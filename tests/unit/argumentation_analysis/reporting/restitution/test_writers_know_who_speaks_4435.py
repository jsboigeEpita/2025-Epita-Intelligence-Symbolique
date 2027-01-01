"""#4435 — the three acts receive who says each passage they quote.

Hand reading of 27 written reports: 11 of the 26 false sentences were one
defect, all on the one document of the panel where several voices speak. Seven
present a single character as the only person who speaks, four give one
character's line to another. The prompts carried neither fact: the speaker
line named the one character a reading had kept, and no quotation said whose
it was.

Every assertion reads the prompts the acts are built from, or the record a
reader prints. Privacy: invented voices, invented text. No model call.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from argumentation_analysis.core.fallacy_attribution import (
    author_pair_on_document,
    move_author_note,
)
from argumentation_analysis.core.shared_state import UnifiedAnalysisState
from argumentation_analysis.reporting.restitution.act1_framing_plugin import (
    build_act1_evidence,
    build_act1_prompt,
)
from argumentation_analysis.reporting.restitution.act2_narrative_plugin import (
    build_act2_evidence,
    build_act2_prompt,
)
from argumentation_analysis.reporting.restitution.act3_conclusion_plugin import (
    build_act3_evidence,
    build_act3_prompt,
    build_act3_retry_prompt,
)
from argumentation_analysis.reporting.restitution.speaker_record import (
    SpeakerRecord,
    build_speaker_record,
    format_speaker_line,
    speaker_naming_rule,
)

MILLER = "Le moulin tourne depuis hier et le grain ne manque pas."
AUNT = "Il tourne à vide, personne ne l'a nourri depuis la foire."

PLAY = f"""MEUNIER.

{MILLER}

TANTE ROSE (à voix basse).

{AUNT}

MEUNIER (se lève).

Le grain viendra demain.

TANTE ROSE.

