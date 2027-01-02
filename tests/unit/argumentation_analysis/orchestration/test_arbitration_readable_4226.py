"""Synthetic witnesses for readable arbitration provenance (#4226)."""

from copy import deepcopy
from types import SimpleNamespace

from argumentation_analysis.reporting.restitution.native_dung import arbitration_note
from argumentation_analysis.utils import taxonomy_loader


def test_contests_define_each_fault_once_and_leave_unknown_bare(monkeypatch):
    definitions = {
        "appel à la peur": "Définition de la peur.",
        "faux dilemme": "Définition du dilemme.",
    }
    monkeypatch.setattr(
        taxonomy_loader,
        "taxonomy_definition",
        lambda name, path: definitions.get(name, ""),
    )
    state = _state()
    framework = state.dung_frameworks["f"]
    ext = framework["extensions"]
    ext["candidates_provenance"].append(
        {"id": "c", "target_argument": "arg_1", "fallacy_type": "faute inconnue"}
    )
    ext["surviving_ids"].append("c")
    framework["attacks"].append(["a", "c"])
    note = arbitration_note(state)
    assert note.count("Définition de la peur.") == 1
    assert note.count("Définition du dilemme.") == 1
    assert "Définition de la peur. (appel à la peur)" in note
    assert "Définition du dilemme. (faux dilemme)" in note
    assert "appel à la peur et faute inconnue se contestent" in note


def test_decided_note_gives_meaning_first_without_final_instruction(monkeypatch):
    monkeypatch.setattr(
        taxonomy_loader,
        "taxonomy_definition",
        lambda name, path: {"appel à la peur": "Sens A", "faux dilemme": "Sens B"}.get(
            name, ""
        ),
    )
    note = arbitration_note(_state(), decided_only=True)
    assert "Sens A (appel à la peur)" in note
    assert "Sens B (faux dilemme)" in note
    assert "Dis-le" not in note
    assert "battement" not in note


def test_contest_definitions_use_candidate_and_unique_finding_paths(monkeypatch):
    monkeypatch.setattr(
        taxonomy_loader,
        "taxonomy_definition",
        lambda name, path: {"1.2": "Définition A.", "2.3": "Définition B."}.get(
            path, ""
        ),
    )
    state = _state()
    provenance = state.dung_frameworks["f"]["extensions"]["candidates_provenance"]
    provenance[0]["taxonomy_path"] = "1.2"
    provenance[1].pop("fallacy_type")
    state.identified_fallacies = {
        "f": {
            "family": "Obstruction",
            "target_argument_id": "arg_1",
            "type": "faux dilemme",
            "taxonomy_path": "2.3",
        }
    }
    note = arbitration_note(state)
    assert "Définition A. (appel à la peur)" in note
    assert "Définition B. (faux dilemme)" in note
    state.identified_fallacies["other"] = deepcopy(state.identified_fallacies["f"])
    assert "Définition B." not in arbitration_note(state)


def _state():
    provenance = [
        {
            "id": "a",
            "family": "Influence",
            "target_argument": "arg_1",
            "fallacy_type": "appel à la peur",
        },
        {
            "id": "b",
            "family": "Obstruction",
            "target_argument": "arg_1",
            "fallacy_type": "faux dilemme",
        },
    ]
    framework = {
        "name": "dung_arbitration",
        "attacks": [["a", "b"]],
        "extensions": {
            "enabled": True,
            "surviving_ids": ["a"],
            "eliminated_ids": {"b": "a"},
            "candidates_provenance": provenance,
        },
    }
    return SimpleNamespace(
        dung_frameworks={"f": framework},
        identified_arguments={"arg_1": "Une phrase inventée."},
        identified_fallacies={},
    )


def test_new_provenance_names_faults_and_passage():
    note = arbitration_note(_state())
    assert "appel à la peur" in note and "faux dilemme" in note
    assert "Une phrase inventée" in note
    assert "Influence" not in note and "Obstruction" not in note
    assert "écarte faux dilemme" in note


def test_unestablished_shared_unit_is_not_rendered():
    for first, second in [
        (None, "arg_1"),
        ("arg_1", None),
        (None, None),
        ("arg_1", "arg_2"),
    ]:
        state = _state()
        provenance = state.dung_frameworks["f"]["extensions"]["candidates_provenance"]
        for candidate, target in zip(provenance, (first, second)):
            if target is None:
                candidate.pop("target_argument")
            else:
                candidate["target_argument"] = target
        for appendix in (False, True):
            note = arbitration_note(state, appendix=appendix)
            assert "se contestent sur la même unité" not in note
            assert "1 concours sans unité commune établie" in note
        assert arbitration_note(state, decided_only=True) == ""

    state = _state()
    assert "se contestent sur la même unité" in arbitration_note(state)
    assert "résiste à" in arbitration_note(state, decided_only=True)


def test_appendix_resolves_reading_and_warned_passages_without_internal_ids():
    state = _state()
    state.identified_arguments = {}
    state.raw_text = "Premier passage. Puis passage signalé."
    state.defining_moves = {"moves": [{"offset": 0, "quote": "Premier passage."}]}
    state.read_first = {
        "items": [
            {
                "offset": state.raw_text.index("passage signalé."),
                "quote": "passage signalé.",
            }
        ]
    }
    provenance = state.dung_frameworks["f"]["extensions"]["candidates_provenance"]
    for unit, expected in (
        ("reading_0", "Premier passage."),
        ("warned_0", "passage signalé"),
        ("reading_9", "passage non retrouvé"),
    ):
        for candidate in provenance:
            candidate["target_argument"] = unit
        note = arbitration_note(state, appendix=True)
        assert expected in note
        assert unit not in note

    from argumentation_analysis.reporting.restitution.state_adapter import (
        state_to_appendix_mapping,
    )
    from argumentation_analysis.reporting.restitution.appendix import render_appendix

    for candidate in provenance:
        candidate["target_argument"] = "warned_0"
    projection = state_to_appendix_mapping(state)
    assert "raw_text" not in projection and "read_first" not in projection
    assert "passage signalé" in render_appendix(projection)


