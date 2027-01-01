"""#4271 point 3 — the map names a passage or its rank, never an internal id.

The map is the first thing a reader reads since #4257. It printed the quality
note of each scored unit as its state key (``arg_4 1,6``, 18 times on three
documents of c29a) and the part an objection aims at in the producer's English
keys (``premise`` / ``inference`` / ``conclusion``). This witness fails if a
printed line of the map carries an internal identifier again, or if the target
of an objection goes back to the producer's words. The quality note itself is
no longer printed: a mark without a scale said nothing of the movement.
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


def test_the_target_of_an_objection_is_said_in_french():
    text = _map_text()
    # #4279 — the line names the aim and carries no mark.
    assert "Objection de l'analyse (vise la prémisse) : " in text
    assert "Objection de l'analyse (vise l'inférence) : " in text
    assert "premise" not in text
    assert "inference" not in text
    assert "note " not in text
    assert "recevable" not in text


def test_a_quality_mark_is_counted_and_never_printed():
    text = _map_text()
    assert "1,6" not in text and "0,7" not in text
    assert "Enregistrés et non repris ici : 2 notes de qualité." in text


def test_a_state_without_the_words_of_its_passages_prints_no_key():
    state, reading = _state_and_reading()
    del state["identified_arguments"]
    for entry in state["argument_provenance"].values():
        entry.pop("source_quote", None)
    movements, _, _, unplaced = join(state, reading)
    text, _, _ = fill(reading, movements, unplaced, 10000)
    assert not INTERNAL_ID.search(text), INTERNAL_ID.findall(text)


def _fallacy_line(justification):
    state, reading = _state_and_reading()
    state["identified_fallacies"] = {
        "f1": {
            "type": "Faux dilemme",
            "family": "Insuffisance",
            "confidence": 0.7,
            "target_argument_id": "arg_1",
            "justification": justification,
        }
    }
    movements, _, _, unplaced = join(state, reading)
    text, _, _ = fill(reading, movements, unplaced, 10000)
    (line,) = [x for x in text.splitlines() if x.startswith("- Sophisme relevé")]
    return line


def test_the_trace_the_recorder_appends_is_not_printed():
    # The recorder writes this shape: the reason, the descent's English trace
    # with the reason again, then the taxonomy key and the path walked.
    reason = "Le passage ne laisse que deux issues au lecteur."
    line = _fallacy_line(
        f"{reason} | Reasoning path: Confirmed Faux dilemme at depth 4: {reason} "
        "[taxonomy:903] [trace:1>90>903]"
    )
    assert line.endswith(f": {reason}")


def test_the_taxonomy_key_goes_without_a_descent_trace():
    reason = "Le passage ne laisse que deux issues au lecteur."
    assert _fallacy_line(f"{reason} [taxonomy:903]").endswith(f": {reason}")


def test_a_reason_of_two_sentences_is_printed_whole():
    # 427 characters is the longest reason of the ten c30 states.
    first = "Le passage ne laisse que deux issues " + "au lecteur " * 14 + "pressé."
    second = "Il s'agit d'un faux dilemme : " + "une autre issue existe " * 8 + "ici."
    reason = f"{first} {second}"
    assert 380 < len(reason) <= 427
    line = _fallacy_line(f"{reason} | Reasoning path: {reason} [taxonomy:903]")
    assert line.endswith(second)
    assert "[…]" not in line
