"""#4271 point 3 — the map names a passage or its rank, never an internal id.

The map is the first thing a reader reads since #4257. It printed the quality
note of each scored unit as its state key (``arg_4 1,6``, 18 times on three
documents of c29a) and the part an objection aims at in the producer's English
keys (``premise`` / ``inference`` / ``conclusion``). This witness fails if a
printed line of the map carries an internal identifier again, or if the target
of an objection goes back to the producer's words.
"""

import re

from argumentation_analysis.reporting.restitution.reference_map import fill, join

INTERNAL_ID = re.compile(r"\barg_\d+\b")

FIRST = "Le premier passage affirme que la mesure protège les foyers modestes."
SECOND = "Le second passage répond que le coût retombe sur les mêmes foyers."
THIRD = "Le troisième passage conclut que la mesure doit être reportée."


def _state_and_reading():
    document = f"{FIRST} {SECOND} {THIRD}"
    a = len(FIRST) + 1
    b = a + len(SECOND) + 1
    reading = {
        "mouvements": [
            {
                "start": 0,
                "debut": FIRST,
                "role": "these_centrale",
                "these": "La mesure protège les foyers modestes.",
            },
            {
                "start": a,
                "debut": SECOND,
                "role": "concession",
                "these": "Le coût retombe sur les mêmes foyers.",
            },
            {
                "start": b,
                "debut": THIRD,
                "role": "pilier",
                "these": "La mesure doit être reportée.",
            },
        ]
    }
    state = {
        "raw_text": document,
        "identified_arguments": {"arg_1": FIRST, "arg_2": SECOND, "arg_3": THIRD},
        "argument_provenance": {
            "arg_1": {"offset": 0, "source_quote": FIRST},
            "arg_2": {"offset": a, "source_quote": SECOND},
            "arg_3": {"offset": b, "source_quote": THIRD},
        },
        "argument_quality_scores": {
            "arg_1": {"overall": 1.6},
            "arg_2": {"overall": 0.7},
        },
        "counter_arguments": [
            {
                "target_arg_id": "arg_1",
                "attacked_component": "premise",
                "counter_content": "Le coût n'est pas supporté par les mêmes foyers.",
                "validation": {"is_valid_attack": True},
                "score": 0.8,
            },
            {
                "target_arg_id": "arg_3",
                "attacked_component": "inference",
                "counter_content": "Rien n'oblige à reporter la mesure.",
                "validation": {"is_valid_attack": True},
                "score": 0.9,
            },
        ],
    }
    return state, reading


def _map_text():
    state, reading = _state_and_reading()
    movements, _, _, unplaced = join(state, reading)
    text, _, _ = fill(reading, movements, unplaced, 10000)
    return text


def test_no_printed_line_of_the_map_carries_an_internal_identifier():
    text = _map_text()
    assert not INTERNAL_ID.search(text), INTERNAL_ID.findall(text)


def test_a_quality_note_names_its_passage_by_what_it_says():
    text = _map_text()
    assert (
        "0,7 pour le passage « Le second passage répond que le coût retombe […] »"
        in text
    )
    assert (
        "1,6 pour le passage « Le premier passage affirme que la mesure protège […] »"
        in text
    )


def test_the_target_of_an_objection_is_said_in_french():
    text = _map_text()
    assert "vise : prémisse" in text
    assert "vise : inférence" in text
    assert "premise" not in text
    assert "inference" not in text


def test_a_passage_without_words_is_named_by_its_rank_in_the_movement():
    """A state that carries no passage words still never prints the key."""
    state, reading = _state_and_reading()
    state = {k: v for k, v in state.items() if k != "identified_arguments"}
    for entry in state["argument_provenance"].values():
        entry.pop("source_quote", None)
    movements, _, _, unplaced = join(state, reading)
    text, _, _ = fill(reading, movements, unplaced, 10000)
    assert not INTERNAL_ID.search(text), INTERNAL_ID.findall(text)
    assert "un passage de ce mouvement" in text