Demain n'est pas un jour.
"""

SPEECH = f"{MILLER} {AUNT} Le grain viendra demain."

UNITS = {
    "arg_1": f'The miller says that the mill turns. [quote: "{MILLER}"]',
    "arg_2": f'The aunt says that nobody fed the mill. [quote: "{AUNT}"]',
}


def _state(text: str, author: str = "character", **fields) -> SimpleNamespace:
    state = SimpleNamespace(
        raw_text=text,
        source_metadata={"speaker": "Autrice enregistrée"},
        identified_arguments=dict(UNITS),
        argument_provenance={
            "arg_1": {
                "offset": text.index(MILLER),
                "source_quote": MILLER,
                "move_author": author,
            },
            "arg_2": {
                "offset": text.index(AUNT),
                "source_quote": AUNT,
                "move_author": author,
            },
        },
        identified_fallacies={
            "fallacy_1": {
                "type": "Hypothèse bancale",
                "family": "Insuffisance",
                "justification": f"La phrase « {AUNT} » ne donne aucun témoin.",
                "problematic_quote": AUNT,
                "target_argument_id": "arg_2",
                "move_author": author,
            }
        },
        deanonymized=True,
    )
    for name, value in fields.items():
        setattr(state, name, value)
    return state


def _prompts(state):
    return {
        "I": build_act1_prompt(build_act1_evidence(state)),
        "II": build_act2_prompt(build_act2_evidence(state)),
        "III": build_act3_prompt(build_act3_evidence(state)),
    }


def _speaker_line(prompt: str) -> str:
    return next(
        line.strip()
        for line in prompt.splitlines()
        if line.strip().startswith("Locuteur :")
    )


class TestTheSpeakerLineNamesEveryVoice:
    @pytest.mark.parametrize("act", ["I", "II", "III"])
    def test_every_act_reads_the_voices_and_their_rule(self, act):
        prompt = _prompts(_state(PLAY))[act]
        line = _speaker_line(prompt)
        assert line.startswith("Locuteur : Autrice enregistrée")
        assert line.endswith(
            "VOIX que le document fait parler, de la plus présente à la moins "
            "présente : Meunier, Tante Rose"
        )
        assert prompt.count("QUI DIT QUOI") == 1

    @pytest.mark.parametrize("act", ["I", "II", "III"])
    def test_a_speech_reads_neither(self, act):
        prompt = _prompts(_state(SPEECH, author="speaker"))[act]
        assert _speaker_line(prompt) == (
            "Locuteur : Autrice enregistrée (provenance : métadonnée enregistrée)"
        )
        assert "QUI DIT QUOI" not in prompt
        assert "dit par" not in prompt

    def test_characters_are_called_characters(self):
        """When the document check found a character (#3556), the line says so,
        of every voice, and the work stays its author's."""
        record = SpeakerRecord(
            value="Autrice enregistrée",
            provenance="metadata",
            characters=("Meunier",),
            voices=("Meunier", "Tante Rose"),
            document=PLAY,
        )
        line = format_speaker_line(record)
        assert line.endswith(
            "PERSONNAGES que le document fait parler, du plus présent au moins "
            "présent : Meunier, Tante Rose"
        )
        rule = speaker_naming_rule(record)
        assert "« PERSONNAGES que le document fait parler »" in rule
        assert "l'œuvre est celle du locuteur enregistré" in rule

    def test_a_long_cast_is_cut_and_says_so(self):
        record = SpeakerRecord(
            value="A", provenance="metadata", voices=tuple(f"V{n}" for n in range(12))
        )
        line = format_speaker_line(record)
        assert line.endswith("V6, V7 et d'autres, moins présents")
        assert "V8" not in line

    def test_a_document_with_voices_and_no_recorded_speaker(self):
        record = build_speaker_record(_state(PLAY, source_metadata={}))
        assert record.value == ""
        assert format_speaker_line(record).endswith("Meunier, Tante Rose")
        assert "QUI DIT QUOI" in speaker_naming_rule(record)


class TestEveryQuotationCarriesItsVoice:
    def test_act_two_names_the_voice_of_each_unit(self):
        prompt = _prompts(_state(PLAY))["II"]
        assert f'[quote: "{AUNT}"] (dit par Tante Rose)' in prompt
        assert f'[quote: "{MILLER}"] (dit par Meunier)' in prompt

    def test_act_three_names_the_voice_of_each_claim(self):
        prompt = _prompts(_state(PLAY))["III"]
        assert " (dit par Tante Rose) : The aunt says" in prompt

    def test_the_first_reading_s_moves_carry_the_voice_of_their_quotation(self):
        """The recorded case: a move whose sentence names one character and
        whose quotation is another's."""
        state = _state(
            PLAY,
            defining_moves={
                "status": "ok",
                "basis": "first_reading",
                "dropped_quotes": 0,
                "read_scope": {
                    "offset": 0,
                    "window": len(PLAY),
                    "status": "selected",
                    "text_length": len(PLAY),
                    "whole_document": True,
                },
                "moves": [
                    {
                        "kind": "mechanism",
                        "slot": "mechanism",
                        "basis": "first_reading",
                        "reading": "La tante presse la maison de répondre.",
                        "quote": AUNT,
                        "offset": PLAY.index(AUNT),
                    }
                ],
            },
        )
        for act in ("II", "III"):
            prompt = _prompts(state)[act]
            line = next(
                line for line in prompt.splitlines() if "presse la maison" in line
            )
            assert f"« {AUNT} » (dit par Tante Rose)" in line

    def test_the_first_act_says_who_speaks_of_a_player(self):
        """The line that names a player is somebody's line."""
        quote = "La commune paiera la farine."
        play = f"{PLAY}\nMEUNIER.\n\n{quote}\n"
        player = {
            "name": "La commune",
            "role": "payeur attendu",
            "stance": "uncommitted",
            "basis": "text",
            "quote": quote,
            "offset": play.index(quote),
        }
        prompt = _prompts(
            _state(play, strategic_read={"status": "ok", "players": [player]})
        )["I"]
        assert f"le texte dit : « {quote} » (dit par Meunier)" in prompt

    def test_a_second_writing_receives_the_same_voices(self):
        evidence = build_act3_evidence(_state(PLAY))
        retry = build_act3_retry_prompt(evidence, ["Une phrase reprise."])
        assert " (dit par Tante Rose) : The aunt says" in retry


class TestACharactersMoveNamesTheCharacter:
    def test_the_label_left_out_is_read_on_the_document(self):
        state = _state(PLAY)
        record = state.identified_fallacies["fallacy_1"]
        assert author_pair_on_document(state, record) == ("character", "Tante Rose")

    def test_the_unit_decides_when_the_detector_quotes_nothing(self):
        state = _state(PLAY)
        record = dict(state.identified_fallacies["fallacy_1"], problematic_quote="")
        assert author_pair_on_document(state, record) == ("character", "Tante Rose")

    def test_a_stated_label_stays(self):
        state = _state(PLAY)
        record = dict(
            state.identified_fallacies["fallacy_1"], move_author_label="Le facteur"
        )
        assert author_pair_on_document(state, record) == ("character", "Le facteur")

    def test_a_document_without_voices_names_nobody(self):
        state = _state(SPEECH)
        record = state.identified_fallacies["fallacy_1"]
        assert author_pair_on_document(state, record) == ("character", "")

    @pytest.mark.parametrize("author", ["speaker", "audience"])
    def test_another_author_receives_no_name(self, author):
        state = _state(PLAY)
        record = dict(state.identified_fallacies["fallacy_1"], move_author=author)
        assert author_pair_on_document(state, record) == (author, "")

    def test_the_state_s_door_stores_it(self):
        state = UnifiedAnalysisState(PLAY)
        fallacy_id = state.add_fallacy(
            "Hypothèse bancale",
            "Aucun témoin n'est donné.",
            problematic_quote=AUNT,
            move_author="character",
        )
        assert state.identified_fallacies[fallacy_id]["move_author_label"] == (
            "Tante Rose"
        )

    def test_the_printed_note_names_the_character(self):
        named = {"move_author": "character", "move_author_label": "Tante Rose"}
        assert "personnage de la fiction (Tante Rose) — pas" in move_author_note(named)
        unnamed = {"move_author": "character"}
        assert "personnage de la fiction — pas" in move_author_note(unnamed)
