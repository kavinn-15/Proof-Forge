"""Stage 3: Candidate generation, filtering with rejection reasons, diverse selection, and similarity matrix."""

from __future__ import annotations

import json
import math
import re
from collections import Counter
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Callable

from src.gap_miner import GapEvidence
from src.repository_analyzer import RepoIndex

TOKEN_RE = re.compile(r"[a-z0-9_]+")
BUG_FIX_RE = re.compile(r"\b(fix|bug|regression|crash|broken|typo|patch\s+error)\b", re.IGNORECASE)
NETWORK_RE = re.compile(
    r"\b(http|https|url\s+fetch|download|upload|remote\s+api|socket|network|telemetry|webhook|webhook|cloud)\b",
    re.IGNORECASE,
)

CATEGORIES = (
    "cli_parsing",
    "formatting_help",
    "shell_completion",
    "type_conversion",
    "testing_runner",
    "output_styling",
    "context_lifecycle",
)


@dataclass(frozen=True)
class FeatureCandidate:
    """Proposed feature candidate tied to mined repository evidence."""

    candidate_id: str
    title: str
    description: str
    category: str
    target_modules: list[str]
    provenance_ids: list[str]
    proposed_symbol: str | None = None
    requires_network: bool = False
    is_bug_fix: bool = False


@dataclass(frozen=True)
class RejectedCandidate:
    """A candidate that failed validation along with the explicit reason."""

    candidate: FeatureCandidate
    rejection_reason: str


@dataclass(frozen=True)
class DiscoveryResult:
    """Complete output of Stage 3 feature discovery."""

    total_generated: int
    accepted_pool_count: int
    selected: list[FeatureCandidate]
    rejected: list[RejectedCandidate]
    categories_covered: list[str]
    similarity_labels: list[str]
    similarity_matrix: list[list[float]]

    def to_json(self, output_path: Path | str) -> Path:
        target = Path(output_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(asdict(self), indent=2), encoding="utf-8")
        return target


def _tokenize(text: str) -> list[str]:
    return [t for t in TOKEN_RE.findall(text.lower()) if len(t) > 2]


def cosine_text_similarity(a: FeatureCandidate, b: FeatureCandidate) -> float:
    """Compute cosine similarity over token counts of title, description, and category."""
    text_a = f"{a.title} {a.description} {a.category}"
    text_b = f"{b.title} {b.description} {b.category}"
    ca = Counter(_tokenize(text_a))
    cb = Counter(_tokenize(text_b))
    if not ca or not cb:
        return 0.0
    common = set(ca) & set(cb)
    dot = sum(ca[k] * cb[k] for k in common)
    norm_a = math.sqrt(sum(v * v for v in ca.values()))
    norm_b = math.sqrt(sum(v * v for v in cb.values()))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return round(dot / (norm_a * norm_b), 4)


def build_similarity_matrix(features: list[FeatureCandidate]) -> list[list[float]]:
    """Build an N x N pairwise cosine similarity matrix for the selected features."""
    matrix: list[list[float]] = []
    for f1 in features:
        row: list[float] = []
        for f2 in features:
            row.append(1.0 if f1.candidate_id == f2.candidate_id else cosine_text_similarity(f1, f2))
        matrix.append(row)
    return matrix


def _infer_category(text: str, idx: int) -> str:
    lower = text.lower()
    if any(k in lower for k in ("help", "format", "epilog", "usage", "wrap")):
        return "formatting_help"
    if any(k in lower for k in ("complete", "completion", "bash", "zsh", "fish")):
        return "shell_completion"
    if any(k in lower for k in ("type", "param", "choice", "range", "path", "convert")):
        return "type_conversion"
    if any(k in lower for k in ("runner", "test", "invoke", "isolated")):
        return "testing_runner"
    if any(k in lower for k in ("echo", "style", "color", "pager", "term")):
        return "output_styling"
    if any(k in lower for k in ("context", "scope", "callback", "close")):
        return "context_lifecycle"
    return CATEGORIES[idx % len(CATEGORIES)]


