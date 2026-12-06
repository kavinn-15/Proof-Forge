"""Lightweight Flask API server for the ProofForge React + Vite dashboard."""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import secrets
import smtplib
import subprocess
import sys
import threading
import time
import uuid
import zipfile
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote

from dotenv import load_dotenv
from flask import Flask, Response, jsonify, redirect, request, session
from flask_cors import CORS

from src.auth_db import AuthStore, validate_password_strength, verify_password
from src.email_service import (
    send_password_changed_email,
    send_password_reset_email,
    send_verification_otp_email,
    send_welcome_email,
    smtp_is_configured,
)
from src.ledger import read_ledger, verify_ledger
from src.oauth_providers import (
    SUPPORTED_PROVIDERS,
    build_authorize_url,
    build_callback_url,
    exchange_code_for_identity,
    generate_pkce_pair,
    is_safe_redirect_path,
    provider_status,
)

load_dotenv()

ROOT = Path(__file__).resolve().parent
LEDGER_PATH = ROOT / "ledger" / "ledger.jsonl"
MANIFEST_PATH = ROOT / "run_manifest.json"
VALIDATION_DIR = ROOT / "validation_results"
TASKS_DIR = ROOT / "generated_tasks"

DEFAULT_ALLOWED_ORIGINS = [
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://localhost:5174",
    "http://127.0.0.1:5174",
    "http://localhost:4173",
    "http://127.0.0.1:4173",
    "http://localhost:8080",
    "http://127.0.0.1:8080",
]
_env_origins = os.getenv("PROOFFORGE_ALLOWED_ORIGINS", "").strip()
ALLOWED_ORIGINS = (
    [o.strip() for o in _env_origins.split(",") if o.strip()]
    if _env_origins
    else DEFAULT_ALLOWED_ORIGINS
)

_is_prod = os.getenv("PROOFFORGE_ENV", "").strip().lower() == "production"
_secret_key = os.getenv("PROOFFORGE_SECRET_KEY", "").strip()
if _is_prod and len(_secret_key) < 32:
    raise RuntimeError("PROOFFORGE_SECRET_KEY (>= 32 chars) is required when PROOFFORGE_ENV=production.")

app = Flask(__name__)
app.secret_key = _secret_key or secrets.token_hex(32)
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=_is_prod or os.getenv("PROOFFORGE_COOKIE_SECURE", "false").strip().lower() == "true",
    PERMANENT_SESSION_LIFETIME=timedelta(days=30),
)
CORS(app, resources={r"/api/*": {"origins": ALLOWED_ORIGINS}}, supports_credentials=True)

AUTH_STORE = AuthStore(Path(os.getenv("PROOFFORGE_AUTH_DB", str(ROOT / "data" / "proofforge_auth.db"))))

_BOOTSTRAP_EMAIL = (os.getenv("PROOFFORGE_BOOTSTRAP_ADMIN_EMAIL") or "").strip().lower()
_BOOTSTRAP_PW = os.getenv("PROOFFORGE_BOOTSTRAP_ADMIN_PASSWORD") or ""
if _BOOTSTRAP_EMAIL and _BOOTSTRAP_PW:
    if validate_password_strength(_BOOTSTRAP_PW) is None:
        AUTH_STORE.ensure_seed_user(_BOOTSTRAP_EMAIL, "ProofForge Admin", _BOOTSTRAP_PW)

FRONTEND_URL = os.getenv("FRONTEND_URL", "http://localhost:5173").strip().rstrip("/")
BACKEND_URL = os.getenv("BACKEND_URL", "http://127.0.0.1:5000").strip().rstrip("/")

_PIPELINE_LOCK = threading.Lock()
_PIPELINE_STATE: dict[str, Any] = {
    "running": False,
    "job_id": None,
    "repo_url": None,
    "ref": None,
    "returncode": None,
    "stdout": "",
    "stderr": "",
    "error": None,
    "started_at": None,
    "finished_at": None,
}

DEFAULT_REPO_URL = "https://github.com/pallets/click.git"
GITHUB_URL_RE = re.compile(r"^https://github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?/?$")
SAFE_REF_RE = re.compile(r"^[A-Za-z0-9._/-]{1,120}$")


