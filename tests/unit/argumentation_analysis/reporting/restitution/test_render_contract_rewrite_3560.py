# -*- coding: utf-8 -*-
"""#3560, a wrong stated count is rewritten where it stands.

On the recorded c28 cycles every movement count the writer stated was wrong,
and 4 item counts named a total that was never handed over. The producer's
line was appended beside them, so the reader read two numbers. A wrong count
is now rewritten in place: the movement count to the measured one, the item
count over a wrong total to the number handed over.

Born red on ``main``: the writer's wrong count stays in the act there.

Synthetic texts only: no corpus text, no source name.
"""

from __future__ import annotations

from types import SimpleNamespace

from argumentation_analysis.reporting.restitution import (
    movement_render_contract as contract,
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


#: One review item no prose below can treat.
_ONE_ITEM_STATE = {
    "coverage_review": {
        "status": "ok",
        "items": [{"quote": "one two three four", "offset": 0}],
    }
}


def test_a_count_on_an_act_that_drops_nothing_is_rewritten_to_zero():
    narrative, motif = contract.apply_render_contract(
        "alpha beta gamma. 1 mouvement non traité sur 3.", _evidence(), {}
    )
    assert narrative == "alpha beta gamma. 0 mouvement non traité sur 3."
    assert motif == (
        "Acte II : aucun mouvement absent du récit sur 3 remis sans compte "
        "exact du rédacteur, compte lu : 1 ; compte de mouvements du "
        "rédacteur réécrit (#3560)"
    )


def test_a_count_of_units_is_rewritten_to_the_movements_count():
    """The recorded shape « 35 mouvements non traités sur 50 »: the sentence
    stays, the count is the measured one, and no line is appended."""
    narrative, motif = contract.apply_render_contract(
        "alpha. **35 mouvements non traités sur 50**. Le reste suit.",
        _evidence(),
        {},
    )
    assert narrative == "alpha. **2 mouvements non traités sur 3**. Le reste suit."
    assert "compte de mouvements du rédacteur réécrit" in motif


def test_every_stated_movement_count_is_rewritten():
    narrative, _motif = contract.apply_render_contract(
        "alpha. 9 mouvements non traités sur 9 (soit 1 mouvement non traité).",
        _evidence(),
        {},
    )
    assert narrative == (
        "alpha. 2 mouvements non traités sur 3 (soit 2 mouvements non traités "
        "sur 3)."
    )


def test_an_item_count_over_a_wrong_total_becomes_the_number_handed_over():
    narrative, motif = contract.apply_render_contract(
        "alpha beta gamma. 1 constat de couverture non repris sur 9.",
        _evidence(),
        _ONE_ITEM_STATE,
    )
    assert narrative == (
        "alpha beta gamma. 1 constat de couverture remis au rédacteur."
    )
    assert "total du rédacteur : 9 pour 1 constat de couverture remis" in motif
    assert "compte de constats du rédacteur réécrit" in motif


def test_an_item_count_over_the_right_total_stays():
    """Positive control: the writer's item count is the only statement of
    treatment, and it is not checked."""
    draft = "alpha beta gamma. 0 constat de couverture non repris sur 1."
    narrative, motif = contract.apply_render_contract(
        draft, _evidence(), _ONE_ITEM_STATE
    )
    assert narrative == draft
    assert "réécrit" not in motif


def test_a_count_quoted_from_the_document_is_neither_read_nor_rewritten():
    draft = "alpha. L'orateur dit « 9 mouvements non traités sur 9 » au début."
    reading = contract.read_render_contract(draft, _evidence(), {})
    assert reading.stated_movement_drops is None
    narrative, _motif = contract.apply_render_contract(draft, _evidence(), {})
    assert narrative == (
        draft + "\n(Compte du récit : 3 mouvements remis au rédacteur, 1 traité ici.)"
    )


def test_the_writer_is_not_asked_for_the_movement_count():
    """The pipeline counts the movements; the writer is asked only for the
    review items' count, which no measure can state."""
    assert "mouvements non traités" not in contract.MOVEMENT_COUNT_RULE
    assert "« N constats de couverture non repris sur M »" in (
        contract.MOVEMENT_COUNT_RULE
    )
