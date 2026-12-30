"""The modal closing count validates evidence, not the human classification."""

import copy

import pytest

from scripts.panel.closing_modal_reading_4301 import count_reading


@pytest.fixture
def sample():
    return (
        {
            "documents": {
                "d0": {
                    "judged_text": "A modal verdict. Another sentence.",
                    "modal_analysis_results": [{"formulas": ["p -> q"]}],
                }
            }
        },
        {"answers": [{"doc": "d0", "quote": "A modal verdict."}]},
    )


def test_counts_manual_evidence(sample):
    assert count_reading(*sample) == {"sentences": 1, "documents": 1}


def test_rejects_duplicate_and_unmatched_evidence(sample):
    population, reading = sample
    duplicate = copy.deepcopy(reading)
    duplicate["answers"].append(duplicate["answers"][0])
    with pytest.raises(ValueError):
        count_reading(population, duplicate)
    reading["answers"][0]["quote"] = "Not in report."
    with pytest.raises(ValueError):
        count_reading(population, reading)


@pytest.mark.parametrize("formulas", [["[]p"], ["<>p"], None])
def test_rejects_operators_or_invalid_formulas(sample, formulas):
    population, reading = sample
    population["documents"]["d0"]["modal_analysis_results"][0]["formulas"] = formulas
    with pytest.raises(ValueError):
        count_reading(population, reading)


def test_missing_main_phase_is_not_a_zero(sample):
    population, reading = sample
    population["documents"]["d0"]["modal_analysis_results"] = []
    with pytest.raises(ValueError):
        count_reading(population, reading)
