"""Requirement-tagged pytest suite for cand-ev-8: Add alias command resolution for FuncParamType in src/click/types.py."""

from __future__ import annotations

import click
from click.testing import CliRunner
from click.types import FuncParamType
from hypothesis import given, settings
from hypothesis import strategies as st
import pytest


@pytest.mark.requirement("R1")
def test_cand_ev_8_r1_func_param_type_aliases_and_normalization() -> None:
    """Verify R1: FuncParamType resolves aliases and normalizes input in Click CLI."""
    ptype = FuncParamType(str.upper, aliases={"st": "status", "cfg": "config"}, normalize=True)
    runner = CliRunner()

    @click.command()
    @click.option("--action", type=ptype, required=True)
    def cmd(action: str) -> None:
        click.echo(action)

    res = runner.invoke(cmd, ["--action", "  ST  "])
    assert res.exit_code == 0
    assert res.output.strip() == "STATUS"
    assert ptype.to_info_dict()["aliases"] == {"st": "status", "cfg": "config"}


@pytest.mark.requirement("R2")
def test_cand_ev_8_r2_invalid_input_exits_two() -> None:
    """Verify R2: Invalid value raising ValueError exits with code 2 and error message."""
    def strict_action(val: str) -> str:
        if val not in {"status", "config"}:
            raise ValueError(f"unknown action {val!r}")
        return val

    ptype = FuncParamType(strict_action, aliases={"st": "status"}, normalize=True)
    runner = CliRunner()

    @click.command()
    @click.option("--action", type=ptype, required=True)
    def cmd(action: str) -> None:
        click.echo(action)

    res = runner.invoke(cmd, ["--action", "bogus"])
    assert res.exit_code == 2
    assert "unknown action" in res.output


@pytest.mark.requirement("R2")
@settings(max_examples=20)
@given(raw=st.text(alphabet=st.characters(min_codepoint=97, max_codepoint=122), min_size=1, max_size=15))
def test_cand_ev_8_r2_property(raw: str) -> None:
    """Property test for R2: Normalized FuncParamType is deterministic on arbitrary strings."""
    ptype = FuncParamType(lambda s: s, aliases={"a": "alpha"}, normalize=True)
    assert ptype.convert(f" {raw.upper()} ", None, None) == ptype.convert(raw, None, None)


@pytest.mark.requirement("R3")
def test_cand_ev_8_r3_backward_compatibility() -> None:
    """Verify R3: FuncParamType without aliases/normalize and --help behave identically."""
    ptype = FuncParamType(int)
    assert ptype.convert("123", None, None) == 123
    assert "aliases" not in ptype.to_info_dict()

    runner = CliRunner()

    @click.command()
    @click.option("--n", type=ptype, default="1", help="Int option.")
    def cmd(n: int) -> None:
        click.echo(str(n))

    assert runner.invoke(cmd, ["--help"]).exit_code == 0
