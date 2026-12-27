"""Synthetic replay provenance and explicit tuple refusal; no corpus or model."""

import hashlib
import json

import pytest

from scripts.panel import map_replay_4222 as replay


def test_historical_report_uses_independent_manifest_on_build_and_replay(monkeypatch):
    state = {
        "raw_text": "A synthetic document with no matching opening.",
        "semantic_priority_spans": [(1, 3)],
    }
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
        {"raw_text": altered["raw_text"], "semantic_priority_spans": [(1, 3)]}
    )
    with pytest.raises(ValueError, match="independent provenance"):
        replay.render_frozen_reference_forms(
            json.dumps(altered), report, "synthetic", provenance=manifest
        )
    with pytest.raises(ValueError, match="report.*digest"):
        replay.render_frozen_reference_forms(
            serialized, report + " changed", "synthetic", provenance=manifest
        )


def test_priority_span_tuples_round_trip_and_replay(monkeypatch):
    state = {
        "raw_text": "synthetic text",
        "semantic_priority_spans": [(1, 3), [5, 7], (8, 10)],
    }
    report = "### Acte I\nHistorical act.\n### Acte III\n### Comment décider\nFin."
    observed = []

    def render(snapshot, source_id=None):
        from types import SimpleNamespace

        observed.append(snapshot["semantic_priority_spans"][:])
        return SimpleNamespace(markdown=report)

    monkeypatch.setattr(replay, "render_spectacular_restitution", render)
    serialized = replay.build_serialized_map_state(
        state,
        lambda prompt: {"mouvements": [{"debut": "missing anchor"}]},
        frozen_report=report,
    )
    encoded = json.loads(serialized)
    assert encoded["argument_map_4203"]["semantic_priority_span_tuple_indices"] == [
        0,
        2,
    ]
    replay.render_frozen_reference_forms(serialized, report)
    assert observed == [[(1, 3), [5, 7], (8, 10)]] * 2
    assert type(observed[1][0]) is tuple and type(observed[1][1]) is list
    assert replay._state_digest(state) != replay._state_digest(
        {
            "raw_text": "synthetic text",
            "semantic_priority_spans": [[1, 3], [5, 7], [8, 10]],
        }
    )
    encoded["argument_map_4203"]["semantic_priority_span_tuple_indices"] = [0]
    with pytest.raises(ValueError, match="state digest"):
        replay.render_frozen_reference_forms(json.dumps(encoded), report)


@pytest.mark.parametrize("indices", [[0, 0], [-1], [1], [True], "0"])
def test_invalid_tuple_metadata_is_rejected(monkeypatch, indices):
    from types import SimpleNamespace

    state = {"raw_text": "synthetic", "semantic_priority_spans": [(1, 3)]}
    report = "### Acte I\nA\n### Acte III\n### Comment décider\nFin."
    monkeypatch.setattr(
        replay,
        "render_spectacular_restitution",
        lambda *a, **k: SimpleNamespace(markdown=report),
    )
    serialized = replay.build_serialized_map_state(
        state,
        lambda prompt: {"mouvements": [{"debut": "missing"}]},
        frozen_report=report,
    )
    encoded = json.loads(serialized)
    encoded["argument_map_4203"]["semantic_priority_span_tuple_indices"] = indices
    with pytest.raises(ValueError, match="priority span tuple"):
        replay.render_frozen_reference_forms(json.dumps(encoded), report)


def test_other_tuples_are_refused_before_reading():
    state = {"raw_text": "synthetic text", "other": [(1, 3)]}
    calls = []
    with pytest.raises(ValueError, match=r"tuple at state.other\[0\].*lossy"):
        replay.build_serialized_map_state(
            state, lambda prompt: calls.append(prompt), frozen_report=""
        )
    assert not calls


def test_invalid_span_tuple_is_refused_before_reading():
    state = {"raw_text": "synthetic text", "semantic_priority_spans": [(True, 3)]}
    calls = []
    with pytest.raises(ValueError, match="invalid semantic priority span tuple"):
        replay.build_serialized_map_state(
            state, lambda prompt: calls.append(prompt), frozen_report=""
        )
    assert not calls
