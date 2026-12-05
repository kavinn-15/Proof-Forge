"""Stage 7b: Harbor NOP and Oracle validation runner with crash classification and ledger logging."""

from __future__ import annotations

import json
import re
import subprocess
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Callable

from src.harbor_builder import HarborNotInstalledError, inspect_harbor_installation
from src.ledger import append_entry

REWARD_RE = re.compile(r"(?:reward|mean_reward)\s*[:=]\s*([0-9]+(?:\.[0-9]+)?)", re.IGNORECASE)
DOCKER_ENV_ERROR_MARKERS = (
    "cannot connect to the docker daemon",
    "docker: command not found",
    "docker is not recognized",
    "error during connect",
    "permission denied while trying to connect to the docker daemon",
    "no space left on device",
    "failed to build",
    "harbor is not recognized",
)


@dataclass(frozen=True)
class HarborRunResult:
    """Result of executing `harbor run` for NOP or Oracle on one task."""

    task_id: str
    agent: str
    command: list[str]
    exit_code: int
    reward: float | None
    classification: str  # "passed" | "test_failure" | "docker_or_env_crash" | "timeout"
    log_path: str
    stdout: str
    stderr: str


def classify_harbor_outcome(
    *,
    agent: str,
    exit_code: int,
    reward: float | None,
    combined_output: str,
    timed_out: bool = False,
) -> str:
    """Classify a Harbor run separately into passed, test_failure, docker_or_env_crash, or timeout."""
    if timed_out:
        return "timeout"
    lower = combined_output.lower()
    if any(marker in lower for marker in DOCKER_ENV_ERROR_MARKERS):
        return "docker_or_env_crash"
    if exit_code != 0 and reward is None:
        return "docker_or_env_crash"
    if agent == "nop":
        return "passed" if reward == 0.0 else "test_failure"
    if agent == "oracle":
        return "passed" if reward == 1.0 else "test_failure"
    return "passed" if exit_code == 0 else "test_failure"


def extract_reward_from_output(output_dir: Path, stdout: str) -> float | None:
    """Extract reward strictly from raw Harbor output files or stdout."""
    if output_dir.exists():
        for json_file in sorted(output_dir.rglob("*.json")):
            try:
                data = json.loads(json_file.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                continue
            if isinstance(data, dict) and isinstance(data.get("reward"), (int, float)):
                return float(data["reward"])

    match = REWARD_RE.search(stdout)
    if match:
        return float(match.group(1))
    return None


CommandRunnerFn = Callable[[list[str], int], subprocess.CompletedProcess[str]]


def _default_runner(cmd: list[str], timeout: int) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        cmd,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


class ValidationEngine:
    """Runs Harbor NOP and Oracle validations with timeouts, crash classification, and ledger logging."""

    def __init__(
        self,
        *,
        ledger_path: Path | str = Path("ledger") / "ledger.jsonl",
        timeout_seconds: int = 300,
        runner: CommandRunnerFn | None = None,
    ) -> None:
        self.ledger_path = Path(ledger_path)
        self.timeout_seconds = timeout_seconds
        self.runner = runner

    def run_agent(
        self,
        *,
        task_dir: Path | str,
        agent: str,
        out_dir: Path | str,
    ) -> HarborRunResult:
        """Execute `harbor run -p <task_dir> -a <agent> -k 1 -o <out_dir> --no-delete -y`."""
        if agent not in {"nop", "oracle"}:
            raise ValueError(f"Unsupported Harbor agent: {agent!r}")

        if self.runner is None:
            inspect_harbor_installation()

        t_dir = Path(task_dir)
        o_dir = Path(out_dir)
        o_dir.mkdir(parents=True, exist_ok=True)
        task_id = t_dir.name

        cmd = [
            "harbor",
            "run",
            "-p",
            str(t_dir),
            "-a",
            agent,
            "-k",
            "1",
            "-o",
            str(o_dir),
            "--no-delete",
            "-y",
        ]

        runner = self.runner or _default_runner
        timed_out = False
        try:
            proc = runner(cmd, self.timeout_seconds)
            exit_code = proc.returncode
            stdout = proc.stdout
            stderr = proc.stderr
        except subprocess.TimeoutExpired as exc:
            timed_out = True
            exit_code = -1
            stdout = exc.stdout if isinstance(exc.stdout, str) else ""
            stderr = exc.stderr if isinstance(exc.stderr, str) else ""
        except OSError as exc:
            raise HarborNotInstalledError(f"Failed to invoke harbor: {exc}") from exc

        combined = f"{stdout}\n{stderr}".strip()
        log_file = o_dir / f"{task_id}_{agent}.log"
        log_file.write_text(combined, encoding="utf-8")

        reward = None if timed_out else extract_reward_from_output(o_dir, stdout)
        classification = classify_harbor_outcome(
            agent=agent,
            exit_code=exit_code,
            reward=reward,
            combined_output=combined,
            timed_out=timed_out,
        )

        result = HarborRunResult(
            task_id=task_id,
            agent=agent,
            command=cmd,
            exit_code=exit_code,
            reward=reward,
            classification=classification,
            log_path=str(log_file),
            stdout=stdout,
            stderr=stderr,
        )

        raw_json = o_dir / f"harbor_{task_id}_{agent}.json"
        raw_json.write_text(json.dumps(asdict(result), indent=2), encoding="utf-8")

        append_entry(
            command=" ".join(cmd),
            exit_code=exit_code,
            key_results={
                "task_id": task_id,
                "agent": agent,
                "reward": reward,
                "classification": classification,
            },
            log_path=str(log_file),
            ledger_path=self.ledger_path,
        )
        return result
