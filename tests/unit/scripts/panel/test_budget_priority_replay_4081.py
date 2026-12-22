"""Witnesses for the #4081 free replay (``scripts/panel/budget_priority_replay``).

Synthetic text only, with hand-planted offsets; no model call, no network, no
JVM. A zero without a state is refused (exit 2), a replay that does not return
the recorded selection fails the control (exit 3), and no passage ever reaches
the output.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List

import pytest

from argumentation_analysis.orchestration import selection as sel
from scripts.panel import budget_priority_replay as replay

MARKER = "NEVER_PRINT_THIS_SYNTHETIC_TEXT"
N_UNITS = 90
PILLAR_OFFSET = 1_500  # arg_6: outside every unarmed pick on this state


def _state(
    *, pillar_offset: int = PILLAR_OFFSET, pillar_quote: int = 80
) -> Dict[str, Any]:
    """90 units at 300-char steps over a synthetic text, three central claims.

    By default the pillar's passage is arg_6 (offset 1,500), stated by its own
    unit. With ``pillar_offset=60, pillar_quote=100`` the pillar's claim is
    seated on arg_1 by a bare overlap (20 of 80 characters) and stated by no
    passage at all.
    """
    return {
        "raw_text": (MARKER + " synthetic witness text") * 1_000,
        "identified_arguments": {
            f"arg_{i}": f"invented unit {i} of the synthetic witness"
            for i in range(1, N_UNITS + 1)
        },
        "argument_provenance": {
            f"arg_{i}": {
                "offset": (i - 1) * 300,
                "source_quote": "q" * 80,
                "producer": "witness",
            }
            for i in range(1, N_UNITS + 1)
        },
        "defining_moves": {
            "status": "ok",
            "moves": [
                {
                    "slot": "thesis",
                    "offset": 0,
                    "quote": "q" * 80,
                    "reading": "invented thesis reading",
                },
                {
                    "slot": "mechanism",
                    "offset": 300,
                    "quote": "q" * 80,
                    "reading": "invented mechanism reading",
                },
                {
                    "slot": "pillar",
                    "offset": pillar_offset,
                    "quote": "q" * pillar_quote,
                    "reading": "invented pillar reading",
                },
            ],
        },
        "budget_priority_armed": "",
        "analysis_coverage": {},
    }


def _off_ids(state: Dict[str, Any], n: int) -> List[str]:
    ns = replay._state_ns(state)
    units = sel.merged_population_units(ns)
    picked = sel.select_for_budget(
        units, n, text_length=sel.state_text_length(ns)
    ).selected
    return [str(u.unit_id) for u in picked]


def _record(state: Dict[str, Any], **sites: List[str]) -> Dict[str, Any]:
    out = dict(state)
    out["analysis_coverage"] = {
        name: {"unit_ids": ids, "k": len(ids), "N": N_UNITS}
        for name, ids in sites.items()
    }
    return out


def _write(tmp_path: Path, doc: str, state: Dict[str, Any]) -> Path:
    states = tmp_path / "cycle" / "states"
    states.mkdir(parents=True, exist_ok=True)
    (states / f"state_full_{doc}.json").write_text(
        json.dumps(state, ensure_ascii=False), encoding="utf-8"
    )
    return states


def test_a_long_document_is_measured_on_both_arms_without_printing_any_text(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    base = _state()
    state = _record(base, quality=_off_ids(base, 8))
    states = _write(tmp_path, "doc_alpha", state)

    assert replay.main(["--states-dir", str(states)]) == 0

    out = capsys.readouterr().out
    assert "documents: 1 with more than 25 passages" in out
    assert "central claims named by the reading: 3" in out
    assert "with a stating passage: 3" in out
    # Today's pick takes none of the three claims; claims first takes all three.
    assert "| 8.0 | 0% | 0% | 100% | 100% |" in out
    assert "quality | 8.0 | 0% | 0% | 100% | 100% |" in out
    assert "| 5.0 |" in out  # 8 seats - 3 claims, same on both arms
    assert "| 1/1" in out  # the control: the off replay returned the record
    assert "model calls: 0" in out
    assert "none: the two rules seat the same passages" in out
    # Labels, counts and coverage figures only: no text, no quote, no reading.
    assert MARKER not in out
    assert "invented unit" not in out
    assert "invented pillar reading" not in out
    assert "qqqqqqqq" not in out


def test_without_a_panel_the_labels_are_file_order(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    base = _state()
    states = _write(tmp_path, "doc_alpha", _record(base, quality=_off_ids(base, 8)))

    assert replay.main(["--states-dir", str(states)]) == 0
    out = capsys.readouterr().out
    assert "labels: s<N> = state-file order — not a panel position" in out


def test_with_a_panel_the_label_is_the_panel_position(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    base = _state()
    states = _write(tmp_path, "doc_alpha", _record(base, quality=_off_ids(base, 8)))
    panel = tmp_path / "panel.txt"
    panel.write_text("doc_alpha\n", encoding="utf-8")

    assert replay.main(["--states-dir", str(states), "--panel-file", str(panel)]) == 0
    out = capsys.readouterr().out
    assert "labels: d<N> = position in the panel file" in out
    # The document id itself is not a label of the table.
    assert "doc_alpha" not in out.replace(str(panel), "")


def test_a_recorded_selection_the_off_replay_does_not_return_fails_the_control(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    base = _state()
    drifted = [f"arg_{i}" for i in range(40, 48)]  # not the unarmed pick
    assert drifted != _off_ids(base, 8)
    states = _write(tmp_path, "doc_alpha", _record(base, quality=drifted))

    assert replay.main(["--states-dir", str(states)]) == 3
    out = capsys.readouterr().out
    assert "CONTROL FAILED on 1 document-site pair(s)" in out
    assert "| 0/1" in out


def test_a_seat_that_states_no_passage_is_named_in_the_geometry_block(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A pillar seated by a bare overlap (20 of 80 characters) and stated by no
    passage: seated claims outnumber examinable ones, and the note says why."""
    base = _state(pillar_offset=60, pillar_quote=100)
    states = _write(tmp_path, "doc_alpha", _record(base, quality=_off_ids(base, 8)))

    assert replay.main(["--states-dir", str(states)]) == 0
    out = capsys.readouterr().out
    assert "central claims named by the reading: 3" in out
    assert "with a stating passage: 2 (the issue's denominator)" in out
    assert "3 claims seated, 2 with a stating passage" in out
    assert "the seat of a pillar claim" in out
    assert "does not state it" in out


def test_no_state_read_exits_two(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    states = tmp_path / "states"
    states.mkdir()

    assert replay.main(["--states-dir", str(states)]) == 2
    assert "no state read" in capsys.readouterr().out


def test_no_document_above_the_threshold_exits_two(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    short = _state()
    short["identified_arguments"] = {
        f"arg_{i}": f"invented unit {i}" for i in range(1, 11)
    }
    short["argument_provenance"] = {
        f"arg_{i}": short["argument_provenance"][f"arg_{i}"] for i in range(1, 11)
    }
    states = _write(tmp_path, "doc_alpha", _record(short, quality=["arg_1"]))

    assert replay.main(["--states-dir", str(states)]) == 2
    assert "above the threshold" in capsys.readouterr().out


def test_an_unreadable_panel_exits_two(tmp_path: Path) -> None:
    base = _state()
    states = _write(tmp_path, "doc_alpha", _record(base, quality=_off_ids(base, 8)))

    assert (
        replay.main(
            ["--states-dir", str(states), "--panel-file", str(tmp_path / "absent.txt")]
        )
        == 2
    )
