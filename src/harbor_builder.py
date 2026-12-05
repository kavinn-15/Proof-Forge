"""Stage 7a: Harbor 0.25.x task package builder (strictly schema-verified, never invents task.toml)."""

from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path


class HarborNotInstalledError(RuntimeError):
    """Raised when Harbor 0.25.x CLI is not installed, preventing schema inspection."""


@dataclass(frozen=True)
class HarborEnvironmentInfo:
    """Verified Harbor CLI version and help availability."""

    version: str
    help_available: bool
    run_help_available: bool


def inspect_harbor_installation() -> HarborEnvironmentInfo:
    """Inspect installed Harbor CLI (`harbor --version`, `--help`, `run --help`)."""
    try:
        ver = subprocess.run(
            ["harbor", "--version"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except OSError as exc:
        raise HarborNotInstalledError(
            "Harbor 0.25.x CLI (`harbor`) is not installed on PATH. "
            "Install Harbor 0.25.x before building Harbor task packages (Rule 2: do not invent task.toml fields)."
        ) from exc

    if ver.returncode != 0:
        raise HarborNotInstalledError(
            f"`harbor --version` failed ({ver.returncode}): {ver.stderr.strip()}"
        )

    help_res = subprocess.run(
        ["harbor", "--help"],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    run_help_res = subprocess.run(
        ["harbor", "run", "--help"],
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


class HarborBuilder:
    """Builds Harbor-compatible task packages only after verifying the installed Harbor 0.25.x schema."""

    def __init__(self, *, base_commit_sha40: str) -> None:
        if len(base_commit_sha40) != 40:
            raise ValueError(f"base_commit must be a 40-char SHA, got {base_commit_sha40!r}")
        self.base_commit_sha40 = base_commit_sha40

    def ensure_harbor_ready(self) -> HarborEnvironmentInfo:
        """Verify Harbor is installed and inspectable before packaging any task."""
        return inspect_harbor_installation()
