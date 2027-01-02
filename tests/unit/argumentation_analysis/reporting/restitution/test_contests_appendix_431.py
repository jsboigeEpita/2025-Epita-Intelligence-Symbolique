"""Contests remain readable in the folded appendix, grouped by passage."""

from argumentation_analysis.reporting.restitution.appendix import render_appendix
from argumentation_analysis.utils import taxonomy_loader


def test_each_contest_carries_both_meanings_and_escapes_its_passage(monkeypatch):
    meanings = {
        "one": "First meaning",
        "two": "Second meaning",
        "three": "Third meaning",
    }
    monkeypatch.setattr(
        taxonomy_loader,
        "taxonomy_definition",
        lambda name, path: meanings.get(name, ""),
    )
    state = {
        "identified_arguments": {"arg_1": {"text": "A <script> invented passage"}},
        "identified_fallacies": {},
        "dung_frameworks": {
            "f": {
                "name": "dung_arbitration",
                "attacks": [["a", "b"], ["a", "c"]],
                "extensions": {
                    "enabled": True,
                    "candidates_provenance": [
                        {"id": "a", "target_argument": "arg_1", "fallacy_type": "one"},
                        {"id": "b", "target_argument": "arg_1", "fallacy_type": "two"},
                        {
                            "id": "c",
                            "target_argument": "arg_1",
                            "fallacy_type": "three",
                        },
                    ],
                    "surviving_ids": ["a", "c"],
                    "eliminated_ids": {"b": "a"},
                },
            }
        },
    }
    rendered = render_appendix(state)
    lines = [
        line
        for line in rendered.splitlines()
        if "se contestent sur la même unité" in line
    ]
    assert len(lines) == 2
    assert rendered.count("A &lt;script&gt; invented passage") == 1
    for name in ("one", "two", "three"):
        assert rendered.count(f"{meanings[name]} ({name})") == 1
    assert "one et two se contestent" in lines[0]
    assert "one et three se contestent" in lines[1]
    assert "les deux lectures sont maintenues" in lines[1]
    assert "&lt;script&gt;" in rendered and "<script>" not in rendered
    assert "pas de contenu de corpus" not in rendered
    monkeypatch.setattr(taxonomy_loader, "taxonomy_definition", lambda name, path: "")
    unresolved = render_appendix(state)
    assert unresolved.count("définition indisponible") == 3


def test_same_named_readings_keep_their_distinct_paths_in_each_pair(monkeypatch):
    monkeypatch.setattr(
        taxonomy_loader, "taxonomy_definition", lambda name, path: f"definition {path}"
    )
    state = {
        "identified_arguments": {"unit": {"text": "Invented passage"}},
        "dung_frameworks": {
            "f": {
                "name": "dung_arbitration",
                "attacks": [["a", "b"], ["c", "b"]],
                "extensions": {
                    "enabled": True,
                    "candidates_provenance": [
                        {
                            "id": "a",
                            "target_argument": "unit",
                            "fallacy_type": "one",
                            "taxonomy_path": "first",
                        },
                        {
                            "id": "c",
                            "target_argument": "unit",
                            "fallacy_type": "one",
                            "taxonomy_path": "second",
                        },
                        {
                            "id": "b",
                            "target_argument": "unit",
                            "fallacy_type": "two",
                            "taxonomy_path": "third",
                        },
                    ],
                    "surviving_ids": ["a", "b"],
                    "eliminated_ids": {"c": "b"},
                },
            }
        },
    }
    rendered = render_appendix(state)
    assert "definition first (one) (lecture 1)" in rendered
    assert "definition second (one) (lecture 3)" in rendered
    assert "one (lecture 1) et two se contestent" in rendered
    assert "one (lecture 3) et two se contestent" in rendered
    assert "écarte one (lecture 3) et maintient two" in rendered