def validate_repo_input(repo_url: Any, ref: Any) -> tuple[str, str, str | None, dict[str, str] | None]:
    """Validate GitHub repository URL and optional git ref.

    Returns (normalized_url, clone_dir, cleaned_ref, error_payload).
    """
    if repo_url is None:
        normalized_url = DEFAULT_REPO_URL
        owner, repo = "pallets", "click"
    else:
        if not isinstance(repo_url, str) or not repo_url.strip():
            return "", "", None, {"field": "repo_url", "error": "GitHub repository URL is required."}
        raw_url = repo_url.strip()
        match = GITHUB_URL_RE.match(raw_url)
        if not match or ".." in raw_url:
            return "", "", None, {
                "field": "repo_url",
                "error": "Enter a valid GitHub HTTPS URL (e.g. https://github.com/pallets/click).",
            }
        owner, repo = match.group(1), match.group(2)
        if owner in {".", ".."} or repo in {".", ".."}:
            return "", "", None, {"field": "repo_url", "error": "Invalid GitHub repository path."}
        normalized_url = f"https://github.com/{owner}/{repo}.git"

    cleaned_ref: str | None = None
    if ref is not None:
        if not isinstance(ref, str):
            return "", "", None, {"field": "ref", "error": "Branch, tag, or commit must be a string."}
        stripped_ref = ref.strip()
        if stripped_ref:
            if (
                not SAFE_REF_RE.match(stripped_ref)
                or ".." in stripped_ref
                or stripped_ref.startswith(("-", "/"))
                or stripped_ref.endswith(("/", ".lock"))
            ):
                return "", "", None, {
                    "field": "ref",
                    "error": "Invalid branch, tag, or commit ref. Use alphanumeric, '.', '_', '-', or '/' only.",
                }
            cleaned_ref = stripped_ref

    clone_dir = "repos/click" if (owner.lower() == "pallets" and repo.lower() == "click") else f"repos/{owner}_{repo}"
    return normalized_url, clone_dir, cleaned_ref, None

DEFAULT_PIPELINE_STAGES: dict[str, str] = {
    "repository_preparation": "NOT RUN",
    "baseline_testing": "NOT RUN",
    "repository_analysis": "NOT RUN",
    "feature_discovery": "NOT RUN",
    "task_generation": "NOT RUN",
    "test_generation": "NOT RUN",
    "reference_solution_validation": "NOT RUN",
    "mutation_testing": "NOT RUN",
    "quality_checking": "NOT RUN",
    "harbor_packaging": "NOT RUN",
    "harbor_validation": "NOT RUN",
    "evidence_and_reporting": "NOT RUN",
}


def _load_json(path: Path) -> Any:
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None


def _load_text(path: Path) -> str | None:
    if not path.exists():
        return None
    return path.read_text(encoding="utf-8")


def _zip_directory(directory: Path) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for item in sorted(directory.rglob("*")):
            if item.is_file():
                zf.write(item, arcname=item.relative_to(directory.parent).as_posix())
    buf.seek(0)
    return buf.read()


def _build_ast_summary(ast_data: dict[str, Any] | None) -> dict[str, Any] | None:
    if not ast_data:
        return None
    modules = ast_data.get("modules", [])
    rows = [
        {
            "module": m.get("module_name", ""),
            "path": m.get("rel_path", ""),
            "classes": len(m.get("classes", [])),
            "functions": len(m.get("functions", [])),
            "imports": len(m.get("imports", [])),
        }
        for m in modules
    ]
    return {
        "total_modules": len(modules),
        "total_classes": sum(r["classes"] for r in rows),
        "total_functions": sum(r["functions"] for r in rows),
        "modules": rows,
    }


