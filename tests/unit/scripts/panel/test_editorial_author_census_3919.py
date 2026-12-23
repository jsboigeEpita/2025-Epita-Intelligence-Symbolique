# -*- coding: utf-8 -*-
"""#3919 — the census of `editorial` records whose document carries no note.

The instrument is free (0 model call) and reads the production helper: a
store that reads its own copy of « entirely inside a note » would certify
itself. The witnesses below build synthetic states and pin, one class at a
time, what the census says — and that it follows the production function
rather than a private rule.

Synthetic ids and texts only: no source name, no corpus word.
"""

import json
import sys

import pytest

from scripts.panel import editorial_author_census as census

_UNIT = "votre raisonnement ne tient pas, vous répétez une objection déjà réfutée"
_PLAIN = "ADVERSAIRE : " + _UNIT + ".\n"
_NOTE_UNIT = "ce passage reprend une objection déjà réfutée"
_NOTE = (
    "ADVERSAIRE : première réplique.\n\n"
    "[Le traducteur signale que " + _NOTE_UNIT + " dans la première édition.]\n"
)


def _state(raw, unit, *, target="arg_1", author="editorial", prov_author="character"):
    provenance = {}
    if prov_author is not None and raw:
        entry = {"producer": "llm_extract", "offset": raw.find(unit)}
        if prov_author:
            entry["move_author"] = prov_author
        provenance[target] = entry
    return {
        "raw_text": raw,
        "identified_arguments": {target: unit} if raw else {},
        "argument_provenance": provenance,
        "identified_fallacies": {
            "fallacy_1": {
                "type": "Appel à la personne",
                "justification": "Une justification synthétique du geste.",
                "target_argument_id": target,
                "move_author": author,
                "move_author_label": "",
            }
        },
    }


def _write(directory, doc, state):
    directory.mkdir(parents=True, exist_ok=True)
    (directory / f"state_full_{doc}.json").write_text(
        json.dumps({"state": state}), encoding="utf-8"
    )


# --- #3741: an anchored unit — the first reading's move is its whole position --

_EXTRACTED_UNIT = (
    "votre raisonnement ne tient pas, vous répétez une objection déjà réfutée"
)
_NOTE_MOVE = "ce passage reprend une objection déjà réfutée dans la première édition"
_TURN_MOVE = "la réplique qui répond refuse l'accusation et en nomme l'auteur"
_ANCHORED_DOC = (
    "PREMIER ORATEUR : " + _EXTRACTED_UNIT + ".\n\n"
    "[Le traducteur signale que "
    + _NOTE_MOVE
    + " et que les versions publiées divergent.]\n\n"
    "SECOND ORATEUR : " + _TURN_MOVE + ".\n"
)


def _anchored_state(raw, move_quote):
    """A state whose ``editorial`` record targets an ANCHORED unit (#3518): no
    provenance entry, no identified text — the move is its whole position. The
    id is the producer's, derived here as the door derives it. The extracted
    unit states its extent: with an unknown one, a lone unit owns every
    passage and the producer anchors nothing."""
    from types import SimpleNamespace

    from argumentation_analysis.orchestration.selection import (
        anchored_units_for_named_moves,
        merged_population_units,
    )

    state = {
        "raw_text": raw,
        "identified_arguments": {"arg_1": _EXTRACTED_UNIT},
        "argument_provenance": {
            "arg_1": {
                "producer": "llm_extract",
                "offset": raw.find(_EXTRACTED_UNIT),
                "source_quote": _EXTRACTED_UNIT,
            }
        },
        "defining_moves": {
            "moves": [
                {"kind": "claim", "offset": raw.find(move_quote), "quote": move_quote}
            ]
        },
        "identified_fallacies": {},
    }
    view = SimpleNamespace(**state)
    (unit,) = anchored_units_for_named_moves(view, merged_population_units(view))
    state["identified_fallacies"]["fallacy_1"] = {
        "type": "Appel à la personne",
        "justification": "Une justification synthétique du geste.",
        "target_argument_id": unit.unit_id,
        "move_author": "editorial",
        "move_author_label": "",
    }
    return state


