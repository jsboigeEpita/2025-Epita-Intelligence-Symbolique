"""#4419 — les lecteurs d'un saut déclaré : la cause est un code, jamais un texte.

Une callable qui n'a pas fait son travail le dit dans sa sortie
(``{"status": "skipped: <cause>", "reason": <son message>}``). Le message du
fournisseur peut porter une adresse, une clé ou une empreinte : ce qui est
gardé — par le résultat de la phase, par le record du workflow, par la
réponse des routes, par l'état — est le CODE de la liste fermée, jamais le
texte. Une liste de motifs interdits manque toujours un cas ; une liste de
codes autorisés ne peut pas en manquer un.

Et le mode hiérarchique ne perd plus la sortie d'un saut déclaré : il la
remettait à une phase completed, et rien.
"""

from __future__ import annotations

from typing import Any, Dict, List

from argumentation_analysis.core.capability_registry import (
    CapabilityRegistry,
    ComponentType,
)
from argumentation_analysis.core.shared_state import UnifiedAnalysisState
from argumentation_analysis.orchestration.hierarchical.orchestrator import (
    RESTITUTION_OBJECTIVE,
    HierarchicalOrchestrator,
)
from argumentation_analysis.orchestration.state_writers import (
    CAPABILITY_STATE_WRITERS,
)
from argumentation_analysis.orchestration.workflow_dsl import (
    PhaseStatus,
    WorkflowBuilder,
    WorkflowExecutor,
)

#: A refusal carrying an invented address and an invented key.
_ADDRESS = "http://provider.invalid/v1/embeddings"
_KEY = "sk-witness0123456789"


async def _refused(text, ctx):
    return {
        "status": "skipped: embedding_failed",
        "reason": f"ConnectionError: refused by {_ADDRESS} (api_key={_KEY})",
    }


def _lens_workflow():
    return (
        WorkflowBuilder("witness")
        .add_phase("lens", capability="semantic_indexing")
        .build()
    )


def _registry(capability, invoke):
    registry = CapabilityRegistry()
    registry.register(
        "stub", ComponentType.AGENT, capabilities=[capability], invoke=invoke
    )
    return registry


async def test_neither_the_address_nor_the_key_reaches_the_four_places() -> None:
    """Les quatre endroits qui gardent la cause : le résultat de la phase, le
    record du workflow, la ligne et le contexte des routes, l'état."""
    from api.agent_routes import _phase_context, _phase_line

    state = UnifiedAnalysisState(initial_text="un texte")
    results = await WorkflowExecutor(_registry("semantic_indexing", _refused)).execute(
        _lens_workflow(),
        "un texte",
        state=state,
        state_writers=CAPABILITY_STATE_WRITERS,
    )

    lens = results["lens"]
    record = state.workflow_results["witness"]
    context = _phase_context(results)

    places = [
        lens.error or "",
        record["phase_errors"]["lens"],
        _phase_line(lens),
        str(context["phase_errors"]),
        str(context["phases"]),
        str(state.semantic_index_status),
    ]
    for place in places:
        assert "provider.invalid" not in place, place
        assert "sk-witness" not in place, place
        assert "http://" not in place, place
    # the cause is the code, and it is there
    assert lens.error == "embedding_failed"
    assert state.semantic_index_status == {
        "status": "skipped",
        "cause": "embedding_failed",
    }


# --- the hierarchical mode hands over the output of a declared skip ---


def _manager(objectives):
    class Manager:
        def initialize_analysis(self, text):
            return {"objectives": objectives}

        def evaluate_final_results(self, results):
            return {"conclusion": "done"}

    return Manager()


_OUTPUTS: Dict[str, Dict[str, Any]] = {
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

#: The phase that declares it had nothing to do.
_DECLARING = "act2_narrative"


def _registry_with_one_skip() -> CapabilityRegistry:
    registry = CapabilityRegistry()
    for capability, output in _OUTPUTS.items():
        if capability == _DECLARING:

            async def invoke(text, ctx, _capability=capability):
                return {
                    "status": "skipped: no_arguments_upstream",
                    "reason": "the extraction found no argument for this act",
                }

        else:

            async def invoke(text, ctx, _capability=capability):
                return dict(_OUTPUTS[_capability])

        registry.register(
            name=capability,
            component_type=ComponentType.SERVICE,
            capabilities=[capability],
            invoke=invoke,
            metadata={},
        )
    return registry


async def test_the_hierarchical_mode_hands_over_the_output_of_a_declared_skip() -> None:
    result = await HierarchicalOrchestrator(
        _registry_with_one_skip(), _manager([dict(RESTITUTION_OBJECTIVE)])
    ).analyze(
        "Texte synthétique.",
        state=UnifiedAnalysisState("Texte synthétique."),
        state_writers=CAPABILITY_STATE_WRITERS,
    )
    phases = result["phase_results"]
    skipped: List[str] = [
        name for name, pr in phases.items() if pr["status"] == "skipped"
    ]
    assert skipped, "the declared skip is not a skipped phase any more"
    for name in skipped:
        assert phases[name]["output"] is not None, (
            "a declared skip hands its output over: it is where the callable "
            "said what it did not do"
        )
