"""Unit tests for config.py, src.task_generator, and generate_mutant_patches."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from pydantic import BaseModel

from config import load_config
from src.feature_discovery import FeatureCandidate
from src.llm_client import CachedLLMClient, LLMRole
from src.mutation_checker import MutationChecker, generate_mutant_patches
from src.quality_checker import QualityChecker
from src.solution_generator import SolutionGenerator
from src.spec_compiler import SpecCompiler
from src.task_generator import TaskGenerator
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


def test_load_config_reads_settings_yaml() -> None:
    cfg = load_config("config/settings.yaml")
    assert cfg.repo_url == "https://github.com/pallets/click.git"
    assert cfg.min_candidates == 15
    assert cfg.select_count == 5
    assert cfg.min_kill_rate == 0.80
    assert cfg.oracle_repeats == 3


def test_generate_mutant_patches_creates_distinct_diffs() -> None:
    cand = FeatureCandidate(
        candidate_id="feat-m",
        title="Add option flag",
        description="Support flag.",
        category="cli_parsing",
        target_modules=["greet.py", "cli.py"],
        provenance_ids=["ev-1"],
    )
    compiled = SpecCompiler().compile_one(cand)
    oracle_diff = (
        "diff --git a/greet.py b/greet.py\n"
        "--- a/greet.py\n"
        "+++ b/greet.py\n"
        "@@ -1,2 +1,5 @@\n"
        " def greet(name: str, upper: bool = False) -> str:\n"
        "+    if not name:\n"
        "+        raise ValueError('empty')\n"
        "+    return name.upper() if upper else name\n"
    )
    mut_patches = generate_mutant_patches(oracle_diff, compiled.mutants)
    assert len(mut_patches) == 3
    assert all(mut_patches[m.mutant_id] != oracle_diff for m in compiled.mutants)


def test_task_generator_end_to_end_with_fake_llm_and_docker_runner(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(["init"], repo)
    _git(["config", "user.email", "test@example.com"], repo)
    _git(["config", "user.name", "Test"], repo)
    (repo / "greet.py").write_text("def greet(name: str) -> str:\n    return f'hi {name}'\n", encoding="utf-8")
    _git(["add", "greet.py"], repo)
    _git(["commit", "-m", "init"], repo)

    cand = FeatureCandidate(
        candidate_id="feat-1",
        title="Add upper greeting",
        description="Support upper flag.",
        category="cli_parsing",
        target_modules=["greet.py", "cli.py"],
        provenance_ids=["ev-1"],
    )
    compiled = SpecCompiler().compile_one(cand)
    oracle_diff = (
        "diff --git a/greet.py b/greet.py\n"
        "index 1111111..2222222 100644\n"
        "--- a/greet.py\n"
        "+++ b/greet.py\n"
        "@@ -1,2 +1,4 @@\n"
        " def greet(name: str) -> str:\n"
        "+    if not name:\n"
        "+        return ''\n"
        "     return f'hi {name}'\n"
    )

    def fake_provider(role: LLMRole, model: str, sys_p: str, usr_p: str, schema: type[BaseModel]) -> tuple[str, float]:
        if role == LLMRole.PROPOSER:
            return json.dumps({"feature_id": "feat-1", "rationale": "r", "target_modules": ["greet.py"], "approach_summary": "s"}), 0.01
        if role == LLMRole.SPEC_WRITER:
            return json.dumps({"feature_id": "feat-1", "requirement_ids": ["R1", "R2", "R3"], "spec_summary": "s", "edge_cases": []}), 0.01
        if role == LLMRole.SOLUTION_ENGINEER:
            return json.dumps({"feature_id": "feat-1", "patch_diff": oracle_diff, "modified_files": ["greet.py"], "summary": "s"}), 0.01
        if role == LLMRole.TEST_ENGINEER:
            return json.dumps({
                "feature_id": "feat-1",
                "test_filename": "test_feat_1.py",
                "test_code": compiled.test_code,
                "covered_requirements": ["R1", "R2", "R3"],
            }), 0.01
        return json.dumps({"approved": True, "issues": [], "feedback": "ok"}), 0.01

    def fake_docker(_repo: Path, patch: str | None, _test: str) -> tuple[int, str]:
        if patch == oracle_diff:
            return 0, "4 passed in 0.1s"
        return 1, "FAILED test_task.py::test_feat_1_r1_cli"

    ledger_path = tmp_path / "ledger.jsonl"
    client = CachedLLMClient(cache_dir=tmp_path / "cache", provider_fn=fake_provider)
    tg = TaskGenerator(
        solution_generator=SolutionGenerator(client, repo_dir=repo, ledger_path=ledger_path),
        test_generator=TestGenerator(client, repo_dir=repo, ledger_path=ledger_path, test_runner=lambda *_: (True, "4 passed")),
        mutation_checker=MutationChecker(repo_dir=repo, ledger_path=ledger_path, docker_runner=fake_docker),
        quality_checker=QualityChecker(ledger_path=ledger_path),
    )

    res = tg.build_task(
        task_id="task_1",
        compiled=compiled,
        task_dir=tmp_path / "generated_tasks" / "task_1",
        validation_dir=tmp_path / "validation_results",
    )
    assert res.success is True
    assert res.mutation is not None and res.mutation.kill_rate == 1.0
    assert res.quality is not None and res.quality.passed is True
