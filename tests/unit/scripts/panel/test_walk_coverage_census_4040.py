#!/usr/bin/env python3
"""#4040 (item 295) — what the taxonomy walk's windows cover, read two ways.

The witnesses run the instrument on a synthetic world: recorded states, one
recorded run, recorded judge rows. No model is called, no corpus is read.
"""

import hashlib
import json
import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[4]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.panel import walk_coverage_census_4040 as census  # noqa: E402


def _chunk_ids(text):
    """The ids the recorded runs would carry for this text's chunks."""
    return [
        hashlib.sha1(text[first:last].encode("utf-8")).hexdigest()[:10]
        for first, last in census.tier_chunks(text)
    ]


def _state(text, descent_offsets):
    return {
        "raw_text": text,
        "reading_window_status": {
            "fallacy_descent": {
                "window": 500,
                "offsets": list(descent_offsets),
                "branches": len(descent_offsets),
                "chars_read": 500 * len(set(descent_offsets)),
            },
            "fallacy_widenet": {
                "occurrences_by_pk": {
                    "1": {"kept": {"located": {"start": 0, "end": 10}}},
                    "2": {
                        "kept": {"located": {"start": 9000, "end": 9010}},
                        "discarded": [{"located": "not located"}],
                    },
                },
            },
        },
    }


# --------------------------------------------------------------------------
# chunks
# --------------------------------------------------------------------------
def _world(tmp_path, texts, descents, findings, ran=()):
    """Write the states and the run record; return the paths.

    ``ran`` lists documents the arm ran without any finding."""
    states = tmp_path / "states"
    states.mkdir()
    for index, text in enumerate(texts):
        (states / ("state_%02d.json" % index)).write_text(
            json.dumps(_state(text, descents[index])), encoding="utf-8"
        )
    rows = [
        {
            "doc": doc,
            "arm": "default",
            "outcomes": [{"chunk": _chunk_ids(texts[doc])[position], "kind": kind}],
        }
        for doc, position, kind in findings
    ]
    rows += [{"doc": doc, "arm": "default", "outcomes": []} for doc in ran]
    records = tmp_path / "run.jsonl"
    records.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
    return states, records


def _census(states, records):
    return census.chunks_census(
        census.load_states(states), census.load_records([records])
    )


def _only_arm(result):
    arms = result["arms"]
    assert len(arms) == 1
    return next(iter(arms.values()))


def test_a_finding_in_a_chunk_the_walk_never_read_is_beside_its_control(tmp_path):
    # Two chunks: the walk read the first (offset 0), not the second.
    states, records = _world(tmp_path, ["a" * 9000], [[0]], [(0, 1, "fallacy")])
    result = _census(states, records)
    arm = _only_arm(result)
    assert arm["findings"] == 1
    assert arm["walk_findings_never_read"] == 1
    assert arm["walk"] == {"chunks": 1, "never_read": 1, "share": 1.0}
    assert arm["walk_control"] == {"chunks": 2, "never_read": 1, "share": 0.5}
    assert result["distinct"]["walk_control"]["share"] == 0.5
    assert result["mismatched_chunk_ids"] == []


def test_the_control_counts_a_document_run_without_a_finding(tmp_path):
    # Document 1 was run and found nothing; its unread chunk is in the control.
    states, records = _world(
        tmp_path,
        ["a" * 9000, "b" * 9000],
        [[0, 6016], [0]],
        [(0, 0, "fallacy")],
        ran=[1],
    )
    result = _census(states, records)
    assert result["distinct"]["walk"]["share"] == 0.0
    assert result["distinct"]["walk_control"] == {
        "chunks": 4,
        "never_read": 1,
        "share": 0.25,
    }
    assert [doc["never_read"] for doc in result["documents"]] == [0, 1]


