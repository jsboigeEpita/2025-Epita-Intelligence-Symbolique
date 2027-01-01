"""A text quote is not automatically a player's quote (#3556)."""

from argumentation_analysis.agents.core.context import TEXT_BASIS
from argumentation_analysis.reporting.restitution.act1_framing_plugin import (
    Act1Evidence,
    _format_strategic_block,
    build_act1_prompt,
)
from argumentation_analysis.reporting.restitution.speaker_record import SpeakerRecord


def _read(name, quote):
    return {
        "players": [
            {"name": name, "role": "opponent", "basis": TEXT_BASIS, "quote": quote}
        ]
    }


def test_unlocated_opponent_does_not_receive_others_words():
    quote = "Le tribunal a rejeté cette demande."
    read = _read("Camille Martin", quote)
    read["players"][0]["stance"] = "demande une révision"
    block = _format_strategic_block(read, speaker=SpeakerRecord(value="Alex Moreau"))
    assert "Camille Martin (opponent, demande une révision)" in block
    assert quote not in block
    assert "position non vérifiée" not in block
    assert "pour ce joueur" not in block


def test_document_speaker_and_named_player_keep_their_quotes():
    own = "Je demande une nouvelle lecture."
    named = "Camille Martin défend une autre solution."
    assert own in _format_strategic_block(
        _read("Alex Moreau", own), speaker=SpeakerRecord(value="Alex Moreau")
    )
    assert named in _format_strategic_block(_read("Camille Martin", named))
    assert "Camille Martinique" not in _format_strategic_block(
        _read("Camille Martin", "Camille Martinique défend une solution.")
    )


def test_name_in_verified_source_sentence_keeps_quote():
    text = "Camille Martin demande une révision. Une autre personne répond."
    quote = "demande une révision"
    read = _read("Camille Martin", quote)
    read["players"][0]["offset"] = text.index(quote)
    assert quote in _format_strategic_block(read, source_text=text)
    read["players"][0]["offset"] += 1
    assert quote not in _format_strategic_block(read, source_text=text)


def test_initial_inside_player_name_does_not_cut_away_the_name():
    text = "J. Martin demande une révision. Une autre personne répond."
    quote = "demande une révision"
    read = _read("J. Martin", quote)
    read["players"][0]["offset"] = text.index(quote)
    assert quote in _format_strategic_block(read, source_text=text)
    text = "J. Martin répond. Une autre personne demande une révision."
    read["players"][0]["offset"] = text.index(quote)
    assert quote not in _format_strategic_block(read, source_text=text)


def test_title_before_player_name_does_not_hide_the_name():
    text = "M. Martin demande une révision. Une autre personne répond."
    quote = "demande une révision"
    for name in ("M. Martin", "Martin"):
        read = _read(name, quote)
        read["players"][0]["offset"] = text.index(quote)
        assert quote in _format_strategic_block(read, source_text=text)


def test_name_in_first_sentence_does_not_authorize_a_second_sentence():
    quote = "Camille Martin répond. Une autre personne intervient."
    read = _read("Camille Martin", quote)
    read["players"][0]["offset"] = 0
    assert quote not in _format_strategic_block(read, source_text=quote)
    assert quote in _format_strategic_block(
        read, source_text=quote, speaker=SpeakerRecord(value="Camille Martin")
    )


def test_checked_player_keeps_the_checked_passage():
    block = _format_strategic_block(
        _read("Camille Martin", "Une autre personne parle."),
        checked_parties={"Camille Martin": {"quote": "Camille Martin est présente."}},
    )
    assert "Camille Martin est présente." in block
    assert "Une autre personne parle." not in block


def test_writer_prompt_passes_the_speaker_record_to_the_guard():
    quote = "Je demande une nouvelle lecture."
    evidence = Act1Evidence(
        strategic_read=_read("Alex Moreau", quote),
        speaker=SpeakerRecord(value="Alex Moreau"),
    )
    assert quote in build_act1_prompt(evidence)
    evidence.source_text = "private-source-witness"
    assert "private-source-witness" not in repr(evidence)
