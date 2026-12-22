# -*- coding: utf-8 -*-
"""#4037 — the free census of the first reading's moves inside an editorial note.

The instrument reads the door's OWN reading (``first_reading.quote_placement``
— every occurrence of the quote through the locator's three passes, each
tested with ``first_reading.unit_editorial_span`` on the recorded raw text)
on every recorded move, and prints labels and counts only. The witnesses
below pin, on synthetic states, what each class means — a quote whose every
occurrence lies inside a note is ``inside``, one that only crosses its edge
is ``outside``, one that occurs both in the speech and in a note is
``mixed``, a move whose quote the locator does not find and with no usable
offset is ``unplaced`` and is never folded into ``outside`` — what ``slots``
and ``thesis`` count, the label convention (#3910: ``s<N>`` without a panel
file, ``d<N>`` with one), the per-label sums, and the two exits that are no
measure at all.

Synthetic ids and invented sentences only: no source name, no corpus word.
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

from scripts.panel import first_reading_editorial_census as census  # noqa: E402

_SPEECH = "La reforme proposee par l'orateur repose sur trois piliers consecutifs."
_NOTE = "[Note de l'editeur : le debut du manuscrit manque, le texte commence ici.]"
_NOTE_QUOTE = "le debut du manuscrit manque, le texte commence ici"
_EDGE_QUOTE = "trois piliers consecutifs. [Note de l'editeur : le debut"
_RAW = _SPEECH + " " + _NOTE + " " + _SPEECH + "Fin de la troisieme phrase du discours."
_SECOND_SPEECH = _SPEECH + "Fin de la troisieme phrase du discours."
_NOTATION = "La reforme est juste [voir p. 112], disent les auteurs [sic]."
# #4037 review — the same words in the note AND in the speech, the two orders.
_MIXED_SPEECH_FIRST_RAW = (
    _SPEECH + " Un autre passage reprend : " + _NOTE_QUOTE + ". " + _NOTE
)
_MIXED_NOTE_FIRST_RAW = (
    _NOTE + " Un autre passage reprend : " + _NOTE_QUOTE + ". " + _SPEECH
)
_ABSENT_QUOTE = "une citation qui ne figure nulle part dans le document"


def _move(quote: str, offset: Any, **fields: Any) -> Dict[str, Any]:
    return {"kind": "claim", "quote": quote, "offset": offset, **fields}


def _state(moves: list, raw: str = _RAW) -> Dict[str, Any]:
    return {"raw_text": raw, "defining_moves": {"moves": moves, "status": "ok"}}


def _write(directory: Path, doc: str, state: Dict[str, Any]) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    (directory / f"state_full_{doc}.json").write_text(
        json.dumps({"state": state}), encoding="utf-8"
    )


class TestOneMoveAgainstTheDoorsTest:
    def test_entirely_inside_the_note_is_inside(self):
        move = _move(_NOTE_QUOTE, _RAW.index(_NOTE_QUOTE), slot="thesis")
        assert census.move_class(_RAW, move) == "inside"

    def test_outside_every_note_is_outside(self):
        move = _move(_SECOND_SPEECH, _RAW.index(_SECOND_SPEECH))
        assert census.move_class(_RAW, move) == "outside"

    def test_a_quote_crossing_the_notes_edge_is_outside(self):
        """The door's rule is « entirely inside », not « touching a bracket »:
        a quote that begins in the speech and ends in the note keeps its
        class of a speaker's move."""
        assert census.move_class(_RAW, _move(_EDGE_QUOTE, _RAW.index(_EDGE_QUOTE))) == (
            "outside"
        )

    def test_a_quote_the_speech_and_the_note_both_carry_is_mixed(self):
        """#4037 review — the same words in the note and in the speech: the
        speaker said them, and the note repeats them. Both orders class the
        move the same way — the order of the text decides nothing."""
        for raw in (_MIXED_SPEECH_FIRST_RAW, _MIXED_NOTE_FIRST_RAW):
            move = _move(_NOTE_QUOTE, raw.index(_NOTE_QUOTE), slot="thesis")
            assert census.move_class(raw, move) == "mixed"

    def test_the_class_reads_every_occurrence_not_the_recorded_offset(self):
        """#4037 review — a located quote is classed by its occurrences: an
        offset in the note does not make the speaker's words editorial when
        the speech carries them too, and a missing offset is no bar when the
        locator finds the quote."""
        raw = _MIXED_NOTE_FIRST_RAW
        in_note = raw.index(_NOTE_QUOTE)
        assert census.move_class(raw, _move(_NOTE_QUOTE, in_note)) == "mixed"
        assert census.move_class(raw, _move(_NOTE_QUOTE, None)) == "mixed"
        outside = raw.index(_SPEECH)
        assert census.move_class(raw, _move(_SPEECH, outside)) == "outside"
        assert census.move_class(raw, _move(_SPEECH, None)) == "outside"
        assert census.move_class(_RAW, _move(_NOTE_QUOTE, None)) == "inside"

    @pytest.mark.parametrize(
        "offset, quote",
        [
            (None, _ABSENT_QUOTE),
            ("12", _ABSENT_QUOTE),
            (True, _ABSENT_QUOTE),
            (-1, _ABSENT_QUOTE),
            (len(_RAW) + 5, _ABSENT_QUOTE),
            (_RAW.index(_NOTE_QUOTE), ""),
        ],
    )
    def test_no_usable_position_is_unplaced(self, offset: Any, quote: str):
        assert census.move_class(_RAW, _move(quote, offset)) == "unplaced"

    def test_the_class_agrees_with_the_production_helper(self):
        """Not a copy of the rule: the class IS the sign of the helper's
        answer over the same three arguments."""
        from argumentation_analysis.agents.core.reading.first_reading import (
            unit_editorial_span,
        )

        for quote in (_NOTE_QUOTE, _SECOND_SPEECH, _EDGE_QUOTE):
            offset = _RAW.index(quote)
            inside = unit_editorial_span(_RAW, offset, quote) is not None
            assert census.move_class(_RAW, _move(quote, offset)) == (
                "inside" if inside else "outside"
            )


