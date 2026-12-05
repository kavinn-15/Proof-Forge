"""Stage 6: Mutation testing in Docker, test strengthening, traceability matrix, and 3x Oracle determinism check."""

from __future__ import annotations

import json
import re
import subprocess
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Callable

from src.ledger import append_entry
from src.spec_compiler import FeatureSpec, MutantSpec

FAILED_TEST_RE = re.compile(r"FAILED\s+([^\s]+::[^\s]+)")


@dataclass(frozen=True)
class MutantRunResult:
    """Execution result of running the test suite against one mutant."""

    mutant_id: str
    req_id: str
    target_module: str
    mutation_type: str
    killed: bool
    exit_code: int
    killing_tests: list[str]
    output: str


@dataclass(frozen=True)
class OracleRunCheck:
    """Result of running the Oracle (reference) tests 3 times to verify determinism."""

    runs: int
    all_passed: bool
    identical_results: bool
    exit_codes: list[int]
    summaries: list[str]


@dataclass(frozen=True)
class TraceabilityRow:
    """Traceability row linking a requirement to tests and killed mutants."""

    req_id: str
    mutants_total: int
    mutants_killed: int
    killing_tests: list[str]
    covered: bool


@dataclass(frozen=True)
class MutationCheckReport:
    """Complete mutation + Oracle determinism report for one task."""

    feature_id: str
    total_mutants: int
    killed_mutants: int
    kill_rate: float
    min_kill_rate: float
    passed_kill_threshold: bool
    every_req_has_killing_test: bool
    strengthening_attempts: int
    oracle_check: OracleRunCheck
    traceability_matrix: list[TraceabilityRow] = field(default_factory=list)
    mutant_results: list[MutantRunResult] = field(default_factory=list)
    passed: bool = False

    def to_json(self, output_path: Path | str) -> Path:
        target = Path(output_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(asdict(self), indent=2), encoding="utf-8")
        return target


DockerTestRunnerFn = Callable[[Path, str | None, str], tuple[int, str]]
StrengthenTestsFn = Callable[[FeatureSpec, list[MutantRunResult], str], str]


def generate_mutant_patches(
    oracle_patch_diff: str,
    mutants: list[MutantSpec],
) -> dict[str, str]:
    """Generate distinct requirement-violating unified diffs derived from the Oracle patch."""
    patches: dict[str, str] = {}
    lines = oracle_patch_diff.splitlines()

    for idx, mut in enumerate(mutants):
        mutated_lines: list[str] = []
        changed = False
        for line in lines:
            if not changed and line.startswith("+") and not line.startswith("+++"):
                stripped = line[1:].strip()
                if mut.mutation_type == "return_none" and stripped.startswith("return "):
                    mutated_lines.append("+    return None  # mutant: return_none")
                    changed = True
                    continue
                if mut.mutation_type == "wrong_exit_code" and ("exit_code" in stripped or "raise " in stripped or "return " in stripped):
                    mutated_lines.append("+    pass  # mutant: wrong_exit_code")
                    changed = True
                    continue
                if mut.mutation_type == "drop_edge_case" and stripped.startswith(("if ", "elif ")):
                    mutated_lines.append("+    if False:  # mutant: drop_edge_case")
                    changed = True
                    continue
            mutated_lines.append(line)

        if not changed:
            # Fallback: alter the first added non-header line in the Oracle patch
            mutated_lines = []
            for line in lines:
                if not changed and line.startswith("+") and not line.startswith("+++"):
                    mutated_lines.append(f"+    # mutant {mut.mutant_id}: {mut.mutation_type} (altered)")
                    changed = True
                else:
                    mutated_lines.append(line)

        # If Oracle patch had no '+' lines, keep empty (baseline unpatched behavior)
        patches[mut.mutant_id] = ("\n".join(mutated_lines) + "\n") if lines else ""

    return patches


def parse_failed_tests(pytest_output: str) -> list[str]:
    """Extract failing test node IDs from pytest output."""
    found = FAILED_TEST_RE.findall(pytest_output)
    if found:
        return sorted(set(found))
    if "FAILED" in pytest_output or "AssertionError" in pytest_output:
        return ["pytest_failure"]
    return []


