"""Offline witnesses for the standalone pipeline journal."""

import json

import pytest

from scripts.panel import pipeline_resume as resume


@pytest.fixture
def identity():
    return {
        "head": "a" * 40,
        "panel_sha256": "b" * 64,
        "settings": {name: None for name in resume._SETTINGS},
        "openrouter_enabled": False,
        "anthropic_key_present": False,
    }


def test_interruption_and_resume(tmp_path, identity):
    path = tmp_path / "journal.json"
    resume.initialize(path, identity, ["doc1", "doc2", "doc3"])
    run = resume.start(path, identity)
    with pytest.raises(resume.ResumeError, match="interrupted"):
        resume.start(path, identity)
    with pytest.raises(resume.ResumeError, match="interrupted"):
        resume.require_judgeable(path, identity)
    with pytest.raises(resume.ResumeError, match="unknown"):
        resume.finish(
            path, identity, run, identity["head"], 137, "interrupted", ["doc1"]
        )
    resume.finish(path, identity, run, None, 137, "interrupted", ["doc1"])
    first = resume.read(path, identity)["runs"][0]
    assert first["head_after"] is None
    assert first["head_continuity"] == "unverified"
    with pytest.raises(resume.ResumeError, match="head"):
        resume.start(path, dict(identity, head="f" * 40))
    assert resume.pending(path, identity) == ["doc2", "doc3"]
    with pytest.raises(resume.ResumeError, match="incomplete"):
        resume.require_judgeable(path, identity)
    run = resume.start(path, identity)
    resume.finish(
        path, identity, run, identity["head"], 0, "completed", ["doc2", "doc3"]
    )
    with pytest.raises(resume.ResumeError, match="HEAD unknown"):
        resume.require_judgeable(path, identity)
    record = resume.read(path, identity)
    assert len(record["runs"]) == 2
    assert record["runs"][0]["head_after"] is None
    assert record["runs"][0]["head_continuity"] == "unverified"


def test_complete_observed_end_is_judgeable(tmp_path, identity):
    path = tmp_path / "journal.json"
    resume.initialize(path, identity, ["doc1"])
    run = resume.start(path, identity)
    resume.finish(path, identity, run, identity["head"], 0, "completed", ["doc1"])
    resume.require_judgeable(path, identity)
    assert resume.read(path, identity)["runs"][0]["head_continuity"] == "unverified"


def test_identity_refusals(tmp_path, identity):
    path = tmp_path / "journal.json"
    with pytest.raises(resume.ResumeError, match="identity"):
        resume.initialize(path, {}, ["doc1"])
    resume.initialize(path, identity, ["doc1"])
    for key in ("head", "panel_sha256"):
        changed = dict(identity, **{key: "f" * len(identity[key])})
        with pytest.raises(resume.ResumeError, match=key):
            resume.start(path, changed)
    changed = dict(
        identity, settings={**identity["settings"], "ARGUMENTATION_UNIT_CUT": "changed"}
    )
    with pytest.raises(resume.ResumeError, match="ARGUMENTATION_UNIT_CUT"):
        resume.start(path, changed)
    changed = dict(identity, openrouter_enabled=True)
    with pytest.raises(resume.ResumeError, match="openrouter_enabled"):
        resume.start(path, changed)
    changed = dict(
        identity, settings={**identity["settings"], "OPENAI_API_KEY": "secret"}
    )
    with pytest.raises(resume.ResumeError, match="unclassified"):
        resume.start(path, changed)
    assert "secret" not in path.read_text(encoding="utf-8")
    with pytest.raises(resume.ResumeError, match="identity"):
        resume.read(path, {"head": identity["head"]})
    assert resume.read(path, identity)["runs"] == []


def test_mixed_heads_refused(tmp_path, identity):
    path = tmp_path / "journal.json"
    resume.initialize(path, identity, ["doc1"])
    run = resume.start(path, identity)
    resume.finish(path, identity, run, "e" * 40, 0, "completed", ["doc1"])
    for operation in (resume.start, resume.pending, resume.require_judgeable):
        with pytest.raises(resume.ResumeError, match="HEAD"):
            operation(path, identity)


def test_corruption_and_atomic_write_failure(tmp_path, identity, monkeypatch):
    path = tmp_path / "journal.json"
    resume.initialize(path, identity, ["doc1"])
    original = path.read_bytes()

    def fail(*args):
        raise OSError("replace failed")

    monkeypatch.setattr(resume.os, "replace", fail)
    with pytest.raises(OSError):
        resume.start(path, identity)
    assert path.read_bytes() == original
    assert list(tmp_path.iterdir()) == [path]
    path.write_text('{"broken":', encoding="utf-8")
    with pytest.raises(resume.ResumeError, match="journal"):
        resume.read(path, identity)
    path.write_text(json.dumps({"version": 1}), encoding="utf-8")
    with pytest.raises(resume.ResumeError, match="schema"):
        resume.read(path, identity)


def test_invalid_results_do_not_modify_journal(tmp_path, identity):
    path = tmp_path / "journal.json"
    resume.initialize(path, identity, ["doc1"])
    run = resume.start(path, identity)
    original = path.read_bytes()
    with pytest.raises(resume.ResumeError):
        resume.finish(path, identity, run, identity["head"], 0, "completed", ["other"])
    assert path.read_bytes() == original
    with pytest.raises(resume.ResumeError):
        resume.initialize(path, identity, ["doc1"])
