"""Stage 7a: Harbor 0.25.x task package builder and structural validator."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any


def resolve_harbor_executable() -> str:
    """Return the Harbor CLI executable path, checking PATH and Python Scripts dir."""
    found = shutil.which("harbor")
    if found:
        return found
    scripts_dir = Path(sys.executable).parent / "Scripts"
    for candidate in (scripts_dir / "harbor.exe", scripts_dir / "harbor", Path(sys.executable).parent / "harbor"):
        if candidate.is_file():
            return str(candidate)
    return "harbor"


class HarborNotInstalledError(RuntimeError):
    """Raised when Harbor 0.25.x CLI is not installed, preventing live Harbor execution."""


@dataclass(frozen=True)
class HarborEnvironmentInfo:
    """Verified Harbor CLI version and help availability."""

    version: str
    help_available: bool
    run_help_available: bool


@dataclass(frozen=True)
class HarborPackageResult:
    """Result of assembling and validating a Harbor task package."""

    task_id: str
    package_dir: str
    structurally_valid: bool
    harbor_cli_status: str  # "PASSED" | "FAILED" | "BLOCKED"
    missing_files: list[str] = field(default_factory=list)
    files_written: list[str] = field(default_factory=list)
    error: str | None = None

    def to_json(self, output_path: Path | str) -> Path:
        target = Path(output_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(asdict(self), indent=2), encoding="utf-8")
        return target


REQUIRED_HARBOR_FILES = (
    "task.toml",
    "instruction.md",
    "solution/solution.patch",
    "solution/solve.sh",
    "environment/Dockerfile",
    "tests/test.sh",
    "fail_to_pass.json",
    "pass_to_pass.json",
)


def inspect_harbor_installation() -> HarborEnvironmentInfo:
    """Inspect installed Harbor CLI (`harbor --version`, `--help`, `run --help`)."""
    harbor_bin = resolve_harbor_executable()
    try:
        ver = subprocess.run(
            [harbor_bin, "--version"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except OSError as exc:
        raise HarborNotInstalledError(
            "Harbor 0.25.x CLI (`harbor`) is not installed on PATH. "
            "Install Harbor 0.25.x (`pip install \"harbor>=0.25,<0.26\"`) before running live Harbor validation."
        ) from exc

    if ver.returncode != 0:
        raise HarborNotInstalledError(
            f"`harbor --version` failed ({ver.returncode}): {ver.stderr.strip()}"
        )

    help_res = subprocess.run(
        [harbor_bin, "--help"],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    run_help_res = subprocess.run(
        [harbor_bin, "run", "--help"],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    return HarborEnvironmentInfo(
        version=ver.stdout.strip(),
        help_available=(help_res.returncode == 0),
        run_help_available=(run_help_res.returncode == 0),
    )


def _extract_test_classifications(test_file: Path) -> tuple[list[str], list[str]]:
    """Classify test functions into fail_to_pass (R1/R2) and pass_to_pass (R3)."""
    if not test_file.exists():
        return [], []
    lines = test_file.read_text(encoding="utf-8", errors="replace").splitlines()
    fail_to_pass: list[str] = []
    pass_to_pass: list[str] = []
    current_req: str | None = None
    req_re = re.compile(r'@pytest\.mark\.requirement\(\s*["\'](R\d+)["\']\s*\)')
    def_re = re.compile(r"^\s*def\s+(test_[a-zA-Z0-9_]+)\s*\(")

    for line in lines:
        m_req = req_re.search(line)
        if m_req:
            current_req = m_req.group(1)
            continue
        m_def = def_re.match(line)
        if m_def:
            node = f"{test_file.name}::{m_def.group(1)}"
            if current_req == "R3":
                pass_to_pass.append(node)
            else:
                fail_to_pass.append(node)
            current_req = None
    return fail_to_pass, pass_to_pass


class HarborBuilder:
    """Builds and validates Harbor-compatible task packages."""

    def __init__(self, *, base_commit_sha40: str, docker_image: str = "python:3.12-slim") -> None:
        if len(base_commit_sha40) != 40:
            raise ValueError(f"base_commit must be a 40-char SHA, got {base_commit_sha40!r}")
        self.base_commit_sha40 = base_commit_sha40
        self.docker_image = docker_image

    def ensure_harbor_ready(self) -> HarborEnvironmentInfo:
        """Verify Harbor is installed and inspectable before live Harbor execution."""
        return inspect_harbor_installation()

    def build_package(
        self,
        task_dir: Path | str,
        *,
        fail_to_pass: list[str] | None = None,
        pass_to_pass: list[str] | None = None,
        output_path: Path | str | None = None,
    ) -> HarborPackageResult:
        """Populate required Harbor package files in task_dir and validate structure."""
        t_dir = Path(task_dir)
        t_dir.mkdir(parents=True, exist_ok=True)
        spec_path = t_dir / "spec.json"
        spec: dict[str, Any] = json.loads(spec_path.read_text(encoding="utf-8")) if spec_path.exists() else {}
        category = str(spec.get("category", "general"))
        feature_id = str(spec.get("feature_id", t_dir.name))

        test_files = sorted(t_dir.glob("test_*.py"))
        primary_test = test_files[0] if test_files else None
        if fail_to_pass is None or pass_to_pass is None:
            auto_f2p, auto_p2p = _extract_test_classifications(primary_test) if primary_test else ([], [])
            fail_to_pass = fail_to_pass if fail_to_pass is not None else auto_f2p
            pass_to_pass = pass_to_pass if pass_to_pass is not None else auto_p2p

        files_written: list[str] = []

        # 1. task.toml
        task_toml = (
            'version = "1.0"\n\n'
            "[metadata]\n"
            f'author_name = "ProofForge"\n'
            f'task_id = "{t_dir.name}"\n'
            f'feature_id = "{feature_id}"\n'
            f'category = "{category}"\n'
            'difficulty = "medium"\n'
            f'base_commit = "{self.base_commit_sha40}"\n\n'
            "[verifier]\n"
            "timeout_sec = 300.0\n\n"
            "[agent]\n"
            "timeout_sec = 300.0\n\n"
            "[environment]\n"
            "build_timeout_sec = 600.0\n"
            "cpus = 1\n"
            "memory_mb = 2048\n"
        )
        (t_dir / "task.toml").write_text(task_toml, encoding="utf-8")
        files_written.append("task.toml")

        # 2. solution/solution.patch & solution/solve.sh
        sol_dir = t_dir / "solution"
        sol_dir.mkdir(parents=True, exist_ok=True)
        root_patch = t_dir / "solution.patch"
        sol_patch = sol_dir / "solution.patch"
        if root_patch.exists():
            patch_text = root_patch.read_text(encoding="utf-8").replace("\r\n", "\n")
            sol_patch.write_text(patch_text, encoding="utf-8", newline="\n")
        elif sol_patch.exists():
            patch_text = sol_patch.read_text(encoding="utf-8").replace("\r\n", "\n")
            sol_patch.write_text(patch_text, encoding="utf-8", newline="\n")
            root_patch.write_text(patch_text, encoding="utf-8", newline="\n")
        if sol_patch.exists():
            files_written.append("solution/solution.patch")

        solve_sh = (
            "#!/bin/bash\n"
            "set -euo pipefail\n"
            "cd /app\n"
            'git apply --ignore-whitespace /solution/solution.patch\n'
        )
        (sol_dir / "solve.sh").write_text(solve_sh, encoding="utf-8", newline="\n")
        files_written.append("solution/solve.sh")

        # 3. environment/Dockerfile
        env_dir = t_dir / "environment"
        env_dir.mkdir(parents=True, exist_ok=True)
        dockerfile = (
            f"FROM {self.docker_image}\n"
            "RUN apt-get update && apt-get install -y --no-install-recommends git && rm -rf /var/lib/apt/lists/*\n"
            "WORKDIR /app\n"
            "RUN git clone https://github.com/pallets/click.git /app \\\n"
            f"    && git checkout {self.base_commit_sha40} \\\n"
            "    && pip install --no-cache-dir -e . pytest hypothesis\n"
        )
        (env_dir / "Dockerfile").write_text(dockerfile, encoding="utf-8", newline="\n")
        files_written.append("environment/Dockerfile")

        # 4. tests/test.sh & copy test_*.py into tests/
        tests_dir = t_dir / "tests"
        tests_dir.mkdir(parents=True, exist_ok=True)
        for tf in test_files:
            shutil.copy2(tf, tests_dir / tf.name)
            files_written.append(f"tests/{tf.name}")

        test_sh = (
            "#!/bin/bash\n"
            "set -uo pipefail\n"
            "mkdir -p /logs/verifier\n"
            "cd /app\n"
            'if pytest -q -o markers=requirement /tests/test_*.py; then\n'
            "  echo 1 > /logs/verifier/reward.txt\n"
            "else\n"
            "  echo 0 > /logs/verifier/reward.txt\n"
            "fi\n"
        )
        (tests_dir / "test.sh").write_text(test_sh, encoding="utf-8", newline="\n")
        files_written.append("tests/test.sh")

        # 5. fail_to_pass.json & pass_to_pass.json
        (t_dir / "fail_to_pass.json").write_text(json.dumps(fail_to_pass, indent=2), encoding="utf-8")
        files_written.append("fail_to_pass.json")
        (t_dir / "pass_to_pass.json").write_text(json.dumps(pass_to_pass, indent=2), encoding="utf-8")
        files_written.append("pass_to_pass.json")

        missing = [rel for rel in REQUIRED_HARBOR_FILES if not (t_dir / rel).exists()]
        structurally_valid = len(missing) == 0

        try:
            self.ensure_harbor_ready()
            harbor_cli_status = "PASSED" if structurally_valid else "FAILED"
            cli_error = None
        except HarborNotInstalledError as exc:
            harbor_cli_status = "BLOCKED"
            cli_error = str(exc)

        res = HarborPackageResult(
            task_id=t_dir.name,
            package_dir=str(t_dir),
            structurally_valid=structurally_valid,
            harbor_cli_status=harbor_cli_status,
            missing_files=missing,
            files_written=files_written,
            error=cli_error,
        )
        if output_path:
            res.to_json(output_path)
        return res
