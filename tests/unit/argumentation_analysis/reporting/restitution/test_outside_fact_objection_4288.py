"""#4288 — the report says when an objection rests on an outside fact.

Read by hand on the documents of one panel cycle, the map printed 37
objections; 19 of them rested on a fact from outside the document, stated in
the report's own name, with no source and no reservation. Nothing in the run
asks for that fact, and nothing in the record says an objection carries one.
This witness holds the three asks of the issue:

Ask.   the instruction asks for one more field, ``outside_fact``; the stamper
       keeps it; a missing field is recorded as not said, never as "none";
Say.   where an objection that declares one is printed, the line says so, and
       the records given to acts II and III carry the same note;
Choose. the map prints first an objection that rests on the passage, then one
       that says nothing, then one that declares an outside fact — then by the
       words shared with the passage, as in #4279.

Checking the facts themselves is not in the issue, and not here.

All deterministic — no JVM, no LLM service, no network: the model is a stub
answering a recorded reply, and every sentence is invented.
"""

from __future__ import annotations

import json
import re
from types import SimpleNamespace
from typing import List
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

import argumentation_analysis.orchestration.invoke_callables as invoke_mod
import argumentation_analysis.orchestration.state_writers as writers_mod
from argumentation_analysis.agents.core.counter_argument.outside_fact import (
    OUTSIDE_FACT_CAP,
    OUTSIDE_FACT_NOTE,
    declared_outside_fact,
    outside_fact_note,
)
from argumentation_analysis.evaluation.sanitize_state import sanitize_state
from argumentation_analysis.reporting.restitution.act2_narrative_plugin import (
    build_act2_evidence,
    build_act2_prompt,
)
from argumentation_analysis.reporting.restitution.act3_conclusion_plugin import (
    build_act3_evidence,
    build_act3_prompt,
)
from argumentation_analysis.reporting.restitution.reference_map import (
    fill,
    join,
    printed_objection,
)

INVOKE = "argumentation_analysis.orchestration.invoke_callables"

OPENING = (
    "Mesdames, messieurs, je veux ce soir défendre une règle simple, "
    "expliquée en trois passages, et dire ce qu'elle change."
)

FIRST = "Le premier passage affirme que la règle protège les plus petits."
SECOND = "Le second passage répond que le coût retombe sur les mêmes personnes."
THIRD = "Le troisième passage conclut que la règle doit être simplifiée."

#: A sentence that shares many words with the second passage.
NEAR = "Le coût retombe sur les mêmes personnes, la règle ne change rien."
#: A sentence that shares none of them.
FAR = "Rien ne prouve cela."
FACT = "Une règle voisine a coûté dix fois plus, dit un rapport de 2019."


def _near(**more):
    return {"target_arg_id": "arg_2", "counter_content": NEAR, **more}


def _far(**more):
    return {"target_arg_id": "arg_2", "counter_content": FAR, **more}


# ── Ask: the instruction, the stamper, the state ────────────────────────────


def _client_answering(reply):
    """A model that answers each offered key with the counters ``reply`` builds."""
    calls: List[str] = []

    async def create(**kwargs):
        # The instruction is the system message; the user message carries the
        # passages offered.
        instruction = kwargs["messages"][0]["content"]
        calls.append(instruction)
        user = kwargs["messages"][1]["content"]
        keys = re.findall(r"(?m)^\[(\S+)\]", user)
        message = SimpleNamespace(
            content=json.dumps(
                [item for key in keys for item in reply(key, len(calls) - 1)]
            )
        )
        return SimpleNamespace(choices=[SimpleNamespace(message=message)])

    client = SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=create))
    )
    return client, calls


async def _asked_prompts():
    def reply(key, call):
        return {
            "counter_argument": "Une objection inventée.",
            "strategy_used": "counter-example",
            "target_argument": key,
            "strength": "moderate",
            "reasoning": "parce que",
        }

    client, calls = _client_answering(reply)
    with patch(f"{INVOKE}._get_openai_client", return_value=(client, "gpt-witness")):
        await invoke_mod._invoke_counter_argument(
            OPENING, {"phase_extract_output": {"arguments": [{"text": FIRST}]}}
        )
    return calls


