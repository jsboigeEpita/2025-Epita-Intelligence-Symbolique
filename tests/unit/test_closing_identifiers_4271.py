"""Synthetic controls for the literal identifier diagnostic."""

import pytest

from scripts.panel.closing_identifiers_4271 import (
    NOTES_HEADING,
    count_identifiers,
)


def document(report, act1="", act2="", act3=""):
    return {
        "judged_text": report,
        "complete_acts": {
            "act1_framing": act1,
            "act2_narrative": act2,
            "act3_conclusion": act3,
        },
    }


def test_counts_standalone_ids_on_both_sides_of_heading():
    report = "arg_1 arg_2x _arg_4 " + NOTES_HEADING + " arg_3 arg_33"
    result = count_identifiers(
        {"documents": {"d0": document(report, "arg_1", "a", "b")}}
    )
    assert result["full_report_occurrences"] == 3
    assert result["before_heading_occurrences"] == 1
    assert result["after_heading_occurrences"] == 2
    assert result["act_occurrences"] == 1
    assert result["full_report_documents"] == 1
    assert result["missing_act1_framing"] == 0


def test_unknown_boundary_and_missing_acts_are_explicit():
    result = count_identifiers({"documents": {"d0": document("arg_9")}})
    assert result["unknown_boundary_occurrences"] == 1
    assert result["reports_without_heading"] == 1
    assert all(
        result["missing_" + a] == 1
        for a in ("act1_framing", "act2_narrative", "act3_conclusion")
    )


def test_empty_and_missing_reports_are_refused():
    with pytest.raises(ValueError):
        count_identifiers({"documents": {}})
    with pytest.raises(ValueError):
        count_identifiers({"documents": {"d0": document("")}})
    with pytest.raises(ValueError):
        count_identifiers({"documents": {"d0": {"judged_text": "report"}}})


def test_invalid_act_is_refused():
    with pytest.raises(ValueError):
        count_identifiers({"documents": {"d0": document("report", ["arg_1"])}})
