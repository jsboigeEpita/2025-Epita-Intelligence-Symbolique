"""#3814 — a phase skipped by an upstream FAILURE is not "classified the document".

`WorkflowExecutor` partitions a phase's terminal dependencies into ``failed`` and
``succeeded`` (``status != FAILED``). A dependency that was itself SKIPPED is
terminal and not FAILED, so it lands in ``succeeded`` and its descendants report

    Skipped: non-argumentative input — <dep> classified the document (#1909)

although that phase classified nothing: it was skipped one level above. Read
from the log, a failed extraction becomes "non-argumentative document".

Measured instance (free bridge preflight, one panel document, stub LLM): phase 1
failed (`llm_no-json-object`), and the three act phases plus FOL, propositional
logic and argument quality each named the phase before them as a classifier.

The fix partitions on the three terminal statuses: the #1909 wording is kept for
a terminal COMPLETED dependency only (the valid stop), the #2095 shield branch is
untouched, and a chain blocked by a failed or skipped dependency names the chain.

All fixtures are synthetic (privacy HARD). Providers are stubbed at the registry
level — zero network, zero LLM, zero JVM.
"""

from __future__ import annotations

import pytest

from argumentation_analysis.core.capability_registry import CapabilityRegistry
from argumentation_analysis.orchestration.workflow_dsl import (
    PhaseStatus,
    WorkflowBuilder,
    WorkflowExecutor,
)


def _registry(outputs):
    """A registry whose capabilities return the outputs it is given."""

    def _make(capability):
        async def invoke(text, context):
            return dict(outputs[capability])

        return invoke

    registry = CapabilityRegistry()
    for capability in outputs:
        registry.register_agent(
            name=f"synthetic_{capability}",
            agent_class=type("P", (), {}),
            capabilities=[capability],
            invoke=_make(capability),
        )
    return registry


FAILED_EXTRACTION = {
    "arguments": [],
    "claims": ["diagnostic claim"],
    "fallacies": [],
    "summary": "",
    "claim_count": 1,
    "argument_count": 0,
    "extraction_method": "heuristic",
    "extraction_status": "failed:synthetic-auth-error",
}

NON_ARGUMENTATIVE_EXTRACTION = {
    "arguments": [],
    "claims": ["Le secretariat a verifie le quorum."],
    "fallacies": [],
    "summary": "Proces-verbal administratif.",
    "claim_count": 1,
    "argument_count": 0,
    "extraction_method": "llm",
    "extraction_status": "ok",
}

SUBSTANTIVE = {"score": 0.5}


def _chain():
    return (
        WorkflowBuilder("skipped_chain_3814")
        .add_phase("a_extract", capability="fact_extraction")
        .add_phase("b_quality", capability="argument_quality", depends_on=["a_extract"])
        .add_phase(
            "c_counter",
            capability="counter_argument_generation",
            depends_on=["b_quality"],
        )
        .build()
    )


@pytest.mark.asyncio
async def test_a_failed_extraction_does_not_become_a_classification_two_levels_down():
    """DoD: C, two levels under a FAILED A, names the blocked chain and never
    says "classified the document" — the wording that belongs to the #1909
    stop alone."""
    registry = _registry(
        {
            "fact_extraction": FAILED_EXTRACTION,
            "argument_quality": SUBSTANTIVE,
            "counter_argument_generation": SUBSTANTIVE,
        }
    )
    results = await WorkflowExecutor(registry).execute(_chain(), input_data="synthetic")

    assert results["a_extract"].status == PhaseStatus.FAILED
    assert results["a_extract"].terminal is True

    assert results["b_quality"].status == PhaseStatus.SKIPPED
    assert "Blocked by terminal dependency" in (results["b_quality"].error or "")

    assert results["c_counter"].status == PhaseStatus.SKIPPED
    reason = results["c_counter"].error or ""
    assert "classified the document" not in reason, (
        "the phase named here was skipped, not a classifier: naming the wrong "
        "reason is the defect #2095 already refused one status over"
    )
    assert "Blocked by terminal dependency" in reason, (
        "the reason must name the blocked chain so the log tells a failed "
        "extraction from a non-argumentative document"
    )


@pytest.mark.asyncio
async def test_the_valid_1909_stop_keeps_its_wording():
    """The other side of the same branch: a terminal COMPLETED classifier still
    gives the "non-argumentative input" wording, one level and two levels down."""
    registry = _registry(
        {
            "fact_extraction": NON_ARGUMENTATIVE_EXTRACTION,
            "argument_quality": SUBSTANTIVE,
            "counter_argument_generation": SUBSTANTIVE,
        }
    )
    results = await WorkflowExecutor(registry).execute(_chain(), input_data="synthetic")

    assert results["a_extract"].status == PhaseStatus.COMPLETED
    assert results["a_extract"].terminal is True
    assert "non-argumentative input" in (results["b_quality"].error or "")
    # Two levels down the terminal dependency is B, a SKIPPED phase: the chain
    # wording names it, and no phase claims a classification that never happened.
    reason = results["c_counter"].error or ""
    assert "classified the document" not in reason
    assert "Blocked by terminal dependency" in reason