class TestTheClasses:
    def test_outside_every_note_is_counted_and_the_replacement_is_named(self):
        one = census.measure(_state(_PLAIN, _UNIT))
        assert one["editorial"] == 1
        assert one["classes"]["outside"] == 1
        assert one["replacements"]["->character"] == 1

    def test_inside_a_note_is_not_a_defect(self):
        one = census.measure(_state(_NOTE, _NOTE_UNIT))
        assert one["classes"]["inside"] == 1
        assert one["replacements"]["unchanged"] == 1

    def test_no_target_is_its_own_class(self):
        state = _state(_PLAIN, _UNIT)
        state["identified_fallacies"]["fallacy_1"]["target_argument_id"] = ""
        one = census.measure(state)
        assert one["classes"]["no_target"] == 1

    def test_an_unmeasurable_state_is_named_not_folded_into_outside(self):
        one = census.measure(_state("", ""))
        assert one["classes"]["unmeasured"] == 1
        assert one["classes"]["outside"] == 0

    def test_a_record_with_another_author_is_not_counted(self):
        one = census.measure(_state(_PLAIN, _UNIT, author="character"))
        assert one["editorial"] == 0
        assert sum(one["classes"].values()) == 0

    def test_the_instrument_follows_the_production_fact(self, monkeypatch):
        monkeypatch.setattr(census, "unit_editorial_note", lambda state, unit: True)
        one = census.measure(_state(_PLAIN, _UNIT))
        assert one["classes"]["inside"] == 1
        assert one["classes"]["outside"] == 0

    # --- #3741 — an ANCHORED unit has no provenance entry (#3518) -------------

    def test_a_record_on_an_anchored_unit_inside_a_note_is_inside(self):
        """Born red on ``main`` (#3741): the anchored unit's position rides the
        first reading's move, which the census's view did not carry — the
        record was classed ``unmeasured``."""
        one = census.measure(_anchored_state(_ANCHORED_DOC, _NOTE_MOVE))
        assert one["editorial"] == 1
        assert one["classes"]["inside"] == 1
        assert one["classes"]["unmeasured"] == 0

    def test_a_record_on_an_anchored_unit_outside_a_note_is_outside(self):
        """The symmetric class is measured too: an anchored unit is placed
        wherever its anchor is, not only inside a note."""
        one = census.measure(_anchored_state(_ANCHORED_DOC, _TURN_MOVE))
        assert one["classes"]["outside"] == 1
        assert one["classes"]["unmeasured"] == 0


class TestTheLabels:
    def _run(self, tmp_path, panel_text=None, capsys=None):
        states = tmp_path / "cycle" / "states"
        _write(states, "zz_last", _state(_PLAIN, _UNIT))
        _write(states, "aa_first", _state(_PLAIN, _UNIT))
        argv = [str(states)]
        if panel_text is not None:
            panel = tmp_path / "panel.txt"
            panel.write_text(panel_text, encoding="utf-8")
            argv += ["--panel-file", str(panel)]
        code = census.main(argv)
        return code, capsys.readouterr().out

    def test_without_a_panel_the_labels_are_not_panel_positions(self, tmp_path, capsys):
        code, out = self._run(tmp_path, capsys=capsys)
        assert code == census.EXIT_OK
        assert "s0:" in out and "s1:" in out
        assert "d0:" not in out

    def test_with_a_panel_the_label_is_the_panel_position(self, tmp_path, capsys):
        code, out = self._run(tmp_path, "aa_first\nzz_last\n", capsys)
        assert code == census.EXIT_OK
        assert "== " in out
        assert out.index("d0:") < out.index("d1:")

    def test_a_document_the_panel_does_not_list_keeps_its_own_form(
        self, tmp_path, capsys
    ):
        code, out = self._run(tmp_path, "aa_first\n", capsys)
        assert code == census.EXIT_OK
        assert "d0:" in out and "s1:" in out

    def test_a_panel_file_that_is_missing_is_refused(self, tmp_path, capsys):
        states = tmp_path / "states"
        _write(states, "doc", _state(_PLAIN, _UNIT))
        code = census.main([str(states), "--panel-file", str(tmp_path / "nope.txt")])
        assert code == census.EXIT_NO_STATES
        assert "refused" in capsys.readouterr().out

    def test_no_state_loaded_is_not_a_zero(self, tmp_path, capsys):
        empty = tmp_path / "empty"
        empty.mkdir()
        assert census.main([str(empty)]) == census.EXIT_NO_STATES
        assert "not a zero" in capsys.readouterr().out
