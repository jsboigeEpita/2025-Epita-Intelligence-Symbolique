# -*- coding: utf-8 -*-
"""#3903 (item 130) — the free replay of the formal lenses' priority set.

The replay is the issue's ask 3 and 4: what the three formal sites examine
under each arm of the switch (unarmed, half the seats to the targets, every
target), and what the convergence names once the outputs the lever moves are
replayed. It reads recorded states, makes no model call and no JVM call, and
prints counts and panel labels — never a passage.

What these witnesses hold:

* a directory with no state is not a panel of zeroes, it is no panel at all;
* the lens halves partition the production order — a lens that production
  draws from the frame but the instrument neither rebuilds nor holds would
  silently count on the recorded frame;
* a held lens names no unit outside the replayed frame, a rebuilt one keeps
  the units it names;
* the signal set handed to the resolver is the one it reads (the production
  seam ``resolve_convergences(..., signals=...)``);
* the population control separates a faithful replay from an unfaithful one,
  and the exit code says which one was measured;
* the labels follow the panel position when a panel file is given, and file
  order — said so — when it is not (#3910).

Stub seat: hand-written states, invented text, no corpus, no key.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Dict, List

import pytest

REPO_ROOT = Path(__file__).resolve().parents[4]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.panel import formal_lens_priority_replay as replay  # noqa: E402

UNITS = ("u1", "u2", "u3")


def _state(*, recorded: bool = True) -> Dict[str, Any]:
    """A recorded state: three units, no sophisme, invented prose."""
    state: Dict[str, Any] = {
        "raw_text": " ".join(f"passage {unit} de la clairiere." for unit in UNITS),
        "identified_arguments": {unit: f"passage {unit}" for unit in UNITS},
        "argument_provenance": {
            unit: {"producer": "llm_extract", "source_quote": f"passage {unit}"}
            for unit in UNITS
        },
    }
    if recorded:
        state["analysis_coverage"] = {
            site: {"unit_ids": list(UNITS)} for site in replay.SITES
        }
    return state


def _write(directory: Path, doc: str, payload: Dict[str, Any]) -> None:
    (directory / f"state_full_{doc}.json").write_text(
        json.dumps(payload), encoding="utf-8"
    )


def _signals(spec: Dict[str, List[str]]) -> Dict[str, List[Any]]:
    """A signal set as the resolver reads it — the real record, invented."""
    lc, _nd = replay._lenses()
    return {
        unit: [
            lc.LensSignal(
                lens=lens,
                roles=(lc.ROLE_FRAGILE,),
                detail="",
                records=((f"fixture:{lens}", f"unit:{unit}", "observation"),),
            )
            for lens in lenses
        ]
        for unit, lenses in spec.items()
    }


def _routes() -> Dict[str, Any]:
    """A synthetic ledger: every lens discriminates and none is coverage."""
    row = lambda value: {  # noqa: E731 — a row literal, twice
        "present": 1,
        "discriminates": value,
        "credited_passes": 0,
        "consistent_only": 0,
        "unread": 0,
    }
    lc, _nd = replay._lenses()
    return lc.credit_routes(
        {
            "about": "synthetic ledger for the #3903 witnesses",
            "tags": {
                "cXX": {
                    "lX": {
                        "documents": 1,
                        "lenses": {lens: row(1) for lens in lc.LENS_ORDER},
                    }
                }
            },
        }
    )


def test_a_directory_without_a_state_is_not_a_zero(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = replay.main(["--states-dir", str(tmp_path)])
    out = capsys.readouterr().out
    assert code == replay.EXIT_NO_STATE
    assert "no state loaded: a zero is not a measure" in out


def test_the_two_lens_halves_partition_the_production_order() -> None:
    """Neither half may forget a lens the production order carries."""
    lc, _nd = replay._lenses()
    rebuilt = set(replay.rebuilt_lenses())
    held = set(replay.held_lenses())
    assert rebuilt.isdisjoint(held)
    assert rebuilt | held == set(lc.LENS_ORDER)
    assert lc.LENS_ASPIC in held  # the only lens drawn from the frame today


def test_a_held_lens_names_no_unit_outside_the_replayed_frame() -> None:
    lc, _nd = replay._lenses()
    signals = _signals(
        {
            "u1": [lc.LENS_ASPIC, lc.LENS_FALLACY],
            "u2": [lc.LENS_DELP],
            "u3": [lc.LENS_ASPIC],
        }
    )
    kept = replay.restrict_to_frame(signals, {"u1"})
    assert sorted(kept) == ["u1", "u2"]
    assert [signal.lens for signal in kept["u1"]] == [
        lc.LENS_ASPIC,
        lc.LENS_FALLACY,
    ]
    assert [signal.lens for signal in kept["u2"]] == [lc.LENS_DELP]


def test_the_handed_signals_are_the_ones_the_resolver_reads() -> None:
    """The production seam: a caller that holds the signals passes them, and
    the record is left aside — the replay's whole point."""
    lc, _nd = replay._lenses()
    routes = _routes()
    state = _state()
    signals = _signals({"u1": [lc.LENS_BIPOLAR, lc.LENS_JTMS, lc.LENS_FALLACY]})
    handed = replay.convergence_figure(state, routes, signals=signals)
    assert handed["convergences"] == 1
    assert handed["max_lenses"] == 3
    assert lc.resolve_convergences(state, routes, signals=signals) != []
    assert lc.resolve_convergences(state, routes) == []
    assert replay.convergence_figure(state, routes)["convergences"] == 0