async def test_the_instruction_asks_for_the_outside_fact():
    """Red on ``main``: the schema carried no such field, so the model had no
    place to say that its objection rests on a fact the text does not state."""
    calls = await _asked_prompts()
    schema = [call for call in calls if '"attacked_component"' in call]
    assert schema, "no call carried the schema of an objection"
    for call in schema:
        assert '"outside_fact"' in call
        assert "that the passage does not state" in call
        assert "or an empty string" in call
        assert "Argue from the passage first when both are possible" in call


def _stamped(counter):
    key = "[quality=non mesurée] FIRST"
    return invoke_mod._stamp_counter_targets(
        [dict(counter, target_argument=key)], [key], {key: FIRST}, ["arg_1"]
    )[0]


def test_the_stamper_keeps_a_declared_fact_on_one_line():
    stamped = _stamped({"outside_fact": "  Une règle\nvoisine a coûté\tplus.  "})
    assert stamped["outside_fact"] == "Une règle voisine a coûté plus."


def test_the_stamper_keeps_an_empty_declaration_as_such():
    assert _stamped({"outside_fact": "   "})["outside_fact"] == ""


@pytest.mark.parametrize("value", [None, 17, ["a fact"], {"fact": "x"}, True])
def test_a_field_that_is_not_a_sentence_is_not_left_in_place(value):
    """A number, a list or a null is neither a fact nor "none": it is dropped,
    and the state then records that nothing was said."""
    assert "outside_fact" not in _stamped({"outside_fact": value})


def test_a_reply_that_carries_no_field_still_carries_none():
    assert "outside_fact" not in _stamped({})


def _state_with(counters):
    from argumentation_analysis.core.shared_state import UnifiedAnalysisState

    state = UnifiedAnalysisState(initial_text=OPENING)
    for ca in counters:
        state.add_counter_argument(
            original_arg=SECOND,
            counter_content=ca["counter_content"],
            strategy="counter-example",
            score=0.5,
            target_arg_id="arg_2",
            **({"outside_fact": ca["outside_fact"]} if "outside_fact" in ca else {}),
        )
    return state


def test_the_state_keeps_the_three_states_apart():
    state = _state_with(
        [_near(outside_fact=FACT), _far(outside_fact=""), {"counter_content": NEAR}]
    )
    kept = [
        ("outside_fact" in entry, entry.get("outside_fact"))
        for entry in state.counter_arguments
    ]
    assert kept == [(True, FACT), (True, ""), (False, None)]


def test_the_writer_passes_the_field_to_the_state():
    from argumentation_analysis.core.shared_state import UnifiedAnalysisState

    not_given = object()

    def written(outside=not_given, **extra):
        state = UnifiedAnalysisState(initial_text=OPENING)
        state.identified_arguments["arg_2"] = SECOND
        counter = {
            "counter_argument": NEAR,
            "strategy_used": "counter-example",
            "target_unit_id": "arg_2",
            **extra,
        }
        if outside is not not_given:
            counter["outside_fact"] = outside
        writers_mod._write_counter_argument_to_state(
            {"llm_counter_arguments": [counter]}, state, {}
        )
        (entry,) = state.counter_arguments
        return entry.get("outside_fact", not_given)

    assert written(FACT) == FACT
    assert written("") == ""
    assert written() is not_given
    assert written(17) is not_given


async def test_the_conversational_sweep_passes_the_field_too():
    """The path that runs no evaluator writes the same three states."""
    seen = 0

    def _resp(content):
        response = MagicMock()
        choice = MagicMock()
        choice.message.content = content
        response.choices = [choice]
        return response

    async def fake_create(**kwargs):
        nonlocal seen
        user_msg = kwargs["messages"][1]["content"]
        n = len([ln for ln in user_msg.splitlines() if ln.strip()])
        arr = []
        for _ in range(n):
            counter = {
                "counter_argument": f"Objection inventée {seen}",
                "strategy_used": "distinction",
                "target_argument": f"target {seen}",
                "strength": "moderate",
                "reasoning": "because",
            }
            if seen % 3 == 0:
                counter["outside_fact"] = f"fait inventé {seen}"
            elif seen % 3 == 1:
                counter["outside_fact"] = ""
            arr.append(counter)
            seen += 1
        return _resp(json.dumps(arr))

    client = MagicMock()
    client.chat.completions.create = AsyncMock(side_effect=fake_create)

    state = MagicMock()
    state.identified_arguments = [{"text": "a1"}, {"text": "a2"}, {"text": "a3"}]
    state.add_counter_argument = MagicMock(return_value="ca")
    with patch.object(invoke_mod, "_get_openai_client", return_value=(client, "model")):
        result = await invoke_mod._generate_counter_arguments_from_state(state)

    assert result["added"] >= 3
    carried = []
    for call in state.add_counter_argument.call_args_list:
        number = int(call.kwargs["counter_content"].rsplit(" ", 1)[1])
        if number % 3 == 0:
            carried.append(call.kwargs["outside_fact"] == f"fait inventé {number}")
        elif number % 3 == 1:
            carried.append(call.kwargs["outside_fact"] == "")
        else:
            carried.append("outside_fact" not in call.kwargs)
    assert all(carried)


