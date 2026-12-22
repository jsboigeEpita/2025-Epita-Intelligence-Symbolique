# -*- coding: utf-8 -*-
"""#4037 — the selection reads the SPEAKER's moves, never the editor's note.

A first-reading move whose quote lies entirely inside a bracketed note of the
document is filed ``move_author="editorial"`` with no slot (the door,
``first_reading._file``). It is context about the document: the selection's
four readers of « what the speaker does » — the anchors a gap move supplies
(#3518), the units a claim rests on (#3511), the residue naming why a move
was not examined (#3511), the moves a lens retained a finding on (#3511) —
skip it, each through the one rule (``is_editorial_move`` /
``speaker_moves``), never a local test of their own. The indices of the
remaining moves stay those of ``defining_moves`` order, the list the note
reads them against.

Born red on main (baf8e895f): the note's move was a named move like any
other — it supplied a ``reading_0`` unit, pulled the paragraph's carrier
into priority, was counted in ``named_moves_total`` and bound a finding.

Invented sentences only; no document text, no name, no id.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from argumentation_analysis.orchestration.selection import (
    anchored_units_for_named_moves,
    merged_population_units,
    named_move_residue,
    named_moves_with_retained_finding,
    rests_on_unit_ids,
)

_OPEN = (
    "La premiere phrase prononcee par l'orateur ouvre le debat avec un "
    "chiffre : 42 % de baisse."
)
_NOTE = (
    "[Note de l'editeur : cette preface est ajoutee par le traducteur au "
    "texte source.]"
)
_NOTE_QUOTE = "cette preface est ajoutee par le traducteur"
_CARRIER = "Le rapport officiel chiffre la baisse a 42 % selon ses auteurs."
_GAP = (
    "La troisieme phrase prononcee par l'orateur ne correspond a aucune unite extraite."
)
_PARAGRAPH_1 = _OPEN + " " + _NOTE
_PARAGRAPH_2 = _CARRIER + " " + _GAP
_DOC = _PARAGRAPH_1 + "\n\n" + _PARAGRAPH_2


class _CoverageState:
    """The duck-typed state the selection reads: raw text, population,
    provenance, the reading's record and the coverage book."""

    def __init__(self, raw_text: str):
        self.raw_text = raw_text
        self.identified_arguments: Dict[str, str] = {}
        self.argument_provenance: Dict[str, Dict[str, Any]] = {}
        self.defining_moves: Dict[str, Any] = {"moves": [], "status": "ok"}
        self.analysis_coverage: Dict[str, Any] = {}
        self.coverage_review: Dict[str, Any] = {}

    def record_analysis_coverage(
        self, phase, k, n_total, bands_covered, **kwargs
    ):  # noqa: ANN001, ANN003, E501
        return None

    def add_trace_entry(self, *args, **kwargs):  # noqa: ANN002, ANN003
        return None


def _editorial_move(state_raw: str = _DOC) -> Dict[str, Any]:
    """The note's move as the door files it: marked, positioned, no slot."""
    return {
        "kind": "pillar",
        "reading": "la preface du traducteur",
        "quote": _NOTE_QUOTE,
        "offset": state_raw.index(_NOTE_QUOTE),
        "move_author": "editorial",
    }


def _gap_move(state_raw: str = _DOC) -> Dict[str, Any]:
    """A speaker's move no extracted unit touches (after the note in the
    document: index 1 in ``defining_moves`` order)."""
    return {
        "kind": "claim",
        "slot": "pillar",
        "reading": "la phrase que rien ne couvre",
        "quote": _GAP,
        "offset": state_raw.index(_GAP),
    }


def _state(
    *,
    units: Dict[str, str],
    moves: Optional[List[Dict[str, Any]]] = None,
    review_items: Optional[List[Dict[str, Any]]] = None,
) -> _CoverageState:
    state = _CoverageState(_DOC)
    for arg_id, text in units.items():
        state.identified_arguments[arg_id] = text
        state.argument_provenance[arg_id] = {
            "producer": "llm_extract",
            "offset": _DOC.index(text),
            "source_quote": text,
        }
    if moves is None:
        moves = [_editorial_move(), _gap_move()]
    state.defining_moves["moves"] = moves
    if review_items is not None:
        state.coverage_review = {"status": "ok", "items": review_items}
    return state


def _finding(unit_id: str, family: str) -> Dict[str, Any]:
    return {
        "unit_id": unit_id,
        "routed": {"finding": {"fallacies": [{"family": family}]}},
    }