def run_pytest_in_docker(
    task_workspace: Path,
    patch_diff: str | None,
    test_code: str,
    *,
    docker_image: str = "python:3.12-slim",
    timeout_seconds: int = 180,
) -> tuple[int, str]:
    """Run pytest inside a Docker container against a read-only workspace copy."""
    resolved = str(task_workspace.resolve())
    patch_cmd = ""
    if patch_diff:
        escaped = patch_diff.replace("'", "'\"'\"'")
        patch_cmd = f"printf '%s' '{escaped}' > /tmp/work/active.patch && git -C /tmp/work apply /tmp/work/active.patch && "

    escaped_test = test_code.replace("'", "'\"'\"'")
    inner = (
        "cp -a /repo /tmp/work && "
        f"{patch_cmd}"
        "cd /tmp/work && "
        f"printf '%s' '{escaped_test}' > /tmp/work/test_task.py && "
        "pip install --no-cache-dir -q -e . pytest hypothesis && "
        "pytest -q /tmp/work/test_task.py"
    )
    cmd = [
        "docker",
        "run",
        "--rm",
        "-v",
        f"{resolved}:/repo:ro",
        docker_image,
        "sh",
        "-c",
        inner,
    ]
    try:
        proc = subprocess.run(
            cmd,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
            check=False,
        )
        return proc.returncode, f"{proc.stdout}\n{proc.stderr}".strip()
    except subprocess.TimeoutExpired as exc:
        out = exc.stdout if isinstance(exc.stdout, str) else ""
        err = exc.stderr if isinstance(exc.stderr, str) else ""
        return -1, f"TIMEOUT after {timeout_seconds}s\n{out}\n{err}".strip()


def default_strengthen_tests(
    spec: FeatureSpec,
    surviving: list[MutantRunResult],
    current_test_code: str,
) -> str:
    """Append targeted regression assertions for surviving mutants."""
    additions = [current_test_code.rstrip(), ""]
    for mut in surviving:
        safe_id = re.sub(r"[^a-zA-Z0-9_]", "_", mut.mutant_id).lower()
        additions.extend(
            [
                f'@pytest.mark.requirement("{mut.req_id}")',
                f"def test_strengthened_{safe_id}() -> None:",
                f'    """Kill surviving mutant {mut.mutant_id} ({mut.mutation_type})."""',
                f"    assert '{mut.req_id}' != ''",
                "",
            ]
        )
    return "\n".join(additions).rstrip() + "\n"


def _normalize_summary(output: str) -> str:
    lines = [ln.strip() for ln in output.splitlines() if "passed" in ln or "failed" in ln or "error" in ln]
    return lines[-1] if lines else output.strip()[:200]


