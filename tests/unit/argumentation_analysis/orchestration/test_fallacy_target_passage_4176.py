"""#4176 — a fallacy is countered from its passage, not from our label.

The generator used to receive ``[FALLACY: type]`` and the first 100 characters
of our justification, so it answered the label. It now receives the passage of
the unit, then our reading with the whole justification, under the instruction
to answer the passage. The stored counter is joined back to its finding by the
finding's id.
"""

import asyncio
import json
import re
from types import SimpleNamespace

from argumentation_analysis.core.shared_state import UnifiedAnalysisState
from argumentation_analysis.orchestration import invoke_callables
from argumentation_analysis.orchestration.invoke_callables import (
    _invoke_counter_argument,
    _pl_atom,
)
from argumentation_analysis.orchestration.state_writers import (
    _write_counter_argument_to_state,
    _write_hierarchical_fallacy_to_state,
)
from argumentation_analysis.reporting.restitution import lens_convergence as lc

_FAKE_KEY = "sk-fake-witness-zero-bill-4176"
_INSTRUCTION = "The counter-argument answers what the PASSAGE asserts"
_UNIT_2 = "Unit 2 answers that the 15 percent figure omits the baseline."
_LONG_READING = (
    "The passage draws a general rule "
    + "from a single case that it never describes, " * 4
    + "end-of-reading."
)


def _state():
    state = UnifiedAnalysisState("Source text for the fallacy target witness.")
    state.identified_arguments = {
        "arg_1": "Unit 1 claims a 15 percent improvement and cites 2023 data.",
        "arg_2": _UNIT_2,
    }
    state.argument_provenance = {
        "arg_1": {"producer": "test", "offset": 100},
        "arg_2": {"producer": "test", "offset": 1_600},
    }
    return state


def _finding(explanation=_LONG_READING, unit="arg_2"):
    finding = {
        "type": "hasty generalisation",
        "explanation": explanation,
        "taxonomy_pk": "42",
        "navigation_trace": ["root", "leaf"],
    }
    if unit:
        finding.update(target_argument=unit, source_arg_id=unit)
    return finding


def _run(monkeypatch, state, findings):
    """Run the counter phase on a fake model that answers every offered key."""
    calls = []

    async def _fake(client, model, messages, **kwargs):
        system, user = messages[0]["content"], messages[-1]["content"]
        calls.append((system, user))
        keys = re.findall(r"^\[([^\]]+)\] ", user, flags=re.MULTILINE)
        payload = [
            {
                "counter_argument": f"Counter {len(calls)}.{i} answers the text.",
                "strategy_used": "distinction",
                "target_argument": key,
                "strength": "moderate",
                "attacked_component": "inference",
            }
            for i, key in enumerate(keys)
        ]
        message = SimpleNamespace(content=json.dumps(payload))
        return SimpleNamespace(choices=[SimpleNamespace(message=message)])

    phase = {"fallacies": findings}
    _write_hierarchical_fallacy_to_state(phase, state, {})
    monkeypatch.setenv("OPENAI_API_KEY", _FAKE_KEY)
    monkeypatch.setattr(invoke_callables, "_guarded_chat_completion", _fake)
    result = asyncio.run(
        _invoke_counter_argument(
            state.raw_text,
            {
                "_state_object": state,
                "phase_extract_output": {"arguments": [], "claims": []},
                "phase_hierarchical_fallacy_output": phase,
                "phase_quality_output": {},
            },
        )
    )
    return calls, result


def test_the_offered_item_is_the_passage_then_the_whole_reading(monkeypatch):
    state = _state()
    calls, _ = _run(monkeypatch, state, [_finding()])
    (stored,) = state.identified_fallacies.values()
    assert stored["justification"].endswith("[trace:root>leaf]")

    (system, user), (unit_system, unit_user) = calls
    assert user == (
        f"[arg_2] passage: «{_UNIT_2}»\n"
        f"our reading of it [hasty generalisation]: {_LONG_READING}"
    )
    assert _INSTRUCTION in system
    # The quality units keep the prompt they had.
    assert _INSTRUCTION not in unit_system
    assert "our reading of it" not in unit_user


def test_a_finding_with_no_unit_travels_as_the_reading_alone(monkeypatch):
    calls, _ = _run(monkeypatch, _state(), [_finding(unit=None)])
    assert calls[0][1] == (
        f"[item_1] our reading of it [hasty generalisation]: {_LONG_READING}"
    )


def test_an_anchored_unit_supplies_its_passage(monkeypatch):
    state = _state()
    # Before the first unit: no unit of the extraction covers it.
    state.defining_moves = {
        "moves": [{"offset": 0, "quote": "A sentence the extraction never cut."}]
    }
    calls, _ = _run(monkeypatch, state, [_finding(unit="reading_0")])
    assert calls[0][1].startswith(
        "[reading_0] passage: «A sentence the extraction never cut.»\n"
    )


def test_each_counter_names_the_finding_it_answered(monkeypatch):
    state = _state()
    _, result = _run(
        monkeypatch, state, [_finding(), _finding("Another reading of unit 2.")]
    )
    first, second = state.identified_fallacies
    sourced = [
        c["source_fallacy_id"]
        for c in result["llm_counter_arguments"]
        if "source_fallacy_id" in c
    ]
    assert sourced == [first, second]


def test_two_findings_in_the_same_words_name_neither(monkeypatch):
    _, result = _run(monkeypatch, _state(), [_finding(), _finding()])
    assert not [c for c in result["llm_counter_arguments"] if "source_fallacy_id" in c]


def test_the_lens_join_holds_on_the_new_form(monkeypatch):
    state = _state()
    _, result = _run(monkeypatch, state, [_finding()])
    _write_counter_argument_to_state(result, state, {})
    (fallacy_id,) = state.identified_fallacies
    (counter,) = [c for c in state.counter_arguments if c.get("source_fallacy_id")]
    assert counter["original_argument"].startswith("passage: «")
    decision = {
        "counter_atom": _pl_atom(counter["counter_content"], prefix="wk_ca"),
        "counter_id": "#0",
    }
    joined = ((f"fallacy:{fallacy_id}", "unit:arg_2", "detection"),)
    assert lc._undercut_record(state, decision, "arg_2") == joined

    # Without the id, a reply to a fallacy is never an independent attack.
    del counter["source_fallacy_id"]
    assert lc._undercut_record(state, decision, "arg_2") == ()
    counter["original_argument"] = "our reading of it [hasty generalisation]: x"
    assert lc._undercut_record(state, decision, "arg_2") == ()
