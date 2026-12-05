"""Unit tests for main.py CLI flags (--resume, --task N, --skip-llm-cache, verify-ledger)."""

from __future__ import annotations

import json
from pathlib import Path

from pydantic import BaseModel

from main import build_parser, main as cli_main
from src.llm_client import CachedLLMClient, LLMRole, ProposerOutput


def test_build_parser_supports_resume_task_and_skip_llm_cache() -> None:
    parser = build_parser()
    args = parser.parse_args(["run", "--resume", "--task", "3", "--skip-llm-cache"])
    assert args.subcommand == "run"
    assert args.resume is True
    assert args.task == 3
    assert args.skip_llm_cache is True

    top_args = parser.parse_args(["--resume", "--task", "2", "--skip-llm-cache"])
    assert top_args.resume is True
    assert top_args.task == 2
    assert top_args.skip_llm_cache is True


def test_skip_llm_cache_bypasses_disk_cache(tmp_path: Path) -> None:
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
            0.01,
        )

    client_cached = CachedLLMClient(cache_dir=tmp_path / "cache", skip_cache=False, provider_fn=fake_provider)
    client_cached.call_role(
        role=LLMRole.PROPOSER, system_prompt="s", user_prompt="u", response_model=ProposerOutput
    )
    assert calls == 1

    client_bypass = CachedLLMClient(cache_dir=tmp_path / "cache", skip_cache=True, provider_fn=fake_provider)
    _, _, hit = client_bypass.call_role(
        role=LLMRole.PROPOSER, system_prompt="s", user_prompt="u", response_model=ProposerOutput
    )
    assert hit is False
    assert calls == 2


def test_cli_verify_ledger_runs_on_project_ledger() -> None:
    assert cli_main(["verify-ledger"]) == 0
