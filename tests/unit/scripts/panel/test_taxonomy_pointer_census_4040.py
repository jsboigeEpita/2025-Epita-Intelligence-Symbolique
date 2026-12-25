#!/usr/bin/env python3
"""#4040 (item 291) — the census that asks whether the neural tier's findings
land where the taxonomy walk never read.

The witnesses run the instrument on a synthetic world: two recorded states and
one recorded run. No model is called, no corpus is read.
"""

import hashlib
import json
import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[4]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.panel import taxonomy_pointer_census_4040 as census  # noqa: E402


def _chunk_ids(text):
    """The ids the recorded runs would carry for this text's chunks."""
    return [
        hashlib.sha1(text[first:last].encode("utf-8")).hexdigest()[:10]
        for first, last in census.tier_chunks(text)
    ]


def _state(text, descent_offsets, widenet=()):
    return {
        "raw_text": text,
        "reading_window_status": {
            "fallacy_descent": {
                "status": "selected",
                "offset": 0,
                "window": 500,
                "offsets": list(descent_offsets),
                "branches": len(descent_offsets),
                "windows": len(set(descent_offsets)),
                "chars_read": 500 * len(set(descent_offsets)),
            },
            "fallacy_widenet": {
                "status": "selected",
                "offset": 0,
                "window": 8000,
                "occurrences_by_pk": {
                    "1": {"kept": {"chunk": 0, "located": {"start": 0, "end": 10}}},
                    "2": {
                        "kept": {"chunk": 0, "located": {"start": 9000, "end": 9010}},
                        "discarded": [{"chunk": 0, "located": "not located"}],
                    },
                },
                "_widenet": list(widenet),
            },
        },
        "workflow_results": {
            "spectacular_analysis": {"phases": {"neural_detect": "completed"}}
        },
    }


def _only_arm(result):
    """The one arm of a one-run census."""
    arms = result["arms"]
    assert len(arms) == 1
    return next(iter(arms.values()))


def _world(tmp_path, texts, descents, findings):
    """Write the states and the run record; return the paths."""
    states = tmp_path / "states"
    states.mkdir()
    for index, text in enumerate(texts):
        (states / ("state_%02d.json" % index)).write_text(
            json.dumps(_state(text, descents[index])), encoding="utf-8"
        )
    records = tmp_path / "run.jsonl"
    rows = []
    for doc, position, kind in findings:
        rows.append(
            {
                "doc": doc,
                "arm": "default",
                "outcomes": [
                    {
                        "chunk": _chunk_ids(texts[doc])[position],
                        "kind": kind,
                        "name": "X",
                        "pk": "1",
                    }
                ],
                "calls": [],
            }
        )
    records.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
    return states, records


def test_a_finding_in_a_chunk_the_walk_never_read_is_counted(tmp_path):
    # Two chunks: the walk read the first (offset 0), not the second.
    text = "a" * 9000
    states, records = _world(tmp_path, [text], [[0]], [(0, 1, "fallacy")])
    result = census.census(census.load_states(states), census.load_records([records]))
    arm = _only_arm(result)
    assert arm["findings"] == 1
    assert arm["unexamined"] == 1
    assert result["ratio_distinct"] == 1.0
    assert result["mismatched_chunk_ids"] == []


def test_the_proposed_passages_are_the_chunks_the_walk_never_read(tmp_path):
    text = "a" * 9000
    states, records = _world(tmp_path, [text], [[0]], [(0, 1, "fallacy")])
    result = census.census(census.load_states(states), census.load_records([records]))
    proposed = result["proposed"]
    assert len(proposed) == 1
    assert proposed[0]["doc"] == 0
    assert proposed[0]["chunk"] == 1
    assert proposed[0]["first"] == 6016
    assert proposed[0]["last"] == 9000
    assert proposed[0]["walk_recorded"] is True


def test_a_finding_in_a_chunk_the_walk_read_is_not_counted(tmp_path):
    text = "a" * 9000
    states, records = _world(tmp_path, [text], [[0, 6016]], [(0, 0, "fallacy")])
    result = census.census(census.load_states(states), census.load_records([records]))
    arm = _only_arm(result)
    assert arm["findings"] == 1
    assert arm["unexamined"] == 0
    assert result["ratio_distinct"] == 0.0


def test_the_funnel_is_the_sensitivity_and_not_the_measure(tmp_path):
    # The walk read nothing; the funnel placed a passage in the first chunk.
    text = "a" * 9000
    states, records = _world(
        tmp_path, [text], [[]], [(0, 0, "fallacy"), (0, 1, "fallacy")]
    )
    result = census.census(census.load_states(states), census.load_records([records]))
    arm = _only_arm(result)
    assert arm["unexamined"] == 2
    assert arm["unexamined_widenet"] == 1  # the second chunk holds no placement


def test_an_abstention_is_not_a_finding(tmp_path):
    text = "a" * 9000
    states, records = _world(tmp_path, [text], [[0]], [(0, 1, "none")])
    result = census.census(census.load_states(states), census.load_records([records]))
    assert _only_arm(result)["findings"] == 0
    assert result["distinct_chunks_with_a_finding"] == 0


def test_a_chunk_id_that_does_not_reproduce_stops_the_measure(tmp_path):
    text = "a" * 9000
    states, records = _world(tmp_path, [text], [[0]], [(0, 0, "fallacy")])
    broken = tmp_path / "broken.jsonl"
    rows = [
        json.loads(line) for line in records.read_text(encoding="utf-8").splitlines()
    ]
    rows[0]["outcomes"][0]["chunk"] = "deadbeef00"
    broken.write_text(json.dumps(rows[0]) + "\n", encoding="utf-8")
    result = census.census(census.load_states(states), census.load_records([broken]))
    assert len(result["mismatched_chunk_ids"]) == 1
    assert census.main(["--states", str(states), "--records", str(broken)]) == 4


def test_no_state_is_no_measure(tmp_path, capsys):
    empty = tmp_path / "empty"
    empty.mkdir()
    records = tmp_path / "run.jsonl"
    records.write_text("{}\n", encoding="utf-8")
    assert census.main(["--states", str(empty), "--records", str(records)]) == 2


def test_no_record_is_no_measure(tmp_path):
    text = "a" * 9000
    states, records = _world(tmp_path, [text], [[0]], [(0, 0, "fallacy")])
    empty = tmp_path / "empty.jsonl"
    empty.write_text("\n", encoding="utf-8")
    assert census.main(["--states", str(states), "--records", str(empty)]) == 3


@pytest.mark.parametrize("ratio,pointer", [(0.24, False), (0.25, True), (0.58, True)])
def test_the_rule_of_the_item_is_one_finding_in_four(ratio, pointer):
    assert (ratio >= census.POINTER_RATIO) is pointer