_TWO_CARRIERS = {"arg_1": _OPEN, "arg_2": _CARRIER}


class TestTheNoteSuppliesNoUnit:
    def test_the_gap_move_keeps_its_index_and_the_note_anchors_nothing(self):
        """The note's move is index 0, the speaker's gap move index 1: only
        ``reading_1`` is minted, for the speaker's move, under the index the
        note reads. Born red on main: ``reading_0`` was minted over the
        note."""
        state = _state(units=_TWO_CARRIERS)
        merged = merged_population_units(state)
        anchored = anchored_units_for_named_moves(state, merged)
        assert [u.unit_id for u in anchored] == ["reading_1"]
        assert anchored[0].source_quote == _GAP

    def test_a_state_with_only_the_note_anchors_nothing(self):
        state = _state(units=_TWO_CARRIERS, moves=[_editorial_move()])
        merged = merged_population_units(state)
        assert anchored_units_for_named_moves(state, merged) == []


class TestTheNotePullsNoCarrierIntoPriority:
    def test_the_carrier_before_the_note_is_not_rested_on(self):
        """``arg_1`` (a figure, in the note's paragraph, starting before it)
        is what the base rule chose for the note's move. The speaker's gap
        move still rests on its own carrier ``arg_2`` — the control that the
        rule itself is alive."""
        state = _state(units=_TWO_CARRIERS)
        merged = merged_population_units(state)
        rests = rests_on_unit_ids(state, merged)
        assert "arg_1" not in rests
        assert rests == frozenset({"arg_2"})

    def test_a_state_with_only_the_note_rests_on_nothing(self):
        state = _state(units=_TWO_CARRIERS, moves=[_editorial_move()])
        merged = merged_population_units(state)
        assert rests_on_unit_ids(state, merged) == frozenset()


class TestTheResidueNamesTheSpeakersMovesOnly:
    def test_the_note_is_neither_examined_nor_unexamined(self):
        """On the merged population alone the gap move is ``no_overlapping_unit``;
        the note's move is absent from both lists and from the total. Born
        red on main: total 2, index 0 filed ``no_overlapping_unit``."""
        state = _state(units=_TWO_CARRIERS)
        merged = merged_population_units(state)
        residue = named_move_residue(state, [], merged)
        assert residue["named_moves_total"] == 1
        assert residue["named_moves_examined"] == []
        assert [
            (entry["index"], entry["reason"]) for entry in residue["named_unexamined"]
        ] == [(1, "no_overlapping_unit")]

    def test_the_budget_reason_still_names_the_speaker_move(self):
        """A population unit over the gap move that the selection did not buy:
        the speaker's move is filed ``budget``; the note is still absent."""
        state = _state(units={**_TWO_CARRIERS, "arg_3": _GAP})
        merged = merged_population_units(state)
        residue = named_move_residue(state, [], merged)
        assert residue["named_moves_total"] == 1
        assert [
            (entry["index"], entry["reason"]) for entry in residue["named_unexamined"]
        ] == [(1, "budget")]

    def test_a_state_whose_only_moves_are_editorial_keeps_the_empty_record(self):
        state = _state(units=_TWO_CARRIERS, moves=[_editorial_move()])
        merged = merged_population_units(state)
        assert named_move_residue(state, [], merged) == {}
        assert named_move_residue(state, merged, merged) == {}


class TestAFindingOnTheNoteMarksNoSpeakersMove:
    def test_a_finding_over_the_note_does_not_bind_its_move(self):
        """A unit covering the note's whole paragraph carries a retained
        fallacy: the note's move (index 0) is not marked as a speaker's
        examined move; the gap move (index 1) still is, through the finding
        retained on its anchored unit ``reading_1``."""
        state = _state(
            units={"arg_1": _PARAGRAPH_1, "arg_2": _CARRIER},
            review_items=[
                _finding("arg_1", "appel_a_l_autorite"),
                _finding("reading_1", "attaque_personnelle"),
            ],
        )
        assert named_moves_with_retained_finding(state) == frozenset({1})

    def test_a_state_with_only_the_note_binds_nothing(self):
        state = _state(
            units={"arg_1": _PARAGRAPH_1},
            moves=[_editorial_move()],
            review_items=[_finding("arg_1", "appel_a_l_autorite")],
        )
        assert named_moves_with_retained_finding(state) == frozenset()
