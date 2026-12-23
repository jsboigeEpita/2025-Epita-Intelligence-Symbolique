"""JTMS seats recorded support pairs before ordinary selection."""

from argumentation_analysis.orchestration.selection import (
    SelectableUnit,
    jtms_support_selection,
)


async def invoke_with_population(text, context, monkeypatch):
    from types import SimpleNamespace
    from argumentation_analysis.orchestration import invoke_callables

    args = context["phase_extract_output"]["arguments"]
    units = [SelectableUnit(a["unit_id"], a["text"]) for a in args]
    monkeypatch.setattr(invoke_callables, "merged_population_units", lambda _: units)
    context = {
        **context,
        "_state_object": SimpleNamespace(add_trace_entry=lambda **_: None),
    }
    return await invoke_callables._invoke_jtms(text, context)


def test_pairs_are_atomic_and_omissions_are_counted():
    units = [
        SelectableUnit(f"arg_{i}", f"synthetic {i}", offset=i * 10) for i in range(8)
    ]
    result, counts = jtms_support_selection(
        None,
        units,
        3,
        [
            ("arg_6", "arg_7"),
            ("arg_1", "arg_2"),
            ("arg_6", "arg_7"),
            ("arg_3", "missing"),
            ("arg_4", "arg_4"),
        ],
    )
    ids = {u.unit_id for u in result.selected}
    assert {"arg_6", "arg_7"} <= ids
    assert len(ids) == 3
    assert counts == {"eligible": 2, "kept": 1, "omitted_budget": 1, "invalid": 2}


async def test_real_jtms_records_support_seating(monkeypatch):
    from argumentation_analysis.core.shared_state import UnifiedAnalysisState
    from argumentation_analysis.orchestration import invoke_callables
    from argumentation_analysis.orchestration.state_writers import _write_jtms_to_state

    units = [
        SelectableUnit(f"arg_{i}", f"synthetic {i}", offset=i * 10) for i in range(40)
    ]
    state = UnifiedAnalysisState("synthetic " * 100)
    state.bipolar_results = [{"supports": [["arg_38", "arg_39"]]}]
    monkeypatch.setattr(invoke_callables, "merged_population_units", lambda _: units)
    result = await invoke_callables._invoke_jtms(
        "synthetic",
        {
            "_state_object": state,
            "phase_hierarchical_fallacy_output": {
                "fallacies": [{"target_argument_id": "missing"}]
            },
        },
    )
    assert result["unresolved_fallacy_targets"] == 1
    assert result["support_seats"]["kept"] == 1
    assert any(name.startswith("arg_38:") for name in result["beliefs"])
    target = next(
        value for name, value in result["beliefs"].items() if name.startswith("arg_39:")
    )
    assert any(
        any(name.startswith("arg_38:") for name in j["in_list"])
        for j in target["justifications"]
    )
    _write_jtms_to_state(result, state, {})
    assert state.get_state_snapshot()["jtms_support_seats"]["kept"] == 1
    assert state.get_state_snapshot(summarize=True)["jtms_support_seats"]["kept"] == 1
    assert state.get_state_snapshot()["jtms_unresolved_fallacy_targets"] == 1
    assert (
        state.get_state_snapshot(summarize=True)["jtms_unresolved_fallacy_targets"] == 1
    )
    assert "1 de 1 supports enregistrés retenus" in state.analysis_trace[-1]["summary"]
    assert "0 faute de place" in state.analysis_trace[-1]["summary"]


async def test_invalid_support_does_not_expand_budget(monkeypatch):
    from argumentation_analysis.core.shared_state import UnifiedAnalysisState
    from argumentation_analysis.orchestration import invoke_callables

    units = [
        SelectableUnit(f"arg_{i}", f"synthetic {i}", offset=i * 10) for i in range(40)
    ]
    state = UnifiedAnalysisState("synthetic " * 100)
    state.bipolar_results = [{"supports": [["arg_1", "missing"]]}]
    monkeypatch.setattr(invoke_callables, "merged_population_units", lambda _: units)
    result = await invoke_callables._invoke_jtms("synthetic", {"_state_object": state})
    assert len(result["beliefs"]) == 10
    assert result["support_seats"] == {
        "eligible": 0,
        "kept": 0,
        "omitted_budget": 0,
        "invalid": 1,
    }


