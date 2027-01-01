"""#4431 — the debate is handed the records written for the arguments it debates.

Measured on nine recorded states: 7 of the 45 objections the phase received,
and 2 of its 39 detections, were about an argument it debated.
"""

from __future__ import annotations

import json
import re
from types import SimpleNamespace
from typing import Any, Dict, List
from unittest.mock import AsyncMock, MagicMock, patch

from argumentation_analysis.agents.core.debate.debate_material import (
    DEBATE_INSTRUCTION_FR,
    debated_arguments,
    keep_offered_ids,
    render_material,
)
from argumentation_analysis.core.shared_state import UnifiedAnalysisState
from argumentation_analysis.orchestration.selection import SelectableUnit
from argumentation_analysis.orchestration.state_writers import _write_debate_to_state

INVOKE = "argumentation_analysis.orchestration.invoke_callables"
LONG_OBJECTION = (
    "Le pont n'a pas cédé faute d'entretien : le rapport cité parle d'une crue, "
    "et la date de la dernière visite n'est donnée nulle part. " * 4
).strip()


def _unit(n: int, **kw: Any) -> SelectableUnit:
    return SelectableUnit(unit_id=f"arg_{n}", text=f"Le quai {n} doit fermer.", **kw)


def _counter(n: int, said: str, **kw: Any) -> Dict[str, Any]:
    return {"target_arg_id": f"arg_{n}", "counter_content": said, **kw}


class TestTheRecordsAreJoinedById:
    def test_an_objection_goes_to_the_argument_it_answers_and_no_other(self) -> None:
        one, two = debated_arguments(
            [_unit(1), _unit(2)],
            counters=[
                _counter(9, "Objection à un argument non débattu."),
                _counter(2, "Objection au quai deux."),
            ],
        )
        assert one.objections == ()
        assert two.objections == ("Objection au quai deux.",)
        assert "non débattu" not in render_material([one, two])

    def test_an_objection_is_handed_whole(self) -> None:
        said = debated_arguments([_unit(1)], counters=[_counter(1, LONG_OBJECTION)])
        assert LONG_OBJECTION in render_material(said)

    def test_the_phase_output_is_read_like_the_record(self) -> None:
        (arg,) = debated_arguments(
            [_unit(1)],
            counters=[{"target_unit_id": "arg_1", "counter_argument": "Non."}],
            fallacies=[{"target_argument": "arg_1", "explanation": "Rien ne suit."}],
        )
        assert arg.objections == ("Non.",)
        assert arg.findings == ("Rien ne suit.",)

    def test_an_objection_the_report_would_not_print_stays_out(self) -> None:
        (arg,) = debated_arguments(
            [_unit(1)],
            counters=[
                _counter(1, "Défend l'orateur.", objection_aim="defence"),
                _counter(1, "Un fait du dehors.", outside_fact="la crue de mai"),
                _counter(1, "Tient sur le texte.", objection_aim="speaker"),
            ],
        )
        assert arg.objections == ("Tient sur le texte.",)

    def test_a_finding_keeps_its_reason_and_loses_its_trace(self) -> None:
        (arg,) = debated_arguments(
            [_unit(1)],
            fallacies={
                "f1": {
                    "type": "Faux dilemme",
                    "target_argument_id": "arg_1",
                    "justification": "Deux voies, et rien entre. [taxonomy:12]",
                },
                "f2": {
                    "type": "Insulte",
                    "target_argument_id": "arg_1",
                    "justification": "Rapportée.",
                    "move_author": "reported",
                },
            },
        )
        assert arg.findings == ("Deux voies, et rien entre.",)
        assert "Faux dilemme" not in render_material([arg])

    def test_the_appreciation_travels_without_the_mark(self) -> None:
        said = render_material(
            debated_arguments(
                [_unit(1)],
                quality={
                    "arg_1": {
                        "note_finale": 3.25,
                        "llm_assessment": "Il affirme sans appui.",
                    }
                },
            )
        )
        assert "Il affirme sans appui." in said
        assert "3.25" not in said

    def test_what_falls_with_an_argument_is_said_on_both_sides(self) -> None:
        state = SimpleNamespace(
            identified_arguments={
                "arg_1": 'Le quai 1 doit fermer. [quote: "fermons"]',
                "arg_2": "Le trafic passera au nord, sans exception aucune.",
            }
        )
        one, two = debated_arguments(
            [_unit(1), _unit(2)],
            withdrawals=[
                {
                    "premise_unit_id": "arg_1",
                    "falls": [{"unit_id": "arg_2", "text": "Le trafic passera"}],
                }
            ],
            state=state,
        )
        assert one.falls_with_it == (
            "Le trafic passera au nord, sans exception aucune.",
        )
        assert two.rests_on == ("Le quai 1 doit fermer.",)
        said = render_material([one, two])
        assert "S'il cède, cède aussi : Le trafic passera au nord" in said
        assert "Il s'appuie sur : Le quai 1 doit fermer." in said


class TestThePassageTheReaderSees:
    def test_the_claim_loses_its_quotation_tail(self) -> None:
        unit = SelectableUnit(
            unit_id="arg_1",
            text='Il faut fermer. [quote: "fermons ce quai av"]',
            source_quote="Fermons ce quai avant mai.",
        )
        said = render_material(debated_arguments([unit]))
        assert "Passage : « Fermons ce quai avant mai. »" in said
        assert "Ce qu'il avance : Il faut fermer." in said
        assert "[quote:" not in said

    def test_a_raw_segment_is_its_own_passage(self) -> None:
        said = render_material(debated_arguments([_unit(1)]))
        assert said == "[arg_1]\nPassage : « Le quai 1 doit fermer. »"

    def test_a_reported_position_is_said_to_be_one(self) -> None:
        state = SimpleNamespace(
            argument_provenance={"arg_1": {"move_author": "reported"}}
        )
        one, two = debated_arguments([_unit(1), _unit(2)], state=state)
        assert "L'orateur rapporte cette position" in render_material([one])
        assert "L'orateur rapporte cette position" not in render_material([two])