def test_the_funnel_has_its_own_control(tmp_path):
    # The walk read nothing; the funnel placed a passage in the first chunk only.
    states, records = _world(
        tmp_path, ["a" * 9000], [[]], [(0, 0, "fallacy"), (0, 1, "fallacy")]
    )
    arm = _only_arm(_census(states, records))
    assert arm["walk"]["never_read"] == 2
    assert arm["widenet"]["never_read"] == 1
    assert arm["widenet_control"]["share"] == 0.5


def test_an_abstention_is_not_a_finding(tmp_path):
    states, records = _world(tmp_path, ["a" * 9000], [[0]], [(0, 1, "none")])
    result = _census(states, records)
    assert _only_arm(result)["findings"] == 0
    assert result["distinct"]["walk"]["share"] is None
    assert result["distinct"]["walk_control"]["share"] == 0.5


def test_the_chunk_report_prints_the_control_and_no_verdict(tmp_path, capsys):
    states, records = _world(tmp_path, ["a" * 9000], [[0]], [(0, 1, "fallacy")])
    code = census.main(["chunks", "--states", str(states), "--records", str(records)])
    assert code == 0
    out = capsys.readouterr().out
    assert out.startswith("provenance: ")
    assert "all chunks, never read 1/2 (0.500)" in out
    assert "erdict" not in out
    assert "pointer" not in out


def test_a_chunk_id_that_does_not_reproduce_stops_the_measure(tmp_path):
    states, records = _world(tmp_path, ["a" * 9000], [[0]], [(0, 0, "fallacy")])
    row = json.loads(records.read_text(encoding="utf-8"))
    row["outcomes"][0]["chunk"] = "deadbeef00"
    records.write_text(json.dumps(row) + "\n", encoding="utf-8")
    assert len(_census(states, records)["mismatched_chunk_ids"]) == 1
    args = ["chunks", "--states", str(states), "--records", str(records)]
    assert census.main(args) == 4


def test_no_state_is_no_measure(tmp_path):
    empty = tmp_path / "empty"
    empty.mkdir()
    records = tmp_path / "run.jsonl"
    records.write_text("{}\n", encoding="utf-8")
    args = ["chunks", "--states", str(empty), "--records", str(records)]
    assert census.main(args) == 2


def test_no_record_is_no_measure(tmp_path):
    states, _ = _world(tmp_path, ["a" * 9000], [[0]], [(0, 0, "fallacy")])
    empty = tmp_path / "empty.jsonl"
    empty.write_text("\n", encoding="utf-8")
    args = ["chunks", "--states", str(states), "--records", str(empty)]
    assert census.main(args) == 3


# --------------------------------------------------------------------------
# quotes
# --------------------------------------------------------------------------
#: 2 000 characters of distinct words; the walk reads [0, 500).
TEXT = " ".join("word%03d" % i for i in range(250))


def _judge_world(tmp_path, kept, tag="t1", judge="l6"):
    root = tmp_path / "results"
    states = root / "panel_cycles" / tag / "states"
    states.mkdir(parents=True)
    (states / "state_full_docA.json").write_text(
        json.dumps(_state(TEXT, [0])), encoding="utf-8"
    )
    passes = root / f"judge_panel_3375_{tag}_{judge}_p1"
    passes.mkdir()
    (passes / "docA.json").write_text(
        json.dumps({"opaque_id": "docA", "kept": kept}), encoding="utf-8"
    )
    (passes / "META.json").write_text("{}", encoding="utf-8")
    consensus = root / f"judge_panel_3375_{tag}_{judge}_cons6"
    consensus.mkdir()
    (consensus / "docA.json").write_text(
        json.dumps({"opaque_id": "docA", "kept": kept}), encoding="utf-8"
    )
    return root


def _quote(code, quote, severity=None):
    return {"code": code, "severity": severity, "document_quote": quote}


KEPT = [
    _quote("M2", "word001 word002", "severe"),  # read by the walk
    _quote("M2", "word200 word201", "severe"),  # far from it
    _quote("M1", "word003 word004", "moderate"),
    _quote("S1", "word010 word011"),
    _quote("S2", "word1"),  # under 12 characters
    _quote("S3", "nothing of the kind is here"),
]


