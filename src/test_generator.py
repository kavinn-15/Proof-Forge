"""Stage 5b: Generate requirement-tagged pytest suites with Test Engineer / Critic retry loop."""

from __future__ import annotations

import ast
import json
import os
import shutil
import subprocess
import sys
import tempfile
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Callable

from src.ledger import append_entry
from src.llm_client import (
    CachedLLMClient,
    CostCapExceededError,
    CriticOutput,
    LLMRole,
    TestEngineerOutput,
)
from src.spec_compiler import FeatureSpec


@dataclass(frozen=True)
class TestIterationLog:
    """Record of a single test generation attempt."""

    attempt: int
    syntax_valid: bool
    tests_passed: bool
    critic_approved: bool
    test_output: str
    critic_issues: list[str]
    prompt_hashes: dict[str, str]
    total_cost_usd: float


@dataclass(frozen=True)
class TestGenerationResult:
    """Final outcome of generating and verifying tests for one feature."""

    feature_id: str
    success: bool
    test_path: str
    test_code: str
    covered_requirements: list[str]
    attempts: int
    iterations: list[TestIterationLog] = field(default_factory=list)
    error: str | None = None


TestRunnerFn = Callable[[Path, Path, str | None], tuple[bool, str]]


def run_tests_in_temp_copy(
    repo_dir: Path,
    test_file: Path,
    patch_diff: str | None = None,
    *,
    timeout_seconds: int = 120,
) -> tuple[bool, str]:
    """Run pytest in an isolated temporary copy of repo_dir without touching the base repo."""
    with tempfile.TemporaryDirectory() as tmp:
        work_dir = Path(tmp) / "work"
        shutil.copytree(repo_dir, work_dir, ignore=shutil.ignore_patterns(".git", "__pycache__", ".pytest_cache"))

        if patch_diff:
            # Apply unified patch using git apply on an initialized temp repo or patch file
            patch_path = Path(tmp) / "solution.patch"
            normalized = patch_diff if patch_diff.endswith("\n") else patch_diff + "\n"
            patch_path.write_text(normalized, encoding="utf-8")
            subprocess.run(
                ["git", "init"],
                cwd=str(work_dir),
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                check=False,
            )
            apply_res = subprocess.run(
                ["git", "apply", str(patch_path)],
                cwd=str(work_dir),
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
            if apply_res.returncode != 0:
                return False, f"git apply failed: {apply_res.stderr.strip()}"

        dest_test = work_dir / test_file.name
        shutil.copy2(test_file, dest_test)

        env = dict(os.environ)
        src_dir = work_dir / "src"
        if src_dir.is_dir():
            env["PYTHONPATH"] = str(src_dir) + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
        res = subprocess.run(
            [sys.executable, "-m", "pytest", "-q", "-o", "markers=requirement", str(dest_test)],
            cwd=str(work_dir),
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
            check=False,
        )
        combined = f"{res.stdout}\n{res.stderr}".strip()
        return res.returncode == 0, combined


class TestGenerator:
    """Generates pytest suites via Test Engineer + Critic with feedback retries and ledger logging."""

    def __init__(
        self,
        llm_client: CachedLLMClient,
        *,
        repo_dir: Path | str,
        ledger_path: Path | str = Path("ledger") / "ledger.jsonl",
        max_retries: int = 3,
        test_runner: TestRunnerFn | None = None,
    ) -> None:
        self.llm_client = llm_client
        self.repo_dir = Path(repo_dir)
        self.ledger_path = Path(ledger_path)
        self.max_retries = max_retries
        self.test_runner = test_runner or run_tests_in_temp_copy

    def generate(
        self,
        spec: FeatureSpec,
        *,
        output_dir: Path | str,
        patch_diff: str | None = None,
    ) -> TestGenerationResult:
        """Run Test Engineer -> pytest -> Critic loop (max 3 tries, cost capped)."""
        out_root = Path(output_dir)
        out_root.mkdir(parents=True, exist_ok=True)
        log_file = out_root / "test_iterations.json"

        feedback_history: list[str] = []
        iterations: list[TestIterationLog] = []
        last_code = ""
        last_test_path = out_root / f"test_{spec.feature_id.replace('-', '_')}.py"
        last_reqs: list[str] = []
        last_error: str | None = None

        for attempt in range(1, self.max_retries + 1):
            try:
                test_out, h_test, _ = self.llm_client.call_role(
                    role=LLMRole.TEST_ENGINEER,
                    system_prompt=(
                        "You are the Test Engineer. Generate requirement-tagged pytest tests "
                        "using CliRunner (and Hypothesis where appropriate) as JSON."
                    ),
                    user_prompt=json.dumps(
                        {
                            "feature_id": spec.feature_id,
                            "spec": asdict(spec),
                            "attempt": attempt,
                            "previous_failures": feedback_history,
                        },
                        indent=2,
                    ),
                    response_model=TestEngineerOutput,
                )

                last_code = test_out.test_code
                last_reqs = test_out.covered_requirements
                last_test_path = out_root / Path(test_out.test_filename).name
                last_test_path.write_text(last_code, encoding="utf-8")

                syntax_ok = True
                test_output = ""
                tests_passed = False
                try:
                    ast.parse(last_code)
                except SyntaxError as exc:
                    syntax_ok = False
                    test_output = f"SyntaxError: {exc}"

                if syntax_ok:
                    tests_passed, test_output = self.test_runner(
                        self.repo_dir, last_test_path, patch_diff
                    )

                critic_out, h_crit, _ = self.llm_client.call_role(
                    role=LLMRole.CRITIC,
                    system_prompt="You are the Critic. Review the generated tests and test run output; return JSON.",
                    user_prompt=json.dumps(
                        {
                            "feature_id": spec.feature_id,
                            "syntax_valid": syntax_ok,
                            "tests_passed": tests_passed,
                            "test_output": test_output[-2000:],
                            "covered_requirements": last_reqs,
                            "expected_requirements": [r.req_id for r in spec.requirements],
                        },
                        indent=2,
                    ),
                    response_model=CriticOutput,
                )

                iter_log = TestIterationLog(
                    attempt=attempt,
                    syntax_valid=syntax_ok,
                    tests_passed=tests_passed,
                    critic_approved=critic_out.approved,
                    test_output=test_output,
                    critic_issues=critic_out.issues,
                    prompt_hashes={"test_engineer": h_test, "critic": h_crit},
                    total_cost_usd=self.llm_client.total_cost_usd,
                )
                iterations.append(iter_log)
                log_file.write_text(
                    json.dumps([asdict(it) for it in iterations], indent=2),
                    encoding="utf-8",
                )

                succeeded = syntax_ok and tests_passed and critic_out.approved
                append_entry(
                    command=f"test_generator:{spec.feature_id}:attempt_{attempt}",
                    exit_code=0 if succeeded else 1,
                    key_results={
                        "feature_id": spec.feature_id,
                        "attempt": attempt,
                        "syntax_valid": syntax_ok,
                        "tests_passed": tests_passed,
                        "critic_approved": critic_out.approved,
                        "cost_usd": self.llm_client.total_cost_usd,
                    },
                    log_path=str(log_file),
                    ledger_path=self.ledger_path,
                )

                if succeeded:
                    return TestGenerationResult(
                        feature_id=spec.feature_id,
                        success=True,
                        test_path=str(last_test_path),
                        test_code=last_code,
                        covered_requirements=last_reqs,
                        attempts=attempt,
                        iterations=iterations,
                    )

                failure_notes = []
                if not syntax_ok or not tests_passed:
                    failure_notes.append(f"Tests failed: {test_output}")
                if not critic_out.approved:
                    failure_notes.append(
                        f"Critic rejected: {'; '.join(critic_out.issues) or critic_out.feedback}"
                    )
                last_error = " | ".join(failure_notes)
                feedback_history.append(f"Attempt {attempt}: {last_error}")

            except CostCapExceededError as exc:
                last_error = str(exc)
                append_entry(
                    command=f"test_generator:{spec.feature_id}:attempt_{attempt}",
                    exit_code=1,
                    key_results={"feature_id": spec.feature_id, "error": last_error},
                    log_path=str(log_file),
                    ledger_path=self.ledger_path,
                )
                break

        return TestGenerationResult(
            feature_id=spec.feature_id,
            success=False,
            test_path=str(last_test_path),
            test_code=last_code,
            covered_requirements=last_reqs,
            attempts=len(iterations),
            iterations=iterations,
            error=last_error or "Max retries exceeded.",
        )
