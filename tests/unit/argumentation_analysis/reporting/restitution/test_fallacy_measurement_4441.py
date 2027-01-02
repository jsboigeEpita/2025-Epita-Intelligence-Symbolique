"""Controls for the 4441 measurement, using invented records only."""

import pytest

from scripts.panel import measure_fallacy_annex_4441 as measure


def test_map_capture_observes_page_card_and_restores_producer(monkeypatch):
    def original(state, acts):
        assert acts == "actual acts"
        return "card with arg_123", "annex"

    def page(state, classification, opaque_id, outcome):
        card, annex = measure.current.argument_map_and_fallacy_annex(
            state, "actual acts"
        )
        return card + annex

    monkeypatch.setattr(measure.current, "argument_map_and_fallacy_annex", original)
    monkeypatch.setattr(measure.current, "pipeline_full_text", page)
    rendered, card = measure.rendered_page_and_map({})
    assert rendered == "card with arg_123annex"
    assert card == "card with arg_123"
    assert measure.internal_id_count(card) == 1
    assert measure.internal_id_count("reading_1 warned_2") == 2
    assert measure.internal_id_count("Une carte sans identifiant.") == 0
    assert measure.current.argument_map_and_fallacy_annex is original

    def broken(*args):
        raise ValueError("bad state")

    monkeypatch.setattr(measure.current, "pipeline_full_text", broken)
    with pytest.raises(ValueError):
        measure.rendered_page_and_map({})
    assert measure.current.argument_map_and_fallacy_annex is original


def test_marker_control_detects_removed_entry_and_removed_reason(monkeypatch):
    state = {
        "raw_text": "Une phrase inventée pour vérifier le contrôle.",
        "identified_fallacies": {
            "one": {"type": "Exemple", "justification": "Une raison inventée."}
        },
    }
    original = measure.current.argument_map_and_fallacy_annex
    assert measure.marker_coverage(state) == (1, 1, 1)

    def without_entry(*args, **kwargs):
        card, _ = original(*args, **kwargs)
        return card, ""

    monkeypatch.setattr(
        measure.current, "argument_map_and_fallacy_annex", without_entry
    )
    assert measure.marker_coverage(state) == (1, 0, 0)

    def without_reason(*args, **kwargs):
        card, annex = original(*args, **kwargs)
        return card, annex.replace("Une raison inventée.", "")

    monkeypatch.setattr(
        measure.current, "argument_map_and_fallacy_annex", without_reason
    )
    assert measure.marker_coverage(state) == (1, 1, 0)
