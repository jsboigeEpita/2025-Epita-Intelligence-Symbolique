"""#4267 question 4 — the cause left by a first rendering goes with the report it named.

When the argument map's render replaces the report, a ``restitution_report_cause``
left by the first rendering described a report that no longer exists. The same
rule holds on both engines: the pipeline and the conversational one. A reading
that fails keeps the ordinary report *and* its cause (the map never costs the
report).

Seat-free: readers are in-process functions, the model is never called.
"""

from __future__ import annotations

import asyncio
from typing import Any, Dict

import pytest

from argumentation_analysis.core.capability_registry import CapabilityRegistry
from argumentation_analysis.core.shared_state import UnifiedAnalysisState
from argumentation_analysis.orchestration.conversational_orchestrator import (
    _add_conversational_argument_map,
)
from argumentation_analysis.orchestration.unified_pipeline import run_unified_analysis
from argumentation_analysis.orchestration.workflow_dsl import WorkflowBuilder
from argumentation_analysis.reporting.restitution import (
    pipeline_adapter,
    reference_reading,
)
from argumentation_analysis.reporting.restitution.pipeline_adapter import (
    render_spectacular_restitution,
)

DOCUMENT = "Alpha grows slowly. " * 4 + "Beta needs sunlight. " * 4


def _reader(prompt: str) -> Dict[str, Any]:
    sentences = ["Alpha grows slowly.", "Beta needs sunlight."]
    if "<document>" in prompt:
        sentences = sentences[:1]
    return {
        "these_d_ensemble": "Both plants need care.",
        "mouvements": [
            {
                "debut": sentence,
                "citation": sentence,
                "fait": "Présente une plante.",
                "these": None,
                "raisons": [],
            }
            for sentence in sentences
        ],
    }


def _state() -> UnifiedAnalysisState:
    state = UnifiedAnalysisState(DOCUMENT)
    state.act1_framing = "First act."
    state.act2_narrative = "Second act."
    state.act3_conclusion = "Third act."
    return state


def test_the_pipeline_drops_the_first_cause_when_the_map_rewrites_the_report(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv(reference_reading.ARGUMENT_MAP_ENV_VAR, raising=False)
    real = render_spectacular_restitution
    calls = {"n": 0}

    def first_fails(*args: Any, **kwargs: Any) -> Any:
        calls["n"] += 1
        if calls["n"] == 1:
            raise ValueError("the state cannot be read")
        return real(*args, **kwargs)

    monkeypatch.setattr(pipeline_adapter, "render_spectacular_restitution", first_fails)
    state = _state()
    workflow = (
        WorkflowBuilder("test")
        .add_phase("missing", capability="not_registered", optional=True)
        .build()
    )
    result = asyncio.run(
        run_unified_analysis(
            DOCUMENT,
            registry=CapabilityRegistry(),
            custom_workflow=workflow,
            state=state,
            render_restitution=True,
            context={"argument_map_reader": _reader},
        )
    )
    assert calls["n"] == 2
    assert result["argument_map_status"] == "completed"
    assert result["restitution_report"] is not None
    assert "restitution_report_cause" not in result


def test_the_pipeline_keeps_the_cause_when_the_map_render_fails_too(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv(reference_reading.ARGUMENT_MAP_ENV_VAR, raising=False)
    monkeypatch.setattr(
        pipeline_adapter,
        "render_spectacular_restitution",
        lambda *a, **k: (_ for _ in ()).throw(ValueError("no report")),
    )
    state = _state()
    workflow = (
        WorkflowBuilder("test")
        .add_phase("missing", capability="not_registered", optional=True)
        .build()
    )
    result = asyncio.run(
        run_unified_analysis(
            DOCUMENT,
            registry=CapabilityRegistry(),
            custom_workflow=workflow,
            state=state,
            render_restitution=True,
            context={"argument_map_reader": _reader},
        )
    )
    assert result["argument_map_status"] == "failed"
    assert result["argument_map_cause"] == "ValueError"
    assert result["restitution_report"] is None
    assert result["restitution_report_cause"] == "ValueError"


def test_the_pipeline_keeps_the_cause_when_the_map_read_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv(reference_reading.ARGUMENT_MAP_ENV_VAR, raising=False)
    calls = {"n": 0}
    real = render_spectacular_restitution

    def first_fails(*args: Any, **kwargs: Any) -> Any:
        calls["n"] += 1
        if calls["n"] == 1:
            raise ValueError("the state cannot be read")
        return real(*args, **kwargs)

    monkeypatch.setattr(pipeline_adapter, "render_spectacular_restitution", first_fails)

    def refuses(prompt: str) -> Any:
        raise RuntimeError("refused")

    state = _state()
    workflow = (
        WorkflowBuilder("test")
        .add_phase("missing", capability="not_registered", optional=True)
        .build()
    )
    result = asyncio.run(
        run_unified_analysis(
            DOCUMENT,
            registry=CapabilityRegistry(),
            custom_workflow=workflow,
            state=state,
            render_restitution=True,
            context={"argument_map_reader": refuses},
        )
    )
    assert result["argument_map_status"] == "failed"
    assert "argument_map_reading" not in result
    assert result["restitution_report"] is None
    assert result["restitution_report_cause"] == "ValueError"


@pytest.mark.asyncio
async def test_the_conversation_drops_the_first_cause_when_the_map_rewrites() -> None:
    state = _state()
    result: Dict[str, Any] = {
        "restitution_report": render_spectacular_restitution(state),
        "restitution_report_cause": "ValueError",
    }
    original = result["restitution_report"]
    await _add_conversational_argument_map(result, state, _reader)
    assert result["restitution_report"] is not original
    assert "mouvement par mouvement" in result["restitution_report"].markdown
    assert "restitution_report_cause" not in result


@pytest.mark.asyncio
async def test_the_conversation_keeps_the_cause_when_the_map_read_fails() -> None:
    state = _state()
    result: Dict[str, Any] = {
        "restitution_report": render_spectacular_restitution(state),
        "restitution_report_cause": "ValueError",
    }
    original = result["restitution_report"]

    def refuses(prompt: str) -> Any:
        raise RuntimeError("refused")

    await _add_conversational_argument_map(result, state, refuses)
    assert result["restitution_report"] is original
    assert result["restitution_report_cause"] == "ValueError"
    assert result["argument_map_status"] == "failed"
