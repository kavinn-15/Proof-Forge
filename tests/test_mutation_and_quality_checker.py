"""Unit tests for src.mutation_checker and src.quality_checker."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from src.feature_discovery import FeatureCandidate
from src.ledger import verify_ledger
from src.mutation_checker import MutationChecker, run_pytest_in_docker
from src.quality_checker import QualityChecker
from src.spec_compiler import SpecCompiler


def _compiled_sample():
    cand = FeatureCandidate(
        candidate_id="feat-1",
        title="Add compact table formatter",
        description="Render compact aligned columns across formatting and core.",
        category="formatting_help",
        target_modules=["click/formatting.py", "click/core.py"],
        provenance_ids=["ev-1"],
    )
    return SpecCompiler().compile_one(cand)


def test_mutation_checker_strengthens_surviving_mutant_and_checks_3x_oracle(tmp_path: Path) -> None:
    compiled = _compiled_sample()
    ledger_path = tmp_path / "ledger.jsonl"
    oracle_patch = "oracle_patch"
    mutant_patches = {
        compiled.mutants[0].mutant_id: "mut_1",
        compiled.mutants[1].mutant_id: "mut_2",
        compiled.mutants[2].mutant_id: "mut_3_initially_survives",
    }

    def fake_docker_runner(_repo: Path, patch: str | None, test_code: str) -> tuple[int, str]:
        if patch == oracle_patch:
            return 0, "4 passed in 0.12s"
        if patch == "mut_1":
            return 1, "FAILED test_task.py::test_feat_1_r1_cli"
        if patch == "mut_2":
            return 1, "FAILED test_task.py::test_feat_1_r2_cli"
        if patch == "mut_3_initially_survives":
            if "test_strengthened_" in test_code:
                return 1, "FAILED test_task.py::test_strengthened_feat_1_mut_3"
            return 0, "4 passed in 0.12s"
        return 0, "4 passed in 0.12s"

    checker = MutationChecker(
        repo_dir=tmp_path,
        ledger_path=ledger_path,
        min_kill_rate=0.80,
        oracle_repeats=3,
        docker_runner=fake_docker_runner,
    )
    report, strengthened_code = checker.check(
        compiled.spec,
        oracle_patch_diff=oracle_patch,
        mutant_patches=mutant_patches,
        mutants=compiled.mutants,
        test_code=compiled.test_code,
        output_path=tmp_path / "mutation_report.json",
    )

    assert report.passed is True
    assert report.kill_rate == 1.0
    assert report.passed_kill_threshold is True
    assert report.every_req_has_killing_test is True
    assert report.strengthening_attempts == 1
    assert "test_strengthened_" in strengthened_code
    assert report.oracle_check.runs == 3
    assert report.oracle_check.all_passed is True
    assert report.oracle_check.identical_results is True
    assert len(report.traceability_matrix) == 3
    assert all(row.covered for row in report.traceability_matrix)
    assert (tmp_path / "mutation_report.json").exists()

    ver = verify_ledger(ledger_path)
    assert ver.valid is True
    assert ver.entries_checked == 1


def test_mutation_checker_detects_nondeterministic_oracle(tmp_path: Path) -> None:
    compiled = _compiled_sample()
    ledger_path = tmp_path / "ledger.jsonl"
    oracle_calls = 0

    def fake_docker_runner(_repo: Path, patch: str | None, _test_code: str) -> tuple[int, str]:
        nonlocal oracle_calls
        if patch == "oracle":
            oracle_calls += 1
            if oracle_calls == 2:
                return 0, "3 passed in 0.10s"
            return 0, "4 passed in 0.10s"
        return 1, "FAILED test_task.py::test_x"

    checker = MutationChecker(
        repo_dir=tmp_path,
        ledger_path=ledger_path,
        docker_runner=fake_docker_runner,
    )
    report, _ = checker.check(
        compiled.spec,
        oracle_patch_diff="oracle",
        mutant_patches={m.mutant_id: "mut" for m in compiled.mutants},
        mutants=compiled.mutants,
        test_code=compiled.test_code,
    )

    assert report.oracle_check.all_passed is True
    assert report.oracle_check.identical_results is False
    assert report.passed is False


def test_run_pytest_in_docker_handles_timeout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired(cmd=["docker"], timeout=5, output="partial", stderr="err")

    monkeypatch.setattr(subprocess, "run", fake_timeout)
    code, out = run_pytest_in_docker(tmp_path, None, "def test_a(): pass", timeout_seconds=5)
    assert code == -1
    assert "TIMEOUT after 5s" in out


def test_quality_checker_alignment_and_leakage_gates(tmp_path: Path) -> None:
    compiled = _compiled_sample()
    ledger_path = tmp_path / "ledger.jsonl"
    qc = QualityChecker(ledger_path=ledger_path)

    clean_report = qc.check(
        compiled.spec,
        instruction_md=compiled.instruction_md,
        test_code=compiled.test_code,
        patch_diff="diff --git a/x.py b/x.py\n",
        output_path=tmp_path / "quality.json",
    )
    assert clean_report.passed is True
    assert clean_report.alignment_passed is True
    assert clean_report.leakage_passed is True

    # Test leakage + missing requirement
    bad_inst = compiled.instruction_md.replace("R3", "RX") + "\nUse CliRunner here.\n"
    bad_report = qc.check(
        compiled.spec,
        instruction_md=bad_inst,
        test_code=compiled.test_code + "\n# OPENAI_API_KEY=secret12345\n",
    )
    assert bad_report.passed is False
    assert bad_report.alignment_passed is False
    assert bad_report.leakage_passed is False
    assert len(bad_report.issues) >= 3

    ver = verify_ledger(ledger_path)
    assert ver.valid is True
    assert ver.entries_checked == 2