def test_long_passage_marks_the_truncation():
    state = _state()
    text = "Une phrase inventée. " * 12 + "Fin du passage."
    state.identified_arguments["arg_1"] = text
    note = arbitration_note(state)
    assert f"{text[:160]}…" in note
    assert "Fin du passage." not in note


def test_old_provenance_requires_unique_family_and_unit():
    state = _state()
    for p in state.dung_frameworks["f"]["extensions"]["candidates_provenance"]:
        p.pop("fallacy_type")
    state.identified_fallacies = {
        "f1": {
            "family": "Influence",
            "target_argument_id": "arg_1",
            "type": "appel à la peur",
        },
        "f2": {
            "family": "Obstruction",
            "target_argument_id": "arg_1",
            "type": "faux dilemme",
        },
    }
    assert "appel à la peur" in arbitration_note(state)
    state.identified_fallacies["f3"] = deepcopy(state.identified_fallacies["f1"])
    note = arbitration_note(state)
    assert "1 concours sans noms résolus" in note
    assert "Influence" not in note and "Obstruction" not in note


def test_same_unit_pairs_do_not_merge_opposite_outcomes():
    state = _state()
    framework = state.dung_frameworks["f"]
    provenance = framework["extensions"]["candidates_provenance"]
    provenance.append(
        {
            "id": "c",
            "family": "Insuffisance",
            "target_argument": "arg_1",
            "fallacy_type": "faux dilemme",
        }
    )
    framework["attacks"].append(["a", "c"])
    framework["extensions"]["surviving_ids"].append("c")
    note = arbitration_note(state)
    assert "écarte faux dilemme au bénéfice de faux dilemme" not in note
    assert note.count("se contestent sur la même unité") == 2


def test_pair_outcome_does_not_claim_why_or_other_candidates_status():
    state = _state()
    framework = state.dung_frameworks["f"]
    extension = framework["extensions"]
    extension["candidates_provenance"].append(
        {
            "id": "c",
            "family": "Insuffisance",
            "target_argument": "arg_1",
            "fallacy_type": "généralisation hâtive",
        }
    )
    extension["surviving_ids"] = ["c"]
    extension["eliminated_ids"] = {"a": "c", "b": "c"}
    note = arbitration_note(state)
    assert "sans maintenir l'autre lecture de ce concours" in note
    assert "aucune famille ne soit maintenue sur l'unité" not in note
    extension["surviving_ids"] = ["a", "c"]
    extension["eliminated_ids"] = {"b": "c"}
    note = arbitration_note(state)
    assert "écarte faux dilemme et maintient appel à la peur" in note
    assert "au bénéfice de" not in note


def test_limit_counts_units_not_pairs():
    state = _state()
    framework = state.dung_frameworks["f"]
    extension = framework["extensions"]
    # Two distinct contests on the first unit must not displace the eighth.
    extension["candidates_provenance"].append(
        {"id": "c", "target_argument": "arg_1", "fallacy_type": "autre faute"}
    )
    framework["attacks"].append(["a", "c"])
    extension["surviving_ids"].append("c")
    for number in range(2, 10):
        unit = f"arg_{number}"
        state.identified_arguments[unit] = f"Passage inventé numéro {number}."
        first, second = f"a{number}", f"b{number}"
        extension["candidates_provenance"].extend(
            [
                {"id": first, "target_argument": unit, "fallacy_type": "faute A"},
                {"id": second, "target_argument": unit, "fallacy_type": "faute B"},
            ]
        )
        extension["surviving_ids"].append(first)
        extension["eliminated_ids"][second] = first
        framework["attacks"].append([first, second])
    note = arbitration_note(state)
    assert "Passage inventé numéro 8." in note
    assert "Passage inventé numéro 9." not in note
    assert "1 unité au-delà de la limite" in note


def test_three_contests_quote_one_passage_once():
    state = _state()
    framework = state.dung_frameworks["f"]
    extension = framework["extensions"]
    extension["candidates_provenance"].append(
        {"id": "c", "target_argument": "arg_1", "fallacy_type": "autre faute"}
    )
    extension["surviving_ids"].append("c")
    framework["attacks"].extend([["a", "c"], ["b", "c"]])
    note = arbitration_note(state)
    assert note.count("passage « Une phrase inventée. »") == 1
    assert note.count("se contestent sur la même unité") == 3


def test_passage_whitespace_cannot_break_an_entry():
    state = _state()
    state.identified_arguments["arg_1"] = "Une phrase\n\t inventée."
    note = arbitration_note(state)
    entries = [line for line in note.splitlines() if "passage «" in line]
    assert len(entries) == 1
    assert "passage « Une phrase inventée. »" in entries[0]


def test_same_fault_is_not_a_reader_contest():
    state = _state()
    provenance = state.dung_frameworks["f"]["extensions"]["candidates_provenance"]
    provenance[1]["fallacy_type"] = provenance[0]["fallacy_type"]
    note = arbitration_note(state)
    assert "1 concours oppose des fautes de même nom" in note
    assert "ne pas le présenter" in note
    assert "se contestent sur la même unité" not in note
