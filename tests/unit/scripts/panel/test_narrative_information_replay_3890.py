"""#3890 — the narrative-information replay reads a recorded state's findings.

Witnessed on hand-written states (one invented document, its acts, its
records): an atom is the state's finding — the first reading's thesis, its
mechanism, its pillars, the graph's articulation points, the examined units,
the retained fallacies that name their target — never a regex over a prose.
The source list follows the trace's support order, the restitution list the
acts' first appearances, and the two controls run before a score is printed.

The born-red witnesses: the atoms the record holds and the tiers they take,
the order each list follows (the defeats keep the record's order, never the
spelling of their ids), the carrying rule (a « quote » overlapping the atom's
span, or a six-word run of its evidence), the controls' exact values, a
document with no atom reading « no measure » rather than a 1.0, and the
unpositioned atoms being counted instead of scored.

The readings that stand beside a score are witnessed as readings: the source
list following the document, what carries each atom, the recorded restitution
reversed (a telling that is already backwards reads higher once reversed, and
the record fails no control over it), and the summary's medians and tallies.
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

from scripts.panel import narrative_information_replay as rp  # noqa: E402

THESIS = "Un texte affirme que la maison tient par un secret ancien."
PILLAR = "Un premier pilier soutient que chacun cache une faute passee."
UNIT = "Un second pilier avance que l argent regle les consciences."
DEFEAT = "Ce passage frappe le premier pilier d une attaque personnelle."


def _state(**overrides: Any) -> Dict[str, Any]:
    """One invented document, its three acts, and the records that found it."""
    raw = " ".join([THESIS, PILLAR, UNIT, DEFEAT])
    state: Dict[str, Any] = {
        "raw_text": raw,
        "identified_arguments": {"arg_1": UNIT, "arg_2": PILLAR},
        "argument_provenance": {
            "arg_1": {"offset": raw.find(UNIT), "source_quote": UNIT},
            "arg_2": {"offset": raw.find(PILLAR), "source_quote": PILLAR},
        },
        "analysis_trace": [
            {
                "phase": "extract",
                "summary": "unite arg_1",
                "reacts_to": [],
                "timestamp": "t1",
            },
            {
                "phase": "extract",
                "summary": "unite arg_2",
                "reacts_to": [],
                "timestamp": "t2",
            },
        ],
        "defining_moves": {
            "moves": [
                {
                    "kind": "thesis",
                    "slot": "thesis",
                    "quote": THESIS,
                    "offset": raw.find(THESIS),
                },
                {
                    "kind": "claim",
                    "slot": "pillar",
                    "quote": PILLAR,
                    "offset": raw.find(PILLAR),
                },
            ]
        },
        "analysis_coverage": {
            "fallacy_per_argument": {"unit_ids": ["arg_1"], "N": 2, "k": 1}
        },
        "identified_fallacies": {
            "fallacy_1": {
                "type": "Attaque personnelle",
                "target_argument_id": "arg_1",
                "problematic_quote": DEFEAT,
            }
        },
        "bipolar_results": [{"articulation_points": ["arg_2"]}],
        "act1_framing": "Acte I. La these : « " + THESIS + " »",
        "act2_narrative": "Acte II. " + UNIT,
        "act3_conclusion": "Acte III. « " + DEFEAT + " »",
    }
    state.update(overrides)
    return state


def _atomless_state(**overrides: Any) -> Dict[str, Any]:
    """A state that recorded nothing: no atom, so no measure."""
    state = _state(
        defining_moves={"moves": []},
        analysis_coverage={"fallacy_per_argument": {"unit_ids": [], "N": 0}},
        identified_fallacies={},
        bipolar_results=[],
        analysis_trace=[],
        identified_arguments={},
        argument_provenance={},
    )
    state.update(overrides)
    return state


def test_atoms_are_the_records_findings():
    atoms, unpositioned, no_target = rp.atoms_of(_state())
    kinds: Dict[str, int] = {}
    for atom in atoms:
        kinds[atom.kind] = kinds.get(atom.kind, 0) + 1
    assert kinds == {
        "thesis": 1,
        "pillar": 1,
        "articulation": 1,
        "unit": 1,
        "defeat": 1,
    }
    assert unpositioned == {}
    assert no_target == {}


def test_support_order_follows_the_trace():
    atoms, _unpositioned, _no_target = rp.atoms_of(_state())
    assert rp.support_order(atoms) == [
        "move_1",
        "move_2",
        "articulation:arg_2",
        "unit:arg_1",
        "defeat:fallacy_1",
    ]


def test_restitution_order_follows_the_acts():
    state = _state()
    atoms, _unpositioned, _no_target = rp.atoms_of(state)
    acts = rp.act_texts(state)
    doc_norm, doc_idx = rp.document_stream(state)
    positions = rp.carried_positions(atoms, acts, doc_norm, doc_idx)
    assert set(positions) == {"move_1", "unit:arg_1", "defeat:fallacy_1"}
    assert [act for act, _pos in positions.values()] == [0, 1, 2]
    source = rp.support_order(atoms)
    assert rp.restitution_order(source, positions) == [
        "move_1",
        "unit:arg_1",
        "defeat:fallacy_1",
    ]


def test_the_measure_on_the_synthetic_state():
    row = rp.document_row(_state(), label="d0")
    assert row["measure"] == "read"
    assert row["n_source"] == 5
    assert row["n_restitution"] == 3
    assert row["coverage"] == pytest.approx(0.6)
    assert row["order_preservation"] == pytest.approx(1.0)
    assert row["score"] == pytest.approx(0.75)
    assert row["verdict"] == "PRESERVES 50-80%"


def test_the_two_controls_hold_on_the_synthetic_state():
    controls = rp.controls(_state())
    # CoursIA's order term is a normalised Levenshtein: on five atoms of
    # unequal ids, a reversal does not reach 0 (0.2 on this source), so the
    # positive control is « reversed reads strictly lower », never « reads 0 ».
    assert controls["positive_reversed"] < controls["positive_identity"]
    assert controls["positive_identity"] == 1.0
    assert controls["negative_shuffled_coverage"] == controls["forward_coverage"]
    assert controls["ok"] is True


def test_a_document_without_atoms_is_no_measure():
    row = rp.document_row(_atomless_state(), label="d1")
    assert row["measure"] == "none"
    assert row["n_source"] == 0
    # A 1.0 here would say « the restitution carries everything » about a
    # document that recorded nothing: zero is not a measurement.
    assert "coverage" not in row
    assert "verdict" not in row


def test_unpositioned_atoms_are_counted_not_scored():
    state = _state()
    state["identified_fallacies"]["fallacy_2"] = {
        "type": "Insinuation",
        "target_argument_id": "arg_1",
        "problematic_quote": "un passage que le document ne contient pas",
    }
    atoms, unpositioned, _no_target = rp.atoms_of(state)
    assert unpositioned == {"defeat": 1}
    assert "defeat:fallacy_2" not in {atom.atom_id for atom in atoms}


def test_a_fallacy_naming_no_examined_unit_is_counted():
    state = _state()
    state["identified_fallacies"]["fallacy_2"] = {
        "type": "Insinuation",
        "target_argument_id": "arg_99",
        "problematic_quote": DEFEAT,
    }
    atoms, _unpositioned, no_target = rp.atoms_of(state)
    # Counted, so the defeat total reads against the record's own total.
    assert no_target == {"defeat": 1}
    assert "defeat:fallacy_2" not in {atom.atom_id for atom in atoms}


def test_the_defeats_keep_the_records_order():
    quotes = [
        f"Le passage {index} frappe le pilier d une attaque personnelle."
        for index in range(1, 12)
    ]
    raw = " ".join([THESIS, PILLAR, UNIT] + quotes)
    record = {
        f"fallacy_{index}": {
            "type": "Attaque personnelle",
            "target_argument_id": "arg_1",
            "problematic_quote": quote,
        }
        for index, quote in zip(range(1, 12), quotes)
    }
    state = _state(
        raw_text=raw,
        identified_arguments={"arg_1": UNIT},
        argument_provenance={"arg_1": {"offset": raw.find(UNIT), "source_quote": UNIT}},
        defining_moves={
            "moves": [
                {"kind": "thesis", "slot": "thesis", "quote": THESIS, "offset": 0}
            ]
        },
        analysis_coverage={"fallacy_per_argument": {"unit_ids": ["arg_1"]}},
        bipolar_results=[],
        identified_fallacies=record,
    )
    atoms, unpositioned, _no_target = rp.atoms_of(state)
    assert unpositioned == {}
    defeats = [atom.atom_id for atom in atoms if atom.kind == "defeat"]
    # The record's order, never the spelling of the ids: a lexicographic sort
    # would put fallacy_10 and fallacy_11 right after fallacy_1.
    assert defeats == [f"defeat:fallacy_{index}" for index in range(1, 12)]

    scrambled = dict(reversed(list(record.items())))
    state["identified_fallacies"] = scrambled
    atoms, _unpositioned, _no_target = rp.atoms_of(state)
    assert [atom.atom_id for atom in atoms if atom.kind == "defeat"] == [
        f"defeat:fallacy_{index}" for index in range(11, 0, -1)
    ]


def test_a_six_word_run_carries_a_finding():
    state = _state()
    atoms, _unpositioned, _no_target = rp.atoms_of(state)
    acts = dict(rp.act_texts(state))
    acts["act2_narrative"] = ""
    acts["act3_conclusion"] = (
        "Acte III. Le second pilier avance que l argent regle les consciences."
    )
    doc_norm, doc_idx = rp.document_stream(state)
    positions = rp.carried_positions(atoms, acts, doc_norm, doc_idx)
    assert positions["unit:arg_1"][0] == 2


def test_the_paragraph_shuffle_keeps_the_carried_set():
    state = _state()
    atoms, _unpositioned, _no_target = rp.atoms_of(state)
    acts = {
        "act1_framing": "Acte I.\n\nLa these : « " + THESIS + " »\n\nUne note.",
        "act2_narrative": "Acte II.\n\n" + UNIT + "\n\nUne autre note.",
        "act3_conclusion": "Acte III.\n\n« " + DEFEAT + " »\n\nUne conclusion.",
    }
    shuffled = rp.shuffle_within_acts(acts, seed=7)
    for act, text in acts.items():
        assert sorted(shuffled[act].split("\n\n")) == sorted(text.split("\n\n"))
    doc_norm, doc_idx = rp.document_stream(state)
    assert set(rp.carried_positions(atoms, shuffled, doc_norm, doc_idx)) == set(
        rp.carried_positions(atoms, acts, doc_norm, doc_idx)
    )


def test_acts_reversed_is_printed_as_a_reading():
    row = rp.document_row(_state(), label="d0")
    assert "reversed_acts" in row
    # The findings of this restitution are carried in source order; the acts
    # reversed carry them in reverse order, so the reading must fall.
    assert row["reversed_acts"] < row["score"]


def test_the_readings_stand_beside_the_score():
    row = rp.document_row(_state(), label="d0")
    # Act I quotes the thesis and act III the defeat; only act II carries the
    # unit, by a six-word run of its evidence.
    assert row["carriers"] == {"quote": 2, "run": 1}
    # The findings lie in the document in the trace's order here, so the
    # order term reads the same under either source list.
    assert row["document_order"] == pytest.approx(1.0)
    # The carried list reversed atom by atom: three atoms told backwards read
    # an order term of 1/3 against 1.0 forward.
    assert row["reversed_restitution"] == pytest.approx(0.6 * 2 / 3 / (0.6 + 1 / 3))
    assert row["reversed_restitution"] < row["score"]


def test_the_carried_anchors_say_what_carries_an_atom():
    state = _state()
    atoms, _unpositioned, _no_target = rp.atoms_of(state)
    doc_norm, doc_idx = rp.document_stream(state)
    positions, carriers = rp.carried_anchors(
        atoms, rp.act_texts(state), doc_norm, doc_idx
    )
    assert carriers == {
        "move_1": "quote",
        "unit:arg_1": "run",
        "defeat:fallacy_1": "quote",
    }
    assert positions == rp.carried_positions(
        atoms, rp.act_texts(state), doc_norm, doc_idx
    )


def test_a_record_told_backwards_reads_higher_once_reversed():
    state = _state()
    state["act1_framing"] = "Acte I. « " + DEFEAT + " »"
    state["act2_narrative"] = "Acte II. " + UNIT
    state["act3_conclusion"] = "Acte III. « " + THESIS + " »"
    row = rp.document_row(state, label="d0")
    assert row["order_preservation"] == pytest.approx(1 / 3)
    # The same reversal, applied to a recorded restitution, reads the record:
    # a telling that is already backwards reads higher once reversed. It is a
    # reading — the record fails no control over it.
    assert row["reversed_acts"] > row["score"]
    assert row["reversed_restitution"] > row["score"]
    assert row["controls"]["ok"] is True


def test_a_document_with_one_carried_atom_has_no_list_reversal():
    state = _state(
        act2_narrative="Acte II.",
        act3_conclusion="Acte III.",
    )
    row = rp.document_row(state, label="d0")
    assert row["n_carried"] == 1
    assert row["reversed_restitution"] is None
    assert "list_rev -" in rp.format_row(row)


def test_the_summary_counts_the_readings():
    rows = [
        rp.document_row(_state(), label="d0"),
        rp.document_row(_atomless_state(), label="d1"),
    ]
    block = rp.summary_of(rows)
    assert (block["documents"], block["measured"], block["no_measure"]) == (2, 1, 1)
    assert block["atoms"] == 5
    assert block["kinds"]["defeat"] == 1
    assert block["carriers"] == {"quote": 2, "run": 1}
    assert block["ordered_documents"] == 1
    assert block["coverage_median"] == pytest.approx(0.6)
    assert block["order_median"] == pytest.approx(1.0)
    # One document measured, its two reversal readings both fall.
    assert block["acts_reversed"] == {"higher": 0, "lower": 1, "tied": 0}
    assert block["list_reversed"] == {"higher": 0, "lower": 1, "tied": 0}
    line = rp.format_summary(block)
    assert "documents 2 | measured 1 | no measure 1" in line
    assert "acts reversed: higher 0 lower 1 tied 0" in line


def test_the_order_median_skips_a_document_with_no_pair_to_disorder():
    # Two carried atoms or fewer: the order term has no pair, and the
    # measure's 1.0 there is a convention — the median is not taken over it.
    nothing = rp.document_row(_atomless_state(), label="d0")
    assert nothing["measure"] == "none"
    one = rp.document_row(
        _state(act2_narrative="Acte II.", act3_conclusion="Acte III."), label="d1"
    )
    block = rp.summary_of([nothing, one])
    assert block["ordered_documents"] == 0
    assert block["order_median"] is None
    assert block["document_order_median"] is None
    assert block["list_reversed"] == {"higher": 0, "lower": 0, "tied": 0}
    assert block["coverage_median"] == pytest.approx(0.2)


def test_main_writes_nothing_and_reads_a_cycle(tmp_path, capsys):
    states = tmp_path / "states"
    states.mkdir()
    (states / "state_full_doc_A.json").write_text(
        json.dumps(_state()), encoding="utf-8"
    )
    (states / "state_full_doc_B.json").write_text(
        json.dumps(_atomless_state()), encoding="utf-8"
    )
    code = rp.main(["--states-dir", str(states)])
    out = capsys.readouterr().out
    assert code == 0
    assert "no measure" in out
    assert "provenance:" in out
    assert "cycle: documents 2 | measured 1 | no measure 1" in out
    assert "summary: documents 2 | measured 1 | no measure 1" in out
    assert "atoms 5 (thesis 1, pillar 1, articulation 1, unit 1, defeat 1)" in out
    # No recorded text reaches the output: ids, kinds and numbers only.
    assert THESIS not in out and UNIT not in out and DEFEAT not in out


def test_main_without_states_is_no_measure(tmp_path, capsys):
    empty = tmp_path / "states"
    empty.mkdir()
    assert rp.main(["--states-dir", str(empty)]) == 2
    assert "no state file" in capsys.readouterr().out


# ---------------------------------------------------------------------------
# #4037 — a move the record files ``editorial`` (its quote lies inside a
# bracketed note of the document) is context about the document, never the
# speaker's thesis, mechanism or pillar: it forms no atom here.
# ---------------------------------------------------------------------------

_E_NOTE = "[Note de l'editeur : le debut du manuscrit manque, le texte commence ici.]"
_E_NOTE_QUOTE = "le debut du manuscrit manque, le texte commence ici"
_E_SPEECH = "La reforme proposee par l'orateur repose sur trois piliers consecutifs."
_E_SECOND = _E_SPEECH + "Fin de la troisieme phrase du discours."
_E_RAW = _E_SPEECH + " " + _E_NOTE + " " + _E_SECOND


def _editorial_replay_state(note_move: Dict[str, Any]) -> Dict[str, Any]:
    speaker = {
        "kind": "claim",
        "slot": "pillar",
        "quote": _E_SECOND,
        "offset": _E_RAW.index(_E_SECOND),
    }
    return {
        "raw_text": _E_RAW,
        "identified_arguments": {},
        "analysis_coverage": {},
        "defining_moves": {"moves": [note_move, speaker], "status": "ok"},
    }


class TestTheNoteFormsNoAtom:
    def test_a_marked_thesis_inside_the_note_is_no_atom(self):
        """Born red on main baf8e895f: the first recorded move, a thesis
        inside the note, was the document's thesis atom ``move_1``."""
        note_move = {
            "kind": "thesis",
            "slot": "thesis",
            "quote": _E_NOTE_QUOTE,
            "offset": _E_RAW.index(_E_NOTE_QUOTE),
            "move_author": "editorial",
        }
        atoms, unpositioned, _no_target = rp.atoms_of(
            _editorial_replay_state(note_move)
        )
        assert [(a.atom_id, a.kind) for a in atoms] == [("move_2", rp.PILLAR)]
        assert dict(unpositioned) == {}

    def test_a_marked_mechanism_inside_the_note_is_no_atom(self):
        note_move = {
            "kind": "claim",
            "slot": "mechanism",
            "quote": _E_NOTE_QUOTE,
            "offset": _E_RAW.index(_E_NOTE_QUOTE),
            "move_author": "editorial",
        }
        atoms, _unpositioned, _no_target = rp.atoms_of(
            _editorial_replay_state(note_move)
        )
        assert [a.atom_id for a in atoms] == ["move_2"]

    def test_an_unmarked_move_inside_the_note_stays_an_atom(self):
        """Every state recorded before #4037 carries no author: the replay
        reads it unchanged (its thesis is where the record put it)."""
        note_move = {
            "kind": "thesis",
            "slot": "thesis",
            "quote": _E_NOTE_QUOTE,
            "offset": _E_RAW.index(_E_NOTE_QUOTE),
        }
        atoms, _unpositioned, _no_target = rp.atoms_of(
            _editorial_replay_state(note_move)
        )
        assert [(a.atom_id, a.kind) for a in atoms] == [
            ("move_1", rp.THESIS),
            ("move_2", rp.PILLAR),
        ]
