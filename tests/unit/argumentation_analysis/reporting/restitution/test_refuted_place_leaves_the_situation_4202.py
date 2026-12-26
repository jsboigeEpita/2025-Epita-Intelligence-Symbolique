"""#4202 — Act I no longer receives the place its own check has refuted.

Invented towns. Four shapes of the recorded situations: a rank and a date that
belong to the refuted town, a probable event, a town named for another reason,
an institution recorded in place of the town.
"""

import pytest

from argumentation_analysis.reporting.restitution.act1_framing_plugin import (
    _format_historical_block,
)


def _context(situation, items=(), status="refuted", places=("Clairbourg",)):
    return {
        "situation": situation,
        "place": {
            "status": status,
            "model_places": list(places),
            "document": {"name": "Belval", "quote": "ici à Belval", "offset": 3},
        },
        "items": [
            {"claim": claim, "supports": supports, "confidence": 0.8}
            for claim, supports in items
        ],
    }


@pytest.mark.parametrize(
    "situation, places",
    [
        ("Discours du premier débat à Clairbourg, le 21 mars 1901.", ("Clairbourg",)),
        ("Discours de 1901, probablement la réponse à Clairbourg.", ("Clairbourg",)),
        ("Réplique lors du débat de Clairbourg (21 mars 1901).", ("Sénat",)),
    ],
)
def test_the_refuted_event_leaves_with_its_town_and_its_date(situation, places):
    block = _format_historical_block(_context(situation, places=places))
    assert "Belval" in block
    assert "Clairbourg" not in block
    # The town alone cannot be swapped: the day belongs to the other event.
    assert "21 mars" not in block
    assert "premier débat" not in block


def test_an_item_that_places_the_speech_in_the_refuted_town_is_left_out():
    block = _format_historical_block(
        _context(
            "Discours à Clairbourg.",
            items=[
                ("Le texte se situe sans doute lors du débat à Clairbourg.", "x"),
                ("La campagne de 1901 oppose deux candidats sur la réforme.", "y"),
            ],
        )
    )
    assert "Clairbourg" not in block
    assert "La campagne de 1901 oppose deux candidats" in block


def test_a_town_named_for_another_reason_stays():
    claim = "La convention de Clairbourg (1899) a adopté le programme."
    block = _format_historical_block(_context("Discours à Clairbourg.", [(claim, "")]))
    assert claim in block


def test_an_uncertain_dating_does_not_point_to_a_situation_that_left():
    context = _context("Discours à Clairbourg en 1901.")
    context["dating"] = {
        "status": "uncertain",
        "refuted_by": {"quote": "en 1903", "offset": 9, "year": 1903},
        "model_year": 1901,
    }
    block = _format_historical_block(context)
    assert "Datation DÉGRADÉE" in block
    assert "ci-dessous" not in block


def test_nothing_changes_when_the_place_is_not_refuted():
    context = _context(
        "Discours à Clairbourg.",
        [("Le texte se situe à Clairbourg.", "le lieu")],
        status="confirmed",
    )
    assert _format_historical_block(context) == (
        "  Situation : Discours à Clairbourg.\n"
        "  - Le texte se situe à Clairbourg. (confiance 0.80) — explique : le lieu"
    )
