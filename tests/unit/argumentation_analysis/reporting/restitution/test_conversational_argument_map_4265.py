"""The conversational report uses the pipeline's argument-map reader (#4265)."""

from unittest.mock import Mock

import pytest

from argumentation_analysis.core.shared_state import UnifiedAnalysisState
from argumentation_analysis.orchestration import invoke_callables
from argumentation_analysis.orchestration.conversational_orchestrator import (
    _add_conversational_argument_map,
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
async def test_disabled_does_not_read(monkeypatch):
    monkeypatch.setenv(ARGUMENT_MAP_ENV_VAR, "off")
    factory = Mock(side_effect=AssertionError("reader must not run"))
    monkeypatch.setattr(invoke_callables, "_make_argument_map_readers", factory)
    state, result = _state_and_result()
    original = result["restitution_report"]
    await _add_conversational_argument_map(result, state)
    factory.assert_not_called()
    assert result["restitution_report"] is original
    assert "argument_map_status" not in result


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
