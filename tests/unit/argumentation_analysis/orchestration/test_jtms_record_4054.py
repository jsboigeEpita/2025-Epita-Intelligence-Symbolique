"""JTMS record witnesses: selection stays at ten and misses are visible."""

import asyncio

from argumentation_analysis.orchestration import invoke_callables as ic
from argumentation_analysis.orchestration.selection import SelectableUnit


def test_jtms_record_uses_identifiers_and_counts_misses(monkeypatch):
    units = [
        SelectableUnit(f"arg_{i}", f"Passage number {i} has evidence.")
        for i in range(1, 21)
    ]
    monkeypatch.setattr(ic, "merged_population_units", lambda _: units)

    class State:
        bipolar_results = [{"supports": [["arg_1", "arg_2"], ["arg_1", "arg_20"]]}]
        formal_priority_armed = ""

        def __init__(self):
            self.analysis_coverage = {}

        def record_analysis_coverage(self, name, *args, **kwargs):
            self.analysis_coverage[name] = {"unit_ids": kwargs["unit_ids"]}

        def add_trace_entry(self, **kwargs):
            pass

    state = State()
    result = asyncio.run(
        ic._invoke_jtms(
            "synthetic",
            {
                "_state_object": state,
                "phase_quality_output": {
                    "per_argument_scores": {"argument_1": {"note_finale": 0.99}}
                },
                "phase_hierarchical_fallacy_output": {
                    "fallacies": [
                        {
                            "type": "one",
                            "target_argument_id": "arg_20",
                            "target_argument": "Passage number 1 has evidence.",
                        },
                        {
                            "type": "two",
                            "target_argument_id": "missing",
                            "target_argument": "Passage number 1 has evidence.",
                        },
                        {"type": "three", "target_argument": "Passage number 1"},
                    ]
                },
            },
        )
    )
    coverage = state.analysis_coverage["jtms"]
    ids = coverage["unit_ids"]
    assert len(ids) == 10
    expected = sum(
        a not in ids or b not in ids for a, b in state.bipolar_results[0]["supports"]
    )
    assert expected > 0
    assert coverage["supports_without_seat"] == expected
    assert coverage["unresolved_fallacy_targets"] == 1
    assert coverage["fallacy_targets_without_seat"] == 1
    first = result["beliefs"][
        next(name for name in result["beliefs"] if name.startswith("arg_1:"))
    ]
    assert first["confidence"] == 0.5
    assert first["valid"] is False


def test_full_text_distinguishes_long_passages_with_shared_prefix(monkeypatch):
    from argumentation_analysis.core.shared_state import UnifiedAnalysisState

    prefix = "A shared synthetic passage prefix " * 4
    first_text = prefix + "first ending"
    second_text = prefix + "second ending"
    assert len(first_text) > 80 and first_text[:66] == second_text[:66]
    units = [SelectableUnit("arg_1", first_text), SelectableUnit("arg_2", second_text)]
    monkeypatch.setattr(ic, "merged_population_units", lambda _: units)
    state = UnifiedAnalysisState("synthetic")
    result = asyncio.run(
        ic._invoke_jtms(
            "synthetic",
            {
                "_state_object": state,
                "phase_hierarchical_fallacy_output": {
                    "fallacies": [{"type": "one", "target_argument": second_text}]
                },
            },
        )
    )
    first = next(
        b for name, b in result["beliefs"].items() if name.startswith("arg_1:")
    )
    second = next(
        b for name, b in result["beliefs"].items() if name.startswith("arg_2:")
    )
    assert first["valid"] is True
    assert second["valid"] is False
    assert state.analysis_coverage["jtms"]["unresolved_fallacy_targets"] == 0


def test_text_ambiguity_is_checked_outside_selected_seats(monkeypatch):
    from argumentation_analysis.core.shared_state import UnifiedAnalysisState

    duplicate = "Identical full synthetic passage " * 4
    units = [
        SelectableUnit(f"arg_{i}", duplicate if i in (1, 20) else f"Passage {i}")
        for i in range(1, 21)
    ]
    monkeypatch.setattr(ic, "merged_population_units", lambda _: units)
    state = UnifiedAnalysisState("synthetic")
    result = asyncio.run(
        ic._invoke_jtms(
            "synthetic",
            {
                "_state_object": state,
                "phase_hierarchical_fallacy_output": {
                    "fallacies": [{"type": "one", "target_argument": duplicate}]
                },
            },
        )
    )
    assert "arg_1" in state.analysis_coverage["jtms"]["unit_ids"]
    assert "arg_20" not in state.analysis_coverage["jtms"]["unit_ids"]
    first = next(
        b for name, b in result["beliefs"].items() if name.startswith("arg_1:")
    )
    assert first["valid"] is True
    assert state.analysis_coverage["jtms"]["unresolved_fallacy_targets"] == 1
    assert state.analysis_coverage["jtms"]["fallacy_targets_without_seat"] == 0


def test_coverage_survives_real_state_snapshot(monkeypatch):
    from argumentation_analysis.core.shared_state import UnifiedAnalysisState

    units = [
        SelectableUnit("arg_1", "First complete passage."),
        SelectableUnit("arg_2", "Second complete passage."),
    ]
    monkeypatch.setattr(ic, "merged_population_units", lambda _: units)
    state = UnifiedAnalysisState("synthetic text")
    state.bipolar_results = [{"supports": [["arg_1", "arg_9"]]}]
    result = asyncio.run(
        ic._invoke_jtms(
            "synthetic",
            {
                "_state_object": state,
                "phase_hierarchical_fallacy_output": {
                    "fallacies": [
                        {
                            "type": "one",
                            "target_argument_id": "arg_2",
                            "target_argument": "First complete passage.",
                        }
                    ]
                },
            },
        )
    )
    first = next(
        b for name, b in result["beliefs"].items() if name.startswith("arg_1:")
    )
    second = next(
        b for name, b in result["beliefs"].items() if name.startswith("arg_2:")
    )
    assert first["valid"] is True
    assert second["valid"] is False
    assert state.analysis_coverage["jtms"]["supports_without_seat"] == 1
    assert state.analysis_coverage["jtms"]["unresolved_fallacy_targets"] == 0
    assert (
        state.get_state_snapshot()["analysis_coverage"]["jtms"]["supports_without_seat"]
        == 1
    )
