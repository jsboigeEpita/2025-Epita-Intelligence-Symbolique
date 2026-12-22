"""Witnesses for #4090: the acts receive where each argument sits in the text.

Synthetic text and planted offsets only. No model call, no network, no JVM.
"""

from __future__ import annotations

import hashlib
import re
from types import SimpleNamespace
from typing import Any, List, Optional

import pytest

from argumentation_analysis.reporting.restitution import text_place as tp
from argumentation_analysis.reporting.restitution.act2_narrative_plugin import (
    build_act2_evidence,
    build_act2_prompt,
    build_act2_retry_prompt,
)
from argumentation_analysis.reporting.restitution.act3_conclusion_plugin import (
    build_act3_evidence,
    build_act3_prompt,
    build_act3_retry_prompt,
)

_LENGTH = 2000
_ANCHORED = 20


def _state(arm: Optional[str] = None, anchored: int = _ANCHORED) -> SimpleNamespace:
    """``anchored`` arguments, 100 characters apart, extracted in REVERSE order.

    ``arg_1`` is the text's last argument and ``arg_20`` the one it opens on,
    so a writer that follows the ids reads the text backwards. ``arg_21`` has
    no anchor. Two families put a mid-text argument first in the movements.
    """
    offsets = {f"arg_{i}": 100 * (anchored - i) for i in range(1, anchored + 1)}
    state = SimpleNamespace(
        raw_text="x" * _LENGTH,
        identified_arguments={
            f"arg_{i}": f"synthetic passage number {i}." for i in range(1, 22)
        },
        argument_provenance={
            unit_id: {"offset": offset, "source_quote": "x" * 40, "producer": "w"}
            for unit_id, offset in offsets.items()
        },
        analysis_trace=[
            {
                "move": "assert",
                "anchor": {"offset": offset, "length": 40},
                "reacts_to": [unit_id],
            }
            for unit_id, offset in offsets.items()
        ],
        identified_fallacies={
            "f_1": {
                "target_argument_id": "arg_8",
                "family": "ad hominem",
                "type": "ad hominem circonstanciel",
                "justification": "Synthetic justification.",
            },
            "f_2": {
                "target_argument_id": "arg_21",
                "family": "pente glissante",
                "type": "pente glissante",
                "justification": "Another synthetic justification.",
            },
        },
        argument_quality_scores={},
        counter_arguments=[],
        dung_frameworks={},
        fol_analysis_results=[],
        propositional_analysis_results=[],
        modal_analysis_results=[],
        governance_decisions=[],
        debate_transcripts=[],
        narrative_synthesis="",
    )
    if arm is not None:
        state.text_place_armed = arm
    return state


def _act2(state: Any) -> str:
    return build_act2_prompt(build_act2_evidence(state))


def _act3(state: Any) -> str:
    return build_act3_prompt(build_act3_evidence(state))


def _letter(prompt: str, unit_number: int) -> str:
    """The letter the legend gives one unit, found by the unit's own text."""
    legend = prompt[prompt.index("LÉGENDE DES DÉSIGNATIONS") :]
    match = re.search(
        rf"^  • ([α-ω]+)[^:\n]* : synthetic passage number {unit_number}\.",
        legend,
        re.M,
    )
    assert match, f"unit {unit_number} is not in the legend"
    return match.group(1)


def _sequence(prompt: str) -> List[str]:
    block = prompt[prompt.index("SÉQUENCE DU TEXTE") :].split("\n\n", 1)[0]
    return [line for line in block.splitlines() if re.match(r"  \d+\. ", line)]


def _movement_line(prompt: str, unit_number: int) -> str:
    return next(
        line
        for line in prompt.splitlines()
        if line.startswith("  • ")
        and line.endswith(f"synthetic passage number {unit_number}.")
    )


def test_the_sequence_holds_the_two_ends_of_the_text_at_the_same_budget() -> None:
    prompt = _act2(_state("on"))
    lines = _sequence(prompt)

    assert len(lines) == len(_sequence(_act2(_state("off")))) == 8
    assert lines[0] == (
        f"  1. l'argument {_letter(prompt, 20)} — pose "
        "(au début du texte, premier coup ancré du texte)"
    )
    assert lines[-1] == (
        f"  8. l'argument {_letter(prompt, 1)} — pose "
        "(à 95 % du texte, dernier coup ancré du texte)"
    )
    assert "(8 coups montrés sur 20 ancrés, le premier et le dernier compris)" in prompt


def test_the_unarmed_sequence_drops_the_move_the_text_opens_on() -> None:
    """The measured defect, so the witness above cannot pass by accident."""
    lines = _sequence(_act2(_state()))

    assert "(offset 0)" not in lines[0]
    assert "(offset 1900)" not in lines[-1]


def test_the_seats_between_the_ends_still_span_the_text() -> None:
    lines = _sequence(_act2(_state("on")))
    shares = [int(m) for line in lines for m in re.findall(r"à (\d+) % du texte", line)]

    assert shares == sorted(shares)
    assert any(30 <= share <= 60 for share in shares)
    assert all("offset" not in line for line in lines)


def test_an_anchored_argument_shows_its_place_and_one_without_shows_none() -> None:
    prompt = _act2(_state("on"))

    assert "(à 60 % du texte) :" in _movement_line(prompt, 8)
    assert "(au début du texte) :" in _movement_line(prompt, 20)
    assert "du texte" not in _movement_line(prompt, 21)


