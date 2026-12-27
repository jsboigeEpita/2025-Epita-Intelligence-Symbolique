"""Synthetic witnesses of the panel's map replay; no corpus, no model."""

import json

import pytest

from argumentation_analysis.reporting.restitution.reference_map import render_forms
from scripts.panel import map_replay_4222 as replay

REPORT = (
    "Rapport fictif\n\n### Acte I\nUn acte synthétique.\n"
    "### Acte III\n### Comment se faire son avis\nConclusion.\n"
)
DOCUMENT = "Alpha grows slowly in the shade. Beta needs a lot of sunlight."


def _state():
    return {
        "raw_text": DOCUMENT,
        "semantic_priority_spans": [(0, 10), (33, 40)],
        "argument_provenance": {"u1": {"offset": 0, "source_quote": DOCUMENT[:30]}},
        "argument_quality_scores": {"u1": {"overall": 0.6}},
    }


def _reading():
    return {
        "these_d_ensemble": "Une thèse.",
        "mouvements": [
            {
                "start": 0,
                "debut": "Alpha grows slowly in the shade.",
                "citation": "Alpha grows slowly in the shade.",
                "quote_at": 0,
                "fait": "Présente alpha.",
                "role": "pilier",
            }
        ],
    }


def test_a_state_read_back_from_json_renders_the_same_text():
    state = _state()
    from_json = json.loads(json.dumps(state))
    assert from_json["semantic_priority_spans"] == [[0, 10], [33, 40]]
    assert render_forms(REPORT, from_json, _reading()) == render_forms(
        REPORT, state, _reading()
    )


def _cycle(tmp_path, docs):
    cycle = tmp_path / "c99"
    (cycle / "states").mkdir(parents=True)
    (cycle / "judged_text").mkdir()
    readings = tmp_path / "readings"
    readings.mkdir()
    for doc in docs:
        (cycle / "judged_text" / f"{doc}.txt").write_text(REPORT, encoding="utf-8")
        (cycle / "states" / f"state_full_{doc}.json").write_text(
            json.dumps(_state()), encoding="utf-8"
        )
        (readings / f"{doc}.json").write_text(json.dumps(_reading()), encoding="utf-8")
    return cycle, readings


def test_writes_both_forms_beside_the_cycle(tmp_path, capsys):
    cycle, readings = _cycle(tmp_path, ["a", "b"])
    (readings / "b.json").unlink()
    assert replay.main([str(cycle), "--readings", str(readings)]) == 0
    expected = render_forms(REPORT, _state(), _reading())
    for form in ("long", "short"):
        out = tmp_path / f"c99_{form}" / "judged_text"
        assert (out / "a.txt").read_text(encoding="utf-8") == expected[form]
        assert not (out / "b.txt").exists()
    printed = capsys.readouterr().out
    assert "written: 1 of 2 documents" in printed and "skipped b: no reading" in printed


def test_refuses_to_overwrite_and_reports_a_text_without_markers(tmp_path):
    cycle, readings = _cycle(tmp_path, ["a"])
    (cycle / "judged_text" / "a.txt").write_text("no markers", encoding="utf-8")
    written, skipped = replay.write_map_forms(cycle, readings)
    assert written == [] and "ordered Act I" in skipped["a"]
    (tmp_path / "c99_long" / "judged_text").mkdir(parents=True)
    with pytest.raises(FileExistsError):
        replay.write_map_forms(cycle, readings)
