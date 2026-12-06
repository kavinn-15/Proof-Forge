"""Hash-chained append-only JSONL ledger and run manifest utilities."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

GENESIS_HASH = "0" * 64
REQUIRED_FIELDS = (
    "index",
    "timestamp",
    "command",
    "exit_code",
    "key_results",
    "log_path",
    "prev_hash",
    "hash",
)


@dataclass(frozen=True)
class LedgerEntry:
    """Single immutable entry in the hash-chained JSONL ledger."""

    index: int
    timestamp: str
    command: str
    exit_code: int
    key_results: dict[str, Any]
    log_path: str
    prev_hash: str
    hash: str


@dataclass(frozen=True)
class LedgerVerificationResult:
    """Outcome of verifying the hash chain in a ledger JSONL file."""

    valid: bool
    entries_checked: int
    head_hash: str
    error: str | None = None


def compute_entry_hash(payload: dict[str, Any]) -> str:
    """Compute deterministic SHA-256 hex digest over entry fields (excluding 'hash')."""
    hashable = {
        "index": payload["index"],
        "timestamp": payload["timestamp"],
        "command": payload["command"],
        "exit_code": payload["exit_code"],
        "key_results": payload["key_results"],
        "log_path": payload["log_path"],
        "prev_hash": payload["prev_hash"],
    }
    canonical = json.dumps(hashable, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def read_ledger(ledger_path: Path | str = Path("ledger") / "ledger.jsonl") -> list[LedgerEntry]:
    """Read all entries from a JSONL ledger file."""
    path = Path(ledger_path)
    if not path.exists():
        return []
    entries: list[LedgerEntry] = []
    for line_no, raw_line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        stripped = raw_line.strip()
        if not stripped:
            continue
        data = json.loads(stripped)
        if not isinstance(data, dict):
            raise ValueError(f"Line {line_no} is not a JSON object.")
        for field in REQUIRED_FIELDS:
            if field not in data:
                raise ValueError(f"Line {line_no} missing required field {field!r}.")
        entries.append(
            LedgerEntry(
                index=data["index"],
                timestamp=data["timestamp"],
                command=data["command"],
                exit_code=data["exit_code"],
                key_results=data["key_results"],
                log_path=data["log_path"],
                prev_hash=data["prev_hash"],
                hash=data["hash"],
            )
        )
    return entries


def append_entry(
    *,
    command: str,
    exit_code: int,
    key_results: dict[str, Any],
    log_path: str,
    ledger_path: Path | str = Path("ledger") / "ledger.jsonl",
    timestamp: str | None = None,
) -> LedgerEntry:
    """Append a new hash-chained entry to the JSONL ledger."""
    path = Path(ledger_path)
    path.parent.mkdir(parents=True, exist_ok=True)

    existing = read_ledger(path)
    next_index = len(existing)
    prev_hash = existing[-1].hash if existing else GENESIS_HASH
    ts = timestamp or datetime.now(timezone.utc).isoformat()

    payload: dict[str, Any] = {
        "index": next_index,
        "timestamp": ts,
        "command": command,
        "exit_code": exit_code,
        "key_results": key_results,
        "log_path": log_path,
        "prev_hash": prev_hash,
    }
    entry_hash = compute_entry_hash(payload)
    entry = LedgerEntry(
        index=next_index,
        timestamp=ts,
        command=command,
        exit_code=exit_code,
        key_results=key_results,
        log_path=log_path,
        prev_hash=prev_hash,
        hash=entry_hash,
    )

    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(asdict(entry), sort_keys=True, ensure_ascii=False) + "\n")

    return entry


def verify_ledger(
    ledger_path: Path | str = Path("ledger") / "ledger.jsonl",
) -> LedgerVerificationResult:
    """Verify every entry's index, prev_hash link, and SHA-256 digest."""
    path = Path(ledger_path)
    if not path.exists():
        return LedgerVerificationResult(
            valid=False,
            entries_checked=0,
            head_hash=GENESIS_HASH,
            error=f"Ledger file not found: {path}",
        )

    expected_prev = GENESIS_HASH
    checked = 0

    for line_no, raw_line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        stripped = raw_line.strip()
        if not stripped:
            continue
        try:
            data = json.loads(stripped)
        except json.JSONDecodeError as exc:
            return LedgerVerificationResult(
                valid=False,
                entries_checked=checked,
                head_hash=expected_prev,
                error=f"Line {line_no}: invalid JSON ({exc})",
            )

        if not isinstance(data, dict):
            return LedgerVerificationResult(
                valid=False,
                entries_checked=checked,
                head_hash=expected_prev,
                error=f"Line {line_no}: expected JSON object",
            )

        missing = [f for f in REQUIRED_FIELDS if f not in data]
        if missing:
            return LedgerVerificationResult(
                valid=False,
                entries_checked=checked,
                head_hash=expected_prev,
                error=f"Line {line_no}: missing fields {missing}",
            )

        if data["index"] != checked:
            return LedgerVerificationResult(
                valid=False,
                entries_checked=checked,
                head_hash=expected_prev,
                error=f"Line {line_no}: expected index {checked}, got {data['index']!r}",
            )

        if data["prev_hash"] != expected_prev:
            return LedgerVerificationResult(
                valid=False,
                entries_checked=checked,
                head_hash=expected_prev,
                error=f"Line {line_no}: prev_hash mismatch (expected {expected_prev}, got {data['prev_hash']})",
            )

        expected_hash = compute_entry_hash(data)
        if data["hash"] != expected_hash:
            return LedgerVerificationResult(
                valid=False,
                entries_checked=checked,
                head_hash=expected_prev,
                error=f"Line {line_no}: hash mismatch (expected {expected_hash}, got {data['hash']})",
            )

        expected_prev = data["hash"]
        checked += 1

    return LedgerVerificationResult(
        valid=True,
        entries_checked=checked,
        head_hash=expected_prev,
        error=None,
    )