def test_the_movements_say_that_their_order_is_not_the_texts() -> None:
    prompt = _act2(_state("on"))

    head = prompt.index(tp.MOVEMENTS_ORDER_NOTE)
    assert prompt.index("DONNÉES DU STATE") < head < prompt.index("MOUVEMENT «")
    assert "le récit suit l'ordre du texte" not in prompt
    assert "L'ordre du TEXTE diffère de l'ordre d'analyse." in prompt
    assert "le récit suit l'ordre du texte" in _act2(_state("off"))


def test_act_iii_receives_the_two_ends_and_the_place_of_each_unit_it_names() -> None:
    prompt = _act3(_state("on"))
    block = prompt[prompt.index(tp.ACT3_HEADING) :].split("\n\n", 1)[0]

    assert block.splitlines()[1:] == [
        f"  - premier coup ancré du texte : {_letter(prompt, 20)}, au début du texte",
        f"  - dernier coup ancré du texte : {_letter(prompt, 1)}, à 95 % du texte",
    ]
    legend = prompt[prompt.index("LÉGENDE DES DÉSIGNATIONS") :]
    assert f"  • {_letter(prompt, 8)} (à 60 % du texte) : " in legend
    assert f"  • {_letter(prompt, 21)} : " in legend
    assert not re.search(r"\barg_\d", prompt)


def test_the_bounded_retry_carries_the_same_facts() -> None:
    state = _state("on")
    act2 = build_act2_retry_prompt(build_act2_evidence(state), ["Phrase."])
    act3 = build_act3_retry_prompt(build_act3_evidence(state), ["Phrase."])

    assert tp.FIRST_MOVE_NOTE in act2 and tp.MOVEMENTS_ORDER_NOTE in act2
    assert tp.ACT3_HEADING in act3
    assert f"  • {_letter(act3, 8)} (à 60 % du texte) : " in act3


def test_without_an_anchor_only_the_movements_heading_is_added() -> None:
    off, on = _state("off", anchored=0), _state("on", anchored=0)

    assert _act3(on) == _act3(off)
    assert _act2(on) == _act2(off).replace(
        "jamais des données vérifiées) :\n\n",
        f"jamais des données vérifiées) :\n\n{tp.MOVEMENTS_ORDER_NOTE}\n\n",
        1,
    )
    assert _act2(on) != _act2(off)


def test_no_sentence_forbids_the_phrase() -> None:
    for prompt in (_act2(_state("on")), _act3(_state("on"))):
        assert "s'ouvre sur" not in prompt


@pytest.mark.parametrize("arm", [None, "off"])
def test_off_keeps_each_prompt_byte_identical(arm: Optional[str]) -> None:
    # SHA-256 of both prompts built for this exact state on 51b4f4d1f, the
    # commit before this change.
    state = _state(arm)

    assert hashlib.sha256(_act2(state).encode("utf-8")).hexdigest() == (
        "d1cd9987b5ec39d5ce985d9625611ba980e4b21f377c4ad1aca86ac0f9ea21eb"
    )
    assert hashlib.sha256(_act3(state).encode("utf-8")).hexdigest() == (
        "f64e85c637da47871628fa9e574de79d86c5394a564a750ef984456d962ed57d"
    )


def test_a_short_sequence_is_shown_whole_and_an_unknown_length_shows_no_place() -> None:
    moves = tuple(tp.TraceMove("assert", i, 1, f"arg_{i}") for i in range(3))
    assert tp.moves_with_both_ends(moves, 8, 3) == list(moves)

    places = tp.TextPlaces(source_length=0, offsets={"arg_1": 5})
    assert places.suffix("arg_1") == ""
    assert tp.move_note(places, moves[0], 1, 3) == f" ({tp.FIRST_MOVE_NOTE})"
    assert tp.TextPlaces(source_length=100).phrase(100) == ""
    assert tp.TextPlaces(source_length=1000).phrase(999) == "à 99 % du texte"


@pytest.mark.parametrize("raw", ["", " ", "off", "OFF", "on", " On "])
def test_the_setting_reads_only_its_two_arms(raw: str) -> None:
    expected = "on" if raw.strip().lower() == "on" else "off"
    assert tp.parse_text_place_value(raw) == expected


@pytest.mark.parametrize("raw", ["yes", "true", "1", "maybe"])
def test_an_unknown_setting_is_refused(raw: str) -> None:
    with pytest.raises(ValueError, match=tp.TEXT_PLACE_ENV_VAR):
        tp.parse_text_place_value(raw)


def test_the_pipeline_resolver_reads_the_context_then_the_environment(
    monkeypatch: Any,
) -> None:
    from argumentation_analysis.core.shared_state import UnifiedAnalysisState
    from argumentation_analysis.orchestration.unified_pipeline import (
        _resolve_text_place,
    )

    monkeypatch.delenv(tp.TEXT_PLACE_ENV_VAR, raising=False)
    assert _resolve_text_place(None) == "off"
    assert _resolve_text_place({"text_place": "on"}) == "on"
    monkeypatch.setenv(tp.TEXT_PLACE_ENV_VAR, "on")
    assert _resolve_text_place({}) == "on"
    assert _resolve_text_place({"text_place": "off"}) == "off"
    monkeypatch.setenv(tp.TEXT_PLACE_ENV_VAR, "maybe")
    with pytest.raises(ValueError, match=tp.TEXT_PLACE_ENV_VAR):
        _resolve_text_place({})

    state = UnifiedAnalysisState("synthetic text")
    assert state.text_place_armed == ""
    assert "text_place_armed" not in state.get_state_snapshot(summarize=True)
    state.text_place_armed = "on"
    assert state.get_state_snapshot(summarize=True)["text_place_armed"] == "on"
