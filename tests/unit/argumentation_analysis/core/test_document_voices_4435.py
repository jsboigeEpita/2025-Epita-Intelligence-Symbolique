"""#4435 — who says a passage, read from the document's own turn labels.

Measured on the play of the panel: the reader of labels skipped ``NAME
(direction).`` (367 turns of 1,815) and gave 230 recorded passages of 651 to
the voice of the turn before. On two speeches it took ``Mr.`` and ``U. S.``
cut at the end of a sentence for voices.

Privacy: invented voices, invented text. No model, no JVM, no network.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from argumentation_analysis.agents.core.reading.first_reading import (
    document_frame_for_unit,
)
from argumentation_analysis.core.document_voices import (
    document_voices,
    said_by,
    say_who_speaks,
    spoken_name,
    voice_at,
    voice_of_quote,
    voice_of_unit,
    voices_around,
)

PLAY = """PERSONNES

Le meunier. La tante. Un facteur.

PREMIER TABLEAU.

MEUNIER.

Le moulin tourne depuis hier.

TANTE ROSE (à voix basse).

Il tourne à vide, personne ne l'a nourri.

MEUNIER (se lève,
puis se rassied).

Le grain viendra demain. (Il montre la porte fermée.) Nous attendrons.

FACTEUR.

Une lettre pour la maison.

TANTE ROSE.

