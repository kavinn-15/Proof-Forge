"""Stage 5a: Generate unified solution patches with Proposer/Spec Writer/Solution Engineer/Critic loop."""

from __future__ import annotations

import json
import subprocess
from dataclasses import asdict, dataclass, field
from pathlib import Path

from src.ledger import append_entry
from src.llm_client import (
    CachedLLMClient,
    CostCapExceededError,
    CriticOutput,
    LLMRole,
    ProposerOutput,
    SolutionEngineerOutput,
    SpecWriterOutput,
)
from src.spec_compiler import FeatureSpec


@dataclass(frozen=True)
class SolutionIterationLog:
    """Record of a single solution generation attempt."""

    attempt: int
    patch_valid: bool
    critic_approved: bool
    git_apply_stderr: str
    critic_issues: list[str]
    prompt_hashes: dict[str, str]
    total_cost_usd: float


@dataclass(frozen=True)
class SolutionGenerationResult:
    """Final outcome of generating and checking a unified patch for one feature."""

    feature_id: str
    success: bool
    patch_path: str
    patch_diff: str
    modified_files: list[str]
    attempts: int
    iterations: list[SolutionIterationLog] = field(default_factory=list)
    error: str | None = None


def check_patch_with_git_apply(patch_diff: str, repo_dir: Path, patch_file: Path) -> tuple[bool, str]:
    """Write patch_diff to patch_file and run `git apply --check` on a clean checkout."""
    patch_file.parent.mkdir(parents=True, exist_ok=True)
    normalized = patch_diff if patch_diff.endswith("\n") else patch_diff + "\n"
    patch_file.write_text(normalized, encoding="utf-8")

    res = subprocess.run(
        ["git", "apply", "--check", str(patch_file.resolve())],
        cwd=str(repo_dir),
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    return res.returncode == 0, res.stderr.strip()


class SolutionGenerator:
    """Generates a unified diff per task and verifies it with `git apply --check`."""

    def __init__(
        self,
        llm_client: CachedLLMClient,
        *,
        repo_dir: Path | str,
        ledger_path: Path | str = Path("ledger") / "ledger.jsonl",
        max_retries: int = 3,
    ) -> None:
        self.llm_client = llm_client
        self.repo_dir = Path(repo_dir)
        self.ledger_path = Path(ledger_path)
        self.max_retries = max_retries

    def generate(
        self,
        spec: FeatureSpec,
        *,
        output_dir: Path | str,
    ) -> SolutionGenerationResult:
        """Run Proposer -> Spec Writer -> Solution Engineer -> git apply --check -> Critic (max 3 tries)."""
        out_root = Path(output_dir)
        out_root.mkdir(parents=True, exist_ok=True)
        patch_file = out_root / "solution.patch"
        log_file = out_root / "solution_iterations.json"

        # Role 1: Proposer
        proposer_out, h_prop, _ = self.llm_client.call_role(
            role=LLMRole.PROPOSER,
            system_prompt="You are the Proposer. Propose an implementation plan as JSON.",
            user_prompt=json.dumps(asdict(spec), indent=2),
            response_model=ProposerOutput,
        )

        # Role 2: Spec Writer
        spec_out, h_spec, _ = self.llm_client.call_role(
            role=LLMRole.SPEC_WRITER,
            system_prompt="You are the Spec Writer. Summarize requirements and edge cases as JSON.",
            user_prompt=json.dumps(
                {"spec": asdict(spec), "proposal": proposer_out.model_dump()},
                indent=2,
            ),
            response_model=SpecWriterOutput,
        )

        feedback_history: list[str] = []
        iterations: list[SolutionIterationLog] = []
        last_patch = ""
        last_files: list[str] = []
        last_error: str | None = None

        for attempt in range(1, self.max_retries + 1):
            try:
                # Role 3: Solution Engineer
                sol_out, h_sol, _ = self.llm_client.call_role(
                    role=LLMRole.SOLUTION_ENGINEER,
                    system_prompt=(
                        "You are the Solution Engineer. Return a valid unified git diff in JSON "
                        "(fields: feature_id, patch_diff, modified_files, summary)."
                    ),
                    user_prompt=json.dumps(
                        {
                            "feature_id": spec.feature_id,
                            "spec_summary": spec_out.model_dump(),
                            "attempt": attempt,
                            "previous_failures": feedback_history,
                        },
                        indent=2,
                    ),
                    response_model=SolutionEngineerOutput,
                )

                last_patch = sol_out.patch_diff
                last_files = sol_out.modified_files
                patch_ok, git_stderr = check_patch_with_git_apply(
                    sol_out.patch_diff, self.repo_dir, patch_file
                )

                # Role 5: Critic
                critic_out, h_crit, _ = self.llm_client.call_role(
                    role=LLMRole.CRITIC,
                    system_prompt="You are the Critic. Review the patch and git apply status; return JSON.",
                    user_prompt=json.dumps(
                        {
                            "feature_id": spec.feature_id,
                            "patch_valid": patch_ok,
                            "git_apply_stderr": git_stderr,
                            "patch_diff": sol_out.patch_diff,
                            "requirements": [r.req_id for r in spec.requirements],
                        },
                        indent=2,
                    ),
                    response_model=CriticOutput,
                )

                iter_log = SolutionIterationLog(
                    attempt=attempt,
                    patch_valid=patch_ok,
                    critic_approved=critic_out.approved,
                    git_apply_stderr=git_stderr,
                    critic_issues=critic_out.issues,
                    prompt_hashes={
                        "proposer": h_prop,
                        "spec_writer": h_spec,
                        "solution_engineer": h_sol,
                        "critic": h_crit,
                    },
                    total_cost_usd=self.llm_client.total_cost_usd,
                )
                iterations.append(iter_log)
                log_file.write_text(
                    json.dumps([asdict(it) for it in iterations], indent=2),
                    encoding="utf-8",
                )

                succeeded = patch_ok and critic_out.approved
                append_entry(
                    command=f"solution_generator:{spec.feature_id}:attempt_{attempt}",
                    exit_code=0 if succeeded else 1,
                    key_results={
                        "feature_id": spec.feature_id,
                        "attempt": attempt,
                        "patch_valid": patch_ok,
                        "critic_approved": critic_out.approved,
                        "cost_usd": self.llm_client.total_cost_usd,
                    },
                    log_path=str(log_file),
                    ledger_path=self.ledger_path,
                )

                if succeeded:
                    return SolutionGenerationResult(
                        feature_id=spec.feature_id,
                        success=True,
                        patch_path=str(patch_file),
                        patch_diff=last_patch,
                        modified_files=last_files,
                        attempts=attempt,
                        iterations=iterations,
                    )

                failure_notes = []
                if not patch_ok:
                    failure_notes.append(f"git apply --check failed: {git_stderr}")
                if not critic_out.approved:
                    failure_notes.append(
                        f"Critic rejected: {'; '.join(critic_out.issues) or critic_out.feedback}"
                    )
                last_error = " | ".join(failure_notes)
                feedback_history.append(f"Attempt {attempt}: {last_error}")

            except CostCapExceededError as exc:
                last_error = str(exc)
                append_entry(
                    command=f"solution_generator:{spec.feature_id}:attempt_{attempt}",
                    exit_code=1,
                    key_results={"feature_id": spec.feature_id, "error": last_error},
                    log_path=str(log_file),
                    ledger_path=self.ledger_path,
                )
                break

        return SolutionGenerationResult(
            feature_id=spec.feature_id,
            success=False,
            patch_path=str(patch_file),
            patch_diff=last_patch,
            modified_files=last_files,
            attempts=len(iterations),
            iterations=iterations,
            error=last_error or "Max retries exceeded.",
        )
