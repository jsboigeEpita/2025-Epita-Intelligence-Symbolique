# -*- coding: utf-8 -*-
"""#3560, the count line's « sur M » — the stated total is read and compared.

The consigne teaches « N mouvements non traités sur M ». Until this witness
the check read ``N`` alone: the « sur M » was matched and thrown away, so an
act stating a right ``N`` over a wrong ``M`` passed the gate — the State on
#3560 (01/12): « 2 mouvements non traités sur 9 » with 3 movements handed
over and 1 treated. ``M`` is the half of the line the reader can check at a
glance (« nine, here? »), and the total handed over is a deterministic
count, so the comparison needs no new measure.

Born red on ``main``: the module exists there, each witness fails on its
behaviour (a PASS verdict, no stated total, no producer's line).

The line WITHOUT « sur M » keeps today's reading — whether its absence
fails is a separate call, kept out of this slice.

Synthetic texts only: no corpus text, no source name.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from argumentation_analysis.reporting.restitution import (
    movement_render_contract as contract,
)
from argumentation_analysis.reporting.restitution.act2_narrative_plugin import (
    build_act2_narrative,
)
from tests.unit.argumentation_analysis.reporting.restitution.test_movement_render_contract_3560 import (
    _TREAT_ONE,
    _llm,
    _run,
    _state,
)


def _evidence():
    """Three movements a beat treats by its theme alone."""
    return SimpleNamespace(
        movements=[
            SimpleNamespace(theme="alpha", arguments=[]),
            SimpleNamespace(theme="beta", arguments=[]),
            SimpleNamespace(theme="gamma", arguments=[]),
        ]
    )


#: One review item no beat of the unit fixtures can treat.
_ONE_ITEM_STATE = {
    "coverage_review": {
        "status": "ok",
        "items": [{"quote": "one two three four", "offset": 0}],
    }
}


def _read(prose: str, state=None):
    return contract.read_render_contract(prose, _evidence(), state or {})


# --- the reading: M is captured when present -----------------------------------


def test_the_reading_captures_the_stated_total_when_the_line_carries_one():
    reading = _read(
        "alpha. 2 mouvements non traités sur 9 ; 1 constat de couverture non "
        "repris sur 7",
        _ONE_ITEM_STATE,
    )
    assert reading.stated_movement_drops == 2
    assert reading.stated_movement_total == 9
    assert reading.stated_item_drops == 1
    assert reading.stated_item_total == 7


def test_the_stated_total_stays_absent_when_the_line_carries_none():
    reading = _read("alpha. 2 mouvements non traités ; 1 constat de couverture.")
    assert reading.stated_movement_drops == 2
    assert reading.stated_movement_total is None
    assert reading.stated_item_total is None


def test_n_and_m_come_from_the_same_line():
    """Two stated lines: the FIRST one is the datum, its own M with it."""
    reading = _read(
        "alpha. 2 mouvements non traités sur 9 (puis 1 mouvement non traité sur 3)"
    )
    assert (reading.stated_movement_drops, reading.stated_movement_total) == (2, 9)


# --- the verdict: a right N over a wrong M fails, both totals named ------------


def test_a_right_count_over_a_wrong_total_fails_and_names_both_totals():
    """The State's example: 2 untreated of 3, the writer says « sur 9 »."""
    reading = _read("alpha. 2 mouvements non traités sur 9")
    assert reading.movements_total == 3
    assert reading.movements_untreated == 2
    assert reading.stated_movement_drops == 2, "N is exact"
    verdict = contract.check_render_contract(reading)
    assert verdict.band == "FAIL"
    assert verdict.reasons == ["total du rédacteur : 9, 3 mouvements remis (#3560)"]


def test_a_wrong_total_fails_even_when_nothing_was_dropped():
    """The total is false whoever the count is right: 0 of 9 is a statement
    about the nine."""
    reading = _read("alpha beta gamma. 0 mouvement non traité sur 9")
    assert reading.movements_untreated == 0
    verdict = contract.check_render_contract(reading)
    assert verdict.band == "FAIL"
    assert verdict.reasons == ["total du rédacteur : 9, 3 mouvements remis (#3560)"]