class TestTheCounts:
    def test_notes_counts_the_bracketed_spans_reaching_the_floor(self):
        assert census.notes_in(_RAW) == 1
        assert census.notes_in(_NOTATION) == 0
        assert census.notes_in(_RAW + " " + _NOTE) == 2

    def test_measure_sums_each_class_and_the_slots_the_door_drops(self):
        state = _state(
            [
                _move(
                    _NOTE_QUOTE, _RAW.index(_NOTE_QUOTE), slot="thesis", kind="thesis"
                ),
                _move(
                    "le texte commence ici",
                    _RAW.index("le texte commence ici"),
                    slot="mechanism",
                ),
                _move(_SECOND_SPEECH, _RAW.index(_SECOND_SPEECH), slot="pillar"),
                _move("une citation sans position", None),
                "not a move",
            ]
        )
        one = census.measure(state)
        assert one == {
            "moves": 4,
            "inside": 2,
            "mixed": 0,
            "outside": 1,
            "unplaced": 1,
            "notes": 1,
            "slots": 2,
            "thesis": True,
        }

    def test_measure_counts_the_mixed_case_and_it_is_not_a_lost_slot(self):
        """#4037 review — the mixed case is counted in its own column; the
        move stays the speaker's, so its slot is NOT counted among the slots
        the door drops and a mixed thesis does not read thesis_inside."""
        state = _state(
            [
                _move(
                    _NOTE_QUOTE,
                    _MIXED_NOTE_FIRST_RAW.index(_NOTE_QUOTE),
                    slot="thesis",
                    kind="thesis",
                ),
                _move(_SPEECH, _MIXED_NOTE_FIRST_RAW.index(_SPEECH), slot="pillar"),
            ],
            raw=_MIXED_NOTE_FIRST_RAW,
        )
        one = census.measure(state)
        assert one == {
            "moves": 2,
            "inside": 0,
            "mixed": 1,
            "outside": 1,
            "unplaced": 0,
            "notes": 1,
            "slots": 0,
            "thesis": False,
        }

    def test_a_thesis_outside_every_note_reads_false(self):
        state = _state(
            [_move(_SECOND_SPEECH, _RAW.index(_SECOND_SPEECH), slot="thesis")]
        )
        assert census.measure(state)["thesis"] is False

    def test_a_state_without_text_or_record_is_zero_not_a_crash(self):
        assert census.measure({}) == {
            "moves": 0,
            "inside": 0,
            "mixed": 0,
            "outside": 0,
            "unplaced": 0,
            "notes": 0,
            "slots": 0,
            "thesis": False,
        }


