"""#4176 — an objection not aimed at the speaker is not printed.

With the setting on, each counter-argument is asked about once: whom is it aimed
at? Those that defend the speaker, or answer a position the speaker only
reports, stay on the record and leave the report. Off unless the run is set to it.
"""

import asyncio
import json
import re
from types import SimpleNamespace

import pytest

from argumentation_analysis.agents.core.counter_argument import objection_aim as oa
from argumentation_analysis.core.shared_state import UnifiedAnalysisState
from argumentation_analysis.orchestration import invoke_callables, unified_pipeline
from argumentation_analysis.orchestration.state_writers import (
    _write_counter_argument_to_state,
)
from argumentation_analysis.plugins.narrative_synthesis_plugin import (
    compute_argument_convergence,
)
from argumentation_analysis.reporting.restitution.act2_narrative_plugin import (
    build_act2_evidence,
    build_act2_prompt,
)
from argumentation_analysis.reporting.restitution.act3_conclusion_plugin import (
    build_act3_evidence,
    build_act3_prompt,
)
from argumentation_analysis.reporting.restitution.appendix import render_appendix
from argumentation_analysis.reporting.restitution.reference_map import join, render_card

_FAKE_KEY = "sk-fake-witness-zero-bill-4176"
_PASSAGE = "Unit 1 claims a 15 percent improvement."
_DOCUMENT = f"{_PASSAGE} Some ask compared to what."
_SET_ASIDE_LINE = "ne visaient pas le locuteur"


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
    span = (0, len(_PASSAGE))
    aim = asyncio.run(oa.ask_objection_aim(_DOCUMENT, span, "Compared to what?", call))
    return aim, asked


def test_the_arm_is_on_unless_off_is_named():
    assert oa.parse_objection_aim_value("") == "on"
    assert oa.parse_objection_aim_value(" OFF ") == "off"
    assert oa.objection_aim_state_value("off") == ""
    with pytest.raises(ValueError):
        oa.parse_objection_aim_value("yes")


def test_the_pipeline_reads_the_context_before_the_environment(monkeypatch):
    monkeypatch.delenv(oa.OBJECTION_AIM_ENV_VAR, raising=False)
    assert unified_pipeline._resolve_objection_aim({}) == "on"
    monkeypatch.setenv(oa.OBJECTION_AIM_ENV_VAR, "off")
    assert unified_pipeline._resolve_objection_aim({}) == "off"
    assert unified_pipeline._resolve_objection_aim({"objection_aim": "on"}) == "on"


@pytest.mark.parametrize(
    "payload, expected",
    [
        ({"verdict": "A"}, oa.SPEAKER),
        ({"verdict": "b"}, oa.DEFENCE),
        ({"verdict": "C"}, oa.REPORTED),
        ({"verdict": "D"}, oa.OTHER),
        ({"verdict": "E"}, oa.UNCLEAR),
        ({"verdict": "the speaker"}, oa.NOT_JUDGED),
        ("no object at all", oa.NOT_JUDGED),
        (RuntimeError("down"), oa.NOT_JUDGED),
    ],
)
def test_one_letter_names_whom_the_objection_is_aimed_at(payload, expected):
    aim, _ = _ask(payload, payload, payload)
    assert aim == expected


def test_only_the_three_off_target_answers_set_an_objection_aside():
    kept = [{"objection_aim": a} for a in (oa.SPEAKER, oa.UNCLEAR, oa.NOT_JUDGED)]
    dropped = [{"objection_aim": a} for a in (oa.DEFENCE, oa.REPORTED, oa.OTHER)]
    assert oa.printable_counters(kept + dropped + [{}]) == kept + [{}]
    assert oa.set_aside_count(kept + dropped) == 3
    # Nothing to set aside: the very same list, so the control reads as before.
    assert oa.printable_counters(kept) is kept


def test_the_passage_is_the_recorded_quote_before_the_unit_text():
    quote_span = oa.passage_span(_DOCUMENT, "compared to what", _PASSAGE, "")
    assert _DOCUMENT[quote_span[0] : quote_span[1]] == "compared to what"
    text_span = oa.passage_span(_DOCUMENT, "", f'A gloss [quote: "{_PASSAGE}"]', "")
    assert _DOCUMENT[text_span[0] : text_span[1]] == _PASSAGE
    assert oa.passage_span(_DOCUMENT, "", "words nobody said here", "") is None


def test_a_long_speech_is_shown_around_the_passage_only():
    document = "a" * 8000 + " MARKED PASSAGE " + "b" * 8000
    start = document.index("MARKED")
    context = oa.speech_context(document, (start, start + len("MARKED PASSAGE")))
    assert "⟦MARKED PASSAGE⟧" in context
    assert len(context) <= 2 * oa.WINDOW + len("MARKED PASSAGE") + 2
    # A short speech, or a passage that was not located: the whole text.
    assert oa.speech_context(_DOCUMENT, (0, 4)).startswith("⟦Unit⟧ 1")
    assert oa.speech_context(document, None) == document


# --- the phase and the writer -------------------------------------------------


def _run(monkeypatch, armed, persona, reply_armed=""):
    """The counter phase on a fake model, then its state writer."""
    state = UnifiedAnalysisState(_DOCUMENT)
    state.identified_arguments = {"arg_1": _PASSAGE}
    state.argument_provenance = {"arg_1": {"producer": "test", "offset": 0}}
    state.objection_aim_armed = armed
    state.document_reply_armed = reply_armed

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
    assert "objection_aims" not in result
    assert not [c for c in state.counter_arguments if "objection_aim" in c]
    assert "objection_aim_armed" not in state.get_state_snapshot(summarize=True)


