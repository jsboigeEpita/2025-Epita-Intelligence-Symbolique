"""#4237 — a capability the bridge asks for must have a state writer.

The bridge mode of the hierarchical orchestration runs its phases through
``WorkflowExecutor``. A phase's output reaches the analysis only through the
state writer its capability names in ``CAPABILITY_STATE_WRITERS``: the acts
read the shared state, never the phase output.

Measured on the d6 pass of #3378 item 328 (four engines, local model, 0 $):
the bridge's fallacy phase ran 795 s of 2 198 s, spent 85 % of the prompt
tokens, and its trace said "17 sophismes détectés" — while
``state.identified_fallacies`` stayed empty and Act III said the document had
no weak point. The phase had produced its result; nothing had written it.

The cause: ``_OBJECTIVE_CAPABILITY_MAP`` asked ``fallacy_detection``, an alias
TWO providers answer with TWO output shapes (the hierarchical taxonomy descent
returns ``{"fallacies": [...]}``, the self-hosted Camembert adapter returns
``{"detected_fallacies": {...}}``), so no state writer can be keyed on it. The
provider the phase actually ran was the hierarchical one — the provider whose
output ``_write_hierarchical_fallacy_to_state`` reads — under a name that
writer is not keyed on.

The repair names the producer: the bridge asks for
``hierarchical_fallacy_detection``, the name the standard workflows already
request, which has one provider, one output shape and one writer.

The guard below is the preventive half: a capability the bridge can ask for
must have a state writer, or the act reads an empty axis. The witness is the
positive half: a bridge run leaves the fallacies in the state the acts read.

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
    _OBJECTIVE_CAPABILITY_MAP,
)
from argumentation_analysis.orchestration.hierarchical.orchestrator import (
    HierarchicalOrchestrator,
)
from argumentation_analysis.orchestration.state_writers import (
    CAPABILITY_STATE_WRITERS,
)
from argumentation_analysis.orchestration.unified_pipeline import setup_registry
from argumentation_analysis.reporting.restitution.act3_conclusion_plugin import (
    build_act3_evidence,
)

#: The keywords the strategic fallback objective uses to ask for the fallacies
#: ("Détecter les sophismes" — ``strategic/manager.py::_fallback_objectives``).
FALLACY_KEYWORDS = ("détecter", "sophisme")

#: The producer the bridge must name: one provider, one output shape, one
#: writer (``_write_hierarchical_fallacy_to_state`` reads ``output["fallacies"]``).
FALLACY_PRODUCER = "hierarchical_fallacy_detector"

SYNTHETIC_ARGUMENT = "L'argument synthétique."
SYNTHETIC_FALLACY = {
    "type": "pente-glissante",
    "explanation": "Le texte conclut sans soutien.",
    "family": "fallacy",
}


# =============================================================================
# Guard — every capability the bridge asks for has a state writer
# =============================================================================


def test_every_capability_the_bridge_asks_for_has_a_state_writer():
    """The preventive half of the DoD.

    A capability of ``_OBJECTIVE_CAPABILITY_MAP`` without a writer runs, costs
    its tokens, and leaves nothing: the act then reads an empty axis and says
    the document has no weak point.
    """
    asked = {cap for caps in _OBJECTIVE_CAPABILITY_MAP.values() for cap in caps}
    assert asked, "an empty map would pass this guard without checking anything"

    without = sorted(asked - set(CAPABILITY_STATE_WRITERS))
    assert without == [], (
        "the bridge asks for capabilities no state writer answers: "
        f"{without} — their output would leave the state and the acts would "
        "read an empty axis"
    )


def test_the_fallacy_objective_asks_a_capability_with_one_producer():
    """The name must name ONE producer.

    Two producers under one name means two output shapes, and a writer keyed
    on that name can only honour one of them — the other dies silently.
    """
    registry = setup_registry()
    for keyword in FALLACY_KEYWORDS:
        capabilities = _OBJECTIVE_CAPABILITY_MAP[keyword]
        assert capabilities, f"the keyword '{keyword}' asks for nothing"
        for capability in capabilities:
            providers = registry.find_for_capability(capability)
            assert providers, f"no provider serves '{capability}'"
            names = [provider.name for provider in providers]
            assert names == [FALLACY_PRODUCER], (
                f"'{capability}' is served by {names}: two producers under one "
                "name means two output shapes, and only one of them could be "
                "written"
            )


def test_the_fallacy_capability_has_a_state_writer():
    """The writer the acts' axis needs, keyed on the capability the bridge asks."""
    asked = {
        capability
        for keyword in FALLACY_KEYWORDS
        for capability in _OBJECTIVE_CAPABILITY_MAP[keyword]
    }
    assert asked <= set(CAPABILITY_STATE_WRITERS)


