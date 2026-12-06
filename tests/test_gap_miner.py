"""Unit tests for src.gap_miner."""

from __future__ import annotations

from pathlib import Path

from src.gap_miner import GapMiner
from src.repository_analyzer import RepositoryAnalyzer


def test_gap_miner_extracts_all_five_evidence_types_with_provenance(tmp_path: Path) -> None:
    src = tmp_path / "pkg"
    tests = tmp_path / "tests"
    src.mkdir()
    tests.mkdir()

    (src / "core.py").write_text(
        '''class BaseParam:
    def __init__(self, name: str) -> None:
        self.name = name

class OptionParam(BaseParam):
    def __init__(self, name: str, envvar: str | None = None) -> None:
        super().__init__(name)

    def get_help_extra(self) -> dict:
        return {}

class ArgumentParam(BaseParam):
    """Positional argument. Multiple envvars are not supported yet."""
    def __init__(self, name: str) -> None:
        super().__init__(name)

    def shell_complete(self) -> list[str]:
        # TODO: add completion support for argument params
        raise NotImplementedError("completion not implemented")
''',
        encoding="utf-8",
    )

    (tests / "test_core.py").write_text(
        '''import pytest

@pytest.mark.xfail(reason="not yet implemented")
def test_argument_completion() -> None:
    assert False

def test_skipped_case() -> None:
    pytest.skip("waiting on feature")
''',
        encoding="utf-8",
    )

    index = RepositoryAnalyzer(tmp_path).analyze()
    evidence = GapMiner(index).mine()
    types = {e.evidence_type for e in evidence}

    assert "sibling_asymmetry" in types
    assert "not_implemented" in types
    assert "todo_fixme" in types
    assert "skipped_or_xfail_test" in types
    assert "not_supported_docstring" in types

    for item in evidence:
        assert ":" in item.file_line
        path_part, line_part = item.file_line.rsplit(":", 1)
        assert path_part.endswith(".py")
        assert int(line_part) >= 1
        assert item.reason.strip()


def test_gap_miner_resolves_inherited_methods_without_false_asymmetry(tmp_path: Path) -> None:
    (tmp_path / "hierarchy.py").write_text(
        '''class BaseWidget:
    def render(self, ctx):
        return "base"

class ChildOverride(BaseWidget):
    def render(self, ctx):
        return "override"

class ChildInherit(BaseWidget):
    pass
''',
        encoding="utf-8",
    )
    idx = RepositoryAnalyzer(tmp_path).analyze()
    evidence = GapMiner(idx).mine()
    asym = [e for e in evidence if e.evidence_type == "sibling_asymmetry" and e.symbol == "ChildInherit"]
    assert asym == []
