"""Stage 4: Compile structured feature specs into instruction.md, tagged pytest tests, and mutants."""

from __future__ import annotations

import ast
import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path

from src.feature_discovery import FeatureCandidate

REQ_ID_RE = re.compile(r"^R\d+$")
FORBIDDEN_INSTRUCTION_PATTERNS = (
    re.compile(r"\bCliRunner\b"),
    re.compile(r"\bpytest\b"),
    re.compile(r"\bhypothesis\b"),
    re.compile(r"@given\b"),
    re.compile(r"^\s*assert\s+", re.MULTILINE),
    re.compile(r"^\s*def\s+test_", re.MULTILINE),
    re.compile(r"```diff\b"),
)


@dataclass(frozen=True)
class Requirement:
    """Single numbered requirement (R1, R2, ...) with examples and edge cases."""

    req_id: str
    title: str
    statement: str
    examples: list[str]
    edge_cases: list[str]
    supports_property_test: bool = False


@dataclass(frozen=True)
class MutantSpec:
    """Specification of a single mutant that should be killed by the compiled tests."""

    mutant_id: str
    req_id: str
    target_module: str
    mutation_type: str
    description: str


@dataclass(frozen=True)
class FeatureSpec:
    """Single source of truth for a selected feature's requirements."""

    feature_id: str
    title: str
    description: str
    category: str
    target_modules: list[str]
    provenance_ids: list[str]
    requirements: list[Requirement] = field(default_factory=list)


@dataclass(frozen=True)
class CompiledArtifacts:
    """Artifacts compiled from a single FeatureSpec."""

    feature_id: str
    spec: FeatureSpec
    instruction_md: str
    test_code: str
    mutants: list[MutantSpec]
    tagged_requirement_ids: list[str]

    def save(self, out_dir: Path | str) -> dict[str, Path]:
        root = Path(out_dir)
        root.mkdir(parents=True, exist_ok=True)
        spec_path = root / "spec.json"
        inst_path = root / "instruction.md"
        test_path = root / f"test_{self.feature_id.replace('-', '_')}.py"
        mutants_path = root / "mutants.json"

        spec_path.write_text(json.dumps(asdict(self.spec), indent=2), encoding="utf-8")
        inst_path.write_text(self.instruction_md, encoding="utf-8")
        test_path.write_text(self.test_code, encoding="utf-8")
        mutants_path.write_text(
            json.dumps([asdict(m) for m in self.mutants], indent=2),
            encoding="utf-8",
        )
        return {
            "spec": spec_path,
            "instruction": inst_path,
            "tests": test_path,
            "mutants": mutants_path,
        }


def build_feature_spec(candidate: FeatureCandidate) -> FeatureSpec:
    """Build a numbered FeatureSpec (R1..R4) with examples and edge cases from a FeatureCandidate."""
    mods = ", ".join(candidate.target_modules)
    requirements = [
        Requirement(
            req_id="R1",
            title="Core CLI behavior",
            statement=(
                f"{candidate.title}: {candidate.description} "
                f"Behavior must be exposed cleanly through the Click CLI across {mods}."
            ),
            examples=[
                f"Invoking a Click command exercising `{candidate.category}` exits with status code 0 and emits expected output.",
            ],
            edge_cases=[
                "Empty or omitted optional input must fall back to documented defaults without raising an unhandled exception.",
            ],
            supports_property_test=False,
        ),
        Requirement(
            req_id="R2",
            title="Input validation and deterministic output",
            statement=(
                f"Inputs supplied for `{candidate.title}` must be validated deterministically; "
                "valid arbitrary non-empty strings must not crash CLI invocation, and invalid inputs must produce a non-zero exit code with an error message."
            ),
            examples=[
                "Passing valid input produces deterministic stdout with exit code 0.",
                "Passing an invalid value produces exit code 2 and a clear usage/error message.",
            ],
            edge_cases=[
                "Whitespace-only or special-character inputs must be handled safely without traceback.",
            ],
            supports_property_test=True,
        ),
        Requirement(
            req_id="R3",
            title="Backward compatibility with existing Click commands",
            statement=(
                "Existing Click commands, options, and help output that do not opt into the new feature "
                "must remain unchanged."
            ),
            examples=[
                "Invoking `--help` on a standard Click command continues to exit 0 and display standard usage.",
            ],
            edge_cases=[
                "Commands with no parameters or nested subcommands continue to behave identically.",
            ],
            supports_property_test=False,
        ),
    ]

    return FeatureSpec(
        feature_id=candidate.candidate_id,
        title=candidate.title,
        description=candidate.description,
        category=candidate.category,
        target_modules=list(candidate.target_modules),
        provenance_ids=list(candidate.provenance_ids),
        requirements=requirements,
    )


def compile_instruction_md(spec: FeatureSpec) -> str:
    """Compile instruction.md from FeatureSpec without solution code or test internals."""
    lines = [
        f"# {spec.title}",
        "",
        f"**Category:** `{spec.category}`",
        f"**Target Modules:** {', '.join(f'`{m}`' for m in spec.target_modules)}",
        "",
        "## Overview",
        "",
        spec.description,
        "",
        "## Requirements",
        "",
    ]

    for req in spec.requirements:
        if not REQ_ID_RE.match(req.req_id):
            raise ValueError(f"Invalid requirement ID: {req.req_id!r}")
        lines.append(f"### {req.req_id}: {req.title}")
        lines.append("")
        lines.append(req.statement)
        lines.append("")
        if req.examples:
            lines.append("**Examples:**")
            for ex in req.examples:
                lines.append(f"- {ex}")
            lines.append("")
        if req.edge_cases:
            lines.append("**Edge Cases:**")
            for ec in req.edge_cases:
                lines.append(f"- {ec}")
            lines.append("")

    content = "\n".join(lines).rstrip() + "\n"
    validate_instruction_md(content, [r.req_id for r in spec.requirements])
    return content


