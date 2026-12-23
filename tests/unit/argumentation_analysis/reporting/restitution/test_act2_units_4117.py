"""#4117 — Act II's prompt may leave out the units nothing was recorded on.

Off by default: the control lists every unit, as before. Synthetic ids and
invented filler only. No JVM, no model, no network.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any, Dict

import pytest

from argumentation_analysis.core.shared_state import UnifiedAnalysisState
from argumentation_analysis.orchestration.unified_pipeline import _resolve_act2_units
from argumentation_analysis.reporting.restitution.act2_narrative_plugin import (
    build_act2_evidence,
    build_act2_prompt,
)
from argumentation_analysis.reporting.restitution.act2_units import (
    ACT2_UNITS_ENV_VAR,
    act2_units_state_value,
    parse_act2_units_value,
)

SCOPE_LINE = "Axe qualité : non scorée ici"


def _state(armed: str = "", n_units: int = 6, **fields: Any) -> SimpleNamespace:
    """``arg_1`` flagged, ``arg_2`` read and clean, ``arg_3`` objected to but
    never examined; from ``arg_4`` on, nothing was recorded."""
    base: Dict[str, Any] = dict(
        identified_arguments={
            f"arg_{i}": f"The ferry timetable, remark number {i}."
            for i in range(1, n_units + 1)
        },
        identified_fallacies={
            "fl_1": {
                "target_argument_id": "arg_1",
                "family": "ad hominem",
                "type": "ad hominem circonstanciel",
                "justification": "The remark aims at the person.",
            }
        },
        argument_quality_scores={
            "arg_2": {"overall": 0.8, "scores": {"clarte": 0.9, "pertinence": 0.8}}
        },
        counter_arguments=[
            {
                "target_arg_id": "arg_3",
                "strategy": "counter-example",
                "counter_content": "One crossing left early.",
            }
        ],
        dung_frameworks={},
        fol_analysis_results=[],
        propositional_analysis_results=[],
        modal_analysis_results=[],
        governance_decisions=[],
        debate_transcripts=[],
        analysis_coverage={
            "fallacy_per_argument": {
                "k": 2,
                "N": n_units,
                "unit_ids": ["arg_1", "arg_2"],
            },
            "quality": {"k": 1, "N": n_units, "unit_ids": ["arg_2"]},
        },
        act2_units_armed=armed,
    )
    base.update(fields)
    return SimpleNamespace(**base)


def _prompt(state: Any) -> str:
    return build_act2_prompt(build_act2_evidence(state))


def test_control_lists_every_unit_and_an_unrecorded_arm_is_the_control() -> None:
    control = _prompt(_state())
    before_the_field = _state()
    del before_the_field.act2_units_armed
    assert _prompt(before_the_field) == control
    for i in range(1, 7):
        assert f"remark number {i}." in control
    assert SCOPE_LINE in control


def test_found_keeps_what_a_reader_recorded_and_counts_the_rest_once() -> None:
    prompt = _prompt(_state("found"))
    for kept in (1, 2, 3):
        assert f"remark number {kept}." in prompt
    for left_out in (4, 5, 6):
        assert f"remark number {left_out}." not in prompt
    assert "One crossing left early." in prompt
    assert prompt.count("COUVERTURE — 4 unités sur 6 n'ont pas été soumises") == 1
    assert "Unités non listées ici, faute de constat : 3." in prompt
    # the quality scope is said once, for the run, not on every unit
    assert SCOPE_LINE not in prompt
    assert prompt.count("Cet axe a été mesuré sur 1 des 6 unités extraites") == 1


def test_a_unit_another_block_names_keeps_its_line_in_the_legend() -> None:
    evidence = build_act2_evidence(_state("found"))
    evidence.first_reading = "PREMIÈRE LECTURE : arg_5 ouvre le texte."
    legend = build_act2_prompt(evidence).split("LÉGENDE DES DÉSIGNATIONS")[1]
    assert "remark number 5." in legend
    assert "remark number 6." not in legend


def test_a_group_left_empty_has_no_heading_and_one_unit_reads_in_the_singular() -> None:
    prompt = _prompt(_state("found", n_units=4, counter_arguments=[]))
    assert "unités JAMAIS soumises" not in prompt
    assert "Unités non listées ici, faute de constat : 2." in prompt

    one = _state("found", n_units=3, counter_arguments=[])
    prompt = _prompt(one)
    assert "COUVERTURE — 1 unité sur 3 n'a pas été soumise" in prompt
    assert "Unités non listées ici, faute de constat : 1." in prompt
    assert "unités JAMAIS soumises" not in prompt


def test_nothing_left_out_leaves_the_coverage_line_as_it_was() -> None:
    fields = dict(n_units=3)
    control, found = _prompt(_state(**fields)), _prompt(_state("found", **fields))
    line = next(x for x in control.splitlines() if x.startswith("COUVERTURE —"))
    assert line in found


def test_the_switch_refuses_an_unknown_value_before_any_phase() -> None:
    assert parse_act2_units_value("") == "all"
    assert parse_act2_units_value(" FOUND ") == "found"
    assert act2_units_state_value("all") == ""
    with pytest.raises(ValueError, match=ACT2_UNITS_ENV_VAR):
        parse_act2_units_value("some")


def test_the_context_wins_over_the_environment(monkeypatch: Any) -> None:
    monkeypatch.setenv(ACT2_UNITS_ENV_VAR, "found")
    assert _resolve_act2_units(None) == "found"
    assert _resolve_act2_units({"act2_units": "all"}) == "all"
    with pytest.raises(ValueError):
        _resolve_act2_units({"act2_units": "both"})


def test_the_summary_names_the_arm_only_when_set() -> None:
    state = UnifiedAnalysisState("a synthetic text")
    assert "act2_units_armed" not in state.get_state_snapshot(summarize=True)
    state.act2_units_armed = "found"
    assert state.get_state_snapshot(summarize=True)["act2_units_armed"] == "found"