class TestTheRender:
    def test_without_a_panel_the_labels_are_file_order_and_the_sums_per_label(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ):
        _write(
            tmp_path,
            "doc_b",
            _state([_move(_SECOND_SPEECH, _RAW.index(_SECOND_SPEECH))]),
        )
        _write(
            tmp_path,
            "doc_a",
            _state(
                [
                    _move(_NOTE_QUOTE, _RAW.index(_NOTE_QUOTE), slot="thesis"),
                    _move("sans position", None),
                ]
            ),
        )
        code = census.main([str(tmp_path)])
        out = capsys.readouterr().out
        assert code == 0
        assert "labels: s<N> = state-file order" in out
        assert (
            "s0: moves=2 inside=1 mixed=0 outside=0 unplaced=1 notes=1 slots=1 "
            "thesis_inside=yes" in out
        )
        assert (
            "s1: moves=1 inside=0 mixed=0 outside=1 unplaced=0 notes=1 slots=0 "
            "thesis_inside=no" in out
        )
        assert "BY DOCUMENT LABEL (all directories)" in out
        assert (
            "s0: moves=2 inside=1 mixed=0 outside=0 unplaced=1 slots=1 "
            "thesis_inside=yes" in out.split("BY DOCUMENT LABEL")[1]
        )
        assert (
            "TOTAL: moves=3 inside=1 mixed=0 outside=1 unplaced=1 slots=1 "
            "thesis_inside=yes" in out
        )
        assert "model calls: 0" in out
        assert "doc_a" not in out and "doc_b" not in out

    def test_with_a_panel_the_labels_are_panel_positions(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ):
        _write(
            tmp_path,
            "doc_b",
            _state([_move(_SECOND_SPEECH, _RAW.index(_SECOND_SPEECH))]),
        )
        _write(tmp_path, "doc_a", _state([_move(_NOTE_QUOTE, _RAW.index(_NOTE_QUOTE))]))
        panel = tmp_path / "panel.txt"
        panel.write_text("doc_b\ndoc_a\n", encoding="utf-8")
        code = census.main([str(tmp_path), "--panel-file", str(panel)])
        out = capsys.readouterr().out
        assert code == 0
        assert "labels: d<N> = position in the panel file" in out
        assert "d0: moves=1 inside=0 mixed=0 outside=1 unplaced=0" in out
        assert "d1: moves=1 inside=1 mixed=0 outside=0 unplaced=0" in out
        assert "TOTAL: moves=2 inside=1 mixed=0 outside=1 unplaced=0" in out

    def test_a_mixed_move_prints_in_its_own_column(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ):
        """#4037 review — the census's reply to « how many moves fall in the
        mixed case »: a column of its own, on the state line, the label sums
        and the TOTAL."""
        _write(
            tmp_path,
            "doc_a",
            _state(
                [
                    _move(
                        _NOTE_QUOTE,
                        _MIXED_NOTE_FIRST_RAW.index(_NOTE_QUOTE),
                        slot="thesis",
                    ),
                    _move(_SPEECH, _MIXED_NOTE_FIRST_RAW.index(_SPEECH)),
                ],
                raw=_MIXED_NOTE_FIRST_RAW,
            ),
        )
        code = census.main([str(tmp_path)])
        out = capsys.readouterr().out
        assert code == 0
        assert (
            "s0: moves=2 inside=0 mixed=1 outside=1 unplaced=0 notes=1 slots=0 "
            "thesis_inside=no" in out
        )
        assert (
            "TOTAL: moves=2 inside=0 mixed=1 outside=1 unplaced=0 slots=0 "
            "thesis_inside=no" in out
        )

    def test_a_directory_with_no_state_is_no_measure(self, tmp_path: Path):
        assert census.main([str(tmp_path)]) == census.EXIT_NO_STATES

    def test_a_missing_directory_or_an_unreadable_panel_is_refused(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ):
        assert census.main([str(tmp_path / "absent")]) == census.EXIT_NO_STATES
        _write(tmp_path, "doc_a", _state([]))
        empty_panel = tmp_path / "empty_panel.txt"
        empty_panel.write_text("", encoding="utf-8")
        assert census.main([str(tmp_path), "--panel-file", str(empty_panel)]) == (
            census.EXIT_NO_STATES
        )
        out = capsys.readouterr().out
        assert "not a directory" in out
        assert "the panel file is refused" in out
