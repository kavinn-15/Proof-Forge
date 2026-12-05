"""Unit tests for src.report_generator and app.py dashboard."""

from __future__ import annotations

import ast
import json
from pathlib import Path

from src.feature_discovery import FeatureCandidate
from src.ledger import append_entry
from src.report_generator import ReportGenerator
from src.spec_compiler import SpecCompiler


def test_report_generator_reads_only_ledger_and_raw_outputs(tmp_path: Path) -> None:
    ledger_path = tmp_path / "ledger.jsonl"
    tasks_dir = tmp_path / "generated_tasks"
    val_dir = tmp_path / "validation_results"

    cand = FeatureCandidate(
        candidate_id="feat-1",
        title="Add table alignment",
        description="Align table columns cleanly.",
        category="formatting_help",
        target_modules=["click/formatting.py", "click/core.py"],
        provenance_ids=["ev-10"],
    )
    compiled = SpecCompiler().compile_one(cand)
    compiled.save(tasks_dir / "task_1")

    # Log mutation, NOP, and Oracle runs in the ledger
    append_entry(
        command="mutation_checker:feat-1",
        exit_code=0,
        key_results={
            "feature_id": "feat-1",
            "kill_rate": 1.0,
            "oracle_all_passed": True,
            "oracle_identical": True,
            "cost_usd": 0.04,
        },
        log_path="validation_results/feat-1_mutation.json",
        ledger_path=ledger_path,
    )
    nop_entry = append_entry(
        command="harbor run -p generated_tasks/task_1 -a nop",
        exit_code=0,
        key_results={"task_id": "task_1", "agent": "nop", "reward": 0.0},
        log_path="validation_results/task_1_nop.log",
        ledger_path=ledger_path,
    )
    ora_entry = append_entry(
        command="harbor run -p generated_tasks/task_1 -a oracle",
        exit_code=0,
        key_results={"task_id": "task_1", "agent": "oracle", "reward": 1.0},
        log_path="validation_results/task_1_oracle.log",
        ledger_path=ledger_path,
    )

    gen = ReportGenerator(
        ledger_path=ledger_path,
        tasks_dir=tasks_dir,
        validation_dir=val_dir,
    )
    written = gen.write_all()

    assert written["json"].exists()
    assert written["markdown"].exists()
    assert written["passport_task_1"].exists()
    assert written["passport_html_task_1"].exists()
    assert "Task Passport: task_1" in written["passport_html_task_1"].read_text(encoding="utf-8")

    report_json = json.loads(written["json"].read_text(encoding="utf-8"))
    assert report_json["ledger_valid"] is True
    assert report_json["ledger_entries"] == 3
    assert report_json["total_cost_usd"] == 0.04
    assert len(report_json["tasks"]) == 1

    task = report_json["tasks"][0]
    assert task["category"] == "formatting_help"
    assert task["modules"] == ["click/formatting.py", "click/core.py"]
    assert task["provenance"] == ["ev-10"]
    assert task["requirement_count"] == 3
    assert task["test_count"] >= 3
    assert task["kill_rate"] == 1.0
    assert "deterministic" in task["flakiness"]
    assert task["nop_reward"] == 0.0
    assert task["nop_ledger_id"] == f"#{nop_entry.index}:{nop_entry.hash[:12]}"
    assert task["oracle_reward"] == 1.0
    assert task["oracle_ledger_id"] == f"#{ora_entry.index}:{ora_entry.hash[:12]}"

    passport_md = written["passport_task_1"].read_text(encoding="utf-8")
    assert "ev-10" in passport_md
    assert "100.0%" in passport_md
    assert f"#{nop_entry.index}:{nop_entry.hash[:12]}" in passport_md
    assert f"#{ora_entry.index}:{ora_entry.hash[:12]}" in passport_md


def test_report_generator_empty_state_never_invents_rewards(tmp_path: Path) -> None:
    ledger_path = tmp_path / "ledger.jsonl"
    tasks_dir = tmp_path / "generated_tasks"
    val_dir = tmp_path / "validation_results"

    cand = FeatureCandidate(
        candidate_id="feat-empty",
        title="Unvalidated task",
        description="No Harbor run yet.",
        category="cli_parsing",
        target_modules=["click/core.py", "click/decorators.py"],
        provenance_ids=["ev-1"],
    )
    SpecCompiler().compile_one(cand).save(tasks_dir / "task_1")

    gen = ReportGenerator(ledger_path=ledger_path, tasks_dir=tasks_dir, validation_dir=val_dir)
    written = gen.write_all()
    report_json = json.loads(written["json"].read_text(encoding="utf-8"))

    task = report_json["tasks"][0]
    assert task["nop_reward"] is None
    assert task["oracle_reward"] is None
    assert task["kill_rate"] is None
    assert "Not run" in written["passport_task_1"].read_text(encoding="utf-8")


def test_app_py_has_valid_syntax_and_all_ten_pages() -> None:
    source = Path("app.py").read_text(encoding="utf-8")
    ast.parse(source)
    for page in (
        "Overview",
        "Repository Analysis",
        "Gap Atlas",
        "Feature Discovery",
        "Generated Tasks",
        "Mutant Gauntlet",
        "Harbor Validation",
        "Evidence Ledger",
        "Cost and Timing",
        "Reports and Downloads",
    ):
        assert page in source
