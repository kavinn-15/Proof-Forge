"""Requirement-tagged pytest suite for cand-ev-18: Add composite parameter type converter for FishComplete in src/click/shell_completion.py."""

from __future__ import annotations

import click
from click.shell_completion import CompletionItem, FishComplete
from click.testing import CliRunner
from hypothesis import given, settings
from hypothesis import strategies as st
import pytest


@pytest.mark.requirement("R1")
def test_cand_ev_18_r1_fish_composite_converter() -> None:
    """Verify R1: FishComplete parses and formats composite key=value parameters."""
    fish = FishComplete(click.Command("cli"), {}, "cli", "_CLI_COMPLETE")
    parsed = fish.convert_composite_value("env=prod, region=us-east")
    assert parsed == {"env": "prod", "region": "us-east"}

    formatted = fish.format_composite_completion({"env": "prod", "region": "us-east"}, help="deploy\ttarget")
    assert formatted == "plain,env=prod,region=us-east\tdeploy target"


@pytest.mark.requirement("R2")
def test_cand_ev_18_r2_invalid_composite_inputs() -> None:
    """Verify R2: Malformed composite inputs raise ValueError and fail CLI with exit code 2."""
    fish = FishComplete(click.Command("cli"), {}, "cli", "_CLI_COMPLETE")
    for bad in ("", "   ", "missing_equals", "=onlyval", None):
        with pytest.raises(ValueError):
            fish.convert_composite_value(bad)  # type: ignore[arg-type]

    runner = CliRunner()

    @click.command()
    @click.option("--meta", required=True)
    def cmd(meta: str) -> None:
        try:
            data = fish.convert_composite_value(meta)
        except ValueError as exc:
            raise click.BadParameter(str(exc), param_hint="'--meta'") from exc
        click.echo(f"{len(data)}")

    res = runner.invoke(cmd, ["--meta", "invalid"])
    assert res.exit_code == 2


@pytest.mark.requirement("R2")
@settings(max_examples=20)
@given(
    k=st.text(alphabet=st.characters(min_codepoint=97, max_codepoint=122), min_size=1, max_size=10),
    v=st.text(alphabet=st.characters(min_codepoint=97, max_codepoint=122), min_size=1, max_size=10),
)
def test_cand_ev_18_r2_property(k: str, v: str) -> None:
    """Property test for R2: Valid key=value pairs convert deterministically."""
    fish = FishComplete(click.Command("cli"), {}, "cli", "_CLI_COMPLETE")
    assert fish.convert_composite_value(f"{k}={v}") == {k: v}


@pytest.mark.requirement("R3")
def test_cand_ev_18_r3_backward_compatibility() -> None:
    """Verify R3: Standard FishComplete.format_completion and --help remain unchanged."""
    fish = FishComplete(click.Command("cli"), {}, "cli", "_CLI_COMPLETE")
    assert fish.format_completion(CompletionItem("status", help="line1\nline2")) == "plain,status\tline1\\nline2"

    runner = CliRunner()

    @click.command()
    def cmd() -> None:
        click.echo("ok")

    assert runner.invoke(cmd, ["--help"]).exit_code == 0
