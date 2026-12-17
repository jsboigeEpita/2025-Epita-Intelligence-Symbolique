"""Selection contract for the unfinished paired probe (#3741)."""

import pytest

from scripts.panel.quote_tail_probe_3741 import SelectionError, select_units


def test_selects_long_run_and_deduplicates_watched_unit():
    passage = "a synthetic passage with enough words to reach the run threshold"
    state = {
        "identified_arguments": {
            "unit1": f'claim [quote: "{passage}"]',
            "unit2": 'other [quote: "not a copied passage"]',
        },
        "identified_fallacies": {
            "finding1": {"target_argument_id": "unit1", "justification": passage},
            "finding2": {"target_argument_id": "unit1", "justification": passage},
            "watched": {"target_argument_id": "unit2", "justification": "other"},
        },
    }
    assert select_units(state, "watched") == ["unit1", "unit2"]


def test_short_overlap_is_not_selected():
    state = {
        "identified_arguments": {"unit": 'claim [quote: "a short passage"]'},
        "identified_fallacies": {
            "finding": {
                "target_argument_id": "unit",
                "justification": "a short passage",
            }
        },
    }
    assert select_units(state) == []


def test_missing_watched_finding_or_unit_refuses():
    state = {"identified_arguments": {}, "identified_fallacies": {}}
    with pytest.raises(SelectionError, match="finding is missing"):
        select_units(state, "watched")
    state["identified_fallacies"]["watched"] = {"target_argument_id": "missing"}
    with pytest.raises(SelectionError, match="unit is missing"):
        select_units(state, "watched")
