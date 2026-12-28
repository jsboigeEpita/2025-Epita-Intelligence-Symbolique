"""#4237 — a phase that completes with no writer says so.

A phase's result reaches the analysis through the state writer its capability
names in ``CAPABILITY_STATE_WRITERS``. The executor called the writer only when
the capability was in the table — and a capability that was not stayed silent:
the phase had run, had spent its budget, had produced a result, and nothing
said that the result would never be read.

Measured on the bridge's fallacy phase (d6 of #3378): 795 s of 2 198 s, 85 %
of the prompt tokens, "17 sophismes détectés" in the trace — and
``state.identified_fallacies`` empty, so Act III said the document had no weak
point. No line anywhere said why.

The signal is a warning that NAMES the phase and the capability, plus a named
entry in the context the checkpoint callback receives (the batch runs' record).

Hermetic: stub providers, the real executor, no LLM, no JVM, no network.
"""

from __future__ import annotations

import logging
from types import SimpleNamespace
from typing import Any, Dict, List, Optional

import pytest

from argumentation_analysis.core.shared_state import UnifiedAnalysisState
from argumentation_analysis.orchestration.state_writers import (
    CAPABILITY_STATE_WRITERS,
)
from argumentation_analysis.orchestration.workflow_dsl import (
    WorkflowBuilder,
    WorkflowExecutor,
)

#: A capability no state writer answers — the measured shape of the defect.
UNWRITTEN_CAPABILITY = "a_capability_nobody_writes"

#: A capability the table answers — the control.
WRITTEN_CAPABILITY = "fact_extraction"


def _registry_with(capability: str) -> Any:
    """A one-provider registry whose provider's invoke returns a result."""

    async def _invoke(_input: Any, _ctx: Dict[str, Any]) -> Any:
        return {"produced": True, "capability": capability}

    provider = SimpleNamespace(name="stub", invoke=_invoke)
    return SimpleNamespace(find_for_capability=lambda _cap: [provider])


async def _run(
    capability: str,
    state_writers: Optional[Dict[str, Any]],
) -> Any:
    workflow = (
        WorkflowBuilder("w4237")
        .add_phase("the_phase", capability=capability, optional=True)
        .build()
    )
    executor = WorkflowExecutor(registry=_registry_with(capability))
    state = UnifiedAnalysisState("texte synthétique")
    contexts: List[Dict[str, Any]] = []
    await executor.execute(
        workflow,
        "texte synthétique",
        state=state,
        state_writers=state_writers,
        checkpoint_callback=lambda _results, ctx: contexts.append(dict(ctx)),
    )
    return state, contexts


# =============================================================================
# Defect witness — the completed phase without a writer says so
# =============================================================================


@pytest.mark.asyncio
async def test_a_completed_phase_without_a_writer_is_named(caplog):
    """The drop must be said, by name: the phase and the capability."""
    assert UNWRITTEN_CAPABILITY not in CAPABILITY_STATE_WRITERS

    with caplog.at_level(logging.WARNING):
        await _run(UNWRITTEN_CAPABILITY, CAPABILITY_STATE_WRITERS)

    said = [
        record
        for record in caplog.records
        if record.levelno >= logging.WARNING
        and UNWRITTEN_CAPABILITY in record.getMessage()
    ]
    assert said, (
        "the phase completed and nothing said its result would never reach " "the state"
    )
    assert "the_phase" in said[0].getMessage()


@pytest.mark.asyncio
async def test_the_run_record_names_the_phase_without_a_writer():
    """The batch runs' record (the context the checkpoint callback receives)
    carries the same fact, so a reader of the record does not have to have
    been watching the logs."""
    _state, contexts = await _run(UNWRITTEN_CAPABILITY, CAPABILITY_STATE_WRITERS)

    assert contexts, "the checkpoint callback received no context"
    entries = contexts[-1].get("phases_without_state_writer") or []
    assert entries == [
        {"phase": "the_phase", "capability": UNWRITTEN_CAPABILITY}
    ], "the run record does not name the phase whose result was dropped"


# =============================================================================
# Controls — the signal is not fired where there is nothing to say
# =============================================================================


@pytest.mark.asyncio
async def test_a_phase_with_a_writer_is_not_named(caplog):
    """The written phase stays silent: the signal must not become noise."""
    assert WRITTEN_CAPABILITY in CAPABILITY_STATE_WRITERS

    with caplog.at_level(logging.WARNING):
        _state, contexts = await _run(WRITTEN_CAPABILITY, CAPABILITY_STATE_WRITERS)

    said = [
        record
        for record in caplog.records
        if record.levelno >= logging.WARNING
        and "no state writer" in record.getMessage()
    ]
    assert not said, "a phase whose result WAS written was named as dropped"
    assert not contexts[-1].get("phases_without_state_writer")


@pytest.mark.asyncio
async def test_a_run_without_writers_is_not_named(caplog):
    """The caller that asks for no writer at all asked for no write: the
    executor does not report what was never expected."""
    with caplog.at_level(logging.WARNING):
        _state, contexts = await _run(UNWRITTEN_CAPABILITY, None)

    said = [
        record
        for record in caplog.records
        if record.levelno >= logging.WARNING
        and "no state writer" in record.getMessage()
    ]
    assert not said, "a run without writers was told a phase had no writer"
    assert not contexts[-1].get("phases_without_state_writer")
