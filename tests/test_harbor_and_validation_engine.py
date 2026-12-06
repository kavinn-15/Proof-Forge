"""Unit tests for src.harbor_builder and src.validation_engine."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from src.harbor_builder import HarborBuilder, HarborNotInstalledError
from src.ledger import verify_ledger
from src.validation_engine import ValidationEngine, classify_harbor_outcome


def test_harbor_builder_rejects_short_sha_and_raises_when_harbor_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(ValueError, match="40-char SHA"):
        HarborBuilder(base_commit_sha40="abc123")

    monkeypatch.setattr("src.harbor_builder.resolve_harbor_executable", lambda: "__nonexistent_harbor_bin__")
    builder = HarborBuilder(base_commit_sha40="a" * 40)
    with pytest.raises(HarborNotInstalledError):
        builder.ensure_harbor_ready()


def test_classify_harbor_outcome_separates_crashes_from_test_failures() -> None:
    assert (
        classify_harbor_outcome(
            agent="nop",
            exit_code=1,
            reward=None,
            combined_output="Cannot connect to the Docker daemon",
        )
        == "docker_or_env_crash"
    )
    assert (
        classify_harbor_outcome(
            agent="nop",
            exit_code=0,
            reward=0.0,
            combined_output="reward=0.0",
        )
        == "passed"
    )
    assert (
        classify_harbor_outcome(
            agent="oracle",
            exit_code=0,
            reward=1.0,
            combined_output="reward=1.0",
        )
        == "passed"
    )
    assert (
        classify_harbor_outcome(
            agent="oracle",
            exit_code=0,
            reward=0.0,
            combined_output="reward=0.0",
        )
        == "test_failure"
    )


def test_validation_engine_logs_nop_and_oracle_runs_to_ledger(tmp_path: Path) -> None:
    ledger_path = tmp_path / "ledger.jsonl"
    task_dir = tmp_path / "task_1"
    task_dir.mkdir()

    def fake_runner(cmd: list[str], _timeout: int) -> subprocess.CompletedProcess[str]:
        agent = cmd[cmd.index("-a") + 1]
        reward = "0.0" if agent == "nop" else "1.0"
        return subprocess.CompletedProcess(
            args=cmd,
            returncode=0,
            stdout=f"Harbor completed: reward={reward}\n",
            stderr="",
        )

    engine = ValidationEngine(ledger_path=ledger_path, runner=fake_runner)
    nop_res = engine.run_agent(task_dir=task_dir, agent="nop", out_dir=tmp_path / "out_nop")
    ora_res = engine.run_agent(task_dir=task_dir, agent="oracle", out_dir=tmp_path / "out_ora")

    assert nop_res.reward == 0.0
    assert nop_res.classification == "passed"
    assert ora_res.reward == 1.0
    assert ora_res.classification == "passed"

    ver = verify_ledger(ledger_path)
    assert ver.valid is True
    assert ver.entries_checked == 2
