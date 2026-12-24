"""Synthetic passage-validation witnesses for the optional #3556 check."""

from argumentation_analysis.agents.core.context.speaker_party_check import (
    verified_entries,
)


def test_party_requires_located_quote_and_designation_inside_it():
    text = "The council convenes. The citizens respond."
    payload = {
        "parties": [
            {"n": 1, "quote": "The council convenes.", "words": "council"},
            {"n": 2, "quote": "The council convenes.", "words": "citizens"},
            {"n": 3, "quote": "The senate convenes.", "words": "senate"},
        ]
    }
    assert verified_entries(text, payload, "parties", 3) == [payload["parties"][0]]


def test_ambiguous_numbers_and_invalid_name_labels_are_rejected():
    text = "A fictional character speaks."
    duplicate = {"n": 1, "quote": text, "is": "character"}
    payload = {"names": [duplicate, duplicate, {"n": 2, "quote": text, "is": "maybe"}]}
    assert verified_entries(text, payload, "names", 2) == []
