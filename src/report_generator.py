"""Stage 8: Generate JSON, Markdown, and per-task PASSPORT.md reports strictly from ledger and raw Harbor outputs."""

from __future__ import annotations

import html
import json
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from src.ledger import LedgerEntry, read_ledger, verify_ledger


@dataclass(frozen=True)
class TaskPassport:
    """Fact-only summary for a single generated task derived from ledger and raw outputs."""

    task_id: str
    feature_id: str
    title: str
    provenance: list[str]
    category: str
    modules: list[str]
    requirement_count: int
    test_count: int
    kill_rate: float | None
    flakiness: str
    nop_reward: float | None
    nop_ledger_id: str | None
    oracle_reward: float | None
    oracle_ledger_id: str | None


@dataclass(frozen=True)
class PipelineReport:
    """Structured report built strictly from ledger entries and raw Harbor/validation files."""

    generated_at: str
    ledger_valid: bool
    ledger_entries: int
    ledger_head_hash: str
    total_cost_usd: float
    tasks: list[TaskPassport] = field(default_factory=list)
    raw_harbor_runs: list[dict[str, Any]] = field(default_factory=list)


def _load_json_if_exists(path: Path) -> Any:
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None


def _extract_harbor_runs_from_ledger(
    entries: list[LedgerEntry],
    validation_dir: Path,
) -> dict[str, dict[str, dict[str, Any]]]:
    """Index NOP and Oracle rewards + ledger IDs strictly from ledger and raw Harbor output files."""
    by_task: dict[str, dict[str, dict[str, Any]]] = {}

    for entry in entries:
        kr = entry.key_results or {}
        task_id = kr.get("task_id") or kr.get("feature_id")
        agent = str(kr.get("agent", "")).lower()
        if task_id and agent in {"nop", "oracle"} and "reward" in kr:
            by_task.setdefault(str(task_id), {})[agent] = {
                "reward": kr["reward"],
                "ledger_id": f"#{entry.index}:{entry.hash[:12]}",
                "log_path": entry.log_path,
                "exit_code": entry.exit_code,
            }

    # Also check raw Harbor result JSONs in validation_dir/harbor_*.json if present
    if validation_dir.exists():
        for raw_file in sorted(validation_dir.glob("harbor_*.json")):
            data = _load_json_if_exists(raw_file)
            if not isinstance(data, dict):
                continue
            task_id = data.get("task_id")
            agent = str(data.get("agent", "")).lower()
            if task_id and agent in {"nop", "oracle"} and "reward" in data:
                existing = by_task.setdefault(str(task_id), {}).get(agent, {})
                by_task[str(task_id)][agent] = {
                    "reward": data["reward"],
                    "ledger_id": existing.get("ledger_id") or data.get("ledger_id"),
                    "log_path": str(raw_file),
                    "exit_code": data.get("exit_code"),
                }

    return by_task


def _extract_mutation_from_ledger(entries: list[LedgerEntry], validation_dir: Path) -> dict[str, dict[str, Any]]:
    """Extract kill_rate and flakiness strictly from mutation_checker ledger entries / JSON files."""
    by_feature: dict[str, dict[str, Any]] = {}
    for entry in entries:
        if entry.command.startswith("mutation_checker:"):
            kr = entry.key_results or {}
            fid = str(kr.get("feature_id") or entry.command.split(":", 1)[1])
            identical = kr.get("oracle_identical")
            all_passed = kr.get("oracle_all_passed")
            flakiness = (
                "0/3 flaky (deterministic)"
                if identical is True and all_passed is True
                else ("flaky/failed" if identical is False or all_passed is False else "not run")
            )
            by_feature[fid] = {
                "kill_rate": kr.get("kill_rate"),
                "flakiness": flakiness,
            }

    if validation_dir.exists():
        for mut_file in sorted(validation_dir.glob("*_mutation.json")):
            data = _load_json_if_exists(mut_file)
            if not isinstance(data, dict):
                continue
            fid = str(data.get("feature_id", ""))
            if not fid:
                continue
            oracle = data.get("oracle_check", {})
            identical = oracle.get("identical_results")
            all_passed = oracle.get("all_passed")
            flakiness = (
                f"0/{oracle.get('runs', 3)} flaky (deterministic)"
                if identical is True and all_passed is True
                else ("flaky/failed" if identical is False or all_passed is False else "not run")
            )
            by_feature[fid] = {
                "kill_rate": data.get("kill_rate"),
                "flakiness": flakiness,
            }

    return by_feature


def _count_tests_in_file(test_file: Path) -> int:
    if not test_file.exists():
        return 0
    return sum(
        1
        for line in test_file.read_text(encoding="utf-8", errors="replace").splitlines()
        if line.lstrip().startswith("def test_")
    )


