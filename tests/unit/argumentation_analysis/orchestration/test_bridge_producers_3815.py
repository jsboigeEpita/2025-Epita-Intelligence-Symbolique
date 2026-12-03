"""#3815 — the bridge's acts receive the producers they read, before Act I.

After #3626 the bridge's DAG carries the three restitution acts and they run.
Nothing produces what they read: ``_OBJECTIVE_CAPABILITY_MAP`` is the only route
from a strategic objective to a capability, and none of its keywords mapped to
``strategic_read``, ``historical_context``, ``stakes_extraction`` or
``first_reading``. So no objective could ask for them, and the measured bridge
run (free preflight, stub LLM, one panel document) left
``state.strategic_read.status`` at its ``no_llm`` default and
``stakes_and_stakeholders`` empty — Act I rendered degraded on every document,
whatever the model.

The fix requests the four producers from the restitution objective itself, ahead
of the acts; ``objectives_to_workflow`` chains each phase on the previous one, so
they run before Act I. The order mirrors the standard workflows
(``argumentation_analysis/orchestration/workflows.py``): ``first_reading`` is the
whole-document read at L0, the stakes come after the argument work, the historian
needs only the extraction, and the strategist reads the stakes — then the acts.

Stub route only: the providers are recorded at the registry level, the real
state writers persist their outputs. No LLM, no JVM, no network; the text is
synthetic (privacy HARD).
"""

from __future__ import annotations

import pytest

from argumentation_analysis.core.capability_registry import (
    CapabilityRegistry,
    ComponentType,
)
from argumentation_analysis.core.shared_state import UnifiedAnalysisState
from argumentation_analysis.orchestration.hierarchical.hierarchy_bridge import (
    objectives_to_workflow,
)
from argumentation_analysis.orchestration.hierarchical.orchestrator import (
    RESTITUTION_OBJECTIVE,
    HierarchicalOrchestrator,
)
from argumentation_analysis.orchestration.state_writers import (
    CAPABILITY_STATE_WRITERS,
)
from argumentation_analysis.orchestration.unified_pipeline import setup_registry

PRODUCERS = (
    "first_reading",
    "stakes_extraction",
    "historical_context",
    "strategic_read",
)
ACTS = ("act1_framing", "act2_narrative", "act3_conclusion")
EXPECTED = PRODUCERS + ACTS

#: What each stub returns: the shape its real writer persists.
OUTPUTS = {
    "first_reading": {"moves": [], "read_scope": {}, "status": "ok"},
    "stakes_extraction": {
        "stakes": ["synthetic stake"],
        "stakeholders": ["synthetic actor"],
        "rhetorical_register": "",
        "discursive_arena": "",
    },
    "historical_context": {"situation": "Synthetic situation.", "status": "ok"},
    "strategic_read": {
        "players": ["synthetic actor"],
        "options": ["synthetic option"],
        "preferences": {},
        "reading": "Synthetic strategic read.",
        "game": {},
        "status": "ok",
    },
    "act1_framing": {"act1_framing": "Acte I synthétique."},
    "act2_narrative": {"act2_narrative": "Acte II synthétique."},
    "act3_conclusion": {"act3_conclusion": "Acte III synthétique."},
}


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
    for capability in EXPECTED:

        async def invoke(*args, _capability=capability, **kwargs):
            calls.append(_capability)
            return dict(OUTPUTS[_capability])

        registry.register(
            name=capability,
            component_type=ComponentType.SERVICE,
            capabilities=[capability],
            invoke=invoke,
            metadata={},
        )
    return registry


def test_the_restitution_objective_requests_its_producers_before_act_one():
    """The plan resolves to the four producers, then the three acts, chained."""
    registry = setup_registry()
    workflow = objectives_to_workflow([dict(RESTITUTION_OBJECTIVE)], registry)

    phases = workflow.phases
    assert [phase.capability for phase in phases] == list(EXPECTED)
    for previous, phase in zip(phases, phases[1:]):
        assert phase.depends_on == [previous.name]
    assert not workflow.metadata["unresolved_capabilities"]


@pytest.mark.asyncio
async def test_a_bridge_run_leaves_the_state_the_acts_read_non_empty():
    """The witness #3815 asks for: after a bridge run, the strategist read is not
    the constructor default any more and the stakes are not empty."""
    state = UnifiedAnalysisState("Texte synthétique.")
    calls = []

    result = await HierarchicalOrchestrator(
        _recording_registry(calls), _manager([dict(RESTITUTION_OBJECTIVE)])
    ).analyze(
        "Texte synthétique.",
        state=state,
        state_writers=CAPABILITY_STATE_WRITERS,
    )

    assert calls == list(EXPECTED)
    assert calls.index("first_reading") < calls.index("act1_framing"), (
        "the acts read the producers' state: running them after Act I would "
        "leave the act phases with the previous run's default"
    )
    assert result["summary"]["completed"] == len(EXPECTED)
    assert all(
        phase in CAPABILITY_STATE_WRITERS for phase in EXPECTED
    ), "a phase the writer table does not know would run and leave nothing"

    assert state.strategic_read["status"] != "no_llm"
    # Act I reads the stakes: empty here means the producer did not run before it.
    assert state.stakes_and_stakeholders["stakes"]
    assert state.defining_moves["status"] != "no_llm"