def test_the_declared_fact_leaves_the_export():
    state = _state_with([_near(outside_fact=FACT)])
    exported = sanitize_state(state.get_state_snapshot(summarize=False))
    (kept,) = exported["counter_arguments"]
    assert "outside_fact" not in kept
    assert FACT not in json.dumps(exported, ensure_ascii=False)


# ── the note and its three readings ─────────────────────────────────────────


def test_the_three_states_are_read_apart():
    assert declared_outside_fact({"outside_fact": FACT}) == FACT
    assert declared_outside_fact({"outside_fact": "  "}) == ""
    assert declared_outside_fact({}) is None
    assert declared_outside_fact({"outside_fact": None}) is None
    assert declared_outside_fact({"outside_fact": 3}) is None

    assert outside_fact_note({"outside_fact": FACT}) == OUTSIDE_FACT_NOTE
    assert "fait extérieur au texte, non vérifié ici" in OUTSIDE_FACT_NOTE
    for silent in ({"outside_fact": ""}, {}, {"outside_fact": None}):
        assert outside_fact_note(silent) == ""


def test_a_long_fact_is_cut():
    fact = "mot " * (OUTSIDE_FACT_CAP // 2)
    cut = declared_outside_fact({"outside_fact": fact})
    assert cut.endswith(" […]")
    assert len(cut) <= OUTSIDE_FACT_CAP + 3


# ── Choose: what the map prints ─────────────────────────────────────────────


def _state_and_reading(counters):
    document = f"{FIRST} {SECOND} {THIRD}"
    a = len(FIRST) + 1
    b = a + len(SECOND) + 1
    reading = {
        "mouvements": [
            {"start": 0, "debut": FIRST, "role": "these_centrale"},
            {"start": a, "debut": SECOND, "role": "concession"},
            {"start": b, "debut": THIRD, "role": "pilier"},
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
        "counter_arguments": counters,
    }
    return state, reading


def _map_text(counters, budget=10000):
    state, reading = _state_and_reading(counters)
    movements, _, _, unplaced = join(state, reading)
    text, _, _ = fill(reading, movements, unplaced, budget)
    return text


def _objection_lines(text):
    return [line for line in text.splitlines() if line.startswith("- Objection")]


def test_an_objection_that_rests_on_the_passage_is_printed_first():
    """Red on ``main``: the near objection is printed for its shared words,
    and nothing says that it rests on a fact the text does not state."""
    text = _map_text([_near(outside_fact=FACT), _far(outside_fact="")])
    assert _objection_lines(text) == ["- Objection de l'analyse : " + FAR]
    assert "Enregistrés et non repris ici : 1 objection." in text
    assert FACT not in text
    assert OUTSIDE_FACT_NOTE not in text


def test_an_objection_that_says_nothing_is_printed_before_one_that_declares():
    text = _map_text([_near(outside_fact=FACT), _far()])
    assert _objection_lines(text) == ["- Objection de l'analyse : " + FAR]


def test_one_that_declares_none_is_printed_before_one_that_says_nothing():
    text = _map_text([_near(), _far(outside_fact="")])
    assert _objection_lines(text) == ["- Objection de l'analyse : " + FAR]


def test_two_objections_of_the_same_rank_are_chosen_by_shared_words():
    """As in #4279: the rank does not replace the words shared, it comes
    before them."""
    text = _map_text([_far(outside_fact=FACT), _near(outside_fact=FACT + " ")])
    assert _objection_lines(text) == [
        "- Objection de l'analyse (s'appuie sur un fait extérieur au texte, "
        "non vérifié ici.) : " + NEAR
    ]

    def printed(counters):
        state, reading = _state_and_reading(counters)
        movements, _, _, _ = join(state, reading)
        movement = movements[1]
        return movement["counters"][printed_objection(movement)]["counter_content"]

    assert printed([_far(), _near()]) == NEAR
    assert printed([_near(), _far()]) == NEAR
    assert printed([_far(outside_fact=""), _near(outside_fact="")]) == NEAR
    assert printed([_near(outside_fact=FACT), _far(outside_fact=FACT)]) == NEAR


# ── Say: the line, and the records given to acts II and III ─────────────────


def test_the_line_says_that_the_objection_rests_on_an_outside_fact():
    text = _map_text(
        [
            {
                "target_arg_id": "arg_1",
                "attacked_component": "premise",
                "counter_content": FAR,
                "outside_fact": FACT,
            }
        ]
    )
    assert _objection_lines(text) == [
        "- Objection de l'analyse (vise la prémisse ; s'appuie sur un fait "
        "extérieur au texte, non vérifié ici.) : " + FAR
    ]
    # The fact is never printed: the report would then state it in its own name.
    assert FACT not in text


def test_the_line_says_nothing_of_an_objection_that_declares_none_or_is_silent():
    for counter in (_far(outside_fact=""), _far(), _far(outside_fact=None)):
        text = _map_text([counter])
        assert _objection_lines(text) == ["- Objection de l'analyse : " + FAR]
        assert "fait extérieur" not in text


def _evidence_state(counters):
    return SimpleNamespace(
        identified_arguments={"arg_1": SECOND},
        identified_fallacies={},
        argument_quality_scores={},
        argument_provenance={"arg_1": {"offset": 0, "source_quote": SECOND}},
        counter_arguments=[
            {"target_arg_id": "arg_1", "strategy": "distinction", "score": 0.5, **ca}
            for ca in counters
        ],
        jtms_beliefs={},
        dung_frameworks={},
        propositional_analysis_results=[],
        fol_analysis_results=[],
        modal_analysis_results=[],
        narrative_synthesis="",
        governance_decisions=[],
        debate_transcripts=[],
        workflow_results={},
    )


def _prompts(counters):
    state = _evidence_state(counters)
    return (
        build_act2_prompt(build_act2_evidence(state)),
        build_act3_prompt(build_act3_evidence(state)),
    )


def test_the_writers_of_acts_ii_and_iii_receive_the_note():
    for prompt in _prompts([{"counter_content": FAR, "outside_fact": FACT}]):
        assert OUTSIDE_FACT_NOTE in prompt
        # The note follows the objection it qualifies.
        assert prompt.index(FAR) < prompt.index(OUTSIDE_FACT_NOTE)
        assert FACT not in prompt


def test_without_a_declared_fact_the_prompts_are_the_ones_they_were():
    silent = [{"counter_content": FAR}]
    assert _prompts([{"counter_content": FAR, "outside_fact": ""}]) == _prompts(silent)
    assert _prompts([{"counter_content": FAR, "outside_fact": None}]) == _prompts(
        silent
    )
    assert OUTSIDE_FACT_NOTE not in _prompts(silent)[0]
    assert OUTSIDE_FACT_NOTE not in _prompts(silent)[1]


def test_the_records_of_acts_ii_and_iii_carry_the_note():
    state = _evidence_state([{"counter_content": FAR, "outside_fact": FACT}])
    (strategy,) = build_act3_evidence(state).counter_strategies
    assert strategy.outside_note == OUTSIDE_FACT_NOTE
    assert strategy.snippet == FAR

    evidence = build_act2_evidence(state)
    seen = [
        ca for mv in evidence.movements for a in mv.arguments for ca in a.counter_args
    ]
    assert [ca.outside_note for ca in seen] == [OUTSIDE_FACT_NOTE]
    assert [ca.snippet for ca in seen] == [FAR]

    silent = build_act3_evidence(_evidence_state([{"counter_content": FAR}]))
    assert silent.counter_strategies[0].outside_note == ""
    declared_none = build_act3_evidence(
        _evidence_state([{"counter_content": FAR, "outside_fact": ""}])
    )
    assert declared_none.counter_strategies[0].outside_note == ""
