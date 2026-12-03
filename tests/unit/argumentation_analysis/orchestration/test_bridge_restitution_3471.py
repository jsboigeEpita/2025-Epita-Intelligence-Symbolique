"""The hierarchical planner can request its own restitution phases (#3471)."""

import pytest

from argumentation_analysis.core.capability_registry import (
    CapabilityRegistry,
    ComponentType,
)
from argumentation_analysis.orchestration.hierarchical.hierarchy_bridge import (
    objectives_to_workflow,
)
from argumentation_analysis.orchestration.hierarchical.orchestrator import (
    RESTITUTION_OBJECTIVE,
    HierarchicalOrchestrator,
    run_hierarchical_analysis,
)
from argumentation_analysis.orchestration.state_writers import (
    CAPABILITY_STATE_WRITERS,
)
from argumentation_analysis.orchestration.unified_pipeline import setup_registry

ACTS = ("act1_framing", "act2_narrative", "act3_conclusion")
#: #3815 — the restitution objective now asks for what the acts read, before
#: them. The plan is the four producers then the three acts, in that order.
PRODUCERS = (
    "first_reading",
    "stakes_extraction",
    "historical_context",
    "strategic_read",
)
PLANNED = PRODUCERS + ACTS


def _manager(objectives):
    """A strategic tier that returns exactly the objectives it is given."""

    class Manager:
        def initialize_analysis(self, text):
            return {"objectives": objectives}

        def evaluate_final_results(self, results):
            return {"conclusion": "done"}

    return Manager()


def _recording_registry(calls):
    registry = CapabilityRegistry()
    for capability in PLANNED + ("deep_synthesis",):

        async def invoke(*args, _capability=capability, **kwargs):
            calls.append(_capability)
            return {_capability: _capability}

        registry.register(
            name=capability,
            component_type=ComponentType.SERVICE,
            capabilities=[capability],
            invoke=invoke,
            metadata={},
        )
    return registry


def _phase_capabilities(workflow):
    return [phase.capability for phase in workflow.phases]


def test_restitution_objective_builds_native_ordered_act_phases():
    registry = setup_registry()
    workflow = objectives_to_workflow([dict(RESTITUTION_OBJECTIVE)], registry)
    phases = workflow.phases
    assert [phase.capability for phase in phases] == list(PLANNED)
    assert phases[1].depends_on == [phases[0].name]
    assert phases[2].depends_on == [phases[1].name]
    assert not workflow.metadata["unresolved_capabilities"]
    # The executor writes a phase's output into the state through the table
    # keyed by capability (workflow_dsl.py). An act the table does not know
    # would run and leave the reader with nothing.
    for phase in phases:
        assert phase.capability in CAPABILITY_STATE_WRITERS


async def test_bridge_plans_its_own_acts_without_any_harness_append():
    """The witness #3471 asks for: the plan itself ends with the three acts."""
    calls = []
    result = await HierarchicalOrchestrator(
        _recording_registry(calls),
        _manager([dict(RESTITUTION_OBJECTIVE)]),
    ).analyze("synthetic text")

    assert calls == list(PLANNED)
    assert result["summary"]["completed"] == 7
    assert result["unresolved_capabilities"] == {}


async def test_bridge_witness_detects_removal_of_restitution_mapping(monkeypatch):
    from argumentation_analysis.orchestration.hierarchical.hierarchy_bridge import (
        _OBJECTIVE_CAPABILITY_MAP,
    )

    monkeypatch.delitem(_OBJECTIVE_CAPABILITY_MAP, "restitution")
    with pytest.raises(AssertionError):
        await test_bridge_plans_its_own_acts_without_any_harness_append()


