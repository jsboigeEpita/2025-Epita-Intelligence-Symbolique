"""#4251 — « aucun sophisme » alors que l'état en porte.

Le verdict de vertu (`detect_virtuous_mode`) ne comptait que les lignes de
sophisme portant un ``target_argument_id`` ET attribuées au locuteur. Les
lignes sans passage (la descente sur le texte entier) et celles d'un
personnage du texte passaient : le rapport disait « zéro sophisme localisé »
alors que son propre état en portait.

Ces tests pinnent :
- le sophisme du locuteur sans passage : il disqualifie le verdict, et son
  motif NOMME ce qui a été trouvé (jamais un zéro nu) ;
- le sophisme d'un personnage : il disqualifie aussi ;
- le geste RAPPORTÉ : sa règle tient (non compté, dit) ;
- la recherche du passage : par les mots cités, une unité ou un groupe de
  passages ;
- deux unités qui portent les mots : aucun passage (deux groupes) ;
- le document témoin (aucun sophisme enregistré) lit comme avant ;
- les deux phrases d'Acte III qui disaient encore « aucun » : l'examen de
  l'unité gagnante et le bloc des points faibles nomment le sophisme d'un
  personnage, et le prompt d'un état sans sophisme de personnage reste
  byte-for-byte identique.

Aucun appel modèle, aucun JVM, aucun corpus : états inventés.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any, Dict

import pytest

from argumentation_analysis.reporting.restitution.virtuous_identification import (
    detect_virtuous_mode,
    fallacy_passage_attachments,
)

# --- états inventés --------------------------------------------------------

#: Un passage de document (≥ 5 mots : le plancher du groupe de passages).
_PASSAGE_A = "Le comité a examiné les données disponibles avant de conclure."
_PASSAGE_B = "Aucun expert indépendant n'a contredit cette conclusion finale."

#: Les mots que la détection cite, et qui sont dans _PASSAGE_A.
_QUOTE_A = "le comité a examiné les données disponibles"


def _state(**fields: Any) -> SimpleNamespace:
    base: Dict[str, Any] = dict(
        identified_arguments={},
        identified_fallacies={},
        argument_quality_scores={},
        propositional_analysis_results=[],
        fol_analysis_results=[],
    )
    base.update(fields)
    return SimpleNamespace(**base)


def _coverage(*unit_ids: str) -> dict:
    return {"fallacy_per_argument": {"unit_ids": list(unit_ids)}}


def _virtuous_state(**overrides: Any) -> SimpleNamespace:
    """Un état sans sophisme : le témoin qui doit lire comme avant."""
    base = dict(
        identified_arguments={
            "arg_1": "Un raisonnement étayé et honnête, appuyé sur une preuve.",
            "arg_2": "Une seconde thèse, elle aussi appuyée sur une preuve.",
        },
        identified_fallacies={},
        analysis_coverage=_coverage("arg_1", "arg_2"),
        argument_quality_scores={
            "arg_1": {"overall": 7.5, "scores": {"clarte": 8.0}},
            "arg_2": {"overall": 7.0, "scores": {"pertinence": 7.0}},
        },
    )
    base.update(overrides)
    return _state(**base)


def _state_with_units(
    fallacies: Dict[str, dict],
    *,
    passages: Dict[str, str] = None,  # type: ignore[assignment]
    units: Dict[str, str] = None,  # type: ignore[assignment]
) -> SimpleNamespace:
    """Un état dont les unités portent un passage, avec un texte de document.

    ``argument_provenance`` porte le ``source_quote`` de chaque unité : c'est
    le passage que la détection doit retrouver.
    """
    passages = passages if passages is not None else {"arg_1": _PASSAGE_A}
    units = units if units is not None else {"arg_1": "Une thèse du locuteur."}
    return _state(
        identified_arguments=units,
        identified_fallacies=fallacies,
        argument_provenance={
            unit: {"source_quote": quote} for unit, quote in passages.items()
        },
        raw_text=" ".join(passages.values()),
        analysis_coverage=_coverage(*units.keys()),
        argument_quality_scores={
            unit: {"overall": 7.5, "scores": {"clarte": 8.0}} for unit in units
        },
    )


# --- 1. le sophisme du locuteur sans passage -------------------------------


class TestSpeakerFallacyWithoutPassage:
    def test_whole_text_fallacy_disqualifies_the_verdict(self):
        # #4251 — la descente sur le texte entier ne porte aucun
        # ``target_argument_id`` : la ligne est dans l'état, la conclusion
        # disait « zéro sophisme localisé ».
        s = _state_with_units(
            {
                "fl_1": {
                    "family": "sophisme d'autorité",
                    "type": "appeal_to_authority",
                    "problematic_quote": "aucune conclusion",
                    "justification": "L'appel à l'autorité ne soutient rien.",
                }
            }
        )
        a = detect_virtuous_mode(s)
        assert a.is_virtuous is False
        assert a.fallacy_count == 0  # rien n'est localisé : c'est le fait
        assert a.unattached_fallacy_count == 1
        assert "sans passage" in a.reasoning
        # le motif nomme ce qui a été trouvé, jamais un zéro nu
        assert "0 sophisme localisé" not in a.reasoning

    def test_quotation_found_in_one_unit_is_attached(self):
        s = _state_with_units(
            {
                "fl_1": {
                    "family": "sophisme d'autorité",
                    "problematic_quote": _QUOTE_A,
                }
            }
        )
        attachments = fallacy_passage_attachments(s)
        assert attachments["fl_1"] == ["arg_1"]
        a = detect_virtuous_mode(s)
        assert a.fallacy_count == 1
        assert a.unattached_fallacy_count == 0
        assert a.is_virtuous is False

    def test_quotation_in_the_justification_is_found_too(self):
        # la citation peut venir de la justification, pas seulement du champ
        # ``problematic_quote``
        s = _state_with_units(
            {
                "fl_1": {
                    "family": "sophisme d'autorité",
                    "justification": (
                        "Le texte affirme « le comité a examiné les données "
                        "disponibles » sans rien vérifier."
                    ),
                }
            }
        )
        assert fallacy_passage_attachments(s)["fl_1"] == ["arg_1"]

    def test_quotation_found_in_two_units_stays_without_passage(self):
        # deux unités portent les mots, dans DEUX groupes de passages : la
        # citation n'est pas le passage d'une unité — la ligne reste sans
        # passage, et le verdict le dit.
        s = _state_with_units(
            {
                "fl_1": {
                    "family": "sophisme d'autorité",
                    "problematic_quote": "les données disponibles du dossier",
                }
            },
            passages={
                "arg_1": "Le comité a examiné les données disponibles du dossier complet.",
                "arg_2": "Une autre lecture des données disponibles du dossier complet.",
            },
            units={"arg_1": "Une thèse.", "arg_2": "Une autre thèse."},
        )
        attachments = fallacy_passage_attachments(s)
        assert "fl_1" not in attachments
        a = detect_virtuous_mode(s)
        assert a.unattached_fallacy_count == 1
        assert a.is_virtuous is False

    def test_two_units_of_one_passage_group_are_attached(self):
        # même groupe de passages (mêmes mots) : une seule passage, donc la
        # ligne est attachée — l'unicité du passage tient, pas celle de
        # l'identifiant d'unité.
        s = _state_with_units(
            {
                "fl_1": {
                    "family": "sophisme d'autorité",
                    "problematic_quote": "les données disponibles du dossier",
                }
            },
            passages={
                "arg_1": "Le comité a examiné les données disponibles du dossier.",
                "arg_2": "Le comité a examiné les données disponibles du dossier.",
            },
            units={"arg_1": "Une thèse.", "arg_2": "Une autre thèse."},
        )
        attachments = fallacy_passage_attachments(s)
        assert attachments["fl_1"] == ["arg_1", "arg_2"]
        a = detect_virtuous_mode(s)
        assert a.fallacy_count == 1
        assert a.unattached_fallacy_count == 0


# --- 2. le sophisme d'un personnage -----------------------------------------


class TestCharacterFallacy:
    def test_character_fallacy_disqualifies_the_verdict(self):
        # d3 (c29a) : trois sophismes d'un personnage, verdict « vertueux ».
        s = _state_with_units(
            {
                "fl_1": {
                    "family": "ad hominem",
                    "target_argument_id": "arg_1",
                    "move_author": "character",
                }
            }
        )
        a = detect_virtuous_mode(s)
        assert a.is_virtuous is False
        assert a.character_fallacy_count == 1
        assert "personnage" in a.reasoning

    def test_character_fallacy_without_passage_is_both_counted(self):
        s = _state_with_units(
            {
                "fl_1": {
                    "family": "ad hominem",
                    "move_author": "character",
                    "problematic_quote": "aucune conclusion",
                }
            }
        )
        a = detect_virtuous_mode(s)
        assert a.character_fallacy_count == 1
        assert a.unattached_fallacy_count == 0
        assert a.is_virtuous is False


# --- 3. le geste rapporté : sa règle tient ---------------------------------


class TestReportedMoveKeepsItsRule:
    def test_reported_move_is_not_counted_but_is_said(self):
        s = _state_with_units(
            {
                "fl_1": {
                    "family": "ad hominem",
                    "target_argument_id": "arg_1",
                    "move_author": "reported",
                }
            }
        )
        a = detect_virtuous_mode(s)
        assert a.fallacy_count == 0
        assert a.reported_fallacy_count == 1
        assert a.unattached_fallacy_count == 0
        assert a.character_fallacy_count == 0
        assert "RAPPORT" in a.reasoning
        # un geste rapporté ne disqualifie pas le verdict (#3180)
        assert a.is_virtuous is True


# --- 4. le témoin : le document sans sophisme lit comme avant --------------


class TestControlDocument:
    def test_control_document_stays_virtuous(self):
        a = detect_virtuous_mode(_virtuous_state())
        assert a.is_virtuous is True
        assert a.fallacy_count == 0
        assert a.unattached_fallacy_count == 0
        assert a.character_fallacy_count == 0

    def test_control_reading_mentions_no_finding(self):
        a = detect_virtuous_mode(_virtuous_state())
        assert "Mode non-vertueux" not in a.reasoning
        assert "sans passage" not in a.reasoning
        assert "personnage" not in a.reasoning
        assert "RAPPORT" not in a.reasoning


# --- 5. les lecteurs de la même filtre (Acte III) ---------------------------


class TestAct3ReadsTheSameFilter:
    def test_act3_counts_the_attached_fallacy(self):
        from argumentation_analysis.reporting.restitution.act3_conclusion_plugin import (
            build_act3_evidence,
        )

        s = _state_with_units(
            {
                "fl_1": {
                    "family": "sophisme d'autorité",
                    "problematic_quote": _QUOTE_A,
                }
            }
        )
        evidence = build_act3_evidence(s)
        assert evidence.fallacies_total == 1
        assert evidence.unattached_fallacies_total == 0
        assert evidence.character_fallacies_total == 0

    def test_act3_names_the_finding_without_a_passage(self):
        from argumentation_analysis.reporting.restitution.act3_conclusion_plugin import (
            build_act3_evidence,
        )

        s = _state_with_units(
            {
                "fl_1": {
                    "family": "sophisme d'autorité",
                    "problematic_quote": "aucune conclusion",
                }
            }
        )
        evidence = build_act3_evidence(s)
        assert evidence.fallacies_total == 0
        assert evidence.unattached_fallacies_total == 1

    def test_act3_names_the_character_fallacy_apart(self):
        from argumentation_analysis.reporting.restitution.act3_conclusion_plugin import (
            build_act3_evidence,
        )

        s = _state_with_units(
            {
                "fl_1": {
                    "family": "ad hominem",
                    "target_argument_id": "arg_1",
                    "move_author": "character",
                }
            }
        )
        evidence = build_act3_evidence(s)
        assert evidence.character_fallacies_total == 1


# --- 6. les deux phrases d'Acte III qui disaient encore « aucun » -----------
#
# Le verdict de vertu était réparé, mais deux phrases du prompt d'Acte III
# disaient encore « aucun » alors que l'état portait les sophismes d'un
# personnage du texte :
# 1. l'examen de l'unité citée comme gagnante : « examinée, aucun défaut
#    localisé » pour une unité qui porte un sophisme de personnage ;
# 2. le bloc des points faibles : « (aucun point faible localisé) » dans un
#    dossier qui ne contient que des sophismes de personnage, juste avant le
#    bloc qui les nomme.
#
# Les deux témoins mesurent la même chose des deux côtés : le cas qui change
# change, et le cas qui ne change pas reste byte-for-byte identique.

#: SHA-256 du prompt d'Acte III pour un état sans sophisme, mesuré sur la
#: tête qui précède ce correctif (#4251) — le prompt y est identique après.
_DIGEST_NO_FALLACY = "5090168b41d6ce125ee129df850c00d27612f04e1ea4600edbf30ca635c7c79b"

#: SHA-256 du prompt pour un état dont le SEUL sophisme est celui du
#: locuteur, attaché à son unité : lui non plus le prompt ne bouge pas.
_DIGEST_SPEAKER_ONLY = (
    "3394d6a67d5edee40dc8ab3c17a882aab51d7f60398fd35dbfc564d095d86cb4"
)

#: La phrase qui remplace « aucun point faible localisé » quand le dossier ne
#: porte que des sophismes de personnage (texte du coordinateur, 28/12).
_NEW_WEAK_LINE = (
    "  (aucun point faible du locuteur ; voir les sophismes portés "
    "par un personnage du texte)"
)

#: Le libellé qui remplace « examinée, aucun défaut localisé » pour une
#: unité qui porte un sophisme de personnage (texte du coordinateur, 28/12).
_NEW_WINNER_LABEL = "examinée, porte un sophisme attribué à un personnage du texte"


def _act3_prompt(state: SimpleNamespace) -> str:
    from argumentation_analysis.reporting.restitution.act3_conclusion_plugin import (
        _assemble_act3_prompt,
        build_act3_evidence,
    )

    return _assemble_act3_prompt(build_act3_evidence(state))


def _before_4252(prompt: str) -> str:
    """Undo what was reworded after the digests were measured, and only that."""
    from tests.unit.argumentation_analysis.reporting.restitution.prompt_baselines import (
        REWORDED,
        restore_4309_wording,
    )

    prompt = restore_4309_wording(prompt, "act3")
    assert "[POINTS À TRANCHER —" not in prompt
    for entry in REWORDED:  # newest first: stop at what these digests already hold
        if entry.issue == "#4207":
            break
        if "act3" in entry.acts:
            assert prompt.count(entry.now) == entry.count
            prompt = prompt.replace(entry.now, entry.former)
    return prompt


def _character_only_state() -> SimpleNamespace:
    """Un dossier dont le SEUL sophisme est celui d'un personnage du texte."""
    return _state_with_units(
        {
            "fl_1": {
                "family": "ad hominem",
                "target_argument_id": "arg_1",
                "move_author": "character",
            }
        }
    )


