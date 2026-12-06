"""Requirement-tagged pytest suite for cand-ev-10: Add shell completion metadata hook for _NumberParamTypeBase in src/click/types.py."""

from __future__ import annotations

import click
from click.testing import CliRunner
from hypothesis import given, settings
from hypothesis import strategies as st
import pytest


@pytest.mark.requirement("R1")
def test_cand_ev_10_r1_number_completion_metadata() -> None:
    """Verify R1: _NumberParamTypeBase emits typed completion items with metadata."""
    param = click.Option(["--port"])
    with click.Context(click.Command("srv")) as ctx:
        ranged = click.IntRange(1, 65535)
        meta = ranged.get_completion_metadata()
        assert meta["type"] == "integer range"
        assert meta["min"] == 1
        assert meta["max"] == 65535

        items = ranged.shell_complete(ctx, param, "")
        assert [i.value for i in items] == ["1", "65535"]
        assert all(i.help and "1..65535" in i.help for i in items)

        int_items = click.INT.shell_complete(ctx, param, "1")
        assert [i.value for i in int_items] == ["1"]
        assert int_items[0].help == "integer value"


@pytest.mark.requirement("R2")
def test_cand_ev_10_r2_invalid_prefix_and_cli_validation() -> None:
    """Verify R2: Non-numeric incomplete prefixes return [] and invalid CLI input exits 2."""
    param = click.Option(["--count"])
    with click.Context(click.Command("cli")) as ctx:
        assert click.INT.shell_complete(ctx, param, "abc") == []

    runner = CliRunner()

    @click.command()
    @click.option("--count", type=click.IntRange(1, 10), required=True)
    def cmd(count: int) -> None:
        click.echo(str(count))

    bad_res = runner.invoke(cmd, ["--count", "not-a-number"])
    assert bad_res.exit_code == 2
    assert "not a valid integer" in bad_res.output


@pytest.mark.requirement("R2")
@settings(max_examples=20)
@given(incomplete=st.text(alphabet=st.characters(blacklist_categories=("Cs",)), min_size=0, max_size=16))
def test_cand_ev_10_r2_property(incomplete: str) -> None:
    """Property test for R2: shell_complete handles arbitrary strings deterministically without crashing."""
    param = click.Option(["--num"])
    with click.Context(click.Command("cli")) as ctx:
        res1 = click.INT.shell_complete(ctx, param, incomplete)
        res2 = click.INT.shell_complete(ctx, param, incomplete)
        assert [x.value for x in res1] == [x.value for x in res2]


@pytest.mark.requirement("R3")
def test_cand_ev_10_r3_backward_compatibility() -> None:
    """Verify R3: Standard INT conversion and --help remain unchanged."""
    runner = CliRunner()

    @click.command()
    @click.option("--num", type=int, default=5, help="Number option.")
    def cmd(num: int) -> None:
        click.echo(str(num))

    assert click.INT.convert("42", None, None) == 42
    help_res = runner.invoke(cmd, ["--help"])
    assert help_res.exit_code == 0
    assert "Number option." in help_res.output
