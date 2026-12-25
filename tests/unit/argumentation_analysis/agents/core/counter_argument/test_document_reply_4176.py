"""#4176 step 2 — the document is asked whether it replies to the objection.

For the best-scored counters of a run, one call each: does the document say
something in reply? A reply is kept only with words found in the document, and
the writers receive one of two fixed forms. Off unless the run is set to it.
"""

import asyncio
import json
import re
from types import SimpleNamespace

import pytest

from argumentation_analysis.agents.core.counter_argument import document_reply as dr
from argumentation_analysis.core.shared_state import UnifiedAnalysisState
from argumentation_analysis.evaluation.sanitize_state import sanitize_state
from argumentation_analysis.orchestration import invoke_callables, unified_pipeline
from argumentation_analysis.orchestration.state_writers import (
    _write_counter_argument_to_state,
)
from argumentation_analysis.reporting.restitution.act2_narrative_plugin import (
    build_act2_evidence,
    build_act2_prompt,
)
from argumentation_analysis.reporting.restitution.act3_conclusion_plugin import (
    build_act3_evidence,
    build_act3_prompt,
)

_FAKE_KEY = "sk-fake-witness-zero-bill-4176"
_PASSAGE = "Unit 1 claims a 15 percent improvement."
_REPLY = "the baseline of that figure is the 2022 audit"
_DOCUMENT = f"{_PASSAGE} Some ask compared to what: {_REPLY}."
_ANSWERED_FORM = (
    "Dans le texte, quelque chose y répond (sans juger si la réponse tient)"
)
_UNANSWERED_FORM = "Dans le texte : aucune réponse à cette objection."


def _replying(*payloads):
    """A fake model that answers each call with the next payload."""
    asked = []
    queue = list(payloads)

    async def call(prompt):
        asked.append(prompt)
        item = queue.pop(0)
        if isinstance(item, Exception):
            raise item
        return item if isinstance(item, str) else json.dumps(item)

    return call, asked


def _ask(*payloads):
    call, asked = _replying(*payloads)
    verdict = asyncio.run(
        dr.ask_document_reply(_DOCUMENT, _PASSAGE, "Compared to what?", call)
    )
    return verdict, asked


def test_the_arm_is_off_unless_named():
    assert dr.parse_document_reply_value("") == "off"
    assert dr.parse_document_reply_value(" ON ") == "on"
    assert dr.document_reply_state_value("off") == ""
    with pytest.raises(ValueError):
        dr.parse_document_reply_value("yes")


def test_the_pipeline_reads_the_context_before_the_environment(monkeypatch):
    monkeypatch.delenv(dr.DOCUMENT_REPLY_ENV_VAR, raising=False)
    assert unified_pipeline._resolve_document_reply({}) == "off"
    monkeypatch.setenv(dr.DOCUMENT_REPLY_ENV_VAR, "on")
    assert unified_pipeline._resolve_document_reply({}) == "on"
    assert unified_pipeline._resolve_document_reply({"document_reply": "off"}) == "off"


def test_the_document_comes_first_and_the_question_last():
    prompt = dr.build_document_reply_prompt(_DOCUMENT, _PASSAGE, "Compared to what?")
    assert prompt.startswith(f"DOCUMENT\n<<<\n{_DOCUMENT}\n>>>")
    assert prompt.index("OBJECTION\n") < prompt.index("QUESTION\n")
    assert "right or strong does not matter" in prompt


def test_a_reply_is_stored_in_the_words_of_the_document():
    # The model's copy differs by case and spacing; the stored quote does not.
    verdict, _ = _ask({"reply": "answered", "quote": "The baseline  of that figure"})
    assert verdict["state"] == dr.ANSWERED
    start, end = verdict["span"]
    assert verdict["quote"] == _DOCUMENT[start:end] == "the baseline of that figure"


@pytest.mark.parametrize(
    "payload, expected",
    [
        ({"reply": "unanswered"}, {"state": "unanswered"}),
        (
            {"reply": "answered", "quote": "words the document never says"},
            {"state": "not_judged", "reason": "quote_not_found"},
        ),
        ({"reply": "maybe"}, {"state": "not_judged", "reason": "unknown_verdict"}),
        (
            RuntimeError("down"),
            {"state": "not_judged", "reason": "llm_error: RuntimeError"},
        ),
    ],
)
def test_only_a_quoted_reply_counts_as_answered(payload, expected):
    verdict, _ = _ask(payload)
    assert verdict == expected


def test_the_best_scored_objections_are_asked_about():
    counters = [
        {
            "counter_argument": f"objection {i}",
            "target_unit_id": "arg_1",
            "evaluation": {"overall_score": i / 10},
        }
        for i in range(8)
    ]
    # No known passage: nothing to ask about.
    counters.append(
        {
            "counter_argument": "objection elsewhere",
            "target_unit_id": "arg_9",
            "evaluation": {"overall_score": 1.0},
        }
    )
    call, asked = _replying(*[{"reply": "unanswered"}] * 6)
    counts = asyncio.run(
        dr.annotate_document_replies(counters, {"arg_1": _PASSAGE}, _DOCUMENT, call)
    )
    assert counts == {"answered": 0, "unanswered": 6, "not_judged": 0}
    assert [re.search(r"objection \d", p).group() for p in asked] == [
        f"objection {i}" for i in (7, 6, 5, 4, 3, 2)
    ]
    assert [c["counter_argument"] for c in counters if "document_reply" not in c] == [
        "objection 0",
        "objection 1",
        "objection elsewhere",
    ]


