"""#3890 — the narrative-information replay reads a recorded state's findings.

Witnessed on hand-written states (one invented document, its acts, its
records): an atom is the state's finding — the first reading's thesis, its
mechanism, its pillars, the graph's articulation points, the examined units,
the retained fallacies that name their target — never a regex over a prose.
The source list follows the trace's support order, the restitution list the
acts' first appearances, and the two controls run before a score is printed.

The born-red witnesses: the atoms the record holds and the tiers they take,
the order each list follows, the carrying rule (a « quote » overlapping the
atom's span, or a six-word run of its evidence), the controls' exact values, a
document with no atom reading « no measure » rather than a 1.0, and the
unpositioned atoms being counted instead of scored.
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


def test_atoms_are_the_records_findings():
    atoms, unpositioned = rp.atoms_of(_state())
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


def test_support_order_follows_the_trace():
    atoms, _ = rp.atoms_of(_state())
    assert rp.support_order(atoms) == [
        "move_1",
        "move_2",
        "articulation:arg_2",
        "unit:arg_1",
        "defeat:fallacy_1",
    ]


def test_restitution_order_follows_the_acts():
    state = _state()
    atoms, _ = rp.atoms_of(state)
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
    state = _state(
        defining_moves={"moves": []},
        analysis_coverage={"fallacy_per_argument": {"unit_ids": [], "N": 0}},
        identified_fallacies={},
        bipolar_results=[],
        analysis_trace=[],
        identified_arguments={},
        argument_provenance={},
    )
    row = rp.document_row(state, label="d1")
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
    atoms, unpositioned = rp.atoms_of(state)
    assert unpositioned == {"defeat": 1}
    assert "defeat:fallacy_2" not in {atom.atom_id for atom in atoms}


def test_a_six_word_run_carries_a_finding():
    state = _state()
    atoms, _ = rp.atoms_of(state)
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
    atoms, _ = rp.atoms_of(state)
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


def test_main_writes_nothing_and_reads_a_cycle(tmp_path, capsys):
    states = tmp_path / "states"
    states.mkdir()
    (states / "state_full_doc_A.json").write_text(
        json.dumps(_state()), encoding="utf-8"
    )
    atomless = _state(
        defining_moves={"moves": []},
        analysis_coverage={"fallacy_per_argument": {"unit_ids": [], "N": 0}},
        identified_fallacies={},
        bipolar_results=[],
        analysis_trace=[],
        identified_arguments={},
        argument_provenance={},
    )
    (states / "state_full_doc_B.json").write_text(
        json.dumps(atomless), encoding="utf-8"
    )
    code = rp.main(["--states-dir", str(states)])
    out = capsys.readouterr().out
    assert code == 0
    assert "no measure" in out
    assert "provenance:" in out


def test_main_without_states_is_no_measure(tmp_path, capsys):
    empty = tmp_path / "states"
    empty.mkdir()
    assert rp.main(["--states-dir", str(empty)]) == 2
    assert "no state file" in capsys.readouterr().out