def test_a_faithful_replay_exits_zero(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _write(tmp_path, "doc_a", _state())
    code = replay.main(["--states-dir", str(tmp_path)])
    out = capsys.readouterr().out
    assert code == replay.EXIT_OK
    assert "jtms=ok aspic=ok af_family_frame=ok" in out


def test_an_unfaithful_replay_says_what_it_measured(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    state = _state()
    state["analysis_coverage"]["jtms"]["unit_ids"] = ["u9"]
    _write(tmp_path, "doc_a", state)
    code = replay.main(["--states-dir", str(tmp_path)])
    out = capsys.readouterr().out
    assert code == replay.EXIT_CONTROL_FAILED
    assert "jtms=FAILED" in out
    assert "what these lines measure is the replay, not the run" in out


def test_the_labels_follow_the_panel_position(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _write(tmp_path, "doc_a", _state())
    _write(tmp_path, "doc_b", _state())
    panel = tmp_path / "panel.txt"
    panel.write_text("doc_b\ndoc_a\n", encoding="utf-8")
    code = replay.main(["--states-dir", str(tmp_path), "--panel-file", str(panel)])
    out = capsys.readouterr().out
    assert code == replay.EXIT_OK
    assert "labels: d<N> = position in the panel file" in out
    assert "d0 units=3" in out and "d1 units=3" in out


def test_without_a_panel_the_labels_say_they_are_file_order(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _write(tmp_path, "doc_b", _state())
    _write(tmp_path, "doc_a", _state())
    code = replay.main(["--states-dir", str(tmp_path)])
    out = capsys.readouterr().out
    assert code == replay.EXIT_OK
    # the father's sentence (#3910): one wording for every instrument
    assert "labels: s<N> = state-file order — not a panel position" in out
    assert "s0 units=3" in out


def test_the_cycle_panel_is_taken_without_the_option(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """#3910: a cycle records the panel it ran with, and this replay reads it —
    a cycle's lines then follow the order of its own verdict tables."""
    _write(tmp_path, "doc_b", _state())
    _write(tmp_path, "doc_a", _state())
    panel = tmp_path / "panel.txt"
    panel.write_text("doc_a\ndoc_b\n", encoding="utf-8")
    (tmp_path / "cycle.json").write_text(
        json.dumps({"panel_file": str(panel)}), encoding="utf-8"
    )
    code = replay.main(["--states-dir", str(tmp_path)])
    out = capsys.readouterr().out
    assert code == replay.EXIT_OK
    assert "labels: d<N> = position in the panel file" in out
    assert "d0 units=3" in out and "d1 units=3" in out
    assert not [line for line in out.splitlines() if line.startswith("s")]


def _pillar_state() -> Dict[str, Any]:
    """A recorded state with a reading: a thesis on ``u1``, a pillar on
    ``u2``, and a pillar whose passage no unit overlaps."""
    state = _state(recorded=False)
    state["argument_provenance"] = {
        unit: {
            "producer": "witness",
            "offset": index * 100,
            "source_quote": f"passage {unit}",
        }
        for index, unit in enumerate(UNITS)
    }
    state["defining_moves"] = {
        "moves": [
            {"slot": "thesis", "offset": 0, "quote": "passage u1"},
            {"slot": "pillar", "offset": 100, "quote": "passage u2"},
            {"slot": "pillar", "offset": 500, "quote": "absent invented words"},
        ]
    }
    state["analysis_coverage"] = {"af_family_frame": {"unit_ids": list(UNITS)}}
    return state


def test_the_pillar_census_counts_claims_and_seats_without_document_text(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _write(tmp_path, "doc_a", _pillar_state())
    panel = tmp_path / "panel.txt"
    panel.write_text("doc_a\n", encoding="utf-8")

    code = replay.main(
        ["--states-dir", str(tmp_path), "--panel-file", str(panel), "--pillars"]
    )

    out = capsys.readouterr().out
    assert code == replay.EXIT_OK
    assert "d0 | 3 | 2 | 2 | 1" in out
    assert "TOTAL | 3 | 2 | 2 | 1" in out
    assert "passage u1" not in out
    assert "absent invented words" not in out


def test_the_pillar_census_names_a_document_without_a_population(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A document whose state holds no unit is named on its own row, never
    printed as a panel member made of zeroes: the totals are the populated
    documents'."""
    _write(tmp_path, "doc_a", _pillar_state())
    _write(tmp_path, "doc_b", {"raw_text": "rien.", "identified_arguments": {}})
    panel = tmp_path / "panel.txt"
    panel.write_text("doc_a\ndoc_b\n", encoding="utf-8")

    code = replay.main(
        ["--states-dir", str(tmp_path), "--panel-file", str(panel), "--pillars"]
    )

    out = capsys.readouterr().out
    assert code == replay.EXIT_OK
    rows = [line for line in out.splitlines() if line.split(" | ")[0] in ("d0", "d1")]
    assert len(rows) == 2
    assert rows[1] == "d1 | no population | - | - | - | - | -"
    assert rows[0].count(" | ") == rows[1].count(" | "), "one width for the table"
    assert rows[0].startswith("d0 | 3 | 2 | 2 | 1 | ")
    assert "TOTAL | 3 | 2 | 2 | 1" in out


def test_the_pillar_census_names_a_missing_first_reading() -> None:
    sel = replay._selection()
    line = replay.pillar_line("d0", _state(recorded=False))
    assert line["arms"]["pillars"]["claims_seated"] == 0
    assert line["record"]["formal_priority_fallback"] == "no first reading available"
    assert line["record"]["formal_priority_fallback_arm"] == sel.FORMAL_PRIORITY_OFF


def test_a_panel_file_that_cannot_be_read_is_no_measure(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The instrument took ``--panel-file`` before #3910 and let the parser's
    error end the run as a traceback: a file-order fallback would have been
    the confusion #3910 closes."""
    _write(tmp_path, "doc_a", _state())
    panel = tmp_path / "panel.txt"
    panel.write_text("# a comment and nothing else\n", encoding="utf-8")
    code = replay.main(["--states-dir", str(tmp_path), "--panel-file", str(panel)])
    out = capsys.readouterr().out
    assert code == replay.EXIT_NO_STATE
    assert "panel file refused: " in out and "panel.txt" in out
    assert " units=" not in out
