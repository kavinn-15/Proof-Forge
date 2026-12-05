"""Stage 1: Clone pallets/click at a stable tag and run baseline tests in Docker."""

from __future__ import annotations

import json
import re
import subprocess
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path

DEFAULT_REPO_URL = "https://github.com/pallets/click.git"
DEFAULT_DOCKER_IMAGE = "python:3.12-slim"
SHA40_RE = re.compile(r"^[0-9a-f]{40}$")
STABLE_TAG_RE = re.compile(r"^v?(\d+)\.(\d+)(?:\.(\d+))?$")


@dataclass(frozen=True)
class RepoSnapshot:
    """Immutable metadata for the checked-out base repository."""

    repo_url: str
    clone_dir: str
    tag: str
    sha40: str
    checked_out_at: str


@dataclass(frozen=True)
class BaselineResult:
    """Result of running baseline installation and pytest in Docker."""

    repo_url: str
    tag: str
    sha40: str
    docker_image: str
    command: list[str]
    exit_code: int
    passed: bool
    timed_out: bool
    duration_seconds: float
    summary: dict[str, int]
    stdout: str
    stderr: str
    recorded_at: str


def _run_cmd(
    args: list[str],
    *,
    cwd: Path | None = None,
    timeout: int = 120,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        args,
        cwd=str(cwd) if cwd else None,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


def parse_stable_tag_version(tag: str) -> tuple[int, int, int] | None:
    """Return numeric version tuple for stable release tags, or None for pre-releases."""
    match = STABLE_TAG_RE.match(tag.strip())
    if not match:
        return None
    major, minor, patch = match.groups()
    return (int(major), int(minor), int(patch or 0))


def select_latest_stable_tag(tags: list[str]) -> str:
    """Pick the highest semantic stable release tag from a list of git tags."""
    candidates: list[tuple[tuple[int, int, int], str]] = []
    for tag in tags:
        parsed = parse_stable_tag_version(tag)
        if parsed is not None:
            candidates.append((parsed, tag.strip()))
    if not candidates:
        raise ValueError("No stable release tags found in repository.")
    candidates.sort(key=lambda item: item[0])
    return candidates[-1][1]


def parse_pytest_summary(output: str) -> dict[str, int]:
    """Extract pytest count summary fields from output text."""
    counts: dict[str, int] = {}
    for label in ("passed", "failed", "error", "errors", "skipped", "xfailed", "xpassed"):
        matches = re.findall(rf"(\d+)\s+{label}\b", output)
        if matches:
            key = "errors" if label == "error" else label
            counts[key] = int(matches[-1])
    return counts


class RepositoryManager:
    """Clones pallets/click at a stable tag and runs baseline tests in Docker."""

    def __init__(
        self,
        repo_url: str = DEFAULT_REPO_URL,
        clone_dir: Path | str = Path("repos") / "click",
        docker_image: str = DEFAULT_DOCKER_IMAGE,
        docker_timeout_seconds: int = 300,
    ) -> None:
        self.repo_url = repo_url
        self.clone_dir = Path(clone_dir)
        self.docker_image = docker_image
        self.docker_timeout_seconds = docker_timeout_seconds

    def clone_and_checkout(self, tag: str | None = None, ref: str | None = None) -> RepoSnapshot:
        """Clone the repository if needed, check out a tag or ref, and verify 40-char SHA."""
        if not (self.clone_dir / ".git").exists():
            self.clone_dir.parent.mkdir(parents=True, exist_ok=True)
            res = _run_cmd(
                ["git", "clone", "--tags", self.repo_url, str(self.clone_dir)],
                timeout=180,
            )
            if res.returncode != 0:
                raise RuntimeError(
                    f"git clone failed ({res.returncode}): {res.stderr.strip()}"
                )
        else:
            remote_res = _run_cmd(["git", "remote", "get-url", "origin"], cwd=self.clone_dir, timeout=30)
            if remote_res.returncode == 0 and remote_res.stdout.strip() != self.repo_url:
                _run_cmd(["git", "remote", "set-url", "origin", self.repo_url], cwd=self.clone_dir, timeout=30)
            res = _run_cmd(["git", "fetch", "--tags", "origin"], cwd=self.clone_dir, timeout=120)
            if res.returncode != 0:
                raise RuntimeError(
                    f"git fetch failed ({res.returncode}): {res.stderr.strip()}"
                )

        if ref is not None and tag is None:
            resolved_tag = ref.strip()
            co_res = _run_cmd(
                ["git", "checkout", "--detach", f"refs/tags/{resolved_tag}"],
                cwd=self.clone_dir,
                timeout=60,
            )
            if co_res.returncode != 0:
                co_res = _run_cmd(
                    ["git", "checkout", "--detach", f"origin/{resolved_tag}"],
                    cwd=self.clone_dir,
                    timeout=60,
                )
            if co_res.returncode != 0:
                co_res = _run_cmd(
                    ["git", "checkout", "--detach", resolved_tag],
                    cwd=self.clone_dir,
                    timeout=60,
                )
            if co_res.returncode != 0:
                raise RuntimeError(
                    f"git checkout {resolved_tag} failed ({co_res.returncode}): {co_res.stderr.strip()}"
                )
        else:
            resolved_tag = tag
            if resolved_tag is None:
                tags_res = _run_cmd(["git", "tag", "-l"], cwd=self.clone_dir, timeout=30)
                if tags_res.returncode != 0:
                    raise RuntimeError(
                        f"git tag -l failed ({tags_res.returncode}): {tags_res.stderr.strip()}"
                    )
                resolved_tag = select_latest_stable_tag(tags_res.stdout.splitlines())
            elif parse_stable_tag_version(resolved_tag) is None:
                raise ValueError(f"Tag {resolved_tag!r} is not a stable release tag.")

            co_res = _run_cmd(
                ["git", "checkout", "--detach", f"refs/tags/{resolved_tag}"],
                cwd=self.clone_dir,
                timeout=60,
            )
            if co_res.returncode != 0:
                raise RuntimeError(
                    f"git checkout {resolved_tag} failed ({co_res.returncode}): {co_res.stderr.strip()}"
                )

        sha_res = _run_cmd(["git", "rev-parse", "HEAD"], cwd=self.clone_dir, timeout=30)
        if sha_res.returncode != 0:
            raise RuntimeError(
                f"git rev-parse HEAD failed ({sha_res.returncode}): {sha_res.stderr.strip()}"
            )
        sha40 = sha_res.stdout.strip()
        if not SHA40_RE.match(sha40):
            raise ValueError(f"Invalid 40-char git SHA: {sha40!r}")

        return RepoSnapshot(
            repo_url=self.repo_url,
            clone_dir=str(self.clone_dir.resolve()),
            tag=resolved_tag,
            sha40=sha40,
            checked_out_at=datetime.now(timezone.utc).isoformat(),
        )

    def build_docker_command(self, repo_path: Path) -> list[str]:
        """Build the Docker command that copies the read-only repo, installs, and runs pytest."""
        resolved = str(repo_path.resolve())
        inner_script = (
            "apt-get update && "
            "apt-get install -y --no-install-recommends less && "
            "rm -rf /var/lib/apt/lists/* && "
            "cp -a /repo /tmp/work && "
            "cd /tmp/work && "
            "pip install --no-cache-dir -e . && "
            "pip install --no-cache-dir pytest && "
            "pytest"
        )
        return [
            "docker",
            "run",
            "--rm",
            "-v",
            f"{resolved}:/repo:ro",
            self.docker_image,
            "sh",
            "-c",
            inner_script,
        ]

    def run_baseline_in_docker(self, snapshot: RepoSnapshot) -> BaselineResult:
        """Run `pip install -e .` and `pytest` in a clean Docker container with timeout."""
        cmd = self.build_docker_command(Path(snapshot.clone_dir))
        start = time.monotonic()
        timed_out = False
        try:
            proc = subprocess.run(
                cmd,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=self.docker_timeout_seconds,
                check=False,
            )
            exit_code = proc.returncode
            stdout = proc.stdout
            stderr = proc.stderr
        except subprocess.TimeoutExpired as exc:
            timed_out = True
            exit_code = -1
            stdout = exc.stdout if isinstance(exc.stdout, str) else (exc.stdout or b"").decode("utf-8", errors="replace")
            stderr = exc.stderr if isinstance(exc.stderr, str) else (exc.stderr or b"").decode("utf-8", errors="replace")
        duration = round(time.monotonic() - start, 3)

        combined_output = f"{stdout}\n{stderr}"
        summary = parse_pytest_summary(combined_output)
        return BaselineResult(
            repo_url=snapshot.repo_url,
            tag=snapshot.tag,
            sha40=snapshot.sha40,
            docker_image=self.docker_image,
            command=cmd,
            exit_code=exit_code,
            passed=(exit_code == 0 and not timed_out),
            timed_out=timed_out,
            duration_seconds=duration,
            summary=summary,
            stdout=stdout,
            stderr=stderr,
            recorded_at=datetime.now(timezone.utc).isoformat(),
        )

    def save_baseline_result(
        self,
        snapshot: RepoSnapshot,
        result: BaselineResult,
        output_path: Path | str = Path("validation_results") / "baseline.json",
    ) -> Path:
        """Persist snapshot and baseline test results to JSON."""
        target = Path(output_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "snapshot": asdict(snapshot),
            "baseline": asdict(result),
        }
        target.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        return target

    def run(
        self,
        tag: str | None = None,
        output_path: Path | str = Path("validation_results") / "baseline.json",
        ref: str | None = None,
    ) -> tuple[RepoSnapshot, BaselineResult, Path]:
        """Execute full Stage 1: clone, checkout, Docker baseline test, and save."""
        snapshot = self.clone_and_checkout(tag=tag, ref=ref)
        result = self.run_baseline_in_docker(snapshot)
        saved_path = self.save_baseline_result(snapshot, result, output_path=output_path)
        return snapshot, result, saved_path