def render_passport_md(passport: TaskPassport) -> str:
    """Render PASSPORT.md for a single task."""
    prov = ", ".join(f"`{p}`" for p in passport.provenance) if passport.provenance else "None"
    mods = ", ".join(f"`{m}`" for m in passport.modules) if passport.modules else "None"
    kill_str = f"{passport.kill_rate * 100:.1f}%" if passport.kill_rate is not None else "Not run"
    nop_str = (
        f"{passport.nop_reward} (ledger `{passport.nop_ledger_id}`)"
        if passport.nop_reward is not None
        else "Not run"
    )
    oracle_str = (
        f"{passport.oracle_reward} (ledger `{passport.oracle_ledger_id}`)"
        if passport.oracle_reward is not None
        else "Not run"
    )

    return (
        f"# Task Passport: `{passport.task_id}`\n\n"
        f"- **Feature ID:** `{passport.feature_id}`\n"
        f"- **Title:** {passport.title}\n"
        f"- **Category:** `{passport.category}`\n"
        f"- **Modules:** {mods}\n"
        f"- **Provenance:** {prov}\n"
        f"- **Requirements:** {passport.requirement_count}\n"
        f"- **Tests:** {passport.test_count}\n"
        f"- **Mutant Kill Rate:** {kill_str}\n"
        f"- **Flakiness (3x Oracle):** {passport.flakiness}\n"
        f"- **NOP Reward:** {nop_str}\n"
        f"- **Oracle Reward:** {oracle_str}\n"
    )


def render_passport_html(passport: TaskPassport) -> str:
    """Render PASSPORT.html for a single task."""
    esc = html.escape
    prov = ", ".join(esc(p) for p in passport.provenance) or "None"
    mods = ", ".join(esc(m) for m in passport.modules) or "None"
    kill_str = f"{passport.kill_rate * 100:.1f}%" if passport.kill_rate is not None else "Not run"
    nop_str = (
        f"{passport.nop_reward} (ledger {esc(str(passport.nop_ledger_id))})"
        if passport.nop_reward is not None
        else "Not run"
    )
    oracle_str = (
        f"{passport.oracle_reward} (ledger {esc(str(passport.oracle_ledger_id))})"
        if passport.oracle_reward is not None
        else "Not run"
    )
    return (
        "<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'>"
        f"<title>Task Passport: {esc(passport.task_id)}</title>"
        "<style>body{font-family:system-ui,sans-serif;max-width:820px;margin:2rem auto;padding:0 1rem;color:#1f2937}"
        "table{border-collapse:collapse;width:100%}th,td{border:1px solid #d1d5db;padding:.5rem .75rem;text-align:left}"
        "th{background:#f3f4f6;width:30%}</style></head><body>"
        f"<h1>Task Passport: {esc(passport.task_id)}</h1>"
        "<table>"
        f"<tr><th>Feature ID</th><td>{esc(passport.feature_id)}</td></tr>"
        f"<tr><th>Title</th><td>{esc(passport.title)}</td></tr>"
        f"<tr><th>Category</th><td>{esc(passport.category)}</td></tr>"
        f"<tr><th>Modules</th><td>{mods}</td></tr>"
        f"<tr><th>Provenance</th><td>{prov}</td></tr>"
        f"<tr><th>Requirements</th><td>{passport.requirement_count}</td></tr>"
        f"<tr><th>Tests</th><td>{passport.test_count}</td></tr>"
        f"<tr><th>Mutant Kill Rate</th><td>{esc(kill_str)}</td></tr>"
        f"<tr><th>Flakiness (3x Oracle)</th><td>{esc(passport.flakiness)}</td></tr>"
        f"<tr><th>NOP Reward</th><td>{nop_str}</td></tr>"
        f"<tr><th>Oracle Reward</th><td>{oracle_str}</td></tr>"
        "</table></body></html>\n"
    )


def render_report_md(report: PipelineReport) -> str:
    """Render the overall Markdown report from PipelineReport."""
    lines = [
        "# ProofForge Validation Report",
        "",
        f"- **Generated At:** {report.generated_at}",
        f"- **Ledger Valid:** `{report.ledger_valid}` ({report.ledger_entries} entries, head `{report.ledger_head_hash[:12]}`)",
        f"- **Recorded LLM Cost (USD):** `${report.total_cost_usd:.4f}`",
        "",
        "## Tasks Summary",
        "",
    ]

    if not report.tasks:
        lines.append("_No generated tasks found._")
    else:
        lines.extend(
            [
                "| Task | Category | Reqs | Tests | Kill Rate | Flakiness | NOP (Ledger) | Oracle (Ledger) |",
                "| :--- | :--- | ---: | ---: | ---: | :--- | :--- | :--- |",
            ]
        )
        for t in report.tasks:
            kr = f"{t.kill_rate * 100:.1f}%" if t.kill_rate is not None else "—"
            nop = f"{t.nop_reward} (`{t.nop_ledger_id}`)" if t.nop_reward is not None else "—"
            ora = f"{t.oracle_reward} (`{t.oracle_ledger_id}`)" if t.oracle_reward is not None else "—"
            lines.append(
                f"| `{t.task_id}` | `{t.category}` | {t.requirement_count} | {t.test_count} | "
                f"{kr} | {t.flakiness} | {nop} | {ora} |"
            )

    return "\n".join(lines).rstrip() + "\n"


