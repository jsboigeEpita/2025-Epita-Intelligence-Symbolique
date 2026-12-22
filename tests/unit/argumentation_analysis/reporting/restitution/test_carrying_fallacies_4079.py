"""Witnesses for #4079: fallacies placed on the speaker's central claims.

Synthetic text and planted offsets only. No model call, no network, no JVM.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any, Dict, List

import pytest

from argumentation_analysis.orchestration import selection as sel
from argumentation_analysis.reporting.restitution import carrying_fallacies as cf


def _state(
    *, moves: List[Dict[str, Any]], fallacies: Dict[str, Any], record: bool = True
) -> SimpleNamespace:
    state = SimpleNamespace(
        raw_text="x" * 400,
        identified_arguments={
            f"arg_{i}": f"synthetic passage {i}" for i in range(1, 5)
        },
        argument_provenance={
            f"arg_{i}": {
                "offset": (i - 1) * 100,
                "source_quote": "x" * 100,
                "producer": "witness",
            }
            for i in range(1, 5)
        },
        identified_fallacies=fallacies,
    )
    if record:
        state.defining_moves = {"status": "ok", "moves": moves}
    return state


def _fallacy(unit_id: str, author: str = "speaker") -> Dict[str, Any]:
    return {"target_argument_id": unit_id, "move_author": author}


def test_half_of_the_shorter_extent_is_stated_and_one_character_less_is_not() -> None:
    state = _state(
        moves=[
            {"slot": "pillar", "offset": 60, "quote": "x" * 80, "reading": "At half."},
            {"slot": "pillar", "offset": 261, "quote": "x" * 80, "reading": "Below."},
        ],
        fallacies={"f_1": _fallacy("arg_1"), "f_2": _fallacy("arg_3")},
    )

    reading = cf.read_carrying_fallacies(state)

    assert reading.flagged_units[0].claims[0].index == 0
    assert reading.flagged_units[0].claims[0].reading == "At half."
    assert reading.flagged_units[1].claims == ()


def test_the_editor_note_and_a_non_speaker_fallacy_are_excluded() -> None:
    state = _state(
        moves=[
            {
                "slot": "thesis",
                "offset": 10,
                "quote": "x" * 30,
                "reading": "Editor only.",
                "move_author": "editorial",
            }
        ],
        fallacies={
            "f_1": _fallacy("arg_2", "reported"),
            "f_2": _fallacy("arg_3", "character"),
        },
    )

    reading = cf.read_carrying_fallacies(state)

    assert reading.status == "no_speaker_fallacy"
    assert reading.flagged_units == ()
    assert reading.unlocated_claims == ()


def test_an_absent_reading_and_an_empty_reading_are_distinct() -> None:
    absent = _state(moves=[], fallacies={"f_1": _fallacy("arg_1")}, record=False)
    empty = _state(moves=[], fallacies={"f_1": _fallacy("arg_1")})

    assert cf.read_carrying_fallacies(absent).status == "no_first_reading"
    assert cf.read_carrying_fallacies(absent).reading_absence == "absent"
    assert cf.read_carrying_fallacies(empty).status == "read"
    assert cf.read_carrying_fallacies(empty).units_stating_claims == 0


def test_the_claim_number_is_the_one_the_formal_seats_use() -> None:
    state = _state(
        moves=[
            {"slot": "pillar", "offset": -1, "quote": "x", "reading": "Lost."},
            {"slot": "pillar", "offset": 250, "quote": "x" * 50, "reading": "Kept."},
        ],
        fallacies={"f_1": _fallacy("arg_3")},
    )
    units = sel.merged_population_units(state)

    seats, missing, named = sel.central_claim_seats(state, units)
    reading = cf.read_carrying_fallacies(state)

    assert seats["arg_3"] == [{"role": "pillar", "index": 1}]
    assert missing == [{"role": "pillar", "index": 0}]
    assert named == 2
    assert reading.flagged_units[0].claims[0].index == 1
    assert reading.unlocated_claims == ({"role": "pillar", "index": 0},)


@pytest.mark.parametrize("raw", ["", " ", "off", "OFF", "on", " On "])
def test_the_setting_reads_only_its_two_arms(raw: str) -> None:
    expected = "on" if raw.strip().lower() == "on" else "off"
    assert cf.parse_carrying_fallacies_value(raw) == expected


@pytest.mark.parametrize("raw", ["yes", "true", "1", "maybe", "o"])
def test_an_unknown_setting_is_refused(raw: str) -> None:
    with pytest.raises(ValueError, match=cf.CARRYING_FALLACIES_ENV_VAR):
        cf.parse_carrying_fallacies_value(raw)