def _build_gap_groups(gaps: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    if not gaps:
        return []
    by_file: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for item in gaps:
        file_line = str(item.get("file_line", "unknown:0"))
        if ":" in file_line:
            file_part, line_part = file_line.rsplit(":", 1)
            try:
                line_num: int | str = int(line_part)
            except ValueError:
                line_num = line_part
        else:
            file_part, line_num = file_line, 0
        by_file[file_part].append(
            {
                "evidence_id": item.get("evidence_id"),
                "type": item.get("evidence_type", "unknown"),
                "file": file_part,
                "line": line_num,
                "symbol": item.get("symbol", ""),
                "reason": item.get("reason", ""),
                "snippet": item.get("snippet", ""),
            }
        )
    max_count = max((len(v) for v in by_file.values()), default=1)
    return [
        {
            "module": mod,
            "density": round(len(ev) / max_count, 3),
            "evidence": ev,
        }
        for mod, ev in sorted(by_file.items(), key=lambda kv: len(kv[1]), reverse=True)
    ]


@app.get("/api/health")
def api_health() -> Response:
    return jsonify({"status": "ok"})


@app.get("/api/dashboard")
def get_dashboard() -> tuple[Response, int] | Response:
    if not _current_user():
        return jsonify({"error": "Authentication required."}), 401
    manifest = _load_json(MANIFEST_PATH)
    baseline = _load_json(VALIDATION_DIR / "baseline.json")
    ast_index = _build_ast_summary(_load_json(VALIDATION_DIR / "ast_index.json"))
    gap_evidence = _load_json(VALIDATION_DIR / "gap_evidence.json") or []
    discovery = _load_json(VALIDATION_DIR / "discovery.json")
    report_data = _load_json(VALIDATION_DIR / "report.json")
    report_md = _load_text(VALIDATION_DIR / "REPORT.md")
    pipeline_stages = _load_json(VALIDATION_DIR / "pipeline_status.json") or dict(DEFAULT_PIPELINE_STAGES)

    entries = read_ledger(LEDGER_PATH) if LEDGER_PATH.exists() else []
    verification = verify_ledger(LEDGER_PATH) if LEDGER_PATH.exists() else None

    report_tasks_by_id = {
        t.get("task_id"): t for t in (report_data or {}).get("tasks", []) if t.get("task_id")
    }

    tasks: list[dict[str, Any]] = []
    if TASKS_DIR.exists():
        for tdir in sorted(p for p in TASKS_DIR.iterdir() if p.is_dir()):
            spec = _load_json(tdir / "spec.json") or {}
            mutants = _load_json(tdir / "mutants.json")
            passport_md = _load_text(tdir / "PASSPORT.md")
            instruction_md = _load_text(tdir / "instruction.md")
            task_status = _load_json(tdir / "task_status.json") or {}
            rep_task = report_tasks_by_id.get(tdir.name, {})
            feature_id = spec.get("feature_id") or rep_task.get("feature_id") or tdir.name

            ref_val = _load_json(VALIDATION_DIR / f"{feature_id}_ref_validation.json")
            mut_raw = _load_json(VALIDATION_DIR / f"{feature_id}_mutation.json")
            qual_raw = _load_json(VALIDATION_DIR / f"{feature_id}_quality.json")
            pkg_raw = _load_json(VALIDATION_DIR / f"{tdir.name}_harbor_pkg.json")

            tasks.append(
                {
                    "id": tdir.name,
                    "feature_id": feature_id,
                    "title": spec.get("title") or rep_task.get("title") or tdir.name,
                    "description": spec.get("description", ""),
                    "category": spec.get("category") or rep_task.get("category") or "uncategorized",
                    "modules": spec.get("target_modules") or rep_task.get("modules") or [],
                    "provenance": spec.get("provenance_ids") or rep_task.get("provenance") or [],
                    "requirements": [
                        {
                            "id": r.get("req_id", ""),
                            "title": r.get("title", ""),
                            "text": r.get("statement", ""),
                            "examples": r.get("examples", []),
                            "edge_cases": r.get("edge_cases", []),
                        }
                        for r in spec.get("requirements", [])
                    ],
                    "passport_md": passport_md,
                    "instruction_md": instruction_md,
                    "has_mutants": mutants is not None,
                    "stage_statuses": task_status,
                    "ref_validation": ref_val,
                    "mutation": mut_raw,
                    "quality": qual_raw,
                    "harbor_package": pkg_raw,
                    "validation": {
                        "nop": rep_task.get("nop_reward"),
                        "oracle": rep_task.get("oracle_reward"),
                        "nop_status": rep_task.get("nop_status") or task_status.get("harbor_nop", "NOT RUN"),
                        "oracle_status": rep_task.get("oracle_status") or task_status.get("harbor_oracle", "NOT RUN"),
                        "nop_ledger_id": rep_task.get("nop_ledger_id"),
                        "oracle_ledger_id": rep_task.get("oracle_ledger_id"),
                        "kill_rate": rep_task.get("kill_rate"),
                        "flakiness": rep_task.get("flakiness"),
                        "test_count": rep_task.get("test_count"),
                        "errors": rep_task.get("errors", []),
                    },
                }
            )

    mutation_reports: list[dict[str, Any]] = []
    if VALIDATION_DIR.exists():
        for mf in sorted(VALIDATION_DIR.glob("*_mutation.json")):
            mdata = _load_json(mf)
            if isinstance(mdata, dict):
                mutation_reports.append(mdata)

    ledger_list = [
        {
            "id": e.index,
            "index": e.index,
            "ts": e.timestamp,
            "timestamp": e.timestamp,
            "command": e.command,
            "exit_code": e.exit_code,
            "key_results": e.key_results,
            "log_path": e.log_path,
            "prev_hash": e.prev_hash,
            "hash": e.hash,
        }
        for e in entries
    ]

    cost_rows = [
        {
            "index": e.index,
            "timestamp": e.timestamp,
            "command": e.command,
            "cumulative_cost_usd": float(e.key_results["cost_usd"]),
        }
        for e in entries
        if isinstance((e.key_results or {}).get("cost_usd"), (int, float))
    ]

    base_tag = (
        (manifest or {}).get("base_tag")
        or (baseline or {}).get("snapshot", {}).get("tag")
        or None
    )

    active_repo_url = ((baseline or {}).get("snapshot") or {}).get("repo_url") or DEFAULT_REPO_URL
    repo_match = GITHUB_URL_RE.match(str(active_repo_url))
    active_repo_name = f"{repo_match.group(1)}/{repo_match.group(2)}" if repo_match else "pallets/click"

    payload = {
        "summary": {
            "repo": active_repo_name,
            "repo_url": active_repo_url,
            "base_commit": (manifest or {}).get("base_commit"),
            "base_tag": base_tag,
            "updated_at": (manifest or {}).get("updated_at"),
        },
        "pipeline_stages": pipeline_stages,
        "manifest": manifest,
        "baseline": baseline,
        "ast_index": ast_index,
        "gap_evidence": gap_evidence,
        "gap": _build_gap_groups(gap_evidence),
        "discovery": discovery,
        "tasks": tasks,
        "mutation_reports": mutation_reports,
        "ledger": ledger_list,
        "ledger_verification": (
            {
                "valid": verification.valid,
                "entries_checked": verification.entries_checked,
                "head_hash": verification.head_hash,
                "error": verification.error,
            }
            if verification
            else None
        ),
        "cost_rows": cost_rows,
        "report_json": report_data,
        "report_md": report_md,
    }
    return jsonify(payload)


def _client_ip() -> str:
    forwarded = request.headers.get("X-Forwarded-For", "").split(",")[0].strip()
    return forwarded or request.remote_addr or "local"


def _current_user() -> dict[str, Any] | None:
    user = session.get("user")
    sid = session.get("sid")
    if not user or not AUTH_STORE.is_session_valid(sid):
        if user or sid:
            session.pop("user", None)
            session.pop("sid", None)
        return None
    fresh = AUTH_STORE.get_user_by_email(str(user.get("email", "")))
    if not fresh:
        session.pop("user", None)
        session.pop("sid", None)
        return None
    return AUTH_STORE.public_user(fresh)


def _establish_session(user_row: dict[str, Any], remember_me: bool = False) -> dict[str, Any]:
    user_obj = AUTH_STORE.public_user(user_row)
    sid = AUTH_STORE.create_session(user_obj["email"], remember_me=remember_me)
    session.permanent = bool(remember_me)
    session["user"] = user_obj
    session["sid"] = sid
    if not session.get("csrf_token"):
        session["csrf_token"] = secrets.token_urlsafe(32)
    return user_obj


def _verify_csrf() -> tuple[Response, int] | None:
    expected = session.get("csrf_token")
    provided = request.headers.get("X-CSRF-Token", "")
    if not expected or not provided or not secrets.compare_digest(str(expected), str(provided)):
        return jsonify({"error": "Invalid or missing CSRF token."}), 403
    return None


@app.get("/api/auth/me")
def api_auth_me() -> Response:
    user = _current_user()
    if user and not session.get("csrf_token"):
        session["csrf_token"] = secrets.token_urlsafe(32)
    return jsonify({"authenticated": bool(user), "user": user, "csrf_token": session.get("csrf_token") if user else None})


@app.post("/api/auth/login")
def api_auth_login() -> tuple[Response, int] | Response:
    allowed, retry = AUTH_STORE.check_rate_limit(f"login:{_client_ip()}", max_requests=20, window_seconds=300)
    if not allowed:
        return jsonify({"error": f"Too many login attempts. Try again in {retry}s."}), 429

    body = request.get_json(silent=True) or {}
    if not isinstance(body, dict):
        return jsonify({"error": "Invalid JSON request body."}), 400
    email = str(body.get("email") or "").strip().lower()
    password = str(body.get("password") or "")
    if not email:
        return jsonify({"field": "email", "error": "Email is required."}), 400
    if not password:
        return jsonify({"field": "password", "error": "Password is required."}), 400

    record = AUTH_STORE.get_user_by_email(email)
    if not record or not verify_password(record.get("password_hash"), password):
        return jsonify({"error": "Invalid email or password."}), 401

    if not record.get("email_verified"):
        return jsonify(
            {
                "error": "Please verify your email address before signing in.",
                "requires_verification": True,
                "email": record["email"],
            }
        ), 403

    user_obj = _establish_session(record, remember_me=bool(body.get("remember_me")))
    return jsonify({"authenticated": True, "user": user_obj, "csrf_token": session.get("csrf_token")})


@app.post("/api/auth/register")
def api_auth_register() -> tuple[Response, int] | Response:
    allowed, retry = AUTH_STORE.check_rate_limit(f"register:{_client_ip()}", max_requests=12, window_seconds=300)
    if not allowed:
        return jsonify({"error": f"Too many registration attempts. Try again in {retry}s."}), 429

    body = request.get_json(silent=True) or {}
    if not isinstance(body, dict):
        return jsonify({"error": "Invalid JSON request body."}), 400
    email = str(body.get("email") or "").strip().lower()
    name = str(body.get("name") or "").strip() or email.split("@")[0]
    password = str(body.get("password") or "")
    if not email or "@" not in email:
        return jsonify({"field": "email", "error": "Enter a valid email address."}), 400
    pw_err = validate_password_strength(password)
    if pw_err:
        return jsonify({"field": "password", "error": pw_err}), 400

    user_row, err = AUTH_STORE.create_pending_user(email, name, password)
    if err or not user_row:
        return jsonify({"field": "email", "error": err or "Could not register account."}), 409

    otp_code, _ = AUTH_STORE.create_otp(email, "register", enforce_cooldown=False)
    email_configured = smtp_is_configured()
    email_sent = False
    delivery_error: str | None = None
    if otp_code and email_configured:
        email_sent, delivery_error = send_verification_otp_email(email, user_row["name"], otp_code)

    return jsonify(
        {
            "authenticated": False,
            "requires_verification": True,
            "email": email,
            "email_configured": email_configured,
            "email_sent": email_sent,
            "message": (
                "Verification code sent to your email address."
                if email_sent
                else "Account created, but outbound email (SMTP) is not configured or failed to deliver."
                if not email_configured or delivery_error
                else "Account created."
            ),
        }
    ), 201


@app.post("/api/auth/verify-otp")
def api_auth_verify_otp() -> tuple[Response, int] | Response:
    allowed, retry = AUTH_STORE.check_rate_limit(f"verify_otp:{_client_ip()}", max_requests=15, window_seconds=300)
    if not allowed:
        return jsonify({"error": f"Too many verification attempts. Try again in {retry}s."}), 429

    body = request.get_json(silent=True) or {}
    if not isinstance(body, dict):
        return jsonify({"error": "Invalid JSON request body."}), 400
    email = str(body.get("email") or "").strip().lower()
    otp = str(body.get("otp") or "").strip()
    if not email or "@" not in email:
        return jsonify({"field": "email", "error": "Enter a valid email address."}), 400

    ok, err = AUTH_STORE.verify_otp(email, "register", otp)
    if not ok:
        return jsonify({"field": "otp", "error": err or "Invalid or expired verification code."}), 400

    record = AUTH_STORE.get_user_by_email(email)
    if not record:
        return jsonify({"error": "Account not found."}), 404

    if smtp_is_configured():
        send_welcome_email(email, record["name"])

    user_obj = _establish_session(record, remember_me=False)
    return jsonify(
        {
            "authenticated": True,
            "user": user_obj,
            "csrf_token": session.get("csrf_token"),
            "message": "Email verified successfully.",
        }
    )


@app.post("/api/auth/resend-otp")
def api_auth_resend_otp() -> tuple[Response, int] | Response:
    allowed, retry = AUTH_STORE.check_rate_limit(f"resend_otp:{_client_ip()}", max_requests=10, window_seconds=300)
    if not allowed:
        return jsonify({"error": f"Too many resend requests. Try again in {retry}s."}), 429

    body = request.get_json(silent=True) or {}
    if not isinstance(body, dict):
        return jsonify({"error": "Invalid JSON request body."}), 400
    email = str(body.get("email") or "").strip().lower()
    if not email or "@" not in email:
        return jsonify({"field": "email", "error": "Enter a valid email address."}), 400

    record = AUTH_STORE.get_user_by_email(email)
    email_configured = smtp_is_configured()
    if not record or record.get("email_verified"):
        return jsonify(
            {
                "ok": True,
                "email_configured": email_configured,
                "cooldown_seconds": 45,
                "message": "If an unverified account exists for that email, a new verification code has been issued.",
            }
        )

    otp_code, wait = AUTH_STORE.create_otp(email, "register", enforce_cooldown=True)
    if wait > 0:
        return jsonify({"error": f"Please wait {wait} seconds before requesting a new code.", "retry_after": wait}), 429

    email_sent = False
    if otp_code and email_configured:
        email_sent, _ = send_verification_otp_email(email, record["name"], otp_code)

    return jsonify(
        {
            "ok": True,
            "email_configured": email_configured,
            "email_sent": email_sent,
            "cooldown_seconds": 45,
            "message": (
                "A new 6-digit verification code has been sent."
                if email_sent
                else "Verification code regenerated, but outbound email (SMTP) is not configured."
            ),
        }
    )


@app.post("/api/auth/logout")
def api_auth_logout() -> tuple[Response, int] | Response:
    if _current_user():
        csrf_err = _verify_csrf()
        if csrf_err:
            return csrf_err
    AUTH_STORE.revoke_session(session.get("sid"))
    session.pop("user", None)
    session.pop("sid", None)
    session.pop("csrf_token", None)
    return jsonify({"authenticated": False, "user": None})


@app.patch("/api/auth/profile")
def api_auth_profile() -> tuple[Response, int] | Response:
    current = _current_user()
    if not current:
        return jsonify({"error": "Authentication required."}), 401
    csrf_err = _verify_csrf()
    if csrf_err:
        return csrf_err

    body = request.get_json(silent=True) or {}
    if not isinstance(body, dict):
        return jsonify({"error": "Invalid JSON request body."}), 400

    email = current["email"]
    new_name = body.get("name")
    current_pw = body.get("current_password")
    new_pw = body.get("new_password")

    updated, err_payload, status_code = AUTH_STORE.update_profile(
        email,
        new_name=str(new_name) if new_name is not None else None,
        current_password=str(current_pw) if current_pw is not None else None,
        new_password=str(new_pw) if new_pw is not None else None,
    )
    if err_payload or not updated:
        return jsonify(err_payload or {"error": "Update failed."}), status_code

    if new_pw is not None and str(new_pw) != "" and smtp_is_configured():
        send_password_changed_email(email)

    user_obj = AUTH_STORE.public_user(updated)
    session["user"] = user_obj
    return jsonify({"authenticated": True, "user": user_obj})


@app.post("/api/auth/forgot-password")
def api_auth_forgot_password() -> tuple[Response, int] | Response:
    allowed, retry = AUTH_STORE.check_rate_limit(f"forgot:{_client_ip()}", max_requests=8, window_seconds=300)
    if not allowed:
        return jsonify({"error": f"Too many password reset requests. Try again in {retry}s."}), 429

    body = request.get_json(silent=True) or {}
    if not isinstance(body, dict):
        return jsonify({"error": "Invalid JSON request body."}), 400
    email = str(body.get("email") or "").strip().lower()
    if not email or "@" not in email:
        return jsonify({"field": "email", "error": "Enter a valid email address."}), 400

    email_configured = smtp_is_configured()
    record = AUTH_STORE.get_user_by_email(email)
    email_sent = False
    if record:
        raw_token = AUTH_STORE.create_reset_token(email)
        otp_code, _ = AUTH_STORE.create_otp(email, "reset_password", enforce_cooldown=False)
        if email_configured and otp_code:
            reset_url = f"{FRONTEND_URL}/reset-password?token={raw_token}"
            sent, _err = send_password_reset_email(email, reset_url, otp_code)
            email_sent = bool(sent)

    return jsonify(
        {
            "ok": True,
            "email_configured": email_configured,
            "email_sent": email_sent,
            "message": (
                "If an account matches that email, password reset instructions have been processed."
                if email_configured
                else "Password reset request recorded, but outbound email (SMTP) is not configured on this server."
            ),
        }
    )


@app.post("/api/auth/verify-reset-otp")
def api_auth_verify_reset_otp() -> tuple[Response, int] | Response:
    allowed, retry = AUTH_STORE.check_rate_limit(f"verify_reset_otp:{_client_ip()}", max_requests=15, window_seconds=300)
    if not allowed:
        return jsonify({"error": f"Too many attempts. Try again in {retry}s."}), 429

    body = request.get_json(silent=True) or {}
    if not isinstance(body, dict):
        return jsonify({"error": "Invalid JSON request body."}), 400
    email = str(body.get("email") or "").strip().lower()
    otp = str(body.get("otp") or "").strip()
    if not email or "@" not in email:
        return jsonify({"field": "email", "error": "Enter a valid email address."}), 400

    ok, err = AUTH_STORE.verify_otp(email, "reset_password", otp)
    if not ok:
        return jsonify({"field": "otp", "error": err or "Invalid or expired reset code."}), 400

    token = AUTH_STORE.create_reset_token(email)
    return jsonify({"ok": True, "reset_token": token})


@app.post("/api/auth/reset-password")
def api_auth_reset_password() -> tuple[Response, int] | Response:
    allowed, retry = AUTH_STORE.check_rate_limit(f"reset_pw:{_client_ip()}", max_requests=10, window_seconds=300)
    if not allowed:
        return jsonify({"error": f"Too many reset attempts. Try again in {retry}s."}), 429

    body = request.get_json(silent=True) or {}
    if not isinstance(body, dict):
        return jsonify({"error": "Invalid JSON request body."}), 400
    token = str(body.get("token") or "").strip()
    new_password = str(body.get("new_password") or "")
    if not token:
        return jsonify({"field": "token", "error": "Reset token is required."}), 400
    pw_err = validate_password_strength(new_password)
    if pw_err:
        return jsonify({"field": "new_password", "error": pw_err}), 400

    email, err = AUTH_STORE.consume_reset_token_and_set_password(token, new_password)
    if err or not email:
        return jsonify({"error": err or "Reset token is invalid or has expired."}), 400

    if smtp_is_configured():
        send_password_changed_email(email)

    return jsonify({"ok": True, "message": "Password has been reset. You can now sign in."})


@app.get("/api/auth/oauth/providers")
def api_auth_oauth_providers() -> Response:
    return jsonify({"providers": provider_status()})


@app.get("/api/auth/oauth/<provider>/start")
def api_auth_oauth_start(provider: str) -> Response:
    if provider == "apple":
        return redirect(f"{FRONTEND_URL}/login?oauth_error={quote('Sign in with Apple is coming soon!')}")
    if provider == "microsoft":
        return redirect(f"{FRONTEND_URL}/login?oauth_error={quote('Sign in with Microsoft is coming soon!')}")
    if provider not in SUPPORTED_PROVIDERS:
        return redirect(f"{FRONTEND_URL}/login?oauth_error={quote('Unsupported OAuth provider.')}")

    statuses = provider_status()
    if not statuses.get(provider):
        return redirect(
            f"{FRONTEND_URL}/login?oauth_error={quote(f'{provider.title()} OAuth is not configured on this server. Set its credentials in .env.')}"
        )

    state = secrets.token_urlsafe(24)
    nonce = secrets.token_urlsafe(24)
    verifier, challenge = generate_pkce_pair()
    raw_next = request.args.get("next", "/overview")
    next_path = raw_next if is_safe_redirect_path(raw_next) else "/overview"

    session["oauth_state"] = {
        "provider": provider,
        "state": state,
        "nonce": nonce,
        "code_verifier": verifier,
        "next": next_path,
    }
    callback_url = build_callback_url(provider, BACKEND_URL or request.host_url)
    auth_url = build_authorize_url(provider, state, challenge, callback_url, nonce=nonce)
    return redirect(auth_url)


@app.route("/api/auth/oauth/<provider>/callback", methods=["GET", "POST"])
def api_auth_oauth_callback(provider: str) -> Response:
    if provider not in SUPPORTED_PROVIDERS:
        return redirect(f"{FRONTEND_URL}/login?oauth_error={quote('Unsupported OAuth provider.')}")

    params = request.form if request.method == "POST" else request.args
    if params.get("error"):
        err_msg = params.get("error_description") or params.get("error") or "Sign-in was cancelled."
        return redirect(f"{FRONTEND_URL}/login?oauth_error={quote(str(err_msg))}")

    saved = session.pop("oauth_state", None)
    returned_state = params.get("state")
    code = params.get("code")
    if not saved or saved.get("provider") != provider or not returned_state or returned_state != saved.get("state"):
        return redirect(f"{FRONTEND_URL}/login?oauth_error={quote('Invalid or expired OAuth state. Please try again.')}")
    if not code:
        return redirect(f"{FRONTEND_URL}/login?oauth_error={quote('Missing authorization code from provider.')}")

    callback_url = build_callback_url(provider, BACKEND_URL or request.host_url)
    try:
        identity = exchange_code_for_identity(
            provider=provider,
            code=str(code),
            code_verifier=str(saved.get("code_verifier", "")),
            callback_url=callback_url,
            apple_user_json=params.get("user"),
            expected_nonce=str(saved.get("nonce", "")),
        )
        user_row, is_new, link_err = AUTH_STORE.upsert_oauth_user(
            provider=identity.provider,
            provider_user_id=identity.provider_user_id,
            email=identity.email,
            name=identity.name,
            email_verified=identity.email_verified,
        )
        if link_err or not user_row:
            return redirect(f"{FRONTEND_URL}/login?oauth_error={quote(link_err or 'Unable to complete OAuth sign-in.')}")

        if is_new and identity.email and smtp_is_configured():
            send_welcome_email(identity.email, user_row["name"])

        _establish_session(user_row, remember_me=True)
        raw_next = saved.get("next") or "/overview"
        next_path = raw_next if is_safe_redirect_path(raw_next) else "/overview"
        return redirect(f"{FRONTEND_URL}{next_path}")
    except Exception as exc:
        return redirect(f"{FRONTEND_URL}/login?oauth_error={quote(str(exc))}")


@app.post("/api/verify-ledger")
def api_verify_ledger() -> tuple[Response, int] | Response:
    if not _current_user():
        return jsonify({"error": "Authentication required."}), 401
    csrf_err = _verify_csrf()
    if csrf_err:
        return csrf_err
    if not LEDGER_PATH.exists():
        return jsonify({"valid": False, "entries_checked": 0, "head_hash": "", "error": "Ledger file not found."})
    res = verify_ledger(LEDGER_PATH)
    return jsonify(
        {
            "valid": res.valid,
            "entries_checked": res.entries_checked,
            "head_hash": res.head_hash,
            "error": res.error,
        }
    )


def _run_pipeline_worker(job_id: str, cmd: list[str]) -> None:
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(ROOT),
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=600,
            check=False,
        )
        err_msg = None
        if proc.returncode != 0:
            lines = [ln.strip() for ln in (proc.stderr or proc.stdout or "").splitlines() if ln.strip()]
            err_msg = lines[-1][:240] if lines else f"Pipeline exited with code {proc.returncode}."
        with _PIPELINE_LOCK:
            _PIPELINE_STATE.update(
                {
                    "running": False,
                    "job_id": job_id,
                    "returncode": proc.returncode,
                    "stdout": proc.stdout,
                    "stderr": proc.stderr,
                    "error": err_msg,
                    "finished_at": datetime.now(timezone.utc).isoformat(),
                }
            )
    except subprocess.TimeoutExpired:
        with _PIPELINE_LOCK:
            _PIPELINE_STATE.update(
                {
                    "running": False,
                    "job_id": job_id,
                    "returncode": -1,
                    "stdout": "",
                    "stderr": "",
                    "error": "Pipeline execution timed out.",
                    "finished_at": datetime.now(timezone.utc).isoformat(),
                }
            )
    except OSError:
        with _PIPELINE_LOCK:
            _PIPELINE_STATE.update(
                {
                    "running": False,
                    "job_id": job_id,
                    "returncode": -1,
                    "stdout": "",
                    "stderr": "",
                    "error": "Failed to launch pipeline process.",
                    "finished_at": datetime.now(timezone.utc).isoformat(),
                }
            )


