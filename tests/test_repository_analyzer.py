"""Unit tests for src.repository_analyzer."""

from __future__ import annotations

import json
from pathlib import Path

from src.repository_analyzer import RepositoryAnalyzer


def test_repository_analyzer_indexes_modules_classes_functions(tmp_path: Path) -> None:
    pkg = tmp_path / "pkg"
    pkg.mkdir()
    (pkg / "__init__.py").write_text('"""Package doc."""\nfrom .core import BaseCmd\n', encoding="utf-8")
    (pkg / "core.py").write_text(
        '''"""Core module."""

class BaseCmd:
    def __init__(self, name: str, hidden: bool = False) -> None:
        self.name = name

    def format_help(self, ctx: object) -> str:
        return ""

class SubCmdA(BaseCmd):
    def invoke(self, ctx: object) -> None:
        pass

class SubCmdB(BaseCmd):
    pass

async def helper(x: int, *, flag: bool = True) -> int:
    return x
''',
        encoding="utf-8",
    )

    index = RepositoryAnalyzer(tmp_path).analyze()

    assert len(index.modules) == 2
    core = next(m for m in index.modules if m.rel_path == "pkg/core.py")
    assert core.module_name == "pkg.core"
    assert [c.name for c in core.classes] == ["BaseCmd", "SubCmdA", "SubCmdB"]
    assert len(core.functions) == 1
    assert core.functions[0].is_async is True
    assert core.functions[0].params == ["x", "flag"]

    siblings = index.sibling_class_groups()
    assert "BaseCmd" in siblings
    assert [c.name for _, c in siblings["BaseCmd"]] == ["SubCmdA", "SubCmdB"]

    out_json = index.to_json(tmp_path / "ast_index.json")
    loaded = json.loads(out_json.read_text(encoding="utf-8"))
    assert len(loaded["modules"]) == 2