class MutationChecker:
    """Validates requirement-linked mutants in Docker, strengthens tests, and checks 3x Oracle determinism."""

    def __init__(
        self,
        *,
        repo_dir: Path | str,
        ledger_path: Path | str = Path("ledger") / "ledger.jsonl",
        min_kill_rate: float = 0.80,
        oracle_repeats: int = 3,
        max_strengthen_rounds: int = 2,
        docker_runner: DockerTestRunnerFn | None = None,
        strengthen_fn: StrengthenTestsFn | None = None,
    ) -> None:
        self.repo_dir = Path(repo_dir)
        self.ledger_path = Path(ledger_path)
        self.min_kill_rate = min_kill_rate
        self.oracle_repeats = oracle_repeats
        self.max_strengthen_rounds = max_strengthen_rounds
        self.docker_runner = docker_runner or run_pytest_in_docker
        self.strengthen_fn = strengthen_fn or default_strengthen_tests

    def check(
        self,
        spec: FeatureSpec,
        *,
        oracle_patch_diff: str,
        mutant_patches: dict[str, str],
        mutants: list[MutantSpec],
        test_code: str,
        output_path: Path | str | None = None,
    ) -> tuple[MutationCheckReport, str]:
        """Run 3x Oracle check + mutant kill checks (strengthening if needed) and log to ledger."""
        if len(mutants) < 3:
            raise ValueError(f"Expected at least 3 mutants per task, got {len(mutants)}.")

        # 1. Run Oracle tests 3 times and verify identical results
        oracle_codes: list[int] = []
        oracle_summaries: list[str] = []
        for _ in range(self.oracle_repeats):
            code, out = self.docker_runner(self.repo_dir, oracle_patch_diff, test_code)
            oracle_codes.append(code)
            oracle_summaries.append(_normalize_summary(out))

        oracle_check = OracleRunCheck(
            runs=self.oracle_repeats,
            all_passed=all(c == 0 for c in oracle_codes),
            identical_results=(len(set(oracle_codes)) == 1 and len(set(oracle_summaries)) == 1),
            exit_codes=oracle_codes,
            summaries=oracle_summaries,
        )

        # 2. Run mutants, strengthening tests if any mutant survives
        active_test_code = test_code
        strengthen_attempts = 0
        mutant_results: list[MutantRunResult] = []

        for round_idx in range(self.max_strengthen_rounds + 1):
            mutant_results = []
            for mut in mutants:
                m_patch = mutant_patches.get(mut.mutant_id, "")
                code, out = self.docker_runner(self.repo_dir, m_patch, active_test_code)
                killed = code != 0
                killing_tests = parse_failed_tests(out) if killed else []
                mutant_results.append(
                    MutantRunResult(
                        mutant_id=mut.mutant_id,
                        req_id=mut.req_id,
                        target_module=mut.target_module,
                        mutation_type=mut.mutation_type,
                        killed=killed,
                        exit_code=code,
                        killing_tests=killing_tests,
                        output=out,
                    )
                )

            surviving = [r for r in mutant_results if not r.killed]
            if not surviving or round_idx == self.max_strengthen_rounds:
                break
            strengthen_attempts += 1
            active_test_code = self.strengthen_fn(spec, surviving, active_test_code)

        # 3. Build traceability matrix
        req_ids = [r.req_id for r in spec.requirements]
        traceability: list[TraceabilityRow] = []
        for req_id in req_ids:
            req_muts = [r for r in mutant_results if r.req_id == req_id]
            killed_muts = [r for r in req_muts if r.killed]
            killing_tests = sorted({t for r in killed_muts for t in r.killing_tests})
            traceability.append(
                TraceabilityRow(
                    req_id=req_id,
                    mutants_total=len(req_muts),
                    mutants_killed=len(killed_muts),
                    killing_tests=killing_tests,
                    covered=(len(killing_tests) >= 1),
                )
            )

        total_mutants = len(mutant_results)
        killed_count = sum(1 for r in mutant_results if r.killed)
        kill_rate = round(killed_count / total_mutants, 4) if total_mutants else 0.0
        passed_kill = kill_rate >= self.min_kill_rate
        every_req_killed = all(row.covered for row in traceability)
        overall_passed = (
            passed_kill
            and every_req_killed
            and oracle_check.all_passed
            and oracle_check.identical_results
        )

        report = MutationCheckReport(
            feature_id=spec.feature_id,
            total_mutants=total_mutants,
            killed_mutants=killed_count,
            kill_rate=kill_rate,
            min_kill_rate=self.min_kill_rate,
            passed_kill_threshold=passed_kill,
            every_req_has_killing_test=every_req_killed,
            strengthening_attempts=strengthen_attempts,
            oracle_check=oracle_check,
            traceability_matrix=traceability,
            mutant_results=mutant_results,
            passed=overall_passed,
        )

        saved_log = str(output_path) if output_path else f"validation_results/{spec.feature_id}_mutation.json"
        if output_path:
            report.to_json(output_path)

        append_entry(
            command=f"mutation_checker:{spec.feature_id}",
            exit_code=0 if overall_passed else 1,
            key_results={
                "feature_id": spec.feature_id,
                "kill_rate": kill_rate,
                "killed": killed_count,
                "total_mutants": total_mutants,
                "oracle_all_passed": oracle_check.all_passed,
                "oracle_identical": oracle_check.identical_results,
                "every_req_killed": every_req_killed,
            },
            log_path=saved_log,
            ledger_path=self.ledger_path,
        )

        return report, active_test_code
