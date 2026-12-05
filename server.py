"""Lightweight Flask API server for the ProofForge React + Vite dashboard."""

from __future__ import annotations

import io
import json
import os
import re
import secrets
import subprocess
import sys
import threading
import uuid
import zipfile
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from flask import Flask, Response, jsonify, request, session
from flask_cors import CORS
from werkzeug.security import check_password_hash, generate_password_hash

from src.ledger import read_ledger, verify_ledger

ROOT = Path(__file__).resolve().parent
LEDGER_PATH = ROOT / "ledger" / "ledger.jsonl"
MANIFEST_PATH = ROOT / "run_manifest.json"
VALIDATION_DIR = ROOT / "validation_results"
TASKS_DIR = ROOT / "generated_tasks"

DEFAULT_ALLOWED_ORIGINS = [
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://localhost:4173",
    "http://127.0.0.1:4173",
]
_env_origins = os.getenv("PROOFFORGE_ALLOWED_ORIGINS", "").strip()
ALLOWED_ORIGINS = (
    [o.strip() for o in _env_origins.split(",") if o.strip()]
    if _env_origins
    else DEFAULT_ALLOWED_ORIGINS
)

app = Flask(__name__)
app.secret_key = os.getenv("PROOFFORGE_SECRET_KEY", "").strip() or secrets.token_hex(32)
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
)
CORS(app, resources={r"/api/*": {"origins": ALLOWED_ORIGINS}}, supports_credentials=True)

_USERS_LOCK = threading.Lock()
_DEFAULT_USER_EMAIL = os.getenv("PROOFFORGE_AUTH_USER", "admin@proofforge.local").strip().lower()
_DEFAULT_USER_PASSWORD = os.getenv("PROOFFORGE_AUTH_PASSWORD", "proofforge")
_USERS: dict[str, dict[str, str]] = {
    _DEFAULT_USER_EMAIL: {
        "email": _DEFAULT_USER_EMAIL,
        "name": "ProofForge Admin",
        "password_hash": generate_password_hash(_DEFAULT_USER_PASSWORD),
    }
}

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


@app.get("/api/dashboard")
def get_dashboard() -> Response:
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


@app.get("/api/auth/me")
def api_auth_me() -> Response:
    user = session.get("user")
    return jsonify({"authenticated": bool(user), "user": user})


@app.post("/api/auth/login")
def api_auth_login() -> tuple[Response, int] | Response:
    body = request.get_json(silent=True) or {}
    if not isinstance(body, dict):
        return jsonify({"error": "Invalid JSON request body."}), 400
    email = str(body.get("email") or "").strip().lower()
    password = str(body.get("password") or "")
    if not email:
        return jsonify({"field": "email", "error": "Email is required."}), 400
    if not password:
        return jsonify({"field": "password", "error": "Password is required."}), 400

    with _USERS_LOCK:
        record = _USERS.get(email)
    if not record or not check_password_hash(record["password_hash"], password):
        return jsonify({"error": "Invalid email or password."}), 401

    user_obj = {"email": record["email"], "name": record["name"]}
    session["user"] = user_obj
    return jsonify({"authenticated": True, "user": user_obj})


@app.post("/api/auth/register")
def api_auth_register() -> tuple[Response, int] | Response:
    body = request.get_json(silent=True) or {}
    if not isinstance(body, dict):
        return jsonify({"error": "Invalid JSON request body."}), 400
    email = str(body.get("email") or "").strip().lower()
    name = str(body.get("name") or "").strip() or email.split("@")[0]
    password = str(body.get("password") or "")
    if not email or "@" not in email:
        return jsonify({"field": "email", "error": "Enter a valid email address."}), 400
    if len(password) < 6:
        return jsonify({"field": "password", "error": "Password must be at least 6 characters."}), 400

    with _USERS_LOCK:
        if email in _USERS:
            return jsonify({"field": "email", "error": "An account with this email already exists."}), 409
        _USERS[email] = {
            "email": email,
            "name": name[:80],
            "password_hash": generate_password_hash(password),
        }

    user_obj = {"email": email, "name": name[:80]}
    session["user"] = user_obj
    return jsonify({"authenticated": True, "user": user_obj}), 201


@app.post("/api/auth/logout")
def api_auth_logout() -> Response:
    session.pop("user", None)
    return jsonify({"authenticated": False, "user": None})


@app.patch("/api/auth/profile")
def api_auth_profile() -> tuple[Response, int] | Response:
    current = session.get("user")
    if not current:
        return jsonify({"error": "Authentication required."}), 401

    body = request.get_json(silent=True) or {}
    if not isinstance(body, dict):
        return jsonify({"error": "Invalid JSON request body."}), 400

    email = str(current.get("email", "")).lower()
    new_name = body.get("name")
    current_pw = body.get("current_password")
    new_pw = body.get("new_password")

    with _USERS_LOCK:
        record = _USERS.get(email)
        if not record:
            return jsonify({"error": "User account not found."}), 404

        if new_name is not None:
            cleaned_name = str(new_name).strip()
            if not cleaned_name:
                return jsonify({"field": "name", "error": "Display name cannot be empty."}), 400
            record["name"] = cleaned_name[:80]

        if new_pw is not None and str(new_pw) != "":
            if not current_pw or not check_password_hash(record["password_hash"], str(current_pw)):
                return jsonify({"field": "current_password", "error": "Current password is incorrect."}), 400
            if len(str(new_pw)) < 6:
                return jsonify({"field": "new_password", "error": "New password must be at least 6 characters."}), 400
            record["password_hash"] = generate_password_hash(str(new_pw))

        user_obj = {"email": record["email"], "name": record["name"]}
        session["user"] = user_obj

    return jsonify({"authenticated": True, "user": user_obj})


@app.post("/api/verify-ledger")
def api_verify_ledger() -> tuple[Response, int] | Response:
    if not session.get("user"):
        return jsonify({"error": "Authentication required."}), 401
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
    if not session.get("user"):
        return jsonify({"error": "Authentication required."}), 401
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
def api_pipeline_status() -> Response:
    with _PIPELINE_LOCK:
        state = dict(_PIPELINE_STATE)
    state["pipeline_stages"] = _load_json(VALIDATION_DIR / "pipeline_status.json") or dict(DEFAULT_PIPELINE_STAGES)
    return jsonify(state)


@app.get("/api/tasks/<task_id>/zip")
def api_download_task_zip(task_id: str) -> tuple[Response, int] | Response:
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
    path = VALIDATION_DIR / "REPORT.md"
    if not path.exists():
        return jsonify({"error": "REPORT.md not found"}), 404
    return Response(
        path.read_text(encoding="utf-8"),
        mimetype="text/markdown",
        headers={"Content-Disposition": 'attachment; filename="REPORT.md"'},
    )


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=False)