def test_ambiguous_taxonomy_meanings_are_shown_without_choosing(tmp_path, monkeypatch):
    csv_path = tmp_path / "taxonomy.csv"
    csv_path.write_text(
        "PK,path,text_fr,nom_vulgarisé,desc_fr\n"
        "1,1,reading one,,First possible meaning\n"
        "2,2,reading one,,Second possible meaning\n"
        "3,3,reading two,,Other meaning\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(taxonomy_loader, "get_taxonomy_path", lambda: csv_path)
    state = {
        "identified_arguments": {"a": {"text": "Invented passage"}},
        "dung_frameworks": {
            "f": {
                "name": "dung_arbitration",
                "attacks": [["x", "y"]],
                "extensions": {
                    "enabled": True,
                    "candidates_provenance": [
                        {
                            "id": "x",
                            "target_argument": "a",
                            "fallacy_type": "reading one",
                        },
                        {
                            "id": "y",
                            "target_argument": "a",
                            "fallacy_type": "reading two",
                        },
                    ],
                    "surviving_ids": ["x", "y"],
                },
            }
        },
    }
    rendered = render_appendix(state)
    assert "sens possibles, non départagés" in rendered
    assert "First possible meaning / Second possible meaning" in rendered
    assert "Other meaning (reading two)" in rendered
    assert not taxonomy_loader.taxonomy_definition_choices("reading two")
    assert not taxonomy_loader.taxonomy_definition_choices("reading")
    state["dung_frameworks"]["f"]["extensions"]["candidates_provenance"][0][
        "taxonomy_path"
    ] = "1"
    resolved = render_appendix(state)
    assert "First possible meaning (reading one)" in resolved
    assert "Second possible meaning" not in resolved


def test_contest_without_two_matching_units_is_not_claimed_as_same_passage():
    state = {
        "identified_arguments": {"a": {"text": "Invented passage"}},
        "dung_frameworks": {
            "f": {
                "name": "dung_arbitration",
                "attacks": [["x", "y"]],
                "extensions": {
                    "enabled": True,
                    "candidates_provenance": [
                        {"id": "x", "target_argument": "a", "fallacy_type": "one"},
                        {"id": "y", "fallacy_type": "two"},
                    ],
                    "surviving_ids": ["x", "y"],
                },
            }
        },
    }
    rendered = render_appendix(state)
    assert "se contestent sur la même unité" not in rendered
    assert "1 concours" in rendered


def test_formal_derivation_verdict_is_not_a_python_dictionary():
    from argumentation_analysis.reporting.restitution.appendix import (
        _formal_derivation_section,
    )

    state = {
        "fol_analysis_results": [{"consistent": True}],
        "propositional_analysis_results": [{"satisfiable": False}],
    }
    text = "\n".join(_formal_derivation_section(state, include_full=False))
    assert "verdict : décidé" in text
    assert "incompatibles : 1" in text
    assert "{'verdict'" not in text


def test_table_describes_structured_values_without_python_literals():
    from argumentation_analysis.reporting.restitution.appendix import (
        _reader_table_value,
    )

    assert _reader_table_value({"verdict": "décidé", "verifiees": 2}) == (
        "verdict : décidé; verifiees : 2"
    )
    assert _reader_table_value("aspic=disponible; axe_b=absent") == (
        "aspic : disponible; axe b : absent"
    )
    assert _reader_table_value("axe_fol") == "logique du premier ordre"
    assert _reader_table_value("axe_pl") == "logique propositionnelle"
    assert _reader_table_value("setaf_reasoning=no_genuine_relations") == (
        "raisonnement sur les attaques collectives : aucune relation authentique fournie"
    )


def test_vote_annex_uses_recorded_population_and_divergent_methods():
    state = {
        "identified_arguments": {
            "a": {"text": "First option"},
            "b": {"text": "Other option"},
            "c": {"text": "Third option"},
        },
        "governance_decisions": [
            {
                "method": "aggregate",
                "winner": "a",
                "winner_provenance": "vote_aggregate",
                "vote_population": {"k": 2, "N": 8},
                "n_methods_decided": 3,
                "support_by_option": {"a": 2, "b": 1, "c": 1},
                "methods_by_option": {"a": ["majority"], "b": ["borda"]},
                "consensus_protocols": {"raft": "b", "byzantine": "a"},
                "manipulability": {"players": ["p"], "winner": "b"},
            }
        ],
    }
    rendered = render_appendix(state)
    assert "First option" in rendered
    assert "2 passages sur 8" in rendered
    assert "3 méthodes ont décidé" in rendered
    assert "2 des 3 scrutins" in rendered
    assert "1 des 3 scrutins" in rendered
    support_lines = [
        line for line in rendered.splitlines() if line.startswith("Soutien de")
    ]
    assert len(support_lines) == 3
    assert all("plus un protocole de consensus" in line for line in support_lines[:2])
    assert "protocole" not in support_lines[2]
    assert all("deux protocoles" not in line for line in support_lines)
    assert "Protocole de consensus byzantin : « First option »" in rendered
    assert "Protocole de consensus consensus" not in rendered
    assert "Other option (borda)" not in rendered  # passage is quoted
    assert "« Other option » (Borda)" in rendered
    assert "Méthodes pour le passage en tête : « First option » (majorité)" in rendered
    assert "Protocole de consensus Raft : « Other option »" in rendered
    assert "Manipulabilité" in rendered
    assert "pas de contenu de corpus" not in rendered


def test_vote_annex_resolves_coalition_labels_without_changing_writer_note():
    from argumentation_analysis.agents.core.governance.coalition_play import (
        coalition_note,
    )
    from argumentation_analysis.reporting.restitution.vote_appendix import (
        vote_appendix_section,
    )

    decision = {
        "method": "aggregate",
        "winner": "arg_1",
        "winner_provenance": "vote_aggregate",
        "manipulability": {
            "rule": "borda",
            "players": ["elector_test"],
            "report": "arg_2 > arg_1",
            "winner": "arg_2",
            "baseline": "arg_1",
        },
    }
    state = {
        "identified_arguments": {"arg_1": "First", "arg_2": "Second"},
        "governance_decisions": [decision],
    }
    text = " ".join(vote_appendix_section(state))
    assert "elector_test" not in text and "arg_1" not in text and "arg_2" not in text
    assert "électeur 1" in text and "First" in text and "Second" in text
    assert "arg_2 > arg_1" in coalition_note(decision)


def test_coalition_resolves_missing_passage_and_keeps_ranking_order():
    from argumentation_analysis.reporting.restitution.vote_appendix import (
        vote_appendix_section,
    )

    decision = {
        "method": "aggregate",
        "winner": "arg_1",
        "winner_provenance": "vote_aggregate",
        "manipulability": {
            "rule": "borda",
            "players": ["elector_first", "elector_second"],
            "report": "arg_2 > arg_1",
            "winner": "arg_2",
            "baseline": "arg_1",
        },
    }
    state = {
        "identified_arguments": {"arg_1": "First"},
        "governance_decisions": [decision],
    }
    text = " ".join(vote_appendix_section(state))
    assert "électeur 1" in text and "électeur 2" in text
    assert "passage non retrouvé &gt; « First »" in text
    assert "arg_2" not in text


def test_divergent_winner_survives_invalid_method_names():
    state = {
        "identified_arguments": {"a": {"text": "First"}, "b": {"text": "Second"}},
        "governance_decisions": [
            {
                "method": "aggregate",
                "winner": "a",
                "winner_provenance": "vote_aggregate",
                "winners": ["a", "b", "b"],
                "methods_by_option": {"b": [""]},
            }
        ],
    }
    rendered = render_appendix(state)
    assert rendered.count("Autre préférence enregistrée : « Second »") == 1


def test_vote_passage_cuts_at_a_word_boundary():
    from argumentation_analysis.reporting.restitution.vote_appendix import (
        vote_appendix_section,
    )

    text = "word " * 31 + "longword " * 8
    state = {
        "identified_arguments": {"a": {"text": text}},
        "governance_decisions": [
            {
                "method": "aggregate",
                "winner": "a",
                "winner_provenance": "vote_aggregate",
            }
        ],
    }
    rendered = " ".join(vote_appendix_section(state))
    assert "longw […]" not in rendered
    assert "word […] »" in rendered


def test_superseded_vote_is_not_presented_as_current():
    state = {
        "governance_decisions": [
            {
                "method": "aggregate",
                "winner": "a",
                "winner_provenance": "vote_aggregate",
            },
            {
                "method": "mediation",
                "winner": "compromise",
                "winner_provenance": "conflict_resolution",
            },
        ]
    }
    assert "Vote de la délibération" not in render_appendix(state)


def test_vote_population_absence_and_outside_options_are_explicit():
    from argumentation_analysis.reporting.restitution.vote_appendix import (
        vote_appendix_section,
    )

    decision = {
        "method": "aggregate",
        "winner": "a",
        "winner_provenance": "vote_aggregate",
        "vote_population": {"k": 2, "outside_population": ["x"]},
    }
    state = {"governance_decisions": [decision]}
    rendered = " ".join(vote_appendix_section(state))
    assert "2 passages (population totale non enregistrée)" in rendered
    assert "1 option(s) hors population enregistrée" in rendered
    assert "passage non retrouvé" in rendered
    decision["vote_population"] = {"k": 9, "N": 2}
    assert "population absente ou incohérente" in " ".join(vote_appendix_section(state))
