"""Unit tests for src.spec_compiler."""

from __future__ import annotations

import ast
import json
from pathlib import Path

import pytest

from src.feature_discovery import FeatureCandidate
from src.spec_compiler import SpecCompiler, validate_instruction_md


def _make_candidates(count: int = 5) -> list[FeatureCandidate]:
    categories = [
        "formatting_help",
        "shell_completion",
        "type_conversion",
        "testing_runner",
        "context_lifecycle",
    ]
    return [
        FeatureCandidate(
            candidate_id=f"feat-{i + 1}",
            title=f"Feature {i + 1} for {categories[i]}",
            description=f"Implement {categories[i]} enhancement across two Click modules.",
            category=categories[i],
            target_modules=["click/core.py", "click/formatting.py"],
            provenance_ids=[f"ev-{i + 1}"],
        )
        for i in range(count)
    ]


def test_spec_compiler_compiles_five_features_with_traceability(tmp_path: Path) -> None:
    candidates = _make_candidates(5)
    compiler = SpecCompiler()
    artifacts_list = compiler.compile_all(candidates)

    assert len(artifacts_list) == 5

    for idx, art in enumerate(artifacts_list):
        req_ids = [r.req_id for r in art.spec.requirements]
        assert req_ids == ["R1", "R2", "R3"]
        for req in art.spec.requirements:
            assert req.examples
            assert req.edge_cases
            assert req.req_id in art.instruction_md

        # instruction.md must not leak test internals or solution code
        assert "CliRunner" not in art.instruction_md
        assert "pytest" not in art.instruction_md
        assert "hypothesis" not in art.instruction_md

        # Generated test code must parse cleanly and use CliRunner, Hypothesis, and requirement tags
        ast.parse(art.test_code)
        assert "CliRunner" in art.test_code
        assert "from hypothesis import given" in art.test_code
        for req_id in art.tagged_requirement_ids:
            assert f'@pytest.mark.requirement("{req_id}")' in art.test_code
            assert req_id in art.instruction_md

        # Mutants must be linked to requirements
        assert len(art.mutants) == len(art.spec.requirements)
        assert all(m.req_id in req_ids for m in art.mutants)

        saved = art.save(tmp_path / f"task_{idx + 1}")
        assert saved["spec"].exists()
        assert saved["instruction"].exists()
        assert saved["tests"].exists()
        assert saved["mutants"].exists()
        mutants_json = json.loads(saved["mutants"].read_text(encoding="utf-8"))
        assert len(mutants_json) == 3


def test_validate_instruction_md_rejects_leaked_test_internals_and_missing_req() -> None:
    with pytest.raises(ValueError, match="forbidden test/solution pattern"):
        validate_instruction_md("Use CliRunner in R1.", ["R1"])

    with pytest.raises(ValueError, match="missing from instruction.md"):
        validate_instruction_md("### R1: Core\nBehavior.", ["R1", "R2"])