async def test_bridge_persists_ordered_acts_through_real_state_writers():
    from argumentation_analysis.core.shared_state import UnifiedAnalysisState
    from argumentation_analysis.reporting.restitution.pipeline_adapter import (
        build_restitution_acts,
    )

    calls = []
    state = UnifiedAnalysisState("Texte synthétique.")
    result = await HierarchicalOrchestrator(
        _recording_registry(calls), _manager([dict(RESTITUTION_OBJECTIVE)])
    ).analyze("Texte synthétique.", state=state, state_writers=CAPABILITY_STATE_WRITERS)
    assert result["summary"]["completed"] == 7
    assert calls == list(PLANNED)
    acts = build_restitution_acts(state)
    assert [acts.act1_framing, acts.act2_narrative, acts.act3_conclusion] == list(ACTS)


async def test_acts_are_added_only_when_the_caller_asks():
    calls = []
    objectives = [
        {
            "id": "synthesis",
            "description": "Synthèse finale",
            "priority": "high",
        }
    ]

    without = await HierarchicalOrchestrator(
        _recording_registry(calls), _manager(list(objectives))
    ).analyze("synthetic text")
    assert calls == ["deep_synthesis"]
    assert without["summary"]["completed"] == 1

    calls.clear()
    with_acts = await HierarchicalOrchestrator(
        _recording_registry(calls), _manager(list(objectives))
    ).analyze("synthetic text", include_restitution=True)
    assert calls == ["deep_synthesis", *PLANNED]
    assert with_acts["summary"]["completed"] == 8


async def test_explicit_restitution_objective_is_not_added_twice():
    calls = []
    result = await HierarchicalOrchestrator(
        _recording_registry(calls), _manager([dict(RESTITUTION_OBJECTIVE)])
    ).analyze("synthetic text", include_restitution=True)
    assert calls == list(PLANNED)
    assert result["summary"]["completed"] == 7


async def test_injected_objective_avoids_existing_identifier():
    calls = []
    captured = {}
    manager = _manager(
        [{"id": "restitution", "description": "synthèse", "priority": "high"}]
    )
    manager.evaluate_final_results = lambda results: captured.update(results) or {}
    result = await HierarchicalOrchestrator(
        _recording_registry(calls), manager
    ).analyze("synthetic text", include_restitution=True)
    ids = [obj["id"] for obj in result["objectives"]]
    assert len(set(ids)) == 2
    assert len(captured) == 2
    assert calls == ["deep_synthesis", *PLANNED]


async def test_evaluation_assigns_only_phases_of_each_objective():
    calls = []
    captured = {}
    manager = _manager([{"id": "act1", "description": "synthèse", "priority": "high"}])
    manager.evaluate_final_results = lambda results: captured.update(results) or {}
    await HierarchicalOrchestrator(_recording_registry(calls), manager).analyze(
        "synthetic text", include_restitution=True
    )
    assert list(captured["act1"]["phases"]) == ["phase_act1_deep_synthesis"]
    assert len(captured["restitution"]["phases"]) == 7


def test_opt_in_flag_adds_the_objective_after_the_strategic_ones():
    objectives = [
        {"id": "synthesis", "description": "Synthèse finale", "priority": "high"}
    ]
    workflow = objectives_to_workflow(
        [*objectives, dict(RESTITUTION_OBJECTIVE)], setup_registry()
    )
    assert _phase_capabilities(workflow) == ["deep_synthesis", *PLANNED]


async def test_generic_delegation_does_not_dispatch_a_restitution_act():
    from argumentation_analysis.orchestration.hierarchical.delegation_orchestrator import (
        make_registry_operational_executor,
    )

    calls = []
    execute = make_registry_operational_executor(_recording_registry(calls))
    result = await execute(
        {"strategic_objective_description": "Produire la restitution"}
    )
    assert calls == []
    assert result["status"] == "failed"
    assert result["reason"] == "no_provider_for_required_capabilities"


async def test_delegation_mode_rejects_the_restitution_request():
    with pytest.raises(ValueError, match="cannot plan the restitution acts"):
        await run_hierarchical_analysis(
            "synthetic text",
            mode="delegation",
            include_restitution=True,
        )
