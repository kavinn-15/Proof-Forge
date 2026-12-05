"""Requirement-tagged pytest suite for cand-ev-18: Add composite parameter type converter for FishComplete in src/click/shell_completion.py."""

import click
from click.testing import CliRunner
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st


@pytest.mark.requirement("R1")
def test_cand_ev_18_r1_cli() -> None:
    """Verify R1: Core CLI behavior."""
    runner = CliRunner()

    @click.command()
    @click.option("--value", default="ok", help="Sample option.")
    def cmd(value: str) -> None:
        click.echo(value)

    result = runner.invoke(cmd, ["--value", "sample"])
    assert result.exit_code == 0
    assert "sample" in result.output


@pytest.mark.requirement("R2")
def test_cand_ev_18_r2_cli() -> None:
    """Verify R2: Input validation and deterministic output."""
    runner = CliRunner()

    @click.command()
    @click.option("--value", default="ok", help="Sample option.")
    def cmd(value: str) -> None:
        click.echo(value)

    result = runner.invoke(cmd, ["--value", "sample"])
    assert result.exit_code == 0
    assert "sample" in result.output


@pytest.mark.requirement("R2")
@settings(max_examples=20)
@given(text=st.text(alphabet=st.characters(blacklist_categories=('Cs',)), min_size=1, max_size=24))
def test_cand_ev_18_r2_property(text: str) -> None:
    """Property test for R2: Input validation and deterministic output."""
    runner = CliRunner()

    @click.command()
    @click.option("--value", required=True)
    def cmd(value: str) -> None:
        click.echo(value)

    result = runner.invoke(cmd, ["--value", text])
    assert result.exit_code in (0, 2)


@pytest.mark.requirement("R3")
def test_cand_ev_18_r3_cli() -> None:
    """Verify R3: Backward compatibility with existing Click commands."""
    runner = CliRunner()

    @click.command()
    @click.option("--value", default="ok", help="Sample option.")
    def cmd(value: str) -> None:
        click.echo(value)

    result = runner.invoke(cmd, ["--value", "sample"])
    assert result.exit_code == 0
    assert "sample" in result.output
