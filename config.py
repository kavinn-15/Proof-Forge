"""Central configuration loader for ProofForge."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv


@dataclass(frozen=True)
class ProofForgeConfig:
    """Typed runtime configuration loaded from config/settings.yaml and .env."""

    repo_url: str = "https://github.com/pallets/click.git"
    clone_dir: Path = Path("repos") / "click"
    docker_image: str = "python:3.12-slim"
    docker_timeout_seconds: int = 300
    min_candidates: int = 15
    select_count: int = 5
    min_kill_rate: float = 0.80
    oracle_repeats: int = 3
    max_retries: int = 3
    max_cost_usd: float = 2.0
    model: str = ""
    tasks_dir: Path = Path("generated_tasks")
    validation_dir: Path = Path("validation_results")
    ledger_path: Path = Path("ledger") / "ledger.jsonl"
    prompts_dir: Path = Path("prompts")
    logs_dir: Path = Path("logs")
    reports_dir: Path = Path("reports")


def load_config(settings_path: Path | str = Path("config") / "settings.yaml") -> ProofForgeConfig:
    """Load ProofForgeConfig from YAML settings and environment variables."""
    load_dotenv()
    raw: dict[str, Any] = {}
    path = Path(settings_path)
    if path.exists():
        loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            raw = loaded

    paths = raw.get("paths", {})
    pipeline = raw.get("pipeline", {})
    docker = raw.get("docker", {})
    llm = raw.get("llm", {})

    return ProofForgeConfig(
        repo_url=str(raw.get("repo_url", ProofForgeConfig.repo_url)),
        clone_dir=Path(paths.get("clone_dir", ProofForgeConfig.clone_dir)),
        docker_image=str(docker.get("image", ProofForgeConfig.docker_image)),
        docker_timeout_seconds=int(docker.get("timeout_seconds", ProofForgeConfig.docker_timeout_seconds)),
        min_candidates=int(pipeline.get("min_candidates", ProofForgeConfig.min_candidates)),
        select_count=int(pipeline.get("select_count", ProofForgeConfig.select_count)),
        min_kill_rate=float(pipeline.get("min_kill_rate", ProofForgeConfig.min_kill_rate)),
        oracle_repeats=int(pipeline.get("oracle_repeats", ProofForgeConfig.oracle_repeats)),
        max_retries=int(llm.get("max_retries", ProofForgeConfig.max_retries)),
        max_cost_usd=float(llm.get("max_cost_usd", ProofForgeConfig.max_cost_usd)),
        model=os.getenv("PROOFFORGE_MODEL", "").strip() or str(llm.get("model", "")),
        tasks_dir=Path(paths.get("tasks_dir", ProofForgeConfig.tasks_dir)),
        validation_dir=Path(paths.get("validation_dir", ProofForgeConfig.validation_dir)),
        ledger_path=Path(paths.get("ledger_path", ProofForgeConfig.ledger_path)),
        prompts_dir=Path(paths.get("prompts_dir", ProofForgeConfig.prompts_dir)),
        logs_dir=Path(paths.get("logs_dir", ProofForgeConfig.logs_dir)),
        reports_dir=Path(paths.get("reports_dir", ProofForgeConfig.reports_dir)),
    )
