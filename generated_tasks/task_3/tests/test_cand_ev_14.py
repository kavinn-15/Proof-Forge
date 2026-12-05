"""Requirement-tagged pytest suite for cand-ev-14: Add scoped context teardown registry for Argument in src/click/core.py."""

from __future__ import annotations

import click
from click.testing import CliRunner
from hypothesis import given, settings
from hypothesis import strategies as st
import pytest


@pytest.mark.requirement("R1")
def test_cand_ev_14_r1_argument_scoped_teardown() -> None:
    """Verify R1: Argument registers on_teardown callback on Context exit."""
    cleaned: list[str] = []
    runner = CliRunner()

    @click.command()
    @click.argument("target", on_teardown=lambda val: cleaned.append(val))
    def cmd(target: str) -> None:
        click.echo(f"running:{target}")
        assert cleaned == []

    res = runner.invoke(cmd, ["workspace"])
    assert res.exit_code == 0
    assert "running:workspace" in res.output
    assert cleaned == ["workspace"]


@pytest.mark.requirement("R2")
def test_cand_ev_14_r2_invalid_teardown_and_missing_arg() -> None:
    """Verify R2: Non-callable on_teardown raises TypeError and missing required arg exits 2."""
    with pytest.raises(TypeError, match="on_teardown"):
        click.Argument(["item"], on_teardown="not-callable")  # type: ignore[arg-type]

    runner = CliRunner()

    @click.command()
    @click.argument("item", on_teardown=lambda _v: None)
    def cmd(item: str) -> None:
        click.echo(item)

    res = runner.invoke(cmd, [])
    assert res.exit_code == 2


@pytest.mark.requirement("R2")
@settings(max_examples=20)
@given(val=st.text(alphabet=st.characters(min_codepoint=97, max_codepoint=122), min_size=1, max_size=20))
def test_cand_ev_14_r2_property(val: str) -> None:
    """Property test for R2: Teardown receives exact parsed argument value deterministically."""
    seen: list[str] = []
    runner = CliRunner()

    @click.command()
    @click.argument("item", on_teardown=lambda v: seen.append(v))
    def cmd(item: str) -> None:
        click.echo(item)

    res = runner.invoke(cmd, [val])
    assert res.exit_code == 0
    assert seen == [val]


@pytest.mark.requirement("R3")
def test_cand_ev_14_r3_backward_compatibility() -> None:
    """Verify R3: Standard Argument without on_teardown and --help behave identically."""
    runner = CliRunner()

    @click.command()
    @click.argument("item")
    def cmd(item: str) -> None:
        click.echo(item)

    assert runner.invoke(cmd, ["abc"]).output.strip() == "abc"
    help_res = runner.invoke(cmd, ["--help"])
    assert help_res.exit_code == 0
    assert "Usage:" in help_res.output