def _pick_target_modules(mod_names: list[str], primary: str, offset: int) -> list[str]:
    if not mod_names:
        return ["click/core.py", "click/decorators.py"]
    ordered = [m for m in mod_names if m != primary]
    second = ordered[offset % len(ordered)] if ordered else primary
    modules = [primary]
    if second != primary:
        modules.append(second)
    elif len(mod_names) >= 2:
        modules.append(mod_names[1])
    return modules[:3]


def synthesize_candidates_from_evidence(
    index: RepoIndex,
    evidence: list[GapEvidence],
    min_candidates: int = 15,
) -> list[FeatureCandidate]:
    """Synthesize >= min_candidates grounded in mined evidence and AST modules."""
    src_modules = [
        m.rel_path for m in index.modules if not m.rel_path.startswith("tests/")
    ] or [m.rel_path for m in index.modules]

    category_blueprints = {
        "cli_parsing": ("Add alias command resolution", "Support command alias lookup and option normalization"),
        "formatting_help": ("Add structured help section layout", "Render grouped help panels and custom epilog wrapping"),
        "shell_completion": ("Add shell completion metadata hook", "Emit typed completion candidates with descriptions"),
        "type_conversion": ("Add composite parameter type converter", "Validate and coerce structured CLI parameter values"),
        "testing_runner": ("Add runner environment snapshot helper", "Capture isolated filesystem and env state in CliRunner"),
        "output_styling": ("Add adaptive terminal style palette", "Format styled tables and pager output cleanly"),
        "context_lifecycle": ("Add scoped context teardown registry", "Manage deterministic resource cleanup on context exit"),
    }

    candidates: list[FeatureCandidate] = []
    for idx, ev in enumerate(evidence):
        if len(candidates) >= max(min_candidates, 18):
            break
        primary_mod = ev.file_line.split(":", 1)[0]
        if primary_mod not in src_modules and src_modules:
            primary_mod = src_modules[idx % len(src_modules)]
        modules = _pick_target_modules(src_modules, primary_mod, idx + 1)
        inferred = _infer_category(f"{ev.symbol} {ev.reason} {primary_mod}", idx)
        # Rotate category when evidence is generic so candidates span multiple categories
        category = inferred if idx < len(CATEGORIES) else CATEGORIES[idx % len(CATEGORIES)]
        bp_title, bp_desc = category_blueprints[category]
        candidates.append(
            FeatureCandidate(
                candidate_id=f"cand-ev-{idx + 1}",
                title=f"{bp_title} for {ev.symbol} in {primary_mod}",
                description=(
                    f"{bp_desc} targeting {', '.join(modules)} "
                    f"(grounded in {ev.evidence_type} at {ev.file_line})."
                ),
                category=category,
                target_modules=modules,
                provenance_ids=[ev.evidence_id],
                proposed_symbol=f"enhance_{ev.symbol.split('.')[-1].lower()}_{idx + 1}",
            )
        )

    # Ensure at least min_candidates across diverse categories using AST modules.
    sibling_groups = list(index.sibling_class_groups().items())
    pad_idx = 0
    while len(candidates) < min_candidates:
        cat = CATEGORIES[pad_idx % len(CATEGORIES)]
        if src_modules:
            m1 = src_modules[pad_idx % len(src_modules)]
            m2 = src_modules[(pad_idx + 1) % len(src_modules)]
            modules = [m1, m2] if m1 != m2 else [m1]
        else:
            modules = ["core.py", "decorators.py"]
        base_hint = sibling_groups[pad_idx % len(sibling_groups)][0] if sibling_groups else "Command"
        bp_title, bp_desc = category_blueprints[cat]
        candidates.append(
            FeatureCandidate(
                candidate_id=f"cand-ast-{len(candidates) + 1}",
                title=f"{bp_title} for {base_hint} ({pad_idx + 1})",
                description=f"{bp_desc} across {', '.join(modules)} for {base_hint}.",
                category=cat,
                target_modules=modules,
                provenance_ids=[evidence[pad_idx % len(evidence)].evidence_id] if evidence else ["ast-index"],
                proposed_symbol=f"add_{cat}_{pad_idx + 1}",
            )
        )
        pad_idx += 1

    return candidates


