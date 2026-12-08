# -*- coding: utf-8 -*-
"""#3917 (item 141) — the JTMS head is the PHASE's, not the state dict's.

``_invoke_jtms`` applies ``detected_fallacies[:6]``: the first six of the
phase output's list. The state keeps ``identified_fallacies`` as a dict, so a
free replay that walks the dict reproduces the writer's insertion order. On
the c25 panel's d8 the two orders disagree about which fallacy falls inside
the first six — 1 withdrawal replayed instead of 3.

What these witnesses hold:

* the writer carries the phase rank with each record, and a producer that
  declares none is not given one;
* two orders that disagree: a state whose dict puts the SEVENTH phase fallacy
  first only gives back the recorded withdrawals when the rank is read — the
  dict order names another withdrawal, so this is a measure, not a tautology;
* a state with fallacies but no recorded rank is refused by name — an
  uncitable line, neither ``ok`` nor ``FAILED`` — and so is each of the
  other three ways a recorded state cannot give back the run's head;
* a panel made of such states says how many of its lines it cannot cite.

Stub seat: hand-written states, invented text, no corpus, no key, no JVM.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Tuple

import pytest

REPO_ROOT = Path(__file__).resolve().parents[4]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.panel import formal_lens_priority_replay as replay  # noqa: E402

UNITS = ("u1", "u2", "u3", "u4")
#: The phase's list, in the phase's order: five fallacies that undermine
#: nothing, then the one on u3, then the one on u2 — the seventh, OUTSIDE
#: the head of six.
PHASE_TARGETS = ("", "", "", "", "", "u3", "u2")


def _fallacy(rank: int) -> Dict[str, Any]:
    record: Dict[str, Any] = {
        "type": f"sophisme_{rank}",
        "justification": f"lecture {rank} du passage",
        "phase_index": rank,
        "confidence": 0.8,
    }
    target = PHASE_TARGETS[rank]
    if target:
        record["target_argument_id"] = target
    return record


def _state(order: Tuple[int, ...] = tuple(range(len(PHASE_TARGETS)))) -> Dict[str, Any]:
    """A recorded state whose ``identified_fallacies`` dict is inserted in
    ``order`` — the phase order by default, the hostile order in the
    disagreement witness."""
    from argumentation_analysis.agents.core.logic.bipolar_insight import (
        detect_support_articulation_points,
        detect_support_cycles,
    )

    fallacies: Dict[str, Any] = {}
    for rank in order:
        fallacies[f"fallacy_{rank}"] = _fallacy(rank)
    supports = [["u1", "u2"], ["u1", "u3"]]
    return {
        "raw_text": " ".join(f"passage {unit} de la clairiere." for unit in UNITS),
        "identified_arguments": {unit: f"passage {unit}" for unit in UNITS},
        "argument_provenance": {
            unit: {"producer": "llm_extract", "source_quote": f"passage {unit}"}
            for unit in UNITS
        },
        "identified_fallacies": fallacies,
        # The recorded selection, so the population control measures only
        # what this witness is about.
        "analysis_coverage": {site: {"unit_ids": list(UNITS)} for site in replay.SITES},
        # The premise u1 supports u2 and u3: withdrawing it drops exactly
        # the one of the two the head left alive.
        "bipolar_results": [
            {
                "supports": supports,
                "articulation_points": detect_support_articulation_points(supports),
                "support_cycles": detect_support_cycles(supports),
            }
        ],
    }


def _nodes() -> set:
    return set(UNITS)


async def _recorded_run(state: Dict[str, Any]) -> Dict[str, Any]:
    """The phase output's own result, run on the phase's order — the truth
    the state is then expected to give back."""
    ic = replay._callables()
    context, reason = replay._jtms_context(state)
    assert reason is None
    context["_state_object"] = replay._ReplayState(
        state, formal_priority_armed="off", bipolar_results=state["bipolar_results"]
    )
    return await ic._invoke_jtms(str(state["raw_text"]), context)


def _write(directory: Path, doc: str, payload: Dict[str, Any]) -> None:
    (directory / f"state_full_{doc}.json").write_text(
        json.dumps(payload), encoding="utf-8"
    )


def test_the_writer_carries_the_phase_rank() -> None:
    """``add_fallacy`` stores the rank when declared, and nothing when not."""
    from argumentation_analysis.core.shared_state import UnifiedAnalysisState

    state = UnifiedAnalysisState("un texte invente")
    ranked = state.add_fallacy("sophisme", "lecture", phase_index=3)
    plain = state.add_fallacy("sophisme", "lecture")
    assert state.identified_fallacies[ranked]["phase_index"] == 3
    assert "phase_index" not in state.identified_fallacies[plain]


def test_the_hierarchical_writer_stores_the_phase_rank() -> None:
    """The production writer hands the PHASE's rank to each record it stores
    — the link the whole fix rests on."""
    from argumentation_analysis.core.shared_state import UnifiedAnalysisState
    from argumentation_analysis.orchestration.state_writers import (
        _write_hierarchical_fallacy_to_state,
    )

    state = UnifiedAnalysisState("un texte invente")
    output = {
        "fallacies": [
            {"type": "sophisme_a", "explanation": "lecture a"},
            {"type": "sophisme_b", "explanation": "lecture b"},
            {"type": "sophisme_c", "explanation": "lecture c"},
        ]
    }
    _write_hierarchical_fallacy_to_state(output, state, {})
    assert [
        record["phase_index"] for record in state.identified_fallacies.values()
    ] == [0, 1, 2]


@pytest.mark.asyncio
async def test_the_phase_rank_gives_back_the_recorded_withdrawals() -> None:
    """The dict order is hostile — the phase's seventh fallacy sits first —
    and the rank is the only thing that puts it back outside the head."""
    phase = _state()
    recorded = await _recorded_run(phase)
    # The truth: rank 5 (on u3) is inside the head, rank 6 (on u2) is not,
    # so withdrawing u1 drops u2 — and only u2.
    assert [index for index in recorded["applied_fallacy_indexes"]] == [
        0,
        1,
        2,
        3,
        4,
        5,
    ]
    assert replay._withdrawal_keys(recorded["counterfactual_withdrawals"]) == [
        ("u1", ("u2",))
    ]

    hostile = _state(order=(0, 1, 2, 3, 4, 6, 5))
    hostile["jtms_counterfactual_withdrawals"] = recorded["counterfactual_withdrawals"]
    hostile["jtms_applied_fallacy_indexes"] = recorded["applied_fallacy_indexes"]

    # The two orders disagree — otherwise this witness proves nothing. Both
    # put the sixth seat last: the phase's sixth is the one on u3, the dict's
    # is the one on u2.
    ordered_head = [
        record["type"]
        for record in replay._jtms_context(hostile)[0][
            "phase_hierarchical_fallacy_output"
        ]["fallacies"][:6]
    ]
    dict_head = [
        record["type"] for record in list(hostile["identified_fallacies"].values())[:6]
    ]
    assert dict_head == [
        "sophisme_0",
        "sophisme_1",
        "sophisme_2",
        "sophisme_3",
        "sophisme_4",
        "sophisme_6",
    ]
    assert ordered_head != dict_head
    assert ordered_head[-1] == "sophisme_5"
    assert dict_head[-1] != ordered_head[-1]

    view, reason = await replay.formal_view(hostile, "off", _nodes())
    assert reason is None
    assert replay._withdrawal_keys(
        view["jtms_counterfactual_withdrawals"]
    ) == replay._withdrawal_keys(hostile["jtms_counterfactual_withdrawals"])
    assert replay.formal_control(hostile, view, reason)["jtms"] == replay.OK


@pytest.mark.asyncio
async def test_the_dict_order_is_the_other_withdrawal() -> None:
    """What the replay measured before this fix: the same state read off the
    dict names the OTHER unit — a real difference, not a formatting one."""
    phase = _state()
    recorded = await _recorded_run(phase)
    hostile = _state(order=(0, 1, 2, 3, 4, 6, 5))
    ic = replay._callables()
    context, _reason = replay._jtms_context(hostile)
    # The dict order, with the phase's own target mapping — what the replay
    # read before this fix.
    ordered = replay._jtms_context(hostile)[0]["phase_hierarchical_fallacy_output"][
        "fallacies"
    ]
    by_type = {record["type"]: record for record in ordered}
    context["phase_hierarchical_fallacy_output"] = {
        "fallacies": [
            by_type[record["type"]]
            for record in hostile["identified_fallacies"].values()
        ]
    }
    context["_state_object"] = replay._ReplayState(
        hostile, formal_priority_armed="off", bipolar_results=hostile["bipolar_results"]
    )
    wrong = await ic._invoke_jtms(str(hostile["raw_text"]), context)
    assert replay._withdrawal_keys(wrong["counterfactual_withdrawals"]) == [
        ("u1", ("u3",))
    ]
    assert replay._withdrawal_keys(
        wrong["counterfactual_withdrawals"]
    ) != replay._withdrawal_keys(recorded["counterfactual_withdrawals"])


@pytest.mark.asyncio
async def test_a_state_without_the_rank_is_uncitable() -> None:
    """A state recorded before the fix keeps its dict order and says so."""
    state = _state()
    for record in state["identified_fallacies"].values():
        record.pop("phase_index")
    view, reason = await replay.formal_view(state, "off", _nodes())
    assert reason is not None
    assert "no phase order" in reason
    verdict = replay.formal_control(state, view, reason)["jtms"]
    assert verdict.startswith(replay.UNCITABLE)
    assert verdict != replay.FAILED


async def _recorded_state() -> Dict[str, Any]:
    """A state as the run leaves it: the phase's order, its withdrawals and
    the ranks it applied, all from the phase's own result."""
    state = _state()
    recorded = await _recorded_run(state)
    state["jtms_counterfactual_withdrawals"] = recorded["counterfactual_withdrawals"]
    state["jtms_applied_fallacy_indexes"] = recorded["applied_fallacy_indexes"]
    return state


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "break_, expected",
    [
        pytest.param("no_rank", "no phase order", id="a state before the fix"),
        pytest.param("gaps", "do not cover 0..N-1", id="ranks with a hole"),
        pytest.param("no_applied", "no applied fallacy ranks", id="half-keyed"),
        pytest.param("other_head", "not the recorded one", id="another head"),
    ],
)
async def test_each_way_the_head_cannot_be_cited_is_named(
    break_: str, expected: str
) -> None:
    """Four ways a recorded state cannot give back the head the run applied
    — each refused by its own name, none reported as a divergence."""
    state = await _recorded_state()
    records = list(state["identified_fallacies"].values())
    if break_ == "no_rank":
        for record in records:
            record.pop("phase_index")
    elif break_ == "gaps":
        for record in records:
            record["phase_index"] = record["phase_index"] + 1
    elif break_ == "no_applied":
        state.pop("jtms_applied_fallacy_indexes")
    else:
        state["jtms_applied_fallacy_indexes"] = [0, 1, 2, 3, 4, 6]
    view, reason = await replay.formal_view(state, "off", _nodes())
    assert reason is not None
    assert expected in reason
    verdict = replay.formal_control(state, view, reason)["jtms"]
    assert verdict.startswith(replay.UNCITABLE)
    assert verdict != replay.FAILED and verdict != replay.OK


