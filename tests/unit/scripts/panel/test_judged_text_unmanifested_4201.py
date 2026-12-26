"""Synthetic witnesses for a freeze interrupted before its manifest."""

import argparse
from pathlib import Path
from unittest.mock import Mock

import pytest

from scripts.dataset import freeze_judged_text, judge_panel as jp


def args_for(directory):
    return argparse.Namespace(
        states_dir=directory.parent / "states",
        judged_text_dir=directory,
        out_dir=directory.parent / "out",
        dry_run=False,
        rerender_text=False,
    )


def documents():
    return [
        {"opaque_id": "doc_A", "pipeline_text": "first text\n"},
        {"opaque_id": "doc_B", "pipeline_text": "second text\n"},
    ]


@pytest.mark.parametrize("names", [("doc_A", "doc_B"), ("doc_A",)])
def test_matching_unmanifested_freeze_can_resume(tmp_path, names):
    docs = documents()
    for doc in docs:
        if doc["opaque_id"] in names:
            (tmp_path / (doc["opaque_id"] + ".txt")).write_text(
                doc["pipeline_text"], encoding="utf-8"
            )
    _, pending = jp.apply_judged_text(args_for(tmp_path), docs)
    assert pending == tmp_path
    jp.write_judged_text_freeze(pending, docs)
    assert (tmp_path / jp.JUDGED_TEXT_MANIFEST).is_file()


@pytest.mark.parametrize(
    "filename,content", [("doc_A.txt", "different"), ("doc_C.txt", "unknown")]
)
def test_unmanifested_conflict_stops_without_writes_or_judge(
    tmp_path, filename, content
):
    (tmp_path / filename).write_bytes(content.encode("utf-8"))
    before = {p.name: p.read_bytes() for p in tmp_path.iterdir()}
    judge = Mock()
    with pytest.raises(SystemExit) as exc:
        _, pending = jp.apply_judged_text(args_for(tmp_path), documents())
        jp.write_judged_text_freeze(pending, documents())
        judge()
    assert Path(filename).stem in str(exc.value)
    assert "manifest" in str(exc.value).lower()
    assert {p.name: p.read_bytes() for p in tmp_path.iterdir()} == before
    judge.assert_not_called()


def test_manifest_command_freezes_prepared_texts(tmp_path, monkeypatch):
    (tmp_path / "doc_A.txt").write_text("prepared text", encoding="utf-8")
    monkeypatch.setattr("sys.argv", ["freeze_judged_text.py", str(tmp_path)])
    freeze_judged_text.main()
    frozen, _ = jp.read_judged_text_freeze(
        tmp_path, [{"opaque_id": "doc_A", "pipeline_text": "different"}]
    )
    assert frozen == {"doc_A": "prepared text"}


def test_existing_manifest_keeps_using_frozen_text(tmp_path):
    jp.write_judged_text_freeze(tmp_path, documents())
    docs = documents()
    docs[0]["pipeline_text"] = "new rendering"
    provenance, pending = jp.apply_judged_text(args_for(tmp_path), docs)
    assert pending is None
    assert docs[0]["pipeline_text"] == "first text\n"
    assert provenance["differs"] == ["doc_A"]