@app.post("/api/pipeline/run")
def api_run_pipeline() -> tuple[Response, int] | Response:
    if not _current_user():
        return jsonify({"error": "Authentication required."}), 401
    csrf_err = _verify_csrf()
    if csrf_err:
        return csrf_err
    body = request.get_json(silent=True) or {}
    if not isinstance(body, dict):
        return jsonify({"error": "Invalid JSON request body."}), 400

    raw_repo = body.get("repo_url")
    raw_ref = body.get("ref")
    normalized_url, clone_dir, cleaned_ref, val_err = validate_repo_input(raw_repo, raw_ref)
    if val_err is not None:
        return jsonify(val_err), 400

    resume = bool(body.get("resume", True if raw_repo is None else False))
    skip_cache = bool(body.get("skip_llm_cache", False))
    cmd = [
        sys.executable,
        str(ROOT / "main.py"),
        "run",
        "--repo-url",
        normalized_url,
        "--clone-dir",
        clone_dir,
    ]
    if cleaned_ref:
        cmd.extend(["--ref", cleaned_ref])
    if resume:
        cmd.append("--resume")
    if skip_cache:
        cmd.append("--skip-llm-cache")

    with _PIPELINE_LOCK:
        if _PIPELINE_STATE["running"]:
            return jsonify({"error": "Pipeline is already running.", "job_id": _PIPELINE_STATE["job_id"]}), 409
        job_id = str(uuid.uuid4())[:8]
        _PIPELINE_STATE.update(
            {
                "running": True,
                "job_id": job_id,
                "repo_url": normalized_url,
                "ref": cleaned_ref,
                "returncode": None,
                "stdout": "",
                "stderr": "",
                "error": None,
                "started_at": datetime.now(timezone.utc).isoformat(),
                "finished_at": None,
            }
        )

    thread = threading.Thread(target=_run_pipeline_worker, args=(job_id, cmd), daemon=True)
    thread.start()
    return jsonify(
        {
            "job_id": job_id,
            "status": "running",
            "repo_url": normalized_url,
            "ref": cleaned_ref,
        }
    ), 202