def test_a_wrong_count_and_a_wrong_total_name_each_defect():
    reading = _read("alpha. 1 mouvement non traité sur 9")
    verdict = contract.check_render_contract(reading)
    assert verdict.band == "FAIL"
    assert verdict.reasons == [
        "2 mouvements absents du récit sur 3 remis, compte du rédacteur : 1 (#3560)",
        "total du rédacteur : 9, 3 mouvements remis (#3560)",
    ]


@pytest.mark.parametrize("tail", ["", " sur 3"])
def test_a_line_without_total_or_with_the_right_one_keeps_todays_reading(tail):
    """Positive controls: the absence of M is not this slice's call, and a
    right M changes nothing."""
    reading = _read("alpha. 2 mouvements non traités" + tail)
    assert contract.check_render_contract(reading).band == "PASS"
    assert contract.render_count_line(reading) == ""
    assert "total du rédacteur" not in contract.render_contract_motif(reading)


# --- what the reader and the auditor receive ------------------------------------


def test_the_wrong_total_is_rewritten_where_it_stands():
    narrative, motif = contract.apply_render_contract(
        "alpha. 2 mouvements non traités sur 9", _evidence(), {}
    )
    assert narrative == "alpha. 2 mouvements non traités sur 3"
    assert motif == (
        "Acte II : total du rédacteur : 9 pour 3 mouvements remis ; compte de "
        "mouvements du rédacteur réécrit (#3560)"
    )


def test_a_line_with_the_right_total_and_count_stays_byte_identical():
    narrative, motif = contract.apply_render_contract(
        "alpha. 2 mouvements non traités sur 3", _evidence(), {}
    )
    assert narrative == "alpha. 2 mouvements non traités sur 3"
    assert motif == ""


def test_the_readers_act_carries_the_line_through_the_real_builder():
    """End to end, on the issue's synthetic document: the writer treats one
    movement of three and states the State's line. The act the reader
    receives carries the true total in the writer's own sentence, the
    auditor's motif the stated total against the handed one — counts only."""
    draft = (
        _TREAT_ONE
        + "\n\n(2 mouvements non traités sur 9 ; 1 constat de couverture non repris sur 1.)"
    )

    result = _run(build_act2_narrative(_state(), llm_callable=_llm(draft)))

    assert result.status == "woven"
    assert "2 mouvements non traités sur 3" in result.narrative
    assert "sur 9" not in result.narrative
    motif = result.degraded["act2_render_contract"]
    assert "total du rédacteur : 9 pour 3 mouvements remis" in motif
    assert "mouvement absent" not in motif, "N is exact: no drop is missing"


# --- the review-item channel: recorded, the reader's line stays withheld --------


def test_a_wrong_item_total_fails_the_verdict_and_is_recorded_not_told():
    """The item channel's TREATMENT is unproven, so no count line is stated
    for it — that does not change. The TOTAL handed over is a deterministic
    count whatever the treatment: a false one fails the verdict and lands in
    the motif."""
    reading = _read(
        "alpha beta gamma. 1 constat de couverture non repris sur 9", _ONE_ITEM_STATE
    )
    assert reading.items_measured is False
    assert (
        reading.items_total,
        reading.stated_item_drops,
        reading.stated_item_total,
    ) == (
        1,
        1,
        9,
    )
    verdict = contract.check_render_contract(reading)
    assert verdict.band == "FAIL"
    assert verdict.reasons == [
        "total du rédacteur : 9, 1 constat de couverture remis (#3560)"
    ]
    assert contract.render_count_line(reading) == ""
    assert "total du rédacteur : 9 pour 1 constat de couverture remis" in (
        contract.render_contract_motif(reading)
    )


def test_a_wrong_item_total_also_states_the_line_once_the_measure_is_proven(
    monkeypatch,
):
    monkeypatch.setattr(contract, "COVERAGE_ITEM_MEASURE_PROVEN", True)
    reading = _read(
        "alpha beta gamma. 1 constat de couverture non repris sur 9", _ONE_ITEM_STATE
    )
    assert reading.items_measured is True
    assert contract.render_count_line(reading) == (
        "(Compte du récit : 1 constat de couverture remis au rédacteur, "
        "0 repris ici.)"
    )
