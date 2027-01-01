"""Synthetic controls for the private manual-reading count."""

import copy

import pytest

from scripts.panel.closing_passages_4138 import count_reading


@pytest.fixture
def inputs():
    return (
        {"passages": [{"id": "a", "d": "d0"}, {"id": "b", "d": "d1"}]},
        {
            "documents": {
                "d0": {"judged_text": "A report sentence."},
                "d1": {"judged_text": "Another report."},
            }
        },
        {
            "answers": [
                {"id": "a", "label": "NAMED", "quote": "A report sentence."},
                {"id": "b", "label": "ABSENT", "quote": ""},
            ]
        },
    )


def test_counts_manual_labels_and_checks_evidence(inputs):
    assert count_reading(*inputs) == {"total": 2, "NAMED": 1, "SCENE": 0, "ABSENT": 1}


def test_missing_or_duplicate_passages_are_not_zero(inputs):
    reference, population, reading = copy.deepcopy(inputs)
    reading["answers"].pop()
    with pytest.raises(ValueError, match="incomplete"):
        count_reading(reference, population, reading)
    reading["answers"].append(reading["answers"][0])
    with pytest.raises(ValueError, match="duplicate"):
        count_reading(reference, population, reading)


def test_wrong_document_cannot_supply_a_quote(inputs):
    reference, population, reading = copy.deepcopy(inputs)
    reading["answers"][0]["quote"] = "Another report."
    with pytest.raises(ValueError, match="evidence"):
        count_reading(reference, population, reading)


def test_empty_report_and_empty_reference_are_refused(inputs):
    reference, population, reading = copy.deepcopy(inputs)
    population["documents"]["d1"]["judged_text"] = ""
    with pytest.raises(ValueError, match="missing judged report"):
        count_reading(reference, population, reading)
    reference["passages"] = []
    with pytest.raises(ValueError, match="empty reference"):
        count_reading(reference, population, reading)
