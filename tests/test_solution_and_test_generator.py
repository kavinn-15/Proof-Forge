"""Unit tests for src.llm_client, src.solution_generator, and src.test_generator."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest
from pydantic import BaseModel

from src.feature_discovery import FeatureCandidate
from src.ledger import verify_ledger
from src.llm_client import (
    CachedLLMClient,
    CostCapExceededError,
    CriticOutput,
    LLMRole,
    ProposerOutput,
)
from src.solution_generator import SolutionGenerator
from src.spec_compiler import build_feature_spec
from src.test_generator import TestGenerator


def _git(args: list[str], cwd: Path) -> str:
    res = subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        check=True,
    )
    return res.stdout.strip()


def _create_clean_repo(repo_dir: Path) -> None:
    repo_dir.mkdir(parents=True, exist_ok=True)
    _git(["init"], repo_dir)
    _git(["config", "user.email", "test@example.com"], repo_dir)
    _git(["config", "user.name", "Test User"], repo_dir)
    (repo_dir / "greet.py").write_text("def greet(name: str) -> str:\n    return f'hi {name}'\n", encoding="utf-8")
    _git(["add", "greet.py"], repo_dir)
    _git(["commit", "-m", "init"], repo_dir)


def _sample_spec():
    cand = FeatureCandidate(
        candidate_id="feat-1",
        title="Add uppercase greeting option",
        description="Support uppercase output in greet.",
        category="cli_parsing",
        target_modules=["greet.py", "cli.py"],
        provenance_ids=["ev-1"],
    )
    return build_feature_spec(cand)


def test_llm_client_caches_by_prompt_hash_and_enforces_cost_cap(tmp_path: Path) -> None:
    calls = 0

    def fake_provider(role: LLMRole, model: str, sys_p: str, usr_p: str, schema: type[BaseModel]) -> tuple[str, float]:
        nonlocal calls
        calls += 1
        return (
            json.dumps(
                {
                    "feature_id": "feat-1",
                    "rationale": "r",
                    "target_modules": ["a.py"],
                    "approach_summary": "s",
                }
            ),
            0.05,
        )

    client = CachedLLMClient(cache_dir=tmp_path / "cache", max_cost_usd=0.05, provider_fn=fake_provider)

    out1, h1, hit1 = client.call_role(
        role=LLMRole.PROPOSER,
        system_prompt="sys",
        user_prompt="user-1",
        response_model=ProposerOutput,
    )
    out2, h2, hit2 = client.call_role(
        role=LLMRole.PROPOSER,
        system_prompt="sys",
        user_prompt="user-1",
        response_model=ProposerOutput,
    )

    assert hit1 is False
    assert hit2 is True
    assert h1 == h2
    assert calls == 1
    assert out1 == out2
    assert client.total_cost_usd == 0.05

    with pytest.raises(CostCapExceededError):
        client.call_role(
            role=LLMRole.PROPOSER,
            system_prompt="sys",
            user_prompt="user-2",
            response_model=ProposerOutput,
        )


def test_solution_generator_retries_failed_patch_and_logs_ledger(tmp_path: Path) -> None:
    repo_dir = tmp_path / "repo"
    _create_clean_repo(repo_dir)
    ledger_path = tmp_path / "ledger.jsonl"
    spec = _sample_spec()

    valid_diff = (
        "diff --git a/greet.py b/greet.py\n"
        "index 1111111..2222222 100644\n"
        "--- a/greet.py\n"
        "+++ b/greet.py\n"
        "@@ -1,2 +1,3 @@\n"
        "-def greet(name: str) -> str:\n"
        "-    return f'hi {name}'\n"
        "+def greet(name: str, upper: bool = False) -> str:\n"
        "+    msg = f'hi {name}'\n"
        "+    return msg.upper() if upper else msg\n"
    )
    bad_diff = "--- a/nonexistent.py\n+++ b/nonexistent.py\n@@ -1 +1 @@\n-old\n+new\n"

    def fake_provider(role: LLMRole, model: str, sys_p: str, usr_p: str, schema: type[BaseModel]) -> tuple[str, float]:
        if role == LLMRole.PROPOSER:
            return json.dumps({
                "feature_id": "feat-1",
                "rationale": "Add upper flag",
                "target_modules": ["greet.py"],
                "approach_summary": "Extend greet",
            }), 0.01
        if role == LLMRole.SPEC_WRITER:
            return json.dumps({
                "feature_id": "feat-1",
                "requirement_ids": ["R1", "R2", "R3"],
                "spec_summary": "Add upper flag",
                "edge_cases": ["empty name"],
            }), 0.01
        if role == LLMRole.SOLUTION_ENGINEER:
            payload = json.loads(usr_p)
            diff = bad_diff if payload["attempt"] == 1 else valid_diff
            return json.dumps({
                "feature_id": "feat-1",
                "patch_diff": diff,
                "modified_files": ["greet.py"],
                "summary": "Update greet",
            }), 0.01
        if role == LLMRole.CRITIC:
            payload = json.loads(usr_p)
            approved = bool(payload["patch_valid"])
            return json.dumps({
                "approved": approved,
                "issues": [] if approved else ["Patch failed git apply --check"],
                "feedback": "ok" if approved else "fix patch",
            }), 0.01
        raise AssertionError(f"Unexpected role {role}")

    client = CachedLLMClient(cache_dir=tmp_path / "cache", max_cost_usd=1.0, provider_fn=fake_provider)
    gen = SolutionGenerator(client, repo_dir=repo_dir, ledger_path=ledger_path, max_retries=3)
    res = gen.generate(spec, output_dir=tmp_path / "out")

    assert res.success is True
    assert res.attempts == 2
    assert res.iterations[0].patch_valid is False
    assert res.iterations[1].patch_valid is True
    assert res.iterations[1].critic_approved is True
    assert Path(res.patch_path).exists()
    # Base repo must remain clean
    assert _git(["status", "--porcelain"], repo_dir) == ""
    # Every iteration logged in hash-chained ledger
    ver = verify_ledger(ledger_path)
    assert ver.valid is True
    assert ver.entries_checked == 2


def test_test_generator_retries_on_critic_rejection_and_runs_pytest(tmp_path: Path) -> None:
    repo_dir = tmp_path / "repo"
    _create_clean_repo(repo_dir)
    ledger_path = tmp_path / "ledger.jsonl"
    spec = _sample_spec()

    good_test = (
        "from greet import greet\n\n"
        "def test_r1_greet() -> None:\n"
        "    assert greet('world') == 'hi world'\n"
    )
    failing_test = (
        "from greet import greet\n\n"
        "def test_r1_greet() -> None:\n"
        "    assert greet('world') == 'wrong'\n"
    )

    def fake_provider(role: LLMRole, model: str, sys_p: str, usr_p: str, schema: type[BaseModel]) -> tuple[str, float]:
        payload = json.loads(usr_p)
        if role == LLMRole.TEST_ENGINEER:
            code = failing_test if payload["attempt"] == 1 else good_test
            return json.dumps({
                "feature_id": "feat-1",
                "test_filename": "test_feat_1.py",
                "test_code": code,
                "covered_requirements": ["R1", "R2", "R3"],
            }), 0.01
        if role == LLMRole.CRITIC:
            approved = bool(payload["tests_passed"])
            return json.dumps({
                "approved": approved,
                "issues": [] if approved else ["Tests failed in temp copy"],
                "feedback": "ok" if approved else "fix assertion",
            }), 0.01
        raise AssertionError(f"Unexpected role {role}")

    client = CachedLLMClient(cache_dir=tmp_path / "cache", max_cost_usd=1.0, provider_fn=fake_provider)
    gen = TestGenerator(client, repo_dir=repo_dir, ledger_path=ledger_path, max_retries=3)
    res = gen.generate(spec, output_dir=tmp_path / "out")

    assert res.success is True
    assert res.attempts == 2
    assert res.iterations[0].tests_passed is False
    assert res.iterations[1].tests_passed is True
    assert res.iterations[1].critic_approved is True

    ver = verify_ledger(ledger_path)
    assert ver.valid is True
    assert ver.entries_checked == 2
