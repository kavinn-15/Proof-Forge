"""Unit tests for src.repository_manager."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from src.repository_manager import (
    SHA40_RE,
    BaselineResult,
    RepoSnapshot,
    RepositoryManager,
    parse_pytest_summary,
    select_latest_stable_tag,
)


def _git(args: list[str], cwd: Path) -> str:
    res = subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        check=False,
    )
    if res.returncode != 0:
        raise RuntimeError(f"git {args} failed ({res.returncode}): {res.stderr}")
    return res.stdout.strip()


def _create_local_git_repo(repo_dir: Path) -> tuple[str, str]:
    """Create a real local git repo with stable and pre-release tags."""
    repo_dir.mkdir(parents=True, exist_ok=True)
    _git(["init"], repo_dir)
    _git(["config", "user.email", "test@example.com"], repo_dir)
    _git(["config", "user.name", "Test User"], repo_dir)

    (repo_dir / "pyproject.toml").write_text("[project]\nname = 'click'\nversion = '8.1.7'\n", encoding="utf-8")
    _git(["add", "pyproject.toml"], repo_dir)
    _git(["commit", "-m", "v8.1.7"], repo_dir)
    _git(["tag", "8.1.7"], repo_dir)

    (repo_dir / "pyproject.toml").write_text("[project]\nname = 'click'\nversion = '8.1.8'\n", encoding="utf-8")
    _git(["add", "pyproject.toml"], repo_dir)
    _git(["commit", "-m", "v8.1.8"], repo_dir)
    _git(["tag", "8.1.8"], repo_dir)
    stable_sha = _git(["rev-parse", "HEAD"], repo_dir)

    (repo_dir / "pyproject.toml").write_text("[project]\nname = 'click'\nversion = '8.2.0rc1'\n", encoding="utf-8")
    _git(["add", "pyproject.toml"], repo_dir)
    _git(["commit", "-m", "v8.2.0rc1"], repo_dir)
    _git(["tag", "8.2.0rc1"], repo_dir)

    return "8.1.8", stable_sha


def test_select_latest_stable_tag_ignores_prereleases() -> None:
    tags = ["8.0.4", "8.1.7", "8.1.10", "8.2.0a1", "8.2.0rc1", "9.0.0.dev0"]
    assert select_latest_stable_tag(tags) == "8.1.10"


def test_select_latest_stable_tag_raises_when_none() -> None:
    with pytest.raises(ValueError, match="No stable release tags"):
        select_latest_stable_tag(["8.2.0a1", "8.2.0rc1"])


def test_parse_pytest_summary() -> None:
    output = "=== 512 passed, 3 skipped in 4.12s ==="
    assert parse_pytest_summary(output) == {"passed": 512, "skipped": 3}

    fail_output = "=== 2 failed, 10 passed, 1 error in 1.50s ==="
    assert parse_pytest_summary(fail_output) == {"passed": 10, "failed": 2, "errors": 1}


def test_clone_and_checkout_selects_stable_tag_and_40_char_sha(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clone_dir = tmp_path / "cloned_click"
    expected_tag, expected_sha = _create_local_git_repo(clone_dir)

    real_run = subprocess.run

    def passthrough_except_fetch(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        if cmd[:2] == ["git", "fetch"]:
            return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="", stderr="")
        return real_run(cmd, **kwargs)

    monkeypatch.setattr(subprocess, "run", passthrough_except_fetch)

    manager = RepositoryManager(clone_dir=clone_dir)
    snapshot = manager.clone_and_checkout()

    assert snapshot.tag == expected_tag
    assert snapshot.sha40 == expected_sha
    assert SHA40_RE.match(snapshot.sha40)
    assert Path(snapshot.clone_dir).exists()


def test_clone_and_checkout_rejects_prerelease_tag(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clone_dir = tmp_path / "cloned_click"
    _create_local_git_repo(clone_dir)

    real_run = subprocess.run

    def passthrough_except_fetch(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        if cmd[:2] == ["git", "fetch"]:
            return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="", stderr="")
        return real_run(cmd, **kwargs)

    monkeypatch.setattr(subprocess, "run", passthrough_except_fetch)

    manager = RepositoryManager(clone_dir=clone_dir)
    with pytest.raises(ValueError, match="not a stable release tag"):
        manager.clone_and_checkout(tag="8.2.0rc1")


def test_run_baseline_in_docker_and_save_result(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo_dir = tmp_path / "click"
    repo_dir.mkdir()
    snapshot = RepoSnapshot(
        repo_url="https://github.com/pallets/click.git",
        clone_dir=str(repo_dir),
        tag="8.1.8",
        sha40="a" * 40,
        checked_out_at="2026-12-01T00:00:00+00:00",
    )
    manager = RepositoryManager(clone_dir=repo_dir, docker_timeout_seconds=60)

    captured_cmd: list[str] = []

    def fake_run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        captured_cmd.extend(cmd)
        return subprocess.CompletedProcess(
            args=cmd,
            returncode=0,
            stdout="=== 600 passed, 2 skipped in 3.21s ===\n",
            stderr="",
        )

    monkeypatch.setattr(subprocess, "run", fake_run)

    result = manager.run_baseline_in_docker(snapshot)
    assert result.passed is True
    assert result.timed_out is False
    assert result.exit_code == 0
    assert result.summary == {"passed": 600, "skipped": 2}
    assert captured_cmd[:3] == ["docker", "run", "--rm"]
    assert any(part.endswith(":/repo:ro") for part in captured_cmd)
    assert "pip install --no-cache-dir -e ." in captured_cmd[-1]

    out_path = tmp_path / "validation_results" / "baseline.json"
    saved = manager.save_baseline_result(snapshot, result, output_path=out_path)
    loaded = json.loads(saved.read_text(encoding="utf-8"))
    assert loaded["snapshot"]["sha40"] == "a" * 40
    assert loaded["baseline"]["passed"] is True


def test_run_baseline_in_docker_handles_timeout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo_dir = tmp_path / "click"
    repo_dir.mkdir()
    snapshot = RepoSnapshot(
        repo_url="https://github.com/pallets/click.git",
        clone_dir=str(repo_dir),
        tag="8.1.8",
        sha40="b" * 40,
        checked_out_at="2026-12-01T00:00:00+00:00",
    )
    manager = RepositoryManager(clone_dir=repo_dir, docker_timeout_seconds=5)

    def fake_timeout(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        raise subprocess.TimeoutExpired(cmd=cmd, timeout=5, output="partial out", stderr="timed out")

    monkeypatch.setattr(subprocess, "run", fake_timeout)

    result: BaselineResult = manager.run_baseline_in_docker(snapshot)
    assert result.passed is False
    assert result.timed_out is True
    assert result.exit_code == -1
    assert "partial out" in result.stdout