async def test_stateless_fallback_counts_kept_support():
    from argumentation_analysis.orchestration.invoke_callables import _invoke_jtms

    result = await _invoke_jtms(
        "synthetic",
        {
            "phase_extract_output": {
                "arguments": [
                    {"unit_id": "a", "text": "alpha"},
                    {"unit_id": "b", "text": "beta"},
                ]
            },
            "supports": [["a", "b"]],
        },
    )
    assert result["support_seats"] == {}
    target = next(
        value for name, value in result["beliefs"].items() if name.startswith("b:")
    )
    assert any(j["in_list"] for j in target["justifications"])


async def test_stateless_fallback_seats_late_support_endpoints():
    from argumentation_analysis.orchestration.invoke_callables import _invoke_jtms

    arguments = [{"unit_id": f"arg_{i}", "text": f"synthetic {i}"} for i in range(40)]
    result = await _invoke_jtms(
        "synthetic",
        {
            "phase_extract_output": {"arguments": arguments},
            "supports": [["arg_38", "arg_39"]],
        },
    )
    assert result["support_seats"] == {}
    assert not any(name.startswith("arg_38:") for name in result["beliefs"])
    assert not any(name.startswith("arg_39:") for name in result["beliefs"])
    assert len(result["beliefs"]) == 10


async def test_stateless_fallback_does_not_exceed_budget_with_duplicate_ids():
    from argumentation_analysis.orchestration.invoke_callables import _invoke_jtms

    arguments = [{"unit_id": "same", "text": f"duplicate {i}"} for i in range(35)]
    arguments.append({"unit_id": "other", "text": "other"})
    result = await _invoke_jtms(
        "synthetic",
        {
            "phase_extract_output": {"arguments": arguments},
            "supports": [["same", "other"]],
        },
    )
    assert len(result["beliefs"]) <= 10
    assert result["support_seats"] == {}
    assert not any(name.startswith("other:") for name in result["beliefs"])


async def test_stateless_fallback_prioritizes_speaker_target_after_support():
    from argumentation_analysis.orchestration.invoke_callables import _invoke_jtms

    arguments = [{"unit_id": f"arg_{i}", "text": f"synthetic {i}"} for i in range(40)]
    result = await _invoke_jtms(
        "synthetic",
        {
            "phase_extract_output": {"arguments": arguments},
            "supports": [["arg_38", "arg_39"]],
            "phase_hierarchical_fallacy_output": {
                "fallacies": [
                    {"target_argument_id": "arg_37", "move_author": "speaker"},
                    {"target_argument_id": "arg_36", "move_author": "reported"},
                ]
            },
        },
    )
    names = result["beliefs"]
    assert not any(name.startswith("arg_37:") for name in names)
    assert not any(name.startswith("arg_36:") for name in names)
    assert result["unresolved_fallacy_targets"] >= 1


async def test_actionable_target_wins_last_population_seat(monkeypatch):
    async def _invoke_jtms(text, context):
        return await invoke_with_population(text, context, monkeypatch)

    arguments = [{"unit_id": f"arg_{i}", "text": f"synthetic {i}"} for i in range(40)]
    fallacies = [{"target_argument_id": "arg_38", "move_author": "speaker"}]
    fallacies.extend([{"confidence": None}] * 5)
    fallacies.append({"target_argument_id": "arg_29", "move_author": "speaker"})
    result = await _invoke_jtms(
        "synthetic",
        {
            "phase_extract_output": {"arguments": arguments},
            "supports": [[f"arg_{i}", f"arg_{i + 1}"] for i in range(28)],
            "phase_hierarchical_fallacy_output": {"fallacies": fallacies},
        },
    )
    target = next(
        value for name, value in result["beliefs"].items() if name.startswith("arg_38:")
    )
    assert target["valid"] is False
    assert not any(name.startswith("arg_29:") for name in result["beliefs"])