class ReportGenerator:
    """Generates report.json, REPORT.md, and PASSPORT.md strictly from ledger and raw outputs."""

    def __init__(
        self,
        *,
        ledger_path: Path | str = Path("ledger") / "ledger.jsonl",
        tasks_dir: Path | str = Path("generated_tasks"),
        validation_dir: Path | str = Path("validation_results"),
    ) -> None:
        self.ledger_path = Path(ledger_path)
        self.tasks_dir = Path(tasks_dir)
        self.validation_dir = Path(validation_dir)

    def build_report(self) -> PipelineReport:
        entries = read_ledger(self.ledger_path) if self.ledger_path.exists() else []
        verification = (
            verify_ledger(self.ledger_path)
            if self.ledger_path.exists()
            else None
        )

        total_cost = 0.0
        for e in entries:
            cost = (e.key_results or {}).get("cost_usd")
            if isinstance(cost, (int, float)):
                total_cost = max(total_cost, float(cost))

        harbor_by_task = _extract_harbor_runs_from_ledger(entries, self.validation_dir)
        mut_by_feature = _extract_mutation_from_ledger(entries, self.validation_dir)

        tasks: list[TaskPassport] = []
        if self.tasks_dir.exists():
            for task_dir in sorted(p for p in self.tasks_dir.iterdir() if p.is_dir()):
                spec_data = _load_json_if_exists(task_dir / "spec.json")
                if not isinstance(spec_data, dict):
                    continue
                task_id = task_dir.name
                feature_id = str(spec_data.get("feature_id", task_id))
                reqs = spec_data.get("requirements", [])

                test_count = 0
                for tf in task_dir.glob("test_*.py"):
                    test_count += _count_tests_in_file(tf)
                tests_subdir = task_dir / "tests"
                if tests_subdir.exists():
                    for tf in tests_subdir.glob("test_*.py"):
                        test_count += _count_tests_in_file(tf)

                mut_info = mut_by_feature.get(feature_id, {})
                harbor_info = harbor_by_task.get(task_id) or harbor_by_task.get(feature_id) or {}
                nop_info = harbor_info.get("nop", {})
                ora_info = harbor_info.get("oracle", {})

                tasks.append(
                    TaskPassport(
                        task_id=task_id,
                        feature_id=feature_id,
                        title=str(spec_data.get("title", task_id)),
                        provenance=list(spec_data.get("provenance_ids", [])),
                        category=str(spec_data.get("category", "unknown")),
                        modules=list(spec_data.get("target_modules", [])),
                        requirement_count=len(reqs),
                        test_count=test_count,
                        kill_rate=mut_info.get("kill_rate"),
                        flakiness=str(mut_info.get("flakiness", "not run")),
                        nop_reward=nop_info.get("reward"),
                        nop_ledger_id=nop_info.get("ledger_id"),
                        oracle_reward=ora_info.get("reward"),
                        oracle_ledger_id=ora_info.get("ledger_id"),
                    )
                )

        raw_harbor = [
            {"task_id": tid, **agents}
            for tid, agents in sorted(harbor_by_task.items())
        ]

        return PipelineReport(
            generated_at=datetime.now(timezone.utc).isoformat(),
            ledger_valid=verification.valid if verification else False,
            ledger_entries=verification.entries_checked if verification else 0,
            ledger_head_hash=verification.head_hash if verification else ("0" * 64),
            total_cost_usd=round(total_cost, 6),
            tasks=tasks,
            raw_harbor_runs=raw_harbor,
        )

    def write_all(self) -> dict[str, Path]:
        """Build report from ledger/raw outputs and write report.json, REPORT.md, and PASSPORT.md files."""
        report = self.build_report()
        self.validation_dir.mkdir(parents=True, exist_ok=True)

        json_path = self.validation_dir / "report.json"
        md_path = self.validation_dir / "REPORT.md"
        json_path.write_text(json.dumps(asdict(report), indent=2), encoding="utf-8")
        md_path.write_text(render_report_md(report), encoding="utf-8")

        written: dict[str, Path] = {"json": json_path, "markdown": md_path}
        for passport in report.tasks:
            p_path = self.tasks_dir / passport.task_id / "PASSPORT.md"
            h_path = self.tasks_dir / passport.task_id / "PASSPORT.html"
            p_path.parent.mkdir(parents=True, exist_ok=True)
            p_path.write_text(render_passport_md(passport), encoding="utf-8")
            h_path.write_text(render_passport_html(passport), encoding="utf-8")
            written[f"passport_{passport.task_id}"] = p_path
            written[f"passport_html_{passport.task_id}"] = h_path

        return written
