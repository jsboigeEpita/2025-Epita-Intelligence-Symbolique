"""The conversational report uses the pipeline's argument-map reader (#4265)."""

import threading
import time
from unittest.mock import AsyncMock, Mock

import pytest

from argumentation_analysis.core.shared_state import UnifiedAnalysisState
from argumentation_analysis.orchestration import invoke_callables
from argumentation_analysis.orchestration.conversational_orchestrator import (
    _add_conversational_argument_map,
    run_conversational_analysis,
)
from argumentation_analysis.reporting.restitution.pipeline_adapter import (
    render_spectacular_restitution,
)
from argumentation_analysis.reporting.restitution.reference_reading import (
    ARGUMENT_MAP_ENV_VAR,
)

DOCUMENT = "Alpha grows slowly. " * 4 + "Beta needs sunlight. " * 4
HEADING = "## Le document, mouvement par mouvement"


def _state_and_result():
    state = UnifiedAnalysisState(DOCUMENT)
    state.act1_framing = "First act."
    state.act2_narrative = "Second act."
    state.act3_conclusion = "Third act."
    return state, {"restitution_report": render_spectacular_restitution(state)}


def _reader(prompt):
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


@pytest.mark.asyncio
async def test_default_reads_and_renders_the_card(monkeypatch):
    monkeypatch.delenv(ARGUMENT_MAP_ENV_VAR, raising=False)
    reader = Mock(side_effect=_reader)
    monkeypatch.setattr(
        invoke_callables,
        "_make_argument_map_readers",
        lambda deadline=None: (reader, None),
    )
    state, result = _state_and_result()
    await _add_conversational_argument_map(result, state)
    assert reader.called
    assert result["argument_map_status"] == "completed"
    assert result["argument_map_reading"] == state.argument_map_reading
    assert HEADING in result["restitution_report"].markdown
    assert "Acte I" in result["restitution_report"].markdown


@pytest.mark.asyncio
async def test_exhausted_wall_budget_does_not_read(monkeypatch):
    factory = Mock(side_effect=AssertionError("reader must not run"))
    monkeypatch.setattr(invoke_callables, "_make_argument_map_readers", factory)
    state, result = _state_and_result()
    original = result["restitution_report"]
    await _add_conversational_argument_map(result, state, limit=0)
    factory.assert_not_called()
    assert result["restitution_report"] is original
    assert result["argument_map_status"] == "failed"
    assert result["argument_map_cause"]


@pytest.mark.asyncio
async def test_bounded_read_returns_without_waiting_for_blocked_reader():
    release = threading.Event()
    started = threading.Event()

    def blocked(prompt):
        started.set()
        release.wait(5)
        return _reader(prompt)

    state, result = _state_and_result()
    original = result["restitution_report"]
    before = time.monotonic()
    try:
        await _add_conversational_argument_map(result, state, blocked, limit=0.1)
        elapsed = time.monotonic() - before
        assert started.is_set()
        assert elapsed < 2
        assert result["argument_map_status"] == "failed"
        assert result["restitution_report"] is original
    finally:
        release.set()


@pytest.mark.asyncio
async def test_remaining_limit_is_forwarded_to_shared_reader(monkeypatch):
    shared_reader = AsyncMock(
        return_value={"argument_map_status": "failed", "argument_map_cause": "timeout"}
    )
    monkeypatch.setattr(
        "argumentation_analysis.orchestration.unified_pipeline.read_argument_map",
        shared_reader,
    )
    state, result = _state_and_result()
    await _add_conversational_argument_map(result, state, limit=1.5)
    shared_reader.assert_awaited_once_with(state, None, limit=1.5)
    assert result["argument_map_status"] == "failed"


@pytest.mark.asyncio
async def test_invalid_configuration_rejected_before_kernel(monkeypatch):
    monkeypatch.setenv(ARGUMENT_MAP_ENV_VAR, "invalid")
    builder = Mock(side_effect=AssertionError("kernel must not be built"))
    monkeypatch.setattr(
        "argumentation_analysis.orchestration.conversational_orchestrator._build_conversational_kernel",
        builder,
    )
    with pytest.raises(ValueError):
        await run_conversational_analysis(DOCUMENT, render_restitution=True)
    builder.assert_not_called()


@pytest.mark.asyncio
async def test_failed_reader_preserves_report_and_names_cause(monkeypatch):
    monkeypatch.setenv(ARGUMENT_MAP_ENV_VAR, "on")
    monkeypatch.setattr(
        invoke_callables, "_make_argument_map_readers", lambda deadline=None: None
    )
    state, result = _state_and_result()
    original = result["restitution_report"]
    await _add_conversational_argument_map(result, state)
    assert result["restitution_report"] is original
    assert result["argument_map_status"] == "failed"
    assert result["argument_map_cause"]