async def test_exact_text_target_wins_last_population_seat(monkeypatch):
    async def _invoke_jtms(text, context):
        return await invoke_with_population(text, context, monkeypatch)

    arguments = [{"unit_id": f"arg_{i}", "text": f"synthetic {i}"} for i in range(40)]
    result = await _invoke_jtms(
        "synthetic",
        {
            "phase_extract_output": {"arguments": arguments},
            "supports": [[f"arg_{i}", f"arg_{i + 1}"] for i in range(28)],
            "phase_hierarchical_fallacy_output": {
                "fallacies": [
                    {"target_argument_id": "stale", "target_argument": "synthetic 38"}
                ]
            },
        },
    )
    target = next(
        value for name, value in result["beliefs"].items() if name.startswith("arg_38:")
    )
    assert target["valid"] is False


async def test_long_text_target_is_not_seated_by_prefix(monkeypatch):
    async def _invoke_jtms(text, context):
        return await invoke_with_population(text, context, monkeypatch)

    arguments = [
        {
            "unit_id": f"arg_{i}",
            "text": f"synthetic unique argument {i:03d} " + "detail " * 20,
        }
        for i in range(40)
    ]
    result = await _invoke_jtms(
        "synthetic",
        {
            "phase_extract_output": {"arguments": arguments},
            "supports": [[f"arg_{i}", f"arg_{i + 1}"] for i in range(28)],
            "phase_hierarchical_fallacy_output": {
                "fallacies": [{"target_argument": arguments[38]["text"]}]
            },
        },
    )
    assert not any(name.startswith("arg_38:") for name in result["beliefs"])
    assert result["unresolved_fallacy_targets"] == 1


async def test_late_support_does_not_inherit_another_units_positional_score(
    monkeypatch,
):
    async def _invoke_jtms(text, context):
        return await invoke_with_population(text, context, monkeypatch)

    arguments = [{"unit_id": f"arg_{i}", "text": f"synthetic {i}"} for i in range(40)]
    result = await _invoke_jtms(
        "synthetic",
        {
            "phase_extract_output": {"arguments": arguments},
            "phase_quality_output": {
                "per_argument_scores": {"argument_30": {"note_finale": 0.9}}
            },
            "supports": [[f"arg_{i}", f"arg_{i + 1}"] for i in range(28)]
            + [["arg_38", "arg_28"]],
        },
    )
    target = next(
        value for name, value in result["beliefs"].items() if name.startswith("arg_38:")
    )
    assert target["confidence"] == 0.5


async def test_stale_id_does_not_hide_exact_text_target():
    from argumentation_analysis.orchestration.invoke_callables import _invoke_jtms

    result = await _invoke_jtms(
        "synthetic",
        {
            "phase_extract_output": {
                "arguments": [{"unit_id": "a", "text": "exact target"}]
            },
            "phase_hierarchical_fallacy_output": {
                "fallacies": [
                    {"target_argument_id": "missing", "target_argument": "exact target"}
                ]
            },
        },
    )
    target = next(
        value for name, value in result["beliefs"].items() if name.startswith("a:")
    )
    assert target["valid"] is False


async def test_ambiguous_source_id_does_not_justify_claim():
    from argumentation_analysis.orchestration.invoke_callables import _invoke_jtms

    result = await _invoke_jtms(
        "synthetic",
        {
            "phase_extract_output": {
                "arguments": [
                    {"unit_id": "a", "text": "first"},
                    {"unit_id": "a", "text": "second"},
                ],
                "claims": [{"text": "claim", "source_unit": "a"}],
            }
        },
    )
    assert "claim" in result["claims_without_recorded_support"]


def test_actionable_targets_precede_other_flagged_units():
    from types import SimpleNamespace

    units = [SelectableUnit(f"arg_{i}", f"synthetic {i}") for i in range(5)]
    state = SimpleNamespace(identified_fallacies={"f": {"target_argument_id": "arg_2"}})
    result, _ = jtms_support_selection(
        state, units, 3, [("arg_0", "arg_1")], actionable_targets={"arg_4"}
    )
    assert {u.unit_id for u in result.selected} == {"arg_0", "arg_1", "arg_4"}


def test_shared_endpoint_and_unpositioned_are_seated():
    units = [SelectableUnit(f"arg_{i}", "synthetic") for i in range(5)]
    result, counts = jtms_support_selection(
        None, units, 3, [("arg_2", "arg_3"), ("arg_3", "arg_4")]
    )
    assert {u.unit_id for u in result.selected} == {"arg_2", "arg_3", "arg_4"}
    assert counts["kept"] == 2
    assert counts["omitted_budget"] == 0
    assert result.span is None
