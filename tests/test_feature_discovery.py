"""Unit tests for src.feature_discovery."""

from __future__ import annotations

from pathlib import Path

from src.feature_discovery import FeatureCandidate, FeatureDiscovery
from src.gap_miner import GapMiner
from src.repository_analyzer import RepositoryAnalyzer


def _build_sample_repo(tmp_path: Path) -> tuple[RepositoryAnalyzer, Path]:
    src = tmp_path / "click"
    src.mkdir()
    for name in ("core.py", "decorators.py", "formatting.py", "shell_completion.py", "types.py", "testing.py"):
        (src / name).write_text(
            f'''"""Module {name}. Streaming mode is not supported."""

class BaseItem:
    def __init__(self, name: str) -> None:
        self.name = name

class ItemA(BaseItem):
    def extra_method(self) -> None:
        # TODO: extend {name}
        raise NotImplementedError()

class ItemB(BaseItem):
    pass

def existing_helper(existing_param: str) -> str:
    return existing_param
''',
            encoding="utf-8",
        )
    return RepositoryAnalyzer(tmp_path), tmp_path


def test_feature_discovery_generates_15_filters_rejects_and_selects_5(tmp_path: Path) -> None:
    analyzer, _ = _build_sample_repo(tmp_path)
    index = analyzer.analyze()
    evidence = GapMiner(index).mine()

    def custom_generator(_idx, _ev) -> list[FeatureCandidate]:
        cands = [
            # Rejected: network
            FeatureCandidate(
                candidate_id="rej-net",
                title="Fetch remote HTTP help templates",
                description="Download help templates over https from remote api.",
                category="formatting_help",
                target_modules=["click/formatting.py", "click/core.py"],
                provenance_ids=["ev-1"],
            ),
            # Rejected: bug fix
            FeatureCandidate(
                candidate_id="rej-bug",
                title="Fix crash in option parsing",
                description="Fix regression when empty string is passed.",
                category="cli_parsing",
                target_modules=["click/core.py", "click/types.py"],
                provenance_ids=["ev-2"],
            ),
            # Rejected: already exists
            FeatureCandidate(
                candidate_id="rej-exists",
                title="Add existing_helper utility",
                description="Expose helper function across modules.",
                category="cli_parsing",
                target_modules=["click/core.py", "click/decorators.py"],
                provenance_ids=["ev-3"],
                proposed_symbol="existing_helper",
            ),
            # Rejected: only 1 module
            FeatureCandidate(
                candidate_id="rej-single-mod",
                title="Add single-module formatter",
                description="Add compact formatter.",
                category="formatting_help",
                target_modules=["click/formatting.py"],
                provenance_ids=["ev-4"],
            ),
        ]
        # Valid diverse candidates across 6 categories
        valid_specs = [
            ("v-1", "Add structured JSON help formatter", "formatting_help", ["click/formatting.py", "click/core.py"]),
            ("v-2", "Add PowerShell dynamic completion emitter", "shell_completion", ["click/shell_completion.py", "click/core.py"]),
            ("v-3", "Add DurationParamType parser", "type_conversion", ["click/types.py", "click/decorators.py"]),
            ("v-4", "Add CliRunner env snapshot assertions", "testing_runner", ["click/testing.py", "click/core.py"]),
            ("v-5", "Add scoped context resource manager", "context_lifecycle", ["click/core.py", "click/decorators.py", "click/testing.py"]),
            ("v-6", "Add table column alignment helper", "output_styling", ["click/formatting.py", "click/testing.py"]),
            # Near-duplicate of v-1
            ("rej-dup", "Add structured JSON help formatter", "formatting_help", ["click/formatting.py", "click/core.py"]),
            ("v-7", "Add alias group command resolver", "cli_parsing", ["click/core.py", "click/decorators.py"]),
            ("v-8", "Add Fish completion description escaping", "shell_completion", ["click/shell_completion.py", "click/formatting.py"]),
            ("v-9", "Add PathType symlink policy option", "type_conversion", ["click/types.py", "click/core.py"]),
            ("v-10", "Add isolated stdin transcript capture", "testing_runner", ["click/testing.py", "click/formatting.py"]),
        ]
        for cid, title, cat, mods in valid_specs:
            cands.append(
                FeatureCandidate(
                    candidate_id=cid,
                    title=title,
                    description=f"{title} implemented cleanly across {', '.join(mods)}.",
                    category=cat,
                    target_modules=mods,
                    provenance_ids=["ev-x"],
                    proposed_symbol=f"sym_{cid.replace('-', '_')}",
                )
            )
        return cands

    discovery = FeatureDiscovery(index, evidence, candidate_generator=custom_generator)
    result = discovery.discover(min_candidates=15, select_count=5)

    assert result.total_generated >= 15
    assert len(result.selected) == 5
    assert len(result.categories_covered) >= 4
    for feat in result.selected:
        assert 2 <= len(feat.target_modules) <= 3

    rejected_map = {r.candidate.candidate_id: r.rejection_reason for r in result.rejected}
    assert "network" in rejected_map["rej-net"].lower()
    assert "bug fix" in rejected_map["rej-bug"].lower()
    assert "already exists" in rejected_map["rej-exists"].lower()
    assert "2-3 modules" in rejected_map["rej-single-mod"].lower()
    assert "duplicate" in rejected_map["rej-dup"].lower()

    assert len(result.similarity_matrix) == 5
    assert all(len(row) == 5 for row in result.similarity_matrix)
    for i in range(5):
        assert result.similarity_matrix[i][i] == 1.0


def test_feature_discovery_default_synthesizer_produces_15_and_selects_5(tmp_path: Path) -> None:
    analyzer, _ = _build_sample_repo(tmp_path)
    index = analyzer.analyze()
    evidence = GapMiner(index).mine()

    result = FeatureDiscovery(index, evidence).discover(min_candidates=15, select_count=5)

    assert result.total_generated >= 15
    assert len(result.selected) == 5
    assert len(result.categories_covered) >= 4
    assert len(result.similarity_matrix) == 5