class TestTheInstruction:
    def test_it_asks_for_what_the_writer_stores(self) -> None:
        shape = DEBATE_INSTRUCTION_FR[DEBATE_INSTRUCTION_FR.rindex('{"key_exch') :]
        asked = json.loads(shape)["key_exchanges"][0]
        state = UnifiedAnalysisState("Un texte.")
        _write_debate_to_state(
            {"llm_debate_assessment": {"key_exchanges": [asked]}}, state, {}
        )
        (stored,) = state.debate_transcripts[0]["exchanges"]
        assert {"argument_id", "point", "rebuttal", "reply", "outcome"} <= set(stored)

    def test_it_names_no_scheme(self) -> None:
        assert not re.search(
            r"Walton|sch[ée]ma|question critique", DEBATE_INSTRUCTION_FR
        )


class TestTheGivenIdIsOneThatWasOffered:
    def test_an_unknown_id_is_dropped_and_the_exchange_stays(self) -> None:
        said = {
            "key_exchanges": [
                {"argument_id": "[arg_1]", "agent_a_point": "a"},
                {"argument_id": "arg_7", "agent_a_point": "b"},
                "pas un échange",
                {"agent_a_point": "c"},
            ]
        }
        keep_offered_ids(said, debated_arguments([_unit(1)]))
        assert said["key_exchanges"] == [
            {"argument_id": "arg_1", "agent_a_point": "a"},
            {"agent_a_point": "b"},
            "pas un échange",
            {"agent_a_point": "c"},
        ]

    def test_an_answer_of_another_shape_is_left_alone(self) -> None:
        for said in (None, [], {"key_exchanges": "rien"}):
            keep_offered_ids(said, [])


def _state() -> UnifiedAnalysisState:
    state = UnifiedAnalysisState("Un texte. " * 40)
    for n in range(1, 9):
        state.identified_arguments[f"arg_{n}"] = f"Le quai {n} doit fermer."
        state.add_counter_argument(
            original_arg=f"Le quai {n}",
            counter_content=f"Objection propre au quai {n}.",
            strategy="socratic",
            score=None,
            target_arg_id=f"arg_{n}",
        )
    return state


async def _run(context: Dict[str, Any], said: Any) -> Dict[str, Any]:
    from argumentation_analysis.orchestration.invoke_callables import (
        _invoke_debate_analysis,
    )

    answer = MagicMock()
    answer.choices[0].message.content = json.dumps(said)
    call = AsyncMock(return_value=answer)
    with patch(f"{INVOKE}._get_openai_client", return_value=(MagicMock(), "m")), patch(
        f"{INVOKE}._guarded_chat_completion", call
    ):
        out = await _invoke_debate_analysis("Un texte.", context)
    messages: List[Dict[str, str]] = call.call_args.kwargs["messages"]
    return {
        "out": out,
        "system": messages[0]["content"],
        "user": messages[1]["content"],
    }


class TestThePhase:
    async def test_every_objection_handed_answers_a_debated_argument(self) -> None:
        state = _state()
        context = {
            "_state_object": state,
            "phase_extract_output": {"arguments": [{"text": "x"}]},
        }
        run = await _run(context, {"winner": "draw", "debate_quality": 3})
        debated = set(state.analysis_coverage["debate"]["unit_ids"])
        assert len(debated) == 6
        handed = set(re.findall(r"Objection propre au quai (\d)", run["user"]))
        assert {f"arg_{n}" for n in handed} == debated
        assert run["system"] == DEBATE_INSTRUCTION_FR
        trace = [t for t in state.analysis_trace if t["phase"] == "debate"][-1]
        assert "6 objection(s) et 0 détection(s) écrites pour elles" in trace["summary"]
        assert trace["reacts_to"] == ["extract", "counter"]

    async def test_the_exchange_reaches_the_state_with_its_argument(self) -> None:
        state = _state()
        context = {
            "_state_object": state,
            "phase_extract_output": {"arguments": [{"text": "x"}]},
        }
        debated = "arg_1"
        given = {
            "argument_id": debated,
            "agent_a_point": "Le quai est usé.",
            "agent_b_rebuttal": "Rien ne le montre.",
            "agent_a_reply": "La fissure est décrite.",
            "judge_note": "Reste à voir sa date.",
        }
        elsewhere = dict(given, argument_id="arg_99")
        run = await _run(context, {"key_exchanges": [given, elsewhere]})
        assert debated in state.analysis_coverage["debate"]["unit_ids"]
        _write_debate_to_state(run["out"], state, {})
        first, second = state.debate_transcripts[0]["exchanges"]
        assert first["argument_id"] == debated
        assert first["reply"] == "La fissure est décrite."
        assert first["outcome"] == "Reste à voir sa date."
        assert "argument_id" not in second

    async def test_without_a_state_the_phase_outputs_are_joined(self) -> None:
        context = {
            "phase_extract_output": {
                "arguments": [
                    {"text": f"Le quai {n} doit fermer."} for n in range(1, 9)
                ]
            },
            "phase_counter_output": {
                "llm_counter_arguments": [
                    {"target_unit_id": "arg_8", "counter_argument": "Hors du débat."},
                    {"target_unit_id": "arg_2", "counter_argument": "Dans le débat."},
                ]
            },
        }
        run = await _run(context, {"winner": "draw"})
        assert "Objection déjà écrite : Dans le débat." in run["user"]
        assert "Hors du débat." not in run["user"]
        assert run["user"].count("Passage :") == 6
