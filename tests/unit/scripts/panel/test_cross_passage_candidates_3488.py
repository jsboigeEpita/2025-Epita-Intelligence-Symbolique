"""#3488 (item 113) — the candidate-pair census over recorded states.

The instrument reads recorded states, makes no model call, and prints counts
and opaque labels. What it must NOT do is pass an absence off as a
measurement: a directory that holds no state is not a panel of zeroes, it is
no panel at all, and the exit code says so. And where a record carries the
count, the replay compares it to what the code now recomputes — a replay that
disagrees with the record is the drift this file exists to catch.

Stub seat, no key, no network, no corpus: the states are written by hand with
made-up moves and no document text.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Dict

import pytest

REPO_ROOT = Path(__file__).resolve().parents[4]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.panel import cross_passage_candidates_3488 as instrument  # noqa: E402

_QUOTES = [
    "La thèse soutient que la mesure a fait ses preuves partout.",
    "Le mécanisme invoqué est un mécanisme de marché, sans exception.",
] + [
    f"Un pilier de la thèse : le compte rendu numéro {index}." for index in range(1, 12)
]


def _moves(count: int, unpositioned=()) -> list:
    moves = []
    for index in range(count):
        slot = "thesis" if index == 0 else ("mechanism" if index == 1 else "pillar")
        moves.append(
            {
                "kind": "claim",
                "slot": slot,
                "quote": _QUOTES[index],
                "offset": None if index in unpositioned else 400 * (index + 1),
            }
        )
    return moves


def _state(
    count: int = 2, *, record: Dict[str, Any] | None = None, **kwargs
) -> Dict[str, Any]:
    """A recorded state: made-up moves, no corpus text."""
    state: Dict[str, Any] = {"defining_moves": {"moves": _moves(count, **kwargs)}}
    if record is not None:
        state["cross_passage_consistency"] = record
    return state


def _write(directory: Path, name: str, payload: object) -> None:
    (directory / name).write_text(json.dumps(payload), encoding="utf-8")


def test_a_directory_without_a_state_is_not_a_zero(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = instrument.main([str(tmp_path)])
    out = capsys.readouterr().out
    assert code == instrument.EXIT_NO_STATES
    assert "no state file loaded" in out
    assert "not a zero" in out


def test_a_missing_directory_is_not_a_measurement(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = instrument.main([str(tmp_path / "absent")])
    assert code == instrument.EXIT_NO_STATES
    assert "not a directory" in capsys.readouterr().out


def test_the_counts_are_the_producers_own(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Two positioned carriers: one candidate pair, one call, nothing left out."""
    _write(tmp_path, "state_full_0.json", _state(2))
    code = instrument.main([str(tmp_path)])
    out = capsys.readouterr().out
    assert code == instrument.EXIT_OK
    assert "state files loaded=1" in out
    assert "candidate_pairs=1" in out
    assert "selected=2 left_out=0" in out
    assert "with_candidate_pairs=1 without=0 sum_candidate_pairs=1" in out
    assert "documents_with_left_out=0 sum_left_out=0" in out


def test_a_slot_without_a_position_is_not_a_candidate(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The producer only decides pairs a reader could locate: no position, no pair."""
    _write(tmp_path, "state_full_0.json", _state(2, unpositioned=(1,)))
    instrument.main([str(tmp_path)])
    out = capsys.readouterr().out
    assert "candidate_pairs=0" in out
    assert "with_candidate_pairs=0 without=1" in out


def test_seven_carriers_fit_the_one_call(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The production plan, not a second definition (#4062): 21 pairs, one
    call, nothing left out."""
    _write(tmp_path, "state_full_0.json", _state(7))
    instrument.main([str(tmp_path)])
    out = capsys.readouterr().out
    assert "candidate_pairs=21 | selected=7 left_out=0" in out
    assert "documents_with_left_out=0 sum_left_out=0" in out


def test_a_carrier_beyond_the_call_cap_is_counted_as_left_out(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """#4062 — thirteen carriers against a cap of twelve: the call takes
    twelve, the replay says one was left out, and the total says so too."""
    _write(tmp_path, "state_full_0.json", _state(13))
    instrument.main([str(tmp_path)])
    out = capsys.readouterr().out
    assert "candidate_pairs=78 | selected=12 left_out=1" in out
    assert "documents_with_left_out=1 sum_left_out=1" in out


def test_a_record_without_the_count_reads_as_absent_never_as_zero(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """An old record did not measure the count: the replay says so."""
    _write(
        tmp_path,
        "state_full_0.json",
        _state(2, record={"status": "checked", "checked": 2, "findings": []}),
    )
    instrument.main([str(tmp_path)])
    out = capsys.readouterr().out
    assert "candidate_pairs=absent agrees=n/a" in out
    assert "without_the_count=1" in out


def test_a_record_that_disagrees_with_the_code_is_named(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The drift control: the recorded count against the recomputed one."""
    _write(
        tmp_path,
        "state_full_0.json",
        _state(2, record={"status": "checked", "candidate_pairs": 9}),
    )
    instrument.main([str(tmp_path)])
    out = capsys.readouterr().out
    assert "candidate_pairs=9 agrees=no" in out
    assert "disagrees=1" in out


def test_a_record_that_agrees_says_so(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _write(
        tmp_path,
        "state_full_0.json",
        _state(3, record={"status": "checked", "candidate_pairs": 3}),
    )
    instrument.main([str(tmp_path)])
    out = capsys.readouterr().out
    assert "candidate_pairs=3 agrees=yes" in out
    assert "agrees=1 disagrees=0" in out


def test_a_record_carrying_an_unknown_count_is_not_a_disagreement(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """``None`` means the producer never computed it — never « zero » nor « wrong »."""
    _write(
        tmp_path,
        "state_full_0.json",
        _state(2, record={"status": "checked", "candidate_pairs": None}),
    )
    instrument.main([str(tmp_path)])
    out = capsys.readouterr().out
    assert "candidate_pairs=None agrees=unknown" in out
    assert "count_unknown=1" in out
    assert "disagrees=0" in out


def test_the_output_opens_with_its_provenance(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _write(tmp_path, "state_full_0.json", _state(2))
    instrument.main([str(tmp_path)])
    first = capsys.readouterr().out.splitlines()[0]
    assert first.startswith(
        "provenance: python scripts/panel/cross_passage_candidates_3488.py"
    )
    assert str(tmp_path) in first
    assert "head=" in first
    assert "dirty=" in first
    assert "state files loaded=1" in first
    assert "model calls: 0" in first
    digest = first.split("instrument_sha256=")[1].split(" ")[0]
    assert len(digest) == 12


def test_an_absence_opens_with_its_provenance_too(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = instrument.main([str(tmp_path)])
    out = capsys.readouterr().out
    assert code == instrument.EXIT_NO_STATES
    assert out.splitlines()[0].startswith("provenance:")
    assert "state files loaded=0" in out


def test_the_replay_prints_no_content(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Counts and opaque labels only: no quote, no entry id, no slot text."""
    _write(tmp_path, "state_full_0.json", _state(3))
    instrument.main([str(tmp_path)])
    out = capsys.readouterr().out
    for secret in _QUOTES[:3] + ["s1", "s2", "s3"]:
        assert secret not in out


if __name__ == "__main__":  # pragma: no cover
    pytest.main([__file__])
