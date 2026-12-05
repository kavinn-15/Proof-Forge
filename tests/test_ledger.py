"""Unit tests for src.ledger and `main.py verify-ledger`."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from main import main as cli_main
from src.ledger import (
    GENESIS_HASH,
    append_entry,
    read_ledger,
    verify_ledger,
    write_run_manifest,
)


def _populate_sample_ledger(ledger_path: Path) -> None:
    append_entry(
        command="step-1",
        exit_code=0,
        key_results={"ok": True},
        log_path="logs/step1.log",
        ledger_path=ledger_path,
    )
    append_entry(
        command="step-2",
        exit_code=0,
        key_results={"count": 5},
        log_path="logs/step2.log",
        ledger_path=ledger_path,
    )
    append_entry(
        command="step-3",
        exit_code=1,
        key_results={"error": "timeout"},
        log_path="logs/step3.log",
        ledger_path=ledger_path,
    )


def test_append_and_verify_chain(tmp_path: Path) -> None:
    ledger_path = tmp_path / "ledger.jsonl"
    _populate_sample_ledger(ledger_path)

    entries = read_ledger(ledger_path)
    assert len(entries) == 3
    assert entries[0].prev_hash == GENESIS_HASH
    assert entries[1].prev_hash == entries[0].hash
    assert entries[2].prev_hash == entries[1].hash

    res = verify_ledger(ledger_path)
    assert res.valid is True
    assert res.entries_checked == 3
    assert res.head_hash == entries[2].hash
    assert res.error is None


def test_tampering_with_entry_field_is_detected(tmp_path: Path) -> None:
    ledger_path = tmp_path / "ledger.jsonl"
    _populate_sample_ledger(ledger_path)

    lines = ledger_path.read_text(encoding="utf-8").splitlines()
    tampered = json.loads(lines[1])
    tampered["exit_code"] = 99
    lines[1] = json.dumps(tampered, sort_keys=True)
    ledger_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    res = verify_ledger(ledger_path)
    assert res.valid is False
    assert res.entries_checked == 1
    assert "hash mismatch" in (res.error or "")


def test_tampering_with_prev_hash_is_detected(tmp_path: Path) -> None:
    ledger_path = tmp_path / "ledger.jsonl"
    _populate_sample_ledger(ledger_path)

    lines = ledger_path.read_text(encoding="utf-8").splitlines()
    tampered = json.loads(lines[2])
    tampered["prev_hash"] = "f" * 64
    lines[2] = json.dumps(tampered, sort_keys=True)
    ledger_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    res = verify_ledger(ledger_path)
    assert res.valid is False
    assert res.entries_checked == 2
    assert "prev_hash mismatch" in (res.error or "")


def test_deleting_entry_is_detected(tmp_path: Path) -> None:
    ledger_path = tmp_path / "ledger.jsonl"
    _populate_sample_ledger(ledger_path)

    lines = ledger_path.read_text(encoding="utf-8").splitlines()
    del lines[1]
    ledger_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    res = verify_ledger(ledger_path)
    assert res.valid is False
    assert res.entries_checked == 1
    assert "expected index 1" in (res.error or "")


def test_cli_verify_ledger_valid_and_tampered(tmp_path: Path) -> None:
    ledger_path = tmp_path / "ledger.jsonl"
    _populate_sample_ledger(ledger_path)

    assert cli_main(["verify-ledger", "--ledger", str(ledger_path)]) == 0

    lines = ledger_path.read_text(encoding="utf-8").splitlines()
    tampered = json.loads(lines[0])
    tampered["key_results"] = {"ok": False}
    lines[0] = json.dumps(tampered, sort_keys=True)
    ledger_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    assert cli_main(["verify-ledger", "--ledger", str(ledger_path)]) == 1

    proc = subprocess.run(
        [sys.executable, "main.py", "verify-ledger", "--ledger", str(ledger_path)],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 1
    assert "Ledger INVALID" in proc.stdout


def test_write_run_manifest_includes_required_fields_and_prompt_hashes(tmp_path: Path) -> None:
    ledger_path = tmp_path / "ledger.jsonl"
    _populate_sample_ledger(ledger_path)

    prompts_dir = tmp_path / "prompts"
    prompts_dir.mkdir()
    (prompts_dir / "miner.txt").write_text("Mine 5 features.", encoding="utf-8")

    baseline_path = tmp_path / "baseline.json"
    baseline_path.write_text(
        json.dumps({"snapshot": {"tag": "8.1.8", "sha40": "c" * 40}}),
        encoding="utf-8",
    )

    manifest_path = tmp_path / "run_manifest.json"
    write_run_manifest(
        manifest_path=manifest_path,
        baseline_path=baseline_path,
        ledger_path=ledger_path,
        prompts_dir=prompts_dir,
        image_digests={"python:3.12-slim": "sha256:abc"},
        model_names=["gemini-test"],
        harbor_version="0.25.1",
    )

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest["base_commit"] == "c" * 40
    assert manifest["base_tag"] == "8.1.8"
    assert manifest["harbor_version"] == "0.25.1"
    assert manifest["image_digests"] == {"python:3.12-slim": "sha256:abc"}
    assert manifest["model_names"] == ["gemini-test"]
    assert "miner.txt" in manifest["prompt_hashes"]
    assert len(manifest["prompt_hashes"]["miner.txt"]) == 64
    assert manifest["ledger"]["entries"] == 3
    assert manifest["ledger"]["valid"] is True