@pytest.mark.asyncio
async def test_the_run_and_the_replay_agree_end_to_end() -> None:
    """The production path on a real state object, start to finish: the
    fallacy writer, the JTMS phase, the JTMS writer, the JSON round trip,
    then the free replay — with the state's dict order hostile."""
    from argumentation_analysis.agents.core.logic.bipolar_insight import (
        detect_support_articulation_points,
        detect_support_cycles,
    )
    from argumentation_analysis.core.shared_state import UnifiedAnalysisState
    from argumentation_analysis.orchestration.state_writers import (
        _write_hierarchical_fallacy_to_state,
        _write_jtms_to_state,
    )

    text = " ".join(f"passage {unit} de la clairiere." for unit in UNITS)
    state = UnifiedAnalysisState(text)
    ids = [
        state.add_argument(f"passage {unit}", producer="llm_extract") for unit in UNITS
    ]
    supports = [[ids[0], ids[1]], [ids[0], ids[2]]]
    state.bipolar_results = [
        {
            "supports": supports,
            "articulation_points": detect_support_articulation_points(supports),
            "support_cycles": detect_support_cycles(supports),
        }
    ]
    phase_fallacies: List[Dict[str, Any]] = []
    for rank in range(len(PHASE_TARGETS)):
        fallacy: Dict[str, Any] = {
            "type": f"sophisme_{rank}",
            "explanation": f"lecture {rank} du passage",
            "confidence": 0.8,
        }
        if PHASE_TARGETS[rank]:
            target = ids[2] if PHASE_TARGETS[rank] == "u3" else ids[1]
            # What the per-argument harness stamps: the id the descent was
            # run against, and the id the JTMS phase reads (#2968).
            fallacy["source_arg_id"] = target
            fallacy["target_argument"] = target
        phase_fallacies.append(fallacy)
    _write_hierarchical_fallacy_to_state({"fallacies": phase_fallacies}, state, {})
    ic = replay._callables()
    result = await ic._invoke_jtms(
        text,
        {
            "phase_extract_output": {"arguments": [], "claims": []},
            "phase_quality_output": {"per_argument_scores": {}},
            "phase_hierarchical_fallacy_output": {"fallacies": phase_fallacies},
            "phase_counter_output": {"llm_counter_arguments": []},
            "_state_object": state,
        },
    )
    _write_jtms_to_state(result, state, {})
    recorded = json.loads(state.to_json())

    # What the run leaves in the state: the ranks the phase applied.
    assert recorded["jtms_applied_fallacy_indexes"] == [0, 1, 2, 3, 4, 5]
    assert [
        record["phase_index"] for record in recorded["identified_fallacies"].values()
    ] == list(range(7))
    assert replay._withdrawal_keys(recorded["jtms_counterfactual_withdrawals"]) == [
        (ids[0], (ids[1],))
    ]

    # The dict order turns hostile on disk; the replay still gives the run.
    items = list(recorded["identified_fallacies"].items())
    recorded["identified_fallacies"] = dict(
        sorted(
            items,
            key=lambda pair: (pair[1]["phase_index"] == 5, pair[1]["phase_index"]),
        )
    )
    view, reason = await replay.formal_view(recorded, "off", set(ids))
    assert reason is None
    assert replay.formal_control(recorded, view, reason)["jtms"] == replay.OK