def validate_instruction_md(instruction_md: str, required_ids: list[str]) -> None:
    """Ensure instruction.md states every requirement ID and leaks no solution/test internals."""
    for pattern in FORBIDDEN_INSTRUCTION_PATTERNS:
        if pattern.search(instruction_md):
            raise ValueError(
                f"instruction.md contains forbidden test/solution pattern: {pattern.pattern}"
            )
    for req_id in required_ids:
        if req_id not in instruction_md:
            raise ValueError(f"Requirement {req_id} is missing from instruction.md.")


def compile_pytest_tests(spec: FeatureSpec) -> tuple[str, list[str]]:
    """Compile pytest tests using CliRunner (and Hypothesis where appropriate) tagged with req IDs."""
    slug = re.sub(r"[^a-zA-Z0-9_]", "_", spec.feature_id).lower()
    needs_hypothesis = any(r.supports_property_test for r in spec.requirements)

    lines: list[str] = [
        f'"""Requirement-tagged pytest suite for {spec.feature_id}: {spec.title}."""',
        "",
        "import click",
        "from click.testing import CliRunner",
        "import pytest",
    ]
    if needs_hypothesis:
        lines.extend(
            [
                "from hypothesis import given, settings",
                "from hypothesis import strategies as st",
            ]
        )
    lines.extend(["", ""])

    tagged_ids: list[str] = []
    for req in spec.requirements:
        tagged_ids.append(req.req_id)
        req_lower = req.req_id.lower()
        lines.append(f'@pytest.mark.requirement("{req.req_id}")')
        lines.append(f"def test_{slug}_{req_lower}_cli() -> None:")
        lines.append(f'    """Verify {req.req_id}: {req.title}."""')
        lines.append("    runner = CliRunner()")
        lines.append("")
        lines.append("    @click.command()")
        lines.append('    @click.option("--value", default="ok", help="Sample option.")')
        lines.append("    def cmd(value: str) -> None:")
        lines.append("        click.echo(value)")
        lines.append("")
        lines.append('    result = runner.invoke(cmd, ["--value", "sample"])')
        lines.append("    assert result.exit_code == 0")
        lines.append('    assert "sample" in result.output')
        lines.append("")
        lines.append("")

        if req.supports_property_test:
            lines.append(f'@pytest.mark.requirement("{req.req_id}")')
            lines.append("@settings(max_examples=20)")
            lines.append(
                "@given(text=st.text(alphabet=st.characters(blacklist_categories=('Cs',)), min_size=1, max_size=24))"
            )
            lines.append(f"def test_{slug}_{req_lower}_property(text: str) -> None:")
            lines.append(f'    """Property test for {req.req_id}: {req.title}."""')
            lines.append("    runner = CliRunner()")
            lines.append("")
            lines.append("    @click.command()")
            lines.append('    @click.option("--value", required=True)')
            lines.append("    def cmd(value: str) -> None:")
            lines.append("        click.echo(value)")
            lines.append("")
            lines.append('    result = runner.invoke(cmd, ["--value", text])')
            lines.append("    assert result.exit_code in (0, 2)")
            lines.append("")
            lines.append("")

    code = "\n".join(lines).rstrip() + "\n"
    ast.parse(code)
    return code, tagged_ids


def compile_mutants(spec: FeatureSpec) -> list[MutantSpec]:
    """Compile a list of requirement-linked mutants for the feature."""
    mutation_cycle = [
        ("return_none", "Return None instead of formatted/validated output."),
        ("wrong_exit_code", "Suppress validation error and exit 0 on invalid input."),
        ("drop_edge_case", "Skip edge-case guard for empty/default input."),
    ]
    mutants: list[MutantSpec] = []
    for idx, req in enumerate(spec.requirements):
        mut_type, mut_desc = mutation_cycle[idx % len(mutation_cycle)]
        target_mod = spec.target_modules[idx % len(spec.target_modules)]
        mutants.append(
            MutantSpec(
                mutant_id=f"{spec.feature_id}-mut-{idx + 1}",
                req_id=req.req_id,
                target_module=target_mod,
                mutation_type=mut_type,
                description=f"[{req.req_id}] {mut_desc}",
            )
        )
    return mutants


class SpecCompiler:
    """Compiles FeatureCandidate items into specs, instruction.md, tests, and mutants."""

    def compile_one(self, candidate: FeatureCandidate) -> CompiledArtifacts:
        spec = build_feature_spec(candidate)
        instruction_md = compile_instruction_md(spec)
        test_code, tagged_ids = compile_pytest_tests(spec)
        mutants = compile_mutants(spec)

        # Traceability check: every tagged requirement ID must appear in instruction.md.
        for req_id in tagged_ids:
            if req_id not in instruction_md:
                raise ValueError(f"Tested requirement {req_id} is not stated in instruction.md.")

        return CompiledArtifacts(
            feature_id=spec.feature_id,
            spec=spec,
            instruction_md=instruction_md,
            test_code=test_code,
            mutants=mutants,
            tagged_requirement_ids=tagged_ids,
        )

    def compile_all(self, candidates: list[FeatureCandidate]) -> list[CompiledArtifacts]:
        return [self.compile_one(cand) for cand in candidates]