# --- the phase, the writer, the export ----------------------------------------


def _run(monkeypatch, armed, persona):
    """The counter phase on a fake model, then its state writer."""
    state = UnifiedAnalysisState(_DOCUMENT)
    state.identified_arguments = {"arg_1": _PASSAGE}
    state.argument_provenance = {"arg_1": {"producer": "test", "offset": 0}}
    state.document_reply_armed = armed

    async def completion(client, model, messages, **kwargs):
        user = messages[-1]["content"]
        keys = re.findall(r"^\[([^\]]+)\] ", user, flags=re.MULTILINE)
        payload = [
            {
                "counter_argument": f"Objection to {key}: compared to what?",
                "strategy_used": "distinction",
                "target_argument": key,
                "strength": "moderate",
                "attacked_component": "inference",
            }
            for key in keys
        ]
        message = SimpleNamespace(content=json.dumps(payload))
        return SimpleNamespace(choices=[SimpleNamespace(message=message)])

    monkeypatch.setenv("OPENAI_API_KEY", _FAKE_KEY)
    monkeypatch.setattr(invoke_callables, "_guarded_chat_completion", completion)
    monkeypatch.setattr(invoke_callables, "_build_persona_callable", persona)
    result = asyncio.run(
        invoke_callables._invoke_counter_argument(
            _DOCUMENT,
            {
                "_state_object": state,
                "phase_extract_output": {"arguments": [], "claims": []},
                "phase_quality_output": {},
            },
        )
    )
    _write_counter_argument_to_state(result, state, {})
    return state, result


def test_off_no_call_is_made_and_no_record_changes(monkeypatch):
    def persona(*_args, **_kwargs):
        raise AssertionError("the arm is off")

    state, result = _run(monkeypatch, "", persona)
    assert state.counter_arguments
    assert "document_replies" not in result
    assert not [c for c in state.counter_arguments if "document_reply" in c]


def test_on_the_verdict_reaches_the_state_and_its_quote_leaves_the_export(
    monkeypatch,
):
    call, asked = _replying({"reply": "answered", "quote": _REPLY})
    state, result = _run(monkeypatch, "on", lambda *_a, **_k: (call, ""))
    (entry,) = state.counter_arguments
    assert asked and _PASSAGE in asked[0]
    assert result["document_replies"] == {
        "answered": 1,
        "unanswered": 0,
        "not_judged": 0,
    }
    assert entry["document_reply"] == "answered"
    assert entry["document_reply_quote"] == _REPLY
    exported = sanitize_state(state.get_state_snapshot(summarize=False))
    (kept,) = exported["counter_arguments"]
    assert kept["document_reply"] == "answered"
    assert "document_reply_quote" not in kept


# --- what the writers read ----------------------------------------------------


def _evidence_state(counters):
    return SimpleNamespace(
        identified_arguments={"arg_1": "claim alpha asserted early"},
        identified_fallacies={},
        counter_arguments=counters,
        argument_quality_scores={},
        jtms_beliefs={},
        dung_frameworks={},
        propositional_analysis_results=[],
        fol_analysis_results=[],
        modal_analysis_results=[],
        workflow_results={},
    )


def _counter(number, **extra):
    return {
        "id": f"ca_{number}",
        "strategy": "distinction",
        "score": 0.5,
        "counter_content": f"invented objection number {number:02d}",
        "target_arg_id": "arg_1",
        **extra,
    }


def _prompts(counters):
    state = _evidence_state(counters)
    return (
        build_act2_prompt(build_act2_evidence(state)),
        build_act3_prompt(build_act3_evidence(state)),
    )


def test_the_writers_receive_one_of_the_two_forms():
    answered = _counter(1, document_reply="answered", document_reply_quote=_REPLY)
    for prompt in _prompts([answered]):
        assert _ANSWERED_FORM in prompt
        assert f"« {_REPLY} »" in prompt
        assert _UNANSWERED_FORM not in prompt
    for prompt in _prompts([_counter(1, document_reply="unanswered")]):
        assert _UNANSWERED_FORM in prompt
        assert _ANSWERED_FORM not in prompt


def test_without_a_verdict_the_prompts_are_the_ones_they_were():
    not_judged = _counter(
        1, document_reply="not_judged", document_reply_reason="quote_not_found"
    )
    assert _prompts([not_judged]) == _prompts([_counter(1)])


def test_act_three_lists_the_judged_objection_before_its_cap():
    counters = [_counter(i) for i in range(1, 11)]
    _, unjudged = _prompts(counters)
    assert "number 08" in unjudged and "number 10" not in unjudged
    counters[-1]["document_reply"] = "unanswered"
    _, judged = _prompts(counters)
    assert judged.index("number 10") < judged.index("number 01")
    assert "number 08" not in judged