# =============================================================================
# Witness — a bridge run leaves the fallacies in the state the acts read
# =============================================================================


def _registry_recording(calls):
    """A registry serving the capabilities the fallback objectives ask for."""
    registry = CapabilityRegistry()

    async def _extract(text, ctx):
        calls.append("fact_extraction")
        return {
            "arguments": [
                {"text": SYNTHETIC_ARGUMENT, "source_quote": SYNTHETIC_ARGUMENT}
            ],
            "claims": [],
        }

    async def _fallacies(text, ctx):
        calls.append("hierarchical_fallacy_detection")
        # The provider grounds its findings on the arguments it received.
        state = ctx.get("_state_object") or ctx.get("unified_state")
        argument_ids = list(getattr(state, "identified_arguments", {}) or {})
        finding = dict(SYNTHETIC_FALLACY)
        if argument_ids:
            finding["target_argument_id"] = argument_ids[0]
        return {"fallacies": [finding], "exploration_method": "stub"}

    async def _empty(text, ctx):
        calls.append("other")
        return {}

    registry.register(
        name="stub_extractor",
        component_type=ComponentType.SERVICE,
        capabilities=["fact_extraction"],
        invoke=_extract,
        metadata={},
    )
    registry.register(
        name=FALLACY_PRODUCER,
        component_type=ComponentType.SERVICE,
        capabilities=["hierarchical_fallacy_detection"],
        invoke=_fallacies,
        metadata={},
    )
    for capability in ("fol_reasoning", "propositional_logic", "argument_quality"):
        registry.register(
            name=f"stub_{capability}",
            component_type=ComponentType.SERVICE,
            capabilities=[capability],
            invoke=_empty,
            metadata={},
        )
    return registry


@pytest.mark.asyncio
async def test_a_bridge_run_leaves_the_fallacies_the_acts_read():
    """The positive half of the DoD, on the measured path.

    The strategic tier falls back to its four degraded objectives (no kernel),
    the second one asks for the fallacies, and the acts read the state the
    writer filled. Before the repair the fallacies stopped at the phase.
    """
    state = UnifiedAnalysisState("Texte synthétique.")
    calls = []

    result = await HierarchicalOrchestrator(_registry_recording(calls)).analyze(
        "Texte synthétique.",
        state=state,
        state_writers=CAPABILITY_STATE_WRITERS,
    )

    assert "hierarchical_fallacy_detection" in calls, (
        "the bridge never ran the fallacy producer: the objective asked for a "
        f"capability no provider serves (calls: {calls})"
    )
    assert (
        state.identified_fallacies
    ), "the fallacies never reached the state the acts read"
    types = {record.get("type") for record in state.identified_fallacies.values()}
    assert SYNTHETIC_FALLACY["type"] in types

    evidence = build_act3_evidence(state)
    assert evidence.fallacies_total == 1, (
        "Act III reads the state's fallacies: an empty axis is what the "
        "measured run rendered"
    )
    assert result["summary"]["completed"] >= 1