@app.get("/api/pipeline/status")
def api_pipeline_status() -> tuple[Response, int] | Response:
    if not _current_user():
        return jsonify({"error": "Authentication required."}), 401
    with _PIPELINE_LOCK:
        state = dict(_PIPELINE_STATE)
    state["pipeline_stages"] = _load_json(VALIDATION_DIR / "pipeline_status.json") or dict(DEFAULT_PIPELINE_STAGES)
    return jsonify(state)


@app.get("/api/tasks/<task_id>/zip")
def api_download_task_zip(task_id: str) -> tuple[Response, int] | Response:
    if not _current_user():
        return jsonify({"error": "Authentication required."}), 401
    if "/" in task_id or "\\" in task_id or ".." in task_id:
        return jsonify({"error": "Invalid task_id"}), 400
    tdir = TASKS_DIR / task_id
    if not tdir.is_dir():
        return jsonify({"error": f"Task {task_id} not found"}), 404
    data = _zip_directory(tdir)
    return Response(
        data,
        mimetype="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{task_id}.zip"'},
    )


@app.get("/api/reports/report.json")
def api_download_report_json() -> tuple[Response, int] | Response:
    if not _current_user():
        return jsonify({"error": "Authentication required."}), 401
    path = VALIDATION_DIR / "report.json"
    if not path.exists():
        return jsonify({"error": "report.json not found"}), 404
    return Response(
        path.read_text(encoding="utf-8"),
        mimetype="application/json",
        headers={"Content-Disposition": 'attachment; filename="report.json"'},
    )