class FeatureDiscovery:
    """Generates, filters, and selects 5 diverse multi-module features."""

    def __init__(
        self,
        index: RepoIndex,
        evidence: list[GapEvidence],
        *,
        duplicate_threshold: float = 0.75,
        candidate_generator: Callable[[RepoIndex, list[GapEvidence]], list[FeatureCandidate]] | None = None,
    ) -> None:
        self.index = index
        self.evidence = evidence
        self.duplicate_threshold = duplicate_threshold
        self.candidate_generator = candidate_generator

    def _validate_candidate(
        self,
        cand: FeatureCandidate,
        accepted: list[FeatureCandidate],
        existing_symbols: set[str],
        existing_params: set[str],
    ) -> str | None:
        combined_text = f"{cand.title} {cand.description}"
        if cand.requires_network or NETWORK_RE.search(combined_text):
            return "Rejected: requires network access, which violates offline Docker constraints."
        if cand.is_bug_fix or BUG_FIX_RE.search(combined_text):
            return "Rejected: classified as a bug fix rather than a new feature."
        if cand.proposed_symbol and (
            cand.proposed_symbol in existing_symbols or cand.proposed_symbol in existing_params
        ):
            return f"Rejected: symbol `{cand.proposed_symbol}` already exists in the repository AST."
        if not (2 <= len(cand.target_modules) <= 3):
            return (
                f"Rejected: touches {len(cand.target_modules)} module(s); "
                "must touch 2-3 modules."
            )
        for prev in accepted:
            sim = cosine_text_similarity(cand, prev)
            if sim >= self.duplicate_threshold:
                return (
                    f"Rejected: duplicate/near-duplicate of `{prev.candidate_id}` "
                    f"(similarity={sim:.2f} >= {self.duplicate_threshold:.2f})."
                )
        return None

    def discover(self, min_candidates: int = 15, select_count: int = 5) -> DiscoveryResult:
        """Generate >= 15 candidates, filter with rejection reasons, select 5 across >= 4 categories."""
        if self.candidate_generator is not None:
            raw_candidates = self.candidate_generator(self.index, self.evidence)
        else:
            raw_candidates = synthesize_candidates_from_evidence(
                self.index, self.evidence, min_candidates=min_candidates
            )

        if len(raw_candidates) < min_candidates:
            raise ValueError(
                f"Expected at least {min_candidates} candidates, got {len(raw_candidates)}."
            )

        existing_symbols = self.index.all_symbol_names()
        existing_params = self.index.all_param_names()

        accepted: list[FeatureCandidate] = []
        rejected: list[RejectedCandidate] = []

        for cand in raw_candidates:
            reason = self._validate_candidate(cand, accepted, existing_symbols, existing_params)
            if reason is not None:
                rejected.append(RejectedCandidate(candidate=cand, rejection_reason=reason))
            else:
                accepted.append(cand)

        if len(accepted) < select_count:
            raise ValueError(
                f"Only {len(accepted)} valid candidates remained after filtering; need {select_count}."
            )

        selected = self._select_diverse(accepted, select_count=select_count)
        categories_covered = sorted({c.category for c in selected})
        if len(categories_covered) < 4:
            raise ValueError(
                f"Selected features only span {len(categories_covered)} categories; need at least 4."
            )

        matrix = build_similarity_matrix(selected)
        return DiscoveryResult(
            total_generated=len(raw_candidates),
            accepted_pool_count=len(accepted),
            selected=selected,
            rejected=rejected,
            categories_covered=categories_covered,
            similarity_labels=[c.candidate_id for c in selected],
            similarity_matrix=matrix,
        )

    @staticmethod
    def _select_diverse(
        pool: list[FeatureCandidate],
        *,
        select_count: int = 5,
    ) -> list[FeatureCandidate]:
        """Greedy selection maximizing category coverage first, then minimizing max similarity."""
        selected: list[FeatureCandidate] = []
        remaining = list(pool)

        while len(selected) < select_count and remaining:
            covered = {c.category for c in selected}

            def score(cand: FeatureCandidate) -> tuple[int, float]:
                new_cat = 1 if cand.category not in covered else 0
                max_sim = max(
                    (cosine_text_similarity(cand, s) for s in selected),
                    default=0.0,
                )
                return (new_cat, -max_sim)

            best = max(remaining, key=score)
            selected.append(best)
            remaining.remove(best)

        return selected
