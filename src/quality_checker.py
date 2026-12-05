"""Stage 7: Alignment and leakage quality gates for generated tasks."""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path

from src.ledger import append_entry
from src.mutation_checker import MutationCheckReport
from src.spec_compiler import FeatureSpec

TEST_REQ_TAG_RE = re.compile(r'@pytest\.mark\.requirement\(\s*["\'](R\d+)["\']\s*\)')

SOLUTION_LEAK_PATTERNS = (
    re.compile(r"diff --git\b"),
    re.compile(r"^---\s+a/", re.MULTILINE),
    re.compile(r"^\+\+\+\s+b/", re.MULTILINE),
    re.compile(r"\bCliRunner\b"),
    re.compile(r"\bpytest\b"),
    re.compile(r"\bhypothesis\b"),
    re.compile(r"@given\b"),
    re.compile(r"^\s*def\s+test_", re.MULTILINE),
    re.compile(r"^\s*assert\s+", re.MULTILINE),
)

CREDENTIAL_PATTERNS = (
    re.compile(r"\bsk-[A-Za-z0-9_-]{20,}\b"),
    re.compile(r"\bAIza[A-Za-z0-9_-]{20,}\b"),
    re.compile(r"\b(?:OPENAI_API_KEY|GEMINI_API_KEY|GOOGLE_API_KEY)\s*=\s*\S+"),
)


@dataclass(frozen=True)
class QualityReport:
    """Result of running alignment and leakage checks on a generated task."""

    feature_id: str
    passed: bool
    alignment_passed: bool
    leakage_passed: bool
    spec_requirements: list[str]
    instruction_requirements: list[str]
    test_requirements: list[str]
    issues: list[str] = field(default_factory=list)

    def to_json(self, output_path: Path | str) -> Path:
        target = Path(output_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(asdict(self), indent=2), encoding="utf-8")
        return target


class QualityChecker:
    """Runs alignment and leakage checks and logs outcomes to the ledger."""

    def __init__(
        self,
        *,
        ledger_path: Path | str = Path("ledger") / "ledger.jsonl",
    ) -> None:
        self.ledger_path = Path(ledger_path)

    def check(
        self,
        spec: FeatureSpec,
        *,
        instruction_md: str,
        test_code: str,
        patch_diff: str = "",
        mutation_report: MutationCheckReport | None = None,
        output_path: Path | str | None = None,
    ) -> QualityReport:
        issues: list[str] = []
        spec_reqs = [r.req_id for r in spec.requirements]
        inst_reqs = [r for r in spec_reqs if r in instruction_md]
        test_reqs = sorted(set(TEST_REQ_TAG_RE.findall(test_code)))

        # Alignment checks
        alignment_ok = True
        missing_in_inst = [r for r in spec_reqs if r not in inst_reqs]
        if missing_in_inst:
            alignment_ok = False
            issues.append(f"Requirements missing from instruction.md: {missing_in_inst}")

        missing_in_tests = [r for r in spec_reqs if r not in test_reqs]
        if missing_in_tests:
            alignment_ok = False
            issues.append(f"Requirements missing from tagged tests: {missing_in_tests}")

        unlisted_in_inst = [r for r in test_reqs if r not in instruction_md]
        if unlisted_in_inst:
            alignment_ok = False
            issues.append(f"Tests reference requirement(s) not stated in instruction.md: {unlisted_in_inst}")

        if mutation_report is not None and not mutation_report.passed:
            alignment_ok = False
            issues.append(
                f"Mutation check failed (kill_rate={mutation_report.kill_rate}, "
                f"every_req_killed={mutation_report.every_req_has_killing_test}, "
                f"oracle_identical={mutation_report.oracle_check.identical_results})."
            )

        # Leakage checks
        leakage_ok = True
        for pattern in SOLUTION_LEAK_PATTERNS:
            if pattern.search(instruction_md):
                leakage_ok = False
                issues.append(f"Leakage in instruction.md matching pattern: {pattern.pattern}")

        for label, content in (("instruction.md", instruction_md), ("tests", test_code), ("patch", patch_diff)):
            for cred_pat in CREDENTIAL_PATTERNS:
                if cred_pat.search(content):
                    leakage_ok = False
                    issues.append(f"Potential credential leaked in {label}.")

        overall = alignment_ok and leakage_ok
        report = QualityReport(
            feature_id=spec.feature_id,
            passed=overall,
            alignment_passed=alignment_ok,
            leakage_passed=leakage_ok,
            spec_requirements=spec_reqs,
            instruction_requirements=inst_reqs,
            test_requirements=test_reqs,
            issues=issues,
        )

        saved_log = str(output_path) if output_path else f"validation_results/{spec.feature_id}_quality.json"
        if output_path:
            report.to_json(output_path)

        append_entry(
            command=f"quality_checker:{spec.feature_id}",
            exit_code=0 if overall else 1,
            key_results={
                "feature_id": spec.feature_id,
                "passed": overall,
                "alignment_passed": alignment_ok,
                "leakage_passed": leakage_ok,
                "issue_count": len(issues),
            },
            log_path=saved_log,
            ledger_path=self.ledger_path,
        )
        return report
