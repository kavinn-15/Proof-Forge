"""Requirement-tagged pytest suite for cand-ev-1: Add structured help section layout for UsageError in src/click/exceptions.py."""

from __future__ import annotations

import click
from click.testing import CliRunner
from hypothesis import given, settings
from hypothesis import strategies as st
import pytest


@pytest.mark.requirement("R1")
def test_cand_ev_1_r1_usage_error_sections_cli() -> None:
    """Verify R1: UsageError renders structured help sections through Click CLI."""
    runner = CliRunner()

    @click.command()
    @click.option("--count", type=int, default=1)
    def cmd(count: int) -> None:
        if count < 0:
            raise click.UsageError(
                "Count must be non-negative.",
                sections=[("Hints", "Pass --count 1 or higher"), ("Examples", "cmd --count 3")],
            )
        click.echo(f"ok:{count}")

    result = runner.invoke(cmd, ["--count", "-1"])
    assert result.exit_code == 2
    assert "Count must be non-negative." in result.output
    assert "[Hints]" in result.output
    assert "Pass --count 1 or higher" in result.output
    assert "[Examples]" in result.output
    assert "cmd --count 3" in result.output


@pytest.mark.requirement("R2")
def test_cand_ev_1_r2_invalid_section_title_rejected() -> None:
    """Verify R2: Empty or whitespace-only section titles are rejected deterministically."""
    with pytest.raises(ValueError):
        click.UsageError("Bad input", sections=[("   ", "body")])

    err = click.UsageError("Bad input", sections=[("Hints", "")])
    assert err.format_message() == "Bad input\n[Hints]"


@pytest.mark.requirement("R2")
@settings(max_examples=20)
@given(
    title=st.text(alphabet=st.characters(min_codepoint=65, max_codepoint=90), min_size=1, max_size=12),
    body=st.text(alphabet=st.characters(min_codepoint=97, max_codepoint=122), min_size=1, max_size=24),
)
def test_cand_ev_1_r2_property(title: str, body: str) -> None:
    """Property test for R2: Arbitrary valid section titles/bodies format deterministically."""
    err = click.UsageError("Validation failed", sections=[(title, body)])
    msg1 = err.format_message()
    msg2 = err.format_message()
    assert msg1 == msg2
    assert f"[{title}]" in msg1
    assert body in msg1


@pytest.mark.requirement("R3")
def test_cand_ev_1_r3_backward_compatibility() -> None:
    """Verify R3: Standard UsageError and --help remain unchanged without sections."""
    runner = CliRunner()

    @click.command()
    @click.option("--value", default="ok", help="Sample option.")
    def cmd(value: str) -> None:
        click.echo(value)

    help_res = runner.invoke(cmd, ["--help"])
    assert help_res.exit_code == 0
    assert "Sample option." in help_res.output

    plain = click.UsageError("plain message")
    assert plain.format_message() == "plain message"
