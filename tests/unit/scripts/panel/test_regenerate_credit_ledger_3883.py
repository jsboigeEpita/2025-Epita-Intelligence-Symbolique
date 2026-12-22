"""#3883: every block of the tracked credit ledger has a line in the recipe.

The recipe lived in a scratch directory for three rounds. A plain run on the
original pass directories silently loses the items #3968 recovered, so a block
filed without its line would be regenerated wrong, or not at all.
"""

import json
from pathlib import Path

import pytest

from scripts.panel import regenerate_credit_ledger as recipe

LEDGER = (
    Path(__file__).resolve().parents[4]
    / "argumentation_analysis"
    / "evaluation"
    / "lens_credit_ledger.json"
)


def _tracked_blocks():
    tags = json.loads(LEDGER.read_text(encoding="utf-8"))["tags"]
    return [(tag, family) for tag, families in tags.items() for family in families]


def test_the_recipe_and_the_ledger_name_the_same_blocks():
    planned = [(run.tag, family) for run in recipe.RUNS for family in run.families]
    assert len(planned) == len(set(planned))
    assert set(planned) == set(_tracked_blocks())


def test_the_recipe_keeps_the_ledger_order():
    """``credit_routes`` reads the last tag: the order is part of the data."""
    tags = list(json.loads(LEDGER.read_text(encoding="utf-8"))["tags"])
    assert list(dict.fromkeys(run.tag for run in recipe.RUNS)) == tags


def test_every_recorded_block_holds_six_passes():
    tags = json.loads(LEDGER.read_text(encoding="utf-8"))["tags"]
    assert {tags[tag][family]["passes"] for tag, family in _tracked_blocks()} == {
        recipe.PASSES
    }


def test_reverified_passes_are_read_apart_from_the_originals(tmp_path):
    by_block = {(run.tag, run.families): run for run in recipe.RUNS}
    old = recipe.pass_dirs(by_block["c23b", ("l6", "z2")], tmp_path)
    plain = recipe.pass_dirs(by_block["c26", ("l6", "mf")], tmp_path)
    assert len(old) == len(plain) == 12
    assert old[0] == (
        tmp_path / recipe.REVERIFIED / "pre3932" / "judge_panel_3375_c23b_l6_p1"
    )
    assert plain[-1] == tmp_path / "judge_panel_3375_c26_mf_p6"


def test_a_seat_without_the_passes_is_told_so_and_writes_nothing(tmp_path):
    ledger = tmp_path / "ledger.json"
    with pytest.raises(FileNotFoundError, match="not on this seat"):
        recipe.regenerate(ledger, tmp_path / "results", tmp_path / "out")
    assert not ledger.exists()