class TestAct3TheTwoNoneSentences:
    def test_state_without_character_row_keeps_the_prompt_byte_identical(self):
        # le témoin : un état sans sophisme de personnage voit son prompt
        # d'Acte III inchangé, octet pour octet.
        import hashlib

        prompt = _act3_prompt(_state_with_units({}))
        assert hashlib.sha256(_before_4252(prompt).encode("utf-8")).hexdigest() == (
            _DIGEST_NO_FALLACY
        )
        assert "(aucun point faible localisé)" in prompt

    def test_speaker_only_state_keeps_the_prompt_byte_identical(self):
        import hashlib

        s = _state_with_units(
            {
                "fl_1": {
                    "family": "sophisme d'autorité",
                    "target_argument_id": "arg_1",
                    "problematic_quote": _QUOTE_A,
                }
            }
        )
        prompt = _act3_prompt(s)
        assert hashlib.sha256(_before_4252(prompt).encode("utf-8")).hexdigest() == (
            _DIGEST_SPEAKER_ONLY
        )
        assert "personnage du texte" not in prompt

    def test_the_character_row_replaces_the_none_line(self):
        # le dossier ne porte qu'un sophisme de personnage : le bloc des
        # points faibles ne peut pas dire « aucun point faible localisé »
        # quand le bloc suivant en nomme un.
        prompt = _act3_prompt(_character_only_state())
        assert _NEW_WEAK_LINE in prompt
        assert "(aucun point faible localisé)" not in prompt
        # et le bloc qui nomme le sophisme du personnage reste là
        assert "SOPHISMES PORTÉS PAR UN PERSONNAGE DU TEXTE" in prompt

    def test_the_vote_winner_line_names_the_character_sophism(self):
        from argumentation_analysis.reporting.restitution.act3_conclusion_plugin import (
            _vote_winner_examination,
        )

        s = _character_only_state()
        labels = _vote_winner_examination(s, ["arg_1"], s.identified_fallacies)
        assert labels["arg_1"] == _NEW_WINNER_LABEL
        assert "aucun défaut localisé" not in labels["arg_1"]

    def test_the_vote_winner_line_is_unchanged_without_a_character_row(self):
        # sans sophisme de personnage, le libellé reste ce qu'il était
        from argumentation_analysis.reporting.restitution.act3_conclusion_plugin import (
            _vote_winner_examination,
        )

        s = _state_with_units({})
        labels = _vote_winner_examination(s, ["arg_1"], s.identified_fallacies)
        assert labels["arg_1"] == "examinée, aucun défaut localisé"


if __name__ == "__main__":  # pragma: no cover
    pytest.main([__file__])
