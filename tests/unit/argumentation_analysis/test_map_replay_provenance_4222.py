"""Synthetic replay provenance and explicit tuple refusal; no corpus or model."""

import hashlib
import json

import pytest

from scripts.panel import map_replay_4222 as replay


def test_historical_report_uses_independent_manifest_on_build_and_replay(monkeypatch):
    state = {"raw_text": "A synthetic document with no matching opening."}
    report = "### Acte I\nHistorical act.\n### Acte III\n### Comment décider\nFin."
    manifest = {
        "state_sha256": replay._state_digest(state),
        "report_sha256": hashlib.sha256(report.encode("utf-8")).hexdigest(),
        "source_id": "synthetic",
    }
    calls = []

    def reader(prompt):
        calls.append(prompt)
        return {"mouvements": [{"debut": "missing anchor"}]}

    def cannot_reconstruct(*args, **kwargs):
        raise AssertionError("historical report must not use current renderer")

    monkeypatch.setattr(replay, "render_spectacular_restitution", cannot_reconstruct)
    with pytest.raises(ValueError, match="independent provenance"):
        replay.build_serialized_map_state(
            state, reader, frozen_report=report, source_id="other", provenance=manifest
        )
    assert not calls
    serialized = replay.build_serialized_map_state(
        state, reader, frozen_report=report, source_id="synthetic", provenance=manifest
    )
    assert calls
    forms = replay.render_frozen_reference_forms(
        serialized, report, "synthetic", provenance=manifest
    )
    assert "Historical act." in forms["long"]
    altered = json.loads(serialized)
    altered["raw_text"] = "Different synthetic document."
    altered["argument_map_4203"]["state_sha256"] = replay._state_digest(
        {"raw_text": altered["raw_text"]}
    )
    with pytest.raises(ValueError, match="independent provenance"):
        replay.render_frozen_reference_forms(
            json.dumps(altered), report, "synthetic", provenance=manifest
        )
    with pytest.raises(ValueError, match="report.*digest"):
        replay.render_frozen_reference_forms(
            serialized, report + " changed", "synthetic", provenance=manifest
        )


def test_priority_span_tuple_refusal_is_explicit_and_before_reading():
    state = {"raw_text": "synthetic text", "semantic_priority_spans": [(1, 3)]}
    calls = []
    with pytest.raises(
        ValueError, match=r"tuple at state.semantic_priority_spans\[0\].*lossy"
    ):
        replay.build_serialized_map_state(
            state, lambda prompt: calls.append(prompt), frozen_report=""
        )
    assert not calls