Encore une lettre. [Note de l'édition : la scène manque au manuscrit.] Lis-la.

MEUNIER

Je ne sais pas lire.
"""

DEBATE = (
    "PREMIERE VOIX: La route passera par le nord. SECONDE VOIX: Elle passera "
    "par le sud, et nous l'avons promis. PREMIERE VOIX: Promis à qui ?"
)


def _at(text: str, passage: str) -> int:
    return text.index(passage)


class TestTheVoicesOfADocument:
    def test_a_play_gives_its_voices_the_most_present_first(self):
        assert document_voices(PLAY) == (("MEUNIER", 3), ("TANTE ROSE", 2))

    def test_an_exchange_where_one_voice_speaks_once_keeps_both(self):
        assert document_voices(DEBATE) == (("PREMIERE VOIX", 2), ("SECONDE VOIX", 1))

    def test_it_reads_a_state_as_well_as_a_text(self):
        assert document_voices(SimpleNamespace(raw_text=PLAY)) == document_voices(PLAY)

    @pytest.mark.parametrize(
        "text",
        [
            "",
            "Une seule voix tient un propos suivi. Elle avance une raison.",
            # An abbreviation in capitals at the end of a sentence.
            "We asked MR. Smith and the U. S. army. The U. S. answered MR. Smith.",
            # Titles, each met once, with no reply on their line.
            "LA ROUTE.\n\nElle passe au nord.\n\nLE PONT.\n\nIl est fermé.",
            # One voice alone marks nothing.
            "ORATEUR: Je commence.\n\nORATEUR: Je termine.",
        ],
    )
    def test_a_document_with_one_voice_holds_none(self, text):
        assert document_voices(text) == ()
        assert voice_at(text, 3) == ""
        assert say_who_speaks(f"« {text[:60]} »", text) == f"« {text[:60]} »"


class TestTheVoiceOfAPassage:
    @pytest.mark.parametrize(
        "passage, voice",
        [
            ("Le moulin tourne", "MEUNIER"),
            # The label carries a stage direction: the repaired case.
            ("Il tourne à vide", "TANTE ROSE"),
            # A direction that runs over two lines.
            ("Le grain viendra", "MEUNIER"),
            ("Nous attendrons", "MEUNIER"),
            # A stage direction and a note are nobody's line.
            ("Il montre la porte", ""),
            ("la scène manque", ""),
            ("Lis-la", "TANTE ROSE"),
            # A voice met once, in a document whose voices come back.
            ("Une lettre pour", ""),
            # A label without its full stop, for a name already known.
            ("Je ne sais pas lire", "MEUNIER"),
            # Before the first turn.
            ("Un facteur", ""),
        ],
    )
    def test_each_passage_has_its_voice_or_none(self, passage, voice):
        assert voice_at(PLAY, _at(PLAY, passage)) == voice

    def test_the_turn_that_answers(self):
        assert voices_around(PLAY, _at(PLAY, "Le moulin")) == ("MEUNIER", "TANTE ROSE")
        assert voices_around(PLAY, _at(PLAY, "Je ne sais")) == ("MEUNIER", "")

    @pytest.mark.parametrize("offset", [None, True, -1, 10**6, "3"])
    def test_what_is_not_a_place_has_no_voice(self, offset):
        assert voices_around(PLAY, offset) == ("", "")

    def test_an_unclosed_bracket_hides_nothing(self):
        text = DEBATE.replace("et nous", "(et nous")
        assert voice_at(text, _at(text, "l'avons promis")) == "SECONDE VOIX"

    def test_a_quotation_is_found_word_for_word(self):
        assert voice_of_quote(PLAY, "Il tourne à  vide,\npersonne") == "TANTE ROSE"
        assert voice_of_quote(PLAY, "Il tourne à plein") == ""
        assert voice_of_quote(PLAY, "Il") == ""

    def test_two_mouths_give_no_voice(self):
        text = PLAY + "\nTANTE ROSE.\n\nLe grain viendra demain.\n"
        assert voice_of_quote(text, "Le grain viendra demain.") == ""

    def test_a_passage_that_runs_over_a_label_has_no_single_voice(self):
        start = _at(PLAY, "Le moulin")
        end = _at(PLAY, "personne")
        assert voice_of_quote(PLAY, PLAY[start:end]) == ""

    def test_a_unit_is_read_at_its_recorded_place(self):
        start = _at(PLAY, "Le moulin")
        state = SimpleNamespace(
            raw_text=PLAY,
            identified_arguments={
                "arg_1": "The aunt says that the mill turns empty, for nobody fed it.",
                "arg_2": PLAY[start : _at(PLAY, "personne")],
                "arg_3": "No place is recorded for this one.",
            },
            argument_provenance={
                "arg_1": {
                    "offset": _at(PLAY, "Il tourne"),
                    "source_quote": "Il tourne à vide",
                },
                "arg_2": {"offset": start},
                "arg_3": {"source_quote": "Il tourne à vide"},
            },
        )
        assert voice_of_unit(state, "arg_1") == "TANTE ROSE"
        assert voice_of_unit(state, "arg_2") == ""
        assert voice_of_unit(state, "arg_3") == ""
        assert voice_of_unit(state, "arg_9") == ""


class TestTheWalkReceivesTheRightVoice:
    """The defect as it was: the passage under ``TANTE ROSE (à voix basse).``
    went to the walk as the miller's."""

    def test_a_label_with_a_stage_direction_governs_its_turn(self):
        frame = document_frame_for_unit(
            SimpleNamespace(raw_text=PLAY),
            unit_text="Il tourne à vide",
            offset=_at(PLAY, "Il tourne à vide"),
        )
        assert frame["speaker"] == "TANTE ROSE"
        assert frame["next_speaker"] == "MEUNIER"

    def test_an_abbreviation_is_not_a_speaker(self):
        text = (
            "We asked about the U. S. The answer came late. It was long, and "
            "the U. S. We read it twice before the vote was held."
        )
        frame = document_frame_for_unit(
            SimpleNamespace(raw_text=text),
            unit_text="The answer came late.",
            offset=_at(text, "The answer"),
        )
        assert set(frame) == {"before", "after"}


class TestTheLineAWriterReads:
    def test_names_are_written_as_names(self):
        assert spoken_name("TANTE ROSE") == "Tante Rose"
        assert spoken_name("JEAN-PAUL") == "Jean-Paul"
        assert said_by("TANTE ROSE") == "(dit par Tante Rose)"

    def test_every_quotation_of_the_document_gets_its_voice(self):
        line = "- pilier : « Il tourne à vide », vers le début du texte"
        assert say_who_speaks(line, PLAY) == (
            "- pilier : « Il tourne à vide » (dit par Tante Rose), vers le début "
            "du texte"
        )

    def test_the_quotation_an_extracted_unit_carries(self):
        whole = '- α : The mill turns. [quote: "Le moulin tourne depuis hier."]'
        assert say_who_speaks(whole, PLAY) == f"{whole} (dit par Meunier)"
        cut = '- α : The mill turns. [quote: "Le moulin tourne depuis […]'
        assert say_who_speaks(cut, PLAY) == f"{cut} (dit par Meunier)"

    def test_a_quotation_inside_one_of_our_sentences(self):
        line = '« The mill turns. [quote: "Le moulin tourne depuis hier."] » gagne'
        assert say_who_speaks(line, PLAY) == (
            '« The mill turns. [quote: "Le moulin tourne depuis hier."] '
            "(dit par Meunier) » gagne"
        )

    def test_the_same_voice_is_told_once_in_a_row_on_a_line(self):
        line = "« Le moulin tourne » puis « Le grain viendra » et « Il tourne à vide »"
        assert say_who_speaks(line, PLAY) == (
            "« Le moulin tourne » (dit par Meunier) puis « Le grain viendra » et "
            "« Il tourne à vide » (dit par Tante Rose)"
        )
        two_lines = "« Le moulin tourne »\n« Le grain viendra »"
        assert say_who_speaks(two_lines, PLAY).count("(dit par Meunier)") == 2

    def test_what_the_document_does_not_hold_keeps_its_line(self):
        line = "« Les vannes sont ouvertes » et « (Il montre la porte fermée.) »"
        assert say_who_speaks(line, PLAY) == line
