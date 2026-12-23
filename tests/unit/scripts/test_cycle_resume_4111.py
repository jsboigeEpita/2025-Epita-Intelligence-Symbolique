"""Offline witnesses for the resumable panel cycle (#4111)."""

import json
import time
from types import SimpleNamespace

import pytest

from scripts.panel.run_cycle import (
    finished_signature,
    harvest_finished,
    pipeline_problem,
)


@pytest.mark.parametrize(
    "payload, expected",
    [
        ({"outcome": {"status": "ok"}}, True),
        ({"outcome": {"status": "non_argumentative"}}, True),
        ({"outcome": {"status": "failed"}}, False),
        ({"outcome": {}}, False),
        ({}, False),
        ([], False),
    ],
)
def test_only_finished_outcomes_are_eligible(tmp_path, payload, expected):
    path = tmp_path / "signature.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    assert finished_signature(path) is expected


def test_missing_or_unreadable_signature_is_not_complete(tmp_path):
    path = tmp_path / "signature.json"
    assert not finished_signature(path)
    path.write_text("{", encoding="utf-8")
    assert not finished_signature(path)


def test_incremental_harvest_keeps_only_fresh_finished_pairs(tmp_path):
    cfg = SimpleNamespace(
        kb_root=tmp_path / "kb",
        states_dir=tmp_path / "cycle" / "states",
        signatures_dir=tmp_path / "cycle" / "signatures",
    )
    states = cfg.kb_root / "state_dumps"
    signatures = cfg.kb_root / "signatures"
    states.mkdir(parents=True)
    signatures.mkdir(parents=True)
    started = time.time() - 1
    for doc, outcome in [("a", "ok"), ("b", "failed")]:
        (states / f"state_full_{doc}.json").write_text('{"value": 1}', encoding="utf-8")
        (signatures / f"signature_{doc}.json").write_text(
            json.dumps({"outcome": {"status": outcome}}), encoding="utf-8"
        )
    assert harvest_finished(cfg, ["a", "b"], started) == ["a"]
    (states / "state_full_a.json").write_text('{"value": 2}', encoding="utf-8")
    assert harvest_finished(cfg, ["a", "b"], started) == []
    assert json.loads((cfg.states_dir / "state_full_a.json").read_text()) == {
        "value": 1
    }
    assert not (cfg.signatures_dir / "signature_b.json").exists()


def test_aggregated_record_rejects_mixed_heads():
    record = {
        "head": "same",
        "head_after": "same",
        "rc": 0,
        "harvest": {"missing": 0, "stale": 0},
        "runs": [
            {"head": "same", "head_after": "same"},
            {"head": "same", "head_after": "same"},
        ],
    }
    assert pipeline_problem(record) is None
    record["runs"][1]["head"] = "different"
    assert "HEAD changed" in pipeline_problem(record)
    record["runs"][1]["head"] = "same"
    record["runs"][1]["head_after"] = "different"
    assert "HEAD changed" in pipeline_problem(record)