def compute_prompt_hashes(prompts_dir: Path | str = Path("prompts")) -> dict[str, str]:
    """Compute SHA-256 hashes for all prompt files in prompts_dir."""
    root = Path(prompts_dir)
    if not root.exists():
        return {}
    hashes: dict[str, str] = {}
    for file_path in sorted(root.rglob("*")):
        if file_path.is_file() and file_path.name != ".gitkeep":
            rel = file_path.relative_to(root).as_posix()
            hashes[rel] = hashlib.sha256(file_path.read_bytes()).hexdigest()
    return hashes


def _detect_harbor_version() -> str | None:
    """Return installed harbor --version output if available, else None."""
    try:
        res = subprocess.run(
            ["harbor", "--version"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        if res.returncode == 0 and res.stdout.strip():
            return res.stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        pass
    return None


def write_run_manifest(
    *,
    manifest_path: Path | str = Path("run_manifest.json"),
    baseline_path: Path | str = Path("validation_results") / "baseline.json",
    ledger_path: Path | str = Path("ledger") / "ledger.jsonl",
    prompts_dir: Path | str = Path("prompts"),
    image_digests: dict[str, str] | None = None,
    model_names: list[str] | None = None,
    harbor_version: str | None = None,
    base_commit: str | None = None,
) -> Path:
    """Write run_manifest.json from real recorded artifacts and environment state."""
    resolved_base_commit = base_commit
    resolved_tag: str | None = None
    b_path = Path(baseline_path)
    if resolved_base_commit is None and b_path.exists():
        try:
            baseline_data = json.loads(b_path.read_text(encoding="utf-8"))
            snapshot = baseline_data.get("snapshot", {})
            resolved_base_commit = snapshot.get("sha40")
            resolved_tag = snapshot.get("tag")
        except json.JSONDecodeError:
            pass

    resolved_harbor = harbor_version if harbor_version is not None else _detect_harbor_version()

    resolved_models = model_names
    if resolved_models is None:
        env_model = os.getenv("PROOFFORGE_MODEL", "").strip()
        resolved_models = [env_model] if env_model else []

    verification = verify_ledger(ledger_path) if Path(ledger_path).exists() else LedgerVerificationResult(
        valid=True, entries_checked=0, head_hash=GENESIS_HASH
    )

    manifest = {
        "base_commit": resolved_base_commit,
        "base_tag": resolved_tag,
        "harbor_version": resolved_harbor,
        "image_digests": image_digests if image_digests is not None else {},
        "model_names": resolved_models,
        "prompt_hashes": compute_prompt_hashes(prompts_dir),
        "ledger": {
            "path": str(Path(ledger_path).as_posix()),
            "entries": verification.entries_checked,
            "head_hash": verification.head_hash,
            "valid": verification.valid,
        },
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }

    target = Path(manifest_path)
    target.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return target
