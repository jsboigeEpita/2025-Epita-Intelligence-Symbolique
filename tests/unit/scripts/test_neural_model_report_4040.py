"""Model provenance survives a zero-detection phase into the common rendering."""

import pytest

from argumentation_analysis.core.shared_state import UnifiedAnalysisState
from argumentation_analysis.orchestration.state_writers import _write_camembert_to_state
from scripts.dataset.render_campaign_reading_folder import pipeline_full_text


@pytest.mark.parametrize(
    "events,status,expected",
    [
        (
            [
                {
                    "phase": "one-shot",
                    "status": "response",
                    "served_models": ["served-a"],
                }
            ],
            "ran",
            "served-a",
        ),
        (
            [{"phase": "one-shot", "status": "response", "served_models": [None]}],
            "ran",
            "non observé",
        ),
        ([], "unavailable", "non observé"),
    ],
)
def test_provenance_survives_without_detections(events, status, expected):
    state = UnifiedAnalysisState("synthetic")
    _write_camembert_to_state(
        {
            "configured_model": "requested-a",
            "status": status,
            "detected_fallacies": {},
            "finish_reason_events": events,
            "finish_reason_counts": {},
        },
        state,
        {},
    )
    snapshot = state.get_state_snapshot()
    assert snapshot["neural_configured_model"] == "requested-a"
    assert snapshot["neural_phase_status"] == status
    text = pipeline_full_text(snapshot, None, "doc", {})
    assert "modèle configuré : requested-a" in text
    assert f"modèle servi déclaré : {expected}" in text
    assert "ne garantit pas les poids" in text


@pytest.mark.parametrize(
    "output,expected",
    [
        ({"error": "failed"}, "unavailable"),
        (
            {"extraction_method": "widenet_timeout_camembert", "degraded": True},
            "timeout",
        ),
        ({"degraded": True}, "degraded"),
        ({"status": "unavailable", "error": "failed"}, "unavailable"),
        ({"detected_fallacies": {}}, "ran"),
    ],
)
def test_phase_status_without_detections(output, expected):
    state = UnifiedAnalysisState("synthetic")
    _write_camembert_to_state(output, state, {})
    assert state.get_state_snapshot()["neural_phase_status"] == expected


@pytest.mark.parametrize("model", ["model\n>>> injected", "model**bold**", "x" * 201])
def test_model_identifiers_cannot_inject_report(model):
    state = UnifiedAnalysisState("synthetic")
    _write_camembert_to_state(
        {
            "configured_model": model,
            "finish_reason_counts": {},
            "finish_reason_events": [{"status": "response", "served_models": [model]}],
        },
        state,
        {},
    )
    text = pipeline_full_text(state.get_state_snapshot(), None, "doc", {})
    assert model not in text
    assert text.count("identifiant non affichable") == 2


def test_mixed_known_and_unknown_served_models():
    state = UnifiedAnalysisState("synthetic")
    _write_camembert_to_state(
        {
            "configured_model": "requested-a",
            "finish_reason_counts": {},
            "finish_reason_events": [
                {"status": "response", "served_models": ["served-a", None]}
            ],
        },
        state,
        {},
    )
    text = pipeline_full_text(state.get_state_snapshot(), None, "doc", {})
    assert "served-a" in text
    assert "non observé" in text


def test_old_state_has_no_invented_provenance():
    assert "Provenance du détecteur neuronal" not in pipeline_full_text(
        {}, None, "doc", {}
    )
