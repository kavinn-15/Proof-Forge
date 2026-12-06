"""Tests for Flask API authentication, repository input validation, command wiring, and CLI args."""

from __future__ import annotations

import time
from pathlib import Path

import pytest

import main
import server
from src.auth_db import AuthStore
from src.oauth_providers import OAuthIdentity


STRONG_PW = "ProofForge#2026"
STRONG_PW_2 = "ProofForge$2027"


@pytest.fixture(autouse=True)
def _isolated_auth_store(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    store = AuthStore(tmp_path / "test_auth.db")
    store.ensure_seed_user("admin@proofforge.local", "ProofForge Admin", STRONG_PW)
    monkeypatch.setattr(server, "AUTH_STORE", store)


def _login_client(client) -> str:  # noqa: ANN001
    res = client.post(
        "/api/auth/login",
        json={"email": "admin@proofforge.local", "password": STRONG_PW},
    )
    assert res.status_code == 200
    return res.get_json()["csrf_token"]


def test_auth_login_logout_and_register_flow(monkeypatch: pytest.MonkeyPatch) -> None:
    sent_otps: list[tuple[str, str]] = []
    welcomed: list[str] = []

    monkeypatch.setenv("SMTP_HOST", "smtp.example.local")
    monkeypatch.setattr(
        server,
        "send_verification_otp_email",
        lambda recipient, _name, otp, ttl_minutes=5: (sent_otps.append((recipient, otp)) or True, None),
    )
    monkeypatch.setattr(
        server,
        "send_welcome_email",
        lambda recipient, _name: (welcomed.append(recipient) or True, None),
    )

    client = server.app.test_client()

    assert client.get("/api/auth/me").get_json() == {"authenticated": False, "user": None, "csrf_token": None}
    assert client.get("/api/dashboard").status_code == 401
    assert client.get("/api/pipeline/status").status_code == 401
    assert client.get("/api/tasks/task_1/zip").status_code == 401
    assert client.get("/api/reports/report.json").status_code == 401
    assert client.get("/api/reports/REPORT.md").status_code == 401
    assert client.post("/api/pipeline/run", json={"resume": True}).status_code == 401
    assert client.post("/api/verify-ledger").status_code == 401

    bad = client.post("/api/auth/login", json={"email": "admin@proofforge.local", "password": "wrong"})
    assert bad.status_code == 401

    csrf = _login_client(client)
    me = client.get("/api/auth/me").get_json()
    assert me["authenticated"] is True
    assert me["user"]["email"] == "admin@proofforge.local"
    assert client.get("/api/dashboard").status_code == 200
    assert client.get("/api/pipeline/status").status_code == 200

    # State-changing request without CSRF token is rejected with 403
    assert client.patch("/api/auth/profile", json={"name": "No CSRF"}).status_code == 403

    out = client.post("/api/auth/logout", headers={"X-CSRF-Token": csrf}).get_json()
    assert out["authenticated"] is False
    assert client.get("/api/auth/me").get_json()["authenticated"] is False

    # Weak password is rejected
    weak_reg = client.post(
        "/api/auth/register",
        json={"name": "Weak", "email": "weak@example.com", "password": "short"},
    )
    assert weak_reg.status_code == 400

    reg = client.post(
        "/api/auth/register",
        json={"name": "Tester", "email": "tester@example.com", "password": STRONG_PW},
    )
    assert reg.status_code == 201
    reg_body = reg.get_json()
    assert reg_body["requires_verification"] is True
    assert reg_body["authenticated"] is False
    assert len(sent_otps) == 1
    otp_code = sent_otps[0][1]
    assert otp_code not in str(reg_body)

    # Unverified user cannot log in with password yet
    unverified_login = client.post(
        "/api/auth/login",
        json={"email": "tester@example.com", "password": STRONG_PW},
    )
    assert unverified_login.status_code == 403
    assert unverified_login.get_json()["requires_verification"] is True

    # Incorrect OTP is rejected
    bad_otp = client.post(
        "/api/auth/verify-otp",
        json={"email": "tester@example.com", "otp": "000000" if otp_code != "000000" else "111111"},
    )
    assert bad_otp.status_code == 400

    # Correct OTP activates account and authenticates
    ok_otp = client.post(
        "/api/auth/verify-otp",
        json={"email": "tester@example.com", "otp": otp_code},
    )
    assert ok_otp.status_code == 200
    assert ok_otp.get_json()["authenticated"] is True
    assert ok_otp.get_json()["user"]["email"] == "tester@example.com"
    tester_csrf = ok_otp.get_json()["csrf_token"]
    assert welcomed == ["tester@example.com"]

    # Duplicate registration is prevented once verified
    dup = client.post(
        "/api/auth/register",
        json={"name": "Dup", "email": "tester@example.com", "password": STRONG_PW},
    )
    assert dup.status_code == 409

    upd = client.patch("/api/auth/profile", json={"name": "Updated Tester"}, headers={"X-CSRF-Token": tester_csrf})
    assert upd.status_code == 200
    assert upd.get_json()["user"]["name"] == "Updated Tester"

    bad_pw = client.patch(
        "/api/auth/profile",
        json={"current_password": "wrong", "new_password": STRONG_PW_2},
        headers={"X-CSRF-Token": tester_csrf},
    )
    assert bad_pw.status_code == 400
    assert bad_pw.get_json()["field"] == "current_password"

    ok_pw = client.patch(
        "/api/auth/profile",
        json={"current_password": STRONG_PW, "new_password": STRONG_PW_2},
        headers={"X-CSRF-Token": tester_csrf},
    )
    assert ok_pw.status_code == 200
    client.post("/api/auth/logout", headers={"X-CSRF-Token": tester_csrf})
    relogin = client.post(
        "/api/auth/login",
        json={"email": "tester@example.com", "password": STRONG_PW_2},
    )
    assert relogin.status_code == 200


def test_pipeline_run_accepts_valid_github_url_and_ref(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: list[tuple[str, list[str]]] = []

    def fake_worker(job_id: str, cmd: list[str]) -> None:
        captured.append((job_id, cmd))
        with server._PIPELINE_LOCK:
            server._PIPELINE_STATE["running"] = False

    class ImmediateThread:
        def __init__(self, target, args, daemon=True):  # noqa: ANN001
            self._target = target
            self._args = args

        def start(self) -> None:
            self._target(*self._args)

    monkeypatch.setattr(server, "_run_pipeline_worker", fake_worker)
    monkeypatch.setattr(server.threading, "Thread", ImmediateThread)
    with server._PIPELINE_LOCK:
        server._PIPELINE_STATE["running"] = False

    client = server.app.test_client()
    csrf = _login_client(client)
    res = client.post(
        "/api/pipeline/run",
        json={"repo_url": "https://github.com/psf/requests", "ref": "v2.32.3"},
        headers={"X-CSRF-Token": csrf},
    )
    assert res.status_code == 202
    data = res.get_json()
    assert data["repo_url"] == "https://github.com/psf/requests.git"
    assert data["ref"] == "v2.32.3"

    assert len(captured) == 1
    cmd = captured[0][1]
    assert "--repo-url" in cmd
    assert cmd[cmd.index("--repo-url") + 1] == "https://github.com/psf/requests.git"
    assert "--clone-dir" in cmd
    assert cmd[cmd.index("--clone-dir") + 1] == "repos/psf_requests"
    assert "--ref" in cmd
    assert cmd[cmd.index("--ref") + 1] == "v2.32.3"


def test_pipeline_run_preserves_default_when_repo_omitted(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: list[list[str]] = []

    def fake_worker(_job_id: str, cmd: list[str]) -> None:
        captured.append(cmd)
        with server._PIPELINE_LOCK:
            server._PIPELINE_STATE["running"] = False

    class ImmediateThread:
        def __init__(self, target, args, daemon=True):  # noqa: ANN001
            self._target = target
            self._args = args

        def start(self) -> None:
            self._target(*self._args)

    monkeypatch.setattr(server, "_run_pipeline_worker", fake_worker)
    monkeypatch.setattr(server.threading, "Thread", ImmediateThread)
    with server._PIPELINE_LOCK:
        server._PIPELINE_STATE["running"] = False

    client = server.app.test_client()
    csrf = _login_client(client)
    res = client.post("/api/pipeline/run", json={"resume": True}, headers={"X-CSRF-Token": csrf})
    assert res.status_code == 202
    assert captured[0][captured[0].index("--repo-url") + 1] == "https://github.com/pallets/click.git"
    assert "--resume" in captured[0]


@pytest.mark.parametrize(
    "bad_url",
    [
        "",
        "   ",
        "http://github.com/pallets/click",
        "https://gitlab.com/pallets/click",
        "file:///etc/passwd",
        "https://github.com/pallets/click;rm -rf /",
        "https://github.com/pallets/../click",
    ],
)
def test_pipeline_run_rejects_invalid_repo_url(bad_url: str) -> None:
    client = server.app.test_client()
    csrf = _login_client(client)
    res = client.post("/api/pipeline/run", json={"repo_url": bad_url}, headers={"X-CSRF-Token": csrf})
    assert res.status_code == 400
    body = res.get_json()
    assert body["field"] == "repo_url"
    assert "error" in body


@pytest.mark.parametrize(
    "bad_ref",
    [
        "main; echo pwned",
        "../secret",
        "--upload-pack=evil",
        "bad ref with spaces",
        "branch.lock",
    ],
)
def test_pipeline_run_rejects_invalid_ref(bad_ref: str) -> None:
    client = server.app.test_client()
    csrf = _login_client(client)
    res = client.post(
        "/api/pipeline/run",
        json={"repo_url": "https://github.com/pallets/click", "ref": bad_ref},
        headers={"X-CSRF-Token": csrf},
    )
    assert res.status_code == 400
    body = res.get_json()
    assert body["field"] == "ref"
    assert "error" in body


def test_main_cli_parses_repo_url_and_ref() -> None:
    args = main.build_parser().parse_args(
        ["run", "--repo-url", "https://github.com/psf/requests.git", "--ref", "main"]
    )
    assert args.subcommand == "run"
    assert args.repo_url == "https://github.com/psf/requests.git"
    assert args.ref == "main"


def test_forgot_and_reset_password_flow(monkeypatch: pytest.MonkeyPatch) -> None:
    sent: list[tuple[str, str, str]] = []

    monkeypatch.setenv("SMTP_HOST", "smtp.example.local")
    monkeypatch.setattr(
        server,
        "send_password_reset_email",
        lambda recipient, reset_url, otp_code: (sent.append((recipient, reset_url, otp_code)) or True, None),
    )

    server.AUTH_STORE.ensure_seed_user("resetuser@example.com", "Reset User", STRONG_PW)

    # Log in in a separate client to verify session invalidation on password reset
    session_client = server.app.test_client()
    assert session_client.post("/api/auth/login", json={"email": "resetuser@example.com", "password": STRONG_PW}).status_code == 200
    assert session_client.get("/api/auth/me").get_json()["authenticated"] is True

    client = server.app.test_client()
    unknown_res = client.post("/api/auth/forgot-password", json={"email": "nobody@example.com"})
    assert unknown_res.status_code == 200
    assert unknown_res.get_json()["email_configured"] is True
    assert len(sent) == 0

    known_res = client.post(
        "/api/auth/forgot-password",
        json={"email": "resetuser@example.com"},
        headers={"Origin": "https://evil.example.com"},
    )
    assert known_res.status_code == 200
    assert known_res.get_json()["message"] == unknown_res.get_json()["message"]
    assert len(sent) == 1
    _rcpt, reset_url, reset_otp = sent[0]
    assert "evil.example.com" not in reset_url
    raw_token = reset_url.split("token=")[1]

    # Verify reset OTP also yields a valid single-use reset token
    otp_verify = client.post("/api/auth/verify-reset-otp", json={"email": "resetuser@example.com", "otp": reset_otp})
    assert otp_verify.status_code == 200
    token_from_otp = otp_verify.get_json()["reset_token"]
    assert token_from_otp != raw_token

    reset_res = client.post(
        "/api/auth/reset-password",
        json={"token": token_from_otp, "new_password": STRONG_PW_2},
    )
    assert reset_res.status_code == 200

    # Token is single-use
    reuse_res = client.post(
        "/api/auth/reset-password",
        json={"token": token_from_otp, "new_password": STRONG_PW_2},
    )
    assert reuse_res.status_code == 400

    # Existing session was invalidated after password reset
    assert session_client.get("/api/auth/me").get_json()["authenticated"] is False

    # Login works with new password and fails with old password
    assert client.post("/api/auth/login", json={"email": "resetuser@example.com", "password": STRONG_PW}).status_code == 401
    assert client.post("/api/auth/login", json={"email": "resetuser@example.com", "password": STRONG_PW_2}).status_code == 200


def test_otp_expiration_and_resend_cooldown(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SMTP_HOST", "smtp.example.local")
    sent_otps: list[str] = []
    monkeypatch.setattr(
        server,
        "send_verification_otp_email",
        lambda _r, _n, otp, ttl_minutes=5: (sent_otps.append(otp) or True, None),
    )
    client = server.app.test_client()
    client.post(
        "/api/auth/register",
        json={"name": "Expire User", "email": "expire@example.com", "password": STRONG_PW},
    )
    assert len(sent_otps) == 1

    # Immediate resend hits cooldown
    cooldown_res = client.post("/api/auth/resend-otp", json={"email": "expire@example.com"})
    assert cooldown_res.status_code == 429

    # Bypass cooldown by backdating created_at and test expired OTP rejection
    with server.AUTH_STORE._connect() as conn:
        conn.execute("UPDATE email_otps SET expires_at = ? WHERE email = ?", (time.time() - 10, "expire@example.com"))
    expired_res = client.post("/api/auth/verify-otp", json={"email": "expire@example.com", "otp": sent_otps[0]})
    assert expired_res.status_code == 400
    assert "expired" in expired_res.get_json()["error"].lower()


@pytest.mark.parametrize("provider", ["google"])
def test_oauth_start_and_callback_flow(provider: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "gid")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "gsec")

    monkeypatch.setattr(
        server,
        "exchange_code_for_identity",
        lambda **_kw: OAuthIdentity(
            provider=provider,
            provider_user_id=f"{provider}-uid-123",
            email=f"{provider}.user@example.com",
            name=f"{provider.title()} User",
            email_verified=True,
        ),
    )

    client = server.app.test_client()
    providers_res = client.get("/api/auth/oauth/providers")
    assert providers_res.status_code == 200
    assert providers_res.get_json()["providers"][provider] is True

    start = client.get(f"/api/auth/oauth/{provider}/start?next=/overview")
    assert start.status_code == 302
    assert start.headers["Location"].startswith("https://accounts.google.com/o/oauth2/v2/auth?")

    with client.session_transaction() as sess:
        state = sess["oauth_state"]["state"]

    cb = client.get(f"/api/auth/oauth/{provider}/callback?code=authcode&state={state}")
    assert cb.status_code == 302
    assert "/overview" in cb.headers["Location"]

    me = client.get("/api/auth/me").get_json()
    assert me["authenticated"] is True
    assert me["user"]["email"] == f"{provider}.user@example.com"


@pytest.mark.parametrize("provider", ["apple", "microsoft"])
def test_coming_soon_oauth_providers_without_credentials(provider: str) -> None:
    client = server.app.test_client()
    providers_res = client.get("/api/auth/oauth/providers")
    assert providers_res.status_code == 200
    assert providers_res.get_json()["providers"][provider] is False

    start = client.get(f"/api/auth/oauth/{provider}/start?next=/overview")
    assert start.status_code == 302
    loc = start.headers["Location"]
    assert "appleid.apple.com" not in loc
    assert "login.microsoftonline.com" not in loc
    assert "/login?oauth_error=" in loc
    assert "coming%20soon" in loc.lower()


def test_login_remember_me_sets_session_permanence() -> None:
    client = server.app.test_client()
    ephemeral = client.post(
        "/api/auth/login",
        json={"email": "admin@proofforge.local", "password": STRONG_PW, "remember_me": False},
    )
    assert ephemeral.status_code == 200
    assert "Expires=" not in (ephemeral.headers.get("Set-Cookie") or "")

    persistent = client.post(
        "/api/auth/login",
        json={"email": "admin@proofforge.local", "password": STRONG_PW, "remember_me": True},
    )
    assert persistent.status_code == 200
    assert "Expires=" in (persistent.headers.get("Set-Cookie") or "")