def _rows(result, judge="all"):
    return {row["item_class"]: row for row in result["rows"] if row["judge"] == judge}


def test_severe_losses_are_read_against_strengths(tmp_path):
    root = _judge_world(tmp_path, KEPT)
    result = census.quotes_census(root, ["t1"], ["l6"], min_chars=100)
    assert result["passes"] == {"t1/l6": 1}  # the consensus directory is not a pass
    rows = _rows(result)
    assert (rows["M/severe"]["located"], rows["M/severe"]["read"]) == (2, 1)
    assert rows["M/severe"]["share"] == 0.5
    assert rows["M/moderate"]["share"] == 1.0
    assert rows["S"]["items"] == 3
    assert (rows["S"]["located"], rows["S"]["read"]) == (1, 1)
    assert (rows["S"]["no_quote"], rows["S"]["not_located"]) == (1, 1)
    assert _rows(result, "l6") == {
        key: dict(row, judge="l6") for key, row in rows.items()
    }
    assert result["chars"] == {
        "total": len(TEXT),
        "read": 500,
        "share": 500 / len(TEXT),
    }


def test_documents_not_longer_than_the_floor_are_left_out(tmp_path):
    root = _judge_world(tmp_path, KEPT)
    result = census.quotes_census(root, ["t1"], ["l6"], min_chars=len(TEXT))
    assert result["documents"] == {"states": 1, "long": 0, "walk_recorded": 0}
    assert result["rows"] == []


def test_a_quote_cut_at_its_end_is_found_by_its_head():
    text = (
        "Here the argument goes on, at length, about the thing under discussion today."
    )
    norm, positions = census.folded(text + " " + TEXT)
    quote = census.folded(text[:65] + " and then something else entirely")[0].strip()
    # found by its first 60 characters; the span keeps the quote's length
    first, last = census.locate_quote(norm, positions, quote)
    assert first == 0
    assert last == positions[len(quote) - 1] + 1
    assert census.locate_quote(norm, positions, "nowhere " * 10) is None


def test_accents_and_punctuation_are_folded():
    norm, positions = census.folded("Voilà — l’été, déjà !")
    assert norm.strip() == "voila l ete deja"
    assert positions[0] == 0


@pytest.mark.parametrize(
    "spans,length,size,expected",
    [
        ([(0, 500)], 2000, 1, 500 / 2000),
        ([(0, 500)], 2000, 101, 500 / 1900),
        ([(1000, 1500)], 2000, 101, 600 / 1900),
        ([(0, 500), (500, 600)], 2000, 101, 600 / 1900),
        ([], 2000, 10, 0.0),
    ],
)
def test_the_share_a_randomly_placed_passage_would_have(spans, length, size, expected):
    assert census.chance_of_reading(spans, length, size) == pytest.approx(expected)
    # the same count, by enumeration
    starts = range(max(length - size, 0) + 1)
    hits = sum(census.overlaps(spans, s, s + size) for s in starts)
    assert census.chance_of_reading(spans, length, size) == hits / len(starts)


def test_the_quote_report_has_its_header_and_table(tmp_path, capsys):
    root = _judge_world(tmp_path, KEPT)
    args = ["quotes", "--results-root", str(root), "--tags", "t1", "--judge", "l6"]
    assert census.main(args + ["--min-chars", "100"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("provenance: ")
    assert "| all | M/severe | 2 | 2 | 1 | 0.500 |" in out


def test_no_judge_pass_is_no_measure(tmp_path):
    root = _judge_world(tmp_path, KEPT)
    args = ["quotes", "--results-root", str(root), "--tags", "t1", "--judge", "g5"]
    assert census.main(args + ["--min-chars", "100"]) == 3


def test_no_state_for_the_tags_is_no_measure(tmp_path):
    root = _judge_world(tmp_path, KEPT)
    args = ["quotes", "--results-root", str(root), "--tags", "t9", "--judge", "l6"]
    assert census.main(args) == 2