@app.get("/api/reports/REPORT.md")
def api_download_report_md() -> tuple[Response, int] | Response:
    if not _current_user():
        return jsonify({"error": "Authentication required."}), 401
    path = VALIDATION_DIR / "REPORT.md"
    if not path.exists():
        return jsonify({"error": "REPORT.md not found"}), 404
    return Response(
        path.read_text(encoding="utf-8"),
        mimetype="text/markdown",
        headers={"Content-Disposition": 'attachment; filename="REPORT.md"'},
    )


if __name__ == "__main__":
    if len(sys.argv) >= 2 and sys.argv[1] == "bootstrap-admin":
        import getpass

        email = input("Admin email: ").strip().lower()
        name = input("Admin name [ProofForge Admin]: ").strip() or "ProofForge Admin"
        pw = getpass.getpass("Admin password (min 12 chars, upper/lower/digit/special): ")
        err = validate_password_strength(pw)
        if err:
            print(f"Error: {err}", file=sys.stderr)
            sys.exit(1)
        AUTH_STORE.ensure_seed_user(email, name, pw)
        print(f"Bootstrapped admin user: {email}")
        sys.exit(0)
    host = os.getenv("PROOFFORGE_HOST", "127.0.0.1").strip() or "127.0.0.1"
    port = int(os.getenv("PROOFFORGE_PORT", "5000").strip() or "5000")
    app.run(host=host, port=port, debug=False)