def test_on_the_answer_reaches_the_record(monkeypatch):
    call, asked = _replying({"verdict": "B"})
    state, result = _run(monkeypatch, "on", lambda *_a, **_k: (call, ""))
    (entry,) = state.counter_arguments
    assert f"⟦{_PASSAGE}⟧" in asked[0]
    assert entry["counter_content"] in asked[0]
    assert entry["objection_aim"] == oa.DEFENCE
    assert result["objection_aims"] == {oa.DEFENCE: 1}
    assert state.get_state_snapshot(summarize=True)["objection_aim_armed"] == "on"


async def test_each_answer_stays_with_its_own_objection():
    """The calls overlap; the first asked answers last."""
    letters = {"first": "B", "second": "A", "third": "D"}
    in_flight, most = 0, 0

    async def call(prompt):
        nonlocal in_flight, most
        in_flight += 1
        most = max(most, in_flight)
        name = prompt.rsplit("OBJECTION\n", 1)[1].split()[0]
        for _ in range({"first": 9, "second": 6, "third": 3}[name]):
            await asyncio.sleep(0)
        in_flight -= 1
        return json.dumps({"verdict": letters[name], "reason": "r"})

    counters = [{"counter_argument": f"{n} objection"} for n in letters]
    counters.insert(1, {"counter_argument": ""})
    counts = await oa.annotate_objection_aims(counters, {}, {}, _DOCUMENT, call)
    assert [c.get("objection_aim") for c in counters] == [
        oa.DEFENCE,
        None,
        oa.SPEAKER,
        oa.OTHER,
    ]
    assert counts == {oa.DEFENCE: 1, oa.SPEAKER: 1, oa.OTHER: 1}
    assert most > 1


def test_a_set_aside_objection_is_not_asked_for_a_reply(monkeypatch):
    # One answer queued: a second call would raise on an empty queue.
    call, asked = _replying({"verdict": "C"})
    state, result = _run(
        monkeypatch, "on", lambda *_a, **_k: (call, ""), reply_armed="on"
    )
    assert len(asked) == 1
    assert "document_reply" not in state.counter_arguments[0]
    assert result["document_replies"] == {
        "answered": 0,
        "unanswered": 0,
        "not_judged": 0,
    }


# --- what the reader gets -----------------------------------------------------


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


def test_the_writers_do_not_receive_a_set_aside_objection():
    counters = [
        _counter(1, objection_aim=oa.DEFENCE),
        _counter(2, objection_aim=oa.SPEAKER),
    ]
    for prompt in _prompts(counters):
        assert "number 02" in prompt
        assert "number 01" not in prompt


def test_without_a_set_aside_objection_the_prompts_are_the_ones_they_were():
    judged = [_counter(1, objection_aim=oa.SPEAKER)]
    assert _prompts(judged) == _prompts([_counter(1)])


def test_a_set_aside_objection_is_not_a_point_of_contest():
    aside = _evidence_state([_counter(1, objection_aim=oa.REPORTED)])
    none = _evidence_state([])
    assert compute_argument_convergence(aside) == compute_argument_convergence(none)


def test_the_appendix_counts_what_the_acts_leave_out():
    counters = [_counter(1, objection_aim=oa.DEFENCE), _counter(2)]
    rendered = render_appendix({"counter_arguments": counters})
    assert f"1 objection(s) préparée(s) par l'analyse {_SET_ASIDE_LINE}" in rendered
    assert _SET_ASIDE_LINE not in render_appendix({"counter_arguments": [_counter(2)]})


def _map_case(counters):
    sentence = "The speaker states an invented claim about the harbour. " * 4
    state = {
        "raw_text": sentence,
        "argument_provenance": {"arg_1": {"offset": 0, "source_quote": sentence[:60]}},
        "counter_arguments": counters,
    }
    reading = {"mouvements": [{"start": 0, "debut": sentence[:60], "role": "pilier"}]}
    return state, reading


def test_the_map_does_not_draw_a_set_aside_objection():
    state, reading = _map_case(
        [
            _counter(1, objection_aim=oa.DEFENCE),
            _counter(2, objection_aim=oa.SPEAKER),
            # Nothing places this one: it must not reach the unplaced line either.
            _counter(3, objection_aim=oa.REPORTED, target_arg_id="arg_9"),
        ]
    )

    movements, lost, totals, unplaced = join(state, reading)

    assert [c["id"] for c in movements[0]["counters"]] == ["ca_2"]
    assert totals["counter"] == 1
    assert lost["counter"] == 0 and unplaced["counter"] == []


@pytest.mark.parametrize(
    "aims, said",
    [
        ([oa.DEFENCE], "L'objection que nous avions préparée ne visait pas"),
        ([oa.DEFENCE, oa.OTHER], "Les 2 objections que nous avions préparées"),
        # One is left to print, none was prepared, or nobody asked: no line.
        ([oa.DEFENCE, oa.SPEAKER], None),
        ([], None),
        ([None], None),
    ],
)
def test_the_map_says_so_when_no_objection_is_left(aims, said):
    counters = [
        _counter(i, **({"objection_aim": aim} if aim else {}))
        for i, aim in enumerate(aims, 1)
    ]
    card = render_card(*_map_case(counters), 9000)
    if said is None:
        assert "aucune n'est donc reprise" not in card
    else:
        assert said in card
        assert "aucune n'est donc reprise" in card
