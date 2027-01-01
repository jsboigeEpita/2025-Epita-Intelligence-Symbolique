"""Full-render replay controls with entirely synthetic records (#4368)."""

import json

import pytest

from scripts.panel import replay_unrelated_script_render_4368 as replay


def _records(tmp_path, original):
    states = tmp_path / "states"
    judged = tmp_path / "judged_text"
    signatures = tmp_path / "signatures"
    for directory in (states, judged, signatures):
        directory.mkdir()
    state = {
        "raw_text": "Un document français.",
        "act1_framing": "Une phrase 稀étrange. Une phrase correcte.",
    }
    (states / "state_full_example.json").write_text(json.dumps(state), encoding="utf-8")
    (signatures / "signature_example.json").write_text("{}", encoding="utf-8")
    (judged / "example.txt").write_text(original, encoding="utf-8")
    return signatures


def test_render_replay_matches_and_removes_only_flagged_sentence(tmp_path, monkeypatch):
    original = "Une phrase 稀étrange. Une phrase correcte."
    signatures = _records(tmp_path, original)
    monkeypatch.setattr(
        replay, "judge_render", lambda state, signature: state["act1_framing"]
    )
    assert replay.measure(tmp_path, [signatures]) == {
        "states": 1,
        "matched_original": 1,
        "changed": 1,
        "before": 1,
        "after": 0,
        "withdrawn": 1,
    }


def test_render_mismatch_returns_failure(tmp_path, monkeypatch):
    signatures = _records(tmp_path, "Un ancien rendu.")
    monkeypatch.setattr(
        replay, "judge_render", lambda state, signature: state["act1_framing"]
    )
    monkeypatch.setattr("sys.argv", ["replay", str(tmp_path), str(signatures)])
    assert replay.main() == 1


def test_missing_or_duplicate_signatures_are_not_a_measure(tmp_path):
    signatures = _records(tmp_path, "texte")
    with pytest.raises(ValueError, match="exactly one signature"):
        replay.measure(tmp_path, [])
    with pytest.raises(ValueError, match="exactly one signature"):
        replay.measure(tmp_path, [signatures, signatures])
