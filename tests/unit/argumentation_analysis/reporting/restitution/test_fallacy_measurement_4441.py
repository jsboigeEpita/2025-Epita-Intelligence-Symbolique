"""Controls for the 4441 measurement, using invented records only."""

from scripts.panel import measure_fallacy_annex_4441 as measure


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