def test_the_panel_says_how_many_lines_it_cannot_cite(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    state = _state()
    state["jtms_counterfactual_withdrawals"] = [
        {
            "premise": "u1:passage u1",
            "premise_unit_id": "u1",
            "text": "passage u1",
            "falls": [{"name": "u2:passage u2", "unit_id": "u2", "text": "passage u2"}],
            "rest_stands": True,
        }
    ]
    for record in state["identified_fallacies"].values():
        record.pop("phase_index")
    _write(tmp_path, "doc_a", state)
    code = replay.main(["--states-dir", str(tmp_path), "--formal"])
    out = capsys.readouterr().out
    assert code == replay.EXIT_OK
    assert "JTMS head uncitable on 1/1 document(s)" in out
    assert "s0 (uncitable" in out
    assert "resolver=uncitable" in out
    assert replay.FAILED not in out
    assert replay.EXIT_CONTROL_FAILED != code


@pytest.mark.asyncio
async def test_a_state_with_no_fallacy_needs_no_rank() -> None:
    """No fallacy at all: both orders hold nothing, so the head is citable
    without the key — the refusal is about a head that exists and is read
    from the wrong order, never about an empty one."""
    state = _state()
    state["identified_fallacies"] = {}
    recorded = await _recorded_run(state)
    state["jtms_counterfactual_withdrawals"] = recorded["counterfactual_withdrawals"]
    view, reason = await replay.formal_view(state, "off", _nodes())
    assert reason is None
    assert replay.formal_control(state, view, reason)["jtms"] == replay.OK
