"""Offline witnesses for the resumable panel cycle (#4111)."""

import ast
import json
import re
import subprocess
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from scripts.panel import run_cycle
from scripts.panel.run_cycle import (
    finished_signature,
    harvest_finished,
    identity_changes,
    pipeline_environment,
    pipeline_identity,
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


def test_interrupted_publication_never_exposes_partial_signature(tmp_path, monkeypatch):
    cfg = SimpleNamespace(
        kb_root=tmp_path / "kb",
        states_dir=tmp_path / "cycle" / "states",
        signatures_dir=tmp_path / "cycle" / "signatures",
    )
    states = cfg.kb_root / "state_dumps"
    signatures = cfg.kb_root / "signatures"
    states.mkdir(parents=True)
    signatures.mkdir(parents=True)
    (states / "state_full_a.json").write_text("{}", encoding="utf-8")
    (signatures / "signature_a.json").write_text(
        '{"outcome": {"status": "ok"}}', encoding="utf-8"
    )
    replace = run_cycle.os.replace

    def fail_signature(source, target):
        if target.name == "signature_a.json":
            raise OSError("simulated interruption")
        replace(source, target)

    monkeypatch.setattr(run_cycle.os, "replace", fail_signature)
    assert harvest_finished(cfg, ["a"], time.time() - 1) == []
    assert not (cfg.signatures_dir / "signature_a.json").exists()
    assert list(cfg.signatures_dir.iterdir()) == []
    monkeypatch.setattr(run_cycle.os, "replace", replace)
    assert harvest_finished(cfg, ["a"], time.time() - 1) == ["a"]


def test_identity_captures_switches_without_copying_credentials(tmp_path):
    panel = tmp_path / "panel.txt"
    panel.write_text("doc_a\n", encoding="utf-8")
    env = {
        "ARGUMENTATION_UNIT_CUT": "blocks",
        "OPENROUTER_BASE_URL": "https://example.test",
        "OPENROUTER_API_KEY": "synthetic-private-key",
        "OPENROUTER_CHAT_MODEL_ID": "test-model",
    }
    identity = pipeline_identity(panel, "head-a", env)
    assert identity["settings"]["ARGUMENTATION_UNIT_CUT"] == "blocks"
    assert identity["openrouter_enabled"] is True
    assert "synthetic-private-key" not in json.dumps(identity)
    assert pipeline_identity(panel, "head-b", env) != identity
    changed = dict(env, ARGUMENTATION_UNIT_CUT="sentences")
    assert identity_changes(identity, pipeline_identity(panel, "head-a", changed)) == [
        "ARGUMENTATION_UNIT_CUT"
    ]
    panel.write_text("doc_b\n", encoding="utf-8")
    assert pipeline_identity(panel, "head-a", env) != identity
    with pytest.raises(ValueError, match="ARGUMENTATION_UNCLASSIFIED"):
        pipeline_identity(panel, "head-a", {"ARGUMENTATION_UNCLASSIFIED": "x"})


def test_identity_detects_named_route_and_sampling_override(tmp_path):
    panel = tmp_path / "panel.txt"
    panel.write_text("doc_a\n", encoding="utf-8")
    first = pipeline_identity(panel, "head-a", {})
    changed = pipeline_identity(
        panel,
        "head-a",
        {
            "ANTHROPIC_CHAT_MODEL_ID": "test-model",
            "ANTHROPIC_API_KEY": "synthetic-private-key",
            "LLM_FORCE_SAMPLING_PARAMS": "1",
        },
    )
    assert identity_changes(first, changed) == [
        "anthropic_key_present",
        "ANTHROPIC_CHAT_MODEL_ID",
        "LLM_FORCE_SAMPLING_PARAMS",
    ]
    assert "synthetic-private-key" not in json.dumps(changed)


def test_identity_rejects_missing_fields_even_when_current_value_is_none(tmp_path):
    panel = tmp_path / "panel.txt"
    panel.write_text("doc_a\n", encoding="utf-8")
    current = pipeline_identity(panel, "head-a", {})
    previous = {**current, "settings": dict(current["settings"])}
    del previous["settings"]["ARGUMENTATION_UNIT_CUT"]
    del previous["openrouter_enabled"]
    assert identity_changes(previous, current) == [
        "openrouter_enabled",
        "ARGUMENTATION_UNIT_CUT",
    ]


def test_environment_prefers_exported_setting_over_dotenv(tmp_path, monkeypatch):
    (tmp_path / ".env").write_text(
        'ARGUMENTATION_UNIT_CUT=blocks\nOPENAI_CHAT_MODEL_ID="${ARGUMENTATION_UNIT_CUT}-model"\n',
        encoding="utf-8",
    )
    monkeypatch.setenv("ARGUMENTATION_UNIT_CUT", "sentences")
    monkeypatch.delenv("OPENAI_CHAT_MODEL_ID", raising=False)
    environment = pipeline_environment(tmp_path)
    assert environment["ARGUMENTATION_UNIT_CUT"] == "sentences"
    assert environment["OPENAI_CHAT_MODEL_ID"] == "sentences-model"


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
    record["runs"][1]["head_after"] = "same"
    record["runs"][0]["head_after"] = "different"
    assert "HEAD changed" in pipeline_problem(record)
    # A dead writer left no end to read: that alone is not a move.
    record["runs"][0].update(head_after=None, stopped="writer gone")
    assert pipeline_problem(record) is None
    record["runs"][0]["stopped"] = None
    assert "HEAD changed" in pipeline_problem(record)


def test_memory_stop_allows_only_a_complete_harvest():
    record = {
        "head": "same",
        "head_after": "same",
        "rc": -15,
        "memory_stop": "max_commit_gb",
        "harvest": {"copied": 2, "missing": 0, "stale": 0},
    }
    assert pipeline_problem(record) is None
    for harvest in (
        {"copied": 1, "missing": 1, "stale": 0},
        {"copied": 1, "missing": 0, "stale": 1},
        {},
        {"copied": 0, "missing": 0, "stale": 0},
    ):
        assert pipeline_problem({**record, "harvest": harvest})
    assert pipeline_problem({**record, "head_after": "different"})
    assert pipeline_problem({**record, "memory_stop": None})


def test_declared_package_switches_are_recorded():
    root = Path(__file__).resolve().parents[3]
    files = subprocess.check_output(
        ["git", "-C", str(root), "ls-files", "argumentation_analysis/*.py"], text=True
    ).splitlines()
    declared = set()
    for name in files:
        tree = ast.parse((root / name).read_bytes(), filename=name)
        # The value decides, not the constant's own name: a setting declared as
        # ``*_ENV`` was missed when only ``*_ENV_VAR`` targets were read, and a
        # cycle that switched it on would have been refused at setup.
        declared |= {
            node.value
            for node in ast.walk(tree)
            if isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and re.fullmatch(r"ARGUMENTATION_[A-Z0-9_]+", node.value)
        }
    assert "ARGUMENTATION_ACT1_VOTE_APPENDIX" in declared
    assert declared <= run_cycle._PIPELINE_ARM_SWITCHES


def test_opening_switch_is_part_of_identity(tmp_path):
    panel = tmp_path / "panel.txt"
    panel.write_text("doc_a\n", encoding="utf-8")
    before = pipeline_identity(panel, "head", {})
    after = pipeline_identity(panel, "head", {"ARGUMENTATION_OPENING_CHECK": "off"})
    assert identity_changes(before, after) == ["ARGUMENTATION_OPENING_CHECK"]
