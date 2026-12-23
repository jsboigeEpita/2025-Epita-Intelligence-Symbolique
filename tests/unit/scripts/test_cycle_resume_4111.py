"""Offline witnesses for the resumable panel cycle (#4111)."""

import json

import pytest

from scripts.panel.run_cycle import finished_signature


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
