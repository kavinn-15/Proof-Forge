"""Tests for Flask API authentication, repository input validation, command wiring, and CLI args."""

from __future__ import annotations

import pytest

import main
import server


def _login_client(client) -> None:  # noqa: ANN001
    res = client.post(
        "/api/auth/login",
        json={"email": "admin@proofforge.local", "password": "proofforge"},
    )
    assert res.status_code == 200


def test_auth_login_logout_and_register_flow() -> None:
    client = server.app.test_client()

    assert client.get("/api/auth/me").get_json() == {"authenticated": False, "user": None}
    assert client.post("/api/pipeline/run", json={"resume": True}).status_code == 401
    assert client.post("/api/verify-ledger").status_code == 401

    bad = client.post("/api/auth/login", json={"email": "admin@proofforge.local", "password": "wrong"})
    assert bad.status_code == 401

    _login_client(client)
    me = client.get("/api/auth/me").get_json()
    assert me["authenticated"] is True
    assert me["user"]["email"] == "admin@proofforge.local"

    out = client.post("/api/auth/logout").get_json()
    assert out["authenticated"] is False

    reg = client.post(
        "/api/auth/register",
        json={"name": "Tester", "email": "tester@example.com", "password": "secret123"},
    )
    assert reg.status_code == 201
    assert reg.get_json()["user"]["email"] == "tester@example.com"

    upd = client.patch("/api/auth/profile", json={"name": "Updated Tester"})
    assert upd.status_code == 200
    assert upd.get_json()["user"]["name"] == "Updated Tester"

    bad_pw = client.patch(
        "/api/auth/profile",
        json={"current_password": "wrong", "new_password": "newsecret123"},
    )
    assert bad_pw.status_code == 400
    assert bad_pw.get_json()["field"] == "current_password"

    ok_pw = client.patch(
        "/api/auth/profile",
        json={"current_password": "secret123", "new_password": "newsecret123"},
    )
    assert ok_pw.status_code == 200
    client.post("/api/auth/logout")
    relogin = client.post(
        "/api/auth/login",
        json={"email": "tester@example.com", "password": "newsecret123"},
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
    _login_client(client)
    res = client.post(
        "/api/pipeline/run",
        json={"repo_url": "https://github.com/psf/requests", "ref": "v2.32.3"},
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
    _login_client(client)
    res = client.post("/api/pipeline/run", json={"resume": True})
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
    _login_client(client)
    res = client.post("/api/pipeline/run", json={"repo_url": bad_url})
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
    _login_client(client)
    res = client.post(
        "/api/pipeline/run",
        json={"repo_url": "https://github.com/pallets/click", "ref": bad_ref},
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
