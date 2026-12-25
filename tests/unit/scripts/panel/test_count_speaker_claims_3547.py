"""#3547 — the two-speaker count, on synthetic states only.

The JTMS has said nothing of its own on 45 states (coordinator, R1304). The
question that would give it something to say needs two speakers per document.
The count comes first, and it is a count of a RECORD: how many panel
documents have two speakers with at least one QUOTED central claim each.

Two attributions are read, never mixed:

- **the record's** — what the pipeline ties to a speaker. Today a central
  claim carries no person at all, and the document names one speaker, so the
  record can never show two speakers holding a claim;
- **the text's** — what the document's own text shows: a speaker label on
  its own line, counted only when it occurs at least twice (a heading is not
  a voice), the claim attributed to the nearest PRECEDING label.

Every fixture here is invented: no corpus passage, no real name, no quote
from a document. The panel states stay on the coordinator's seat.

What is witnessed here:

- a two-voice document qualifies, a one-voice document does not;
- a label occurring once is not a voice; a scene title is not a voice;
- an unlocated claim — a claim with no passage to quote — belongs to no
  voice;
- a claim that carries a speaker of its own IS counted by the record's
  attribution (the case the record does not support today: the instrument
  would see it if it were written);
- the output carries counts and labels only: no passage, no name.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from panel.count_speaker_claims_3547 import (  # noqa: E402
    attribute_claims,
    read_document,
    render,
    text_label_offsets,
    text_voice_offsets,
)


def _move(slot: str, quote: str, offset: int) -> dict:
    return {
        "slot": slot,
        "kind": slot,
        "reading": f"une lecture de {slot}",
        "quote": quote,
        "offset": offset,
        "basis": "first_reading",
    }


def _state(text: str, moves: list, speaker: str | None = None) -> dict:
    state = {
        "raw_text": text,
        "defining_moves": {"moves": moves, "status": "ok"},
    }
    if speaker is not None:
        state["source_metadata"] = {"speaker": speaker}
    return state


# --- the text's attribution ------------------------------------------------


class TestTextVoices:
    def test_a_label_on_its_own_line_is_a_label(self):
        text = "ALICE.\nune phrase.\n\nBOB.\nune autre phrase.\n"
        labels = text_label_offsets(text)
        assert {name for _, name in labels} == {"ALICE", "BOB"}

    def test_a_label_with_a_colon_is_a_label(self):
        text = "ALICE: une phrase.\nBOB: une autre phrase.\n"
        labels = text_label_offsets(text)
        assert {name for _, name in labels} == {"ALICE", "BOB"}

    def test_a_label_occurring_twice_is_a_voice(self):
        text = "ALICE.\nune phrase.\n\nALICE.\nune autre phrase.\n"
        voices = text_voice_offsets(text)
        assert {name for _, name in voices} == {"ALICE"}

    def test_a_label_occurring_once_is_not_a_voice(self):
        text = "ALICE.\nune phrase.\n\nBOB.\nune autre phrase.\n\nALICE.\n"
        labels = text_label_offsets(text)
        voices = text_voice_offsets(text)
        # ALICE occurs twice, BOB once: the single occurrence is a heading
        # until proven otherwise, and a heading is not a voice.
        assert {name for _, name in labels} == {"ALICE", "BOB"}
        assert {name for _, name in voices} == {"ALICE"}

    def test_a_scene_title_is_not_a_voice(self):
        text = "ACT I.\nALICE.\nune phrase.\n\nALICE.\nune autre phrase.\n"
        voices = text_voice_offsets(text)
        assert {name for _, name in voices} == {"ALICE"}

    def test_a_prose_line_is_not_a_label(self):
        text = "The quick brown fox jumps over the lazy dog.\n"
        assert text_label_offsets(text) == []


class TestAttribution:
    def test_a_claim_belongs_to_the_nearest_preceding_label(self):
        text = (
            "ALICE.\nune phrase.\n\nBOB.\nune autre phrase.\n\n"
            "ALICE.\nune troisieme.\n\nBOB.\nune quatrieme.\n"
        )
        voices = text_voice_offsets(text)
        claims = [{"extent": (0, 5)}, {"extent": (text.index("une autre"), 20)}]
        per_voice = attribute_claims(claims, voices)
        assert per_voice == {"ALICE": 1, "BOB": 1}

    def test_a_claim_before_any_label_belongs_to_nobody(self):
        text = "une phrase sans auteur.\n\nALICE.\nune autre phrase.\n\nALICE.\n"
        voices = text_voice_offsets(text)
        per_voice = attribute_claims([{"extent": (0, 10)}], voices)
        assert per_voice == {}


class TestTheCount:
    def test_two_voices_each_holding_a_claim_qualify(self):
        text = (
            "ALICE.\nune phrase.\n\nBOB.\nune autre phrase.\n\n"
            "ALICE.\nune troisieme.\n\nBOB.\nune quatrieme.\n"
        )
        moves = [
            _move("thesis", "une phrase", 0),
            _move("mechanism", "une autre phrase", text.index("une autre")),
        ]
        reading = read_document("d0", _state(text, moves))
        assert reading.text_voices == 2
        assert reading.text_voices_with_claim == 2
        assert reading.qualifies_text is True

    def test_one_voice_holding_every_claim_does_not_qualify(self):
        text = "ALICE.\nune phrase.\n\nALICE.\nune autre phrase.\n"
        moves = [
            _move("thesis", "une phrase", 0),
            _move("mechanism", "une autre phrase", text.index("une autre")),
        ]
        reading = read_document("d0", _state(text, moves))
        assert reading.text_voices == 1
        assert reading.text_voices_with_claim == 1
        assert reading.qualifies_text is False

    def test_an_unlocated_claim_belongs_to_no_voice(self):
        text = (
            "ALICE.\nune phrase.\n\nBOB.\nune autre phrase.\n\n"
            "ALICE.\nune troisieme.\n\nBOB.\nune quatrieme.\n"
        )
        moves = [
            _move("thesis", "une phrase", 0),
            {
                "slot": "pillar",
                "reading": "r",
                "quote": "sans position",
                "offset": None,
            },
        ]
        reading = read_document("d0", _state(text, moves))
        assert reading.claims == 1
        assert reading.claims_unlocated == 1
        assert reading.text_voices_with_claim == 1
        assert reading.qualifies_text is False


class TestTheRecordAttribution:
    def test_a_document_names_one_speaker_and_its_claims_carry_none(self):
        text = "une phrase.\n"
        moves = [_move("thesis", "une phrase", 0)]
        reading = read_document("d0", _state(text, moves, speaker="ALICE"))
        assert reading.record_speakers == 1
        assert reading.claims_with_recorded_speaker == 0
        assert reading.record_speakers_with_claim == 1
        assert reading.qualifies_record is False

    def test_two_claims_with_a_speaker_of_their_own_qualify(self):
        text = "une phrase.\n\nune autre phrase.\n"
        moves = [
            dict(_move("thesis", "une phrase", 0), speaker="ALICE"),
            dict(_move("pillar", "une autre phrase", 13), speaker="BOB"),
        ]
        reading = read_document("d0", _state(text, moves, speaker="ALICE"))
        assert reading.claims_with_recorded_speaker == 2
        assert reading.record_speakers_with_claim == 2
        assert reading.qualifies_record is True

    def test_the_same_speaker_on_two_claims_is_one_voice(self):
        text = "une phrase.\n\nune autre phrase.\n"
        moves = [
            dict(_move("thesis", "une phrase", 0), speaker="ALICE"),
            dict(_move("pillar", "une autre phrase", 13), speaker="ALICE"),
        ]
        reading = read_document("d0", _state(text, moves, speaker="ALICE"))
        assert reading.record_speakers_with_claim == 1
        assert reading.qualifies_record is False


class TestPrivacy:
    def test_the_output_carries_no_passage_and_no_name(self, capsys):
        text = "ALICE.\nune phrase.\n\nBOB.\nune autre phrase.\n"
        moves = [
            _move("thesis", "une phrase", 0),
            _move("mechanism", "une autre phrase", text.index("une autre")),
        ]
        reading = read_document("d0", _state(text, moves))
        render([reading], threshold=3)
        out = capsys.readouterr().out
        assert "d0" in out
        assert "ALICE" not in out
        assert "BOB" not in out
        assert "une phrase" not in out

    def test_the_json_output_carries_no_passage_and_no_name(self, capsys):
        text = "ALICE.\nune phrase.\n\nBOB.\nune autre phrase.\n"
        moves = [_move("thesis", "une phrase", 0)]
        reading = read_document("d0", _state(text, moves))
        payload = json.dumps(
            {
                "label": reading.label,
                "text_voices": reading.text_voices,
                "qualifies_text": reading.qualifies_text,
            },
            ensure_ascii=False,
        )
        assert "ALICE" not in payload
        assert "une phrase" not in payload


class TestTheThreshold:
    def test_the_totals_name_the_documents_on_each_side(self, capsys):
        text = (
            "ALICE.\nune phrase.\n\nBOB.\nune autre phrase.\n\n"
            "ALICE.\nune troisieme.\n\nBOB.\nune quatrieme.\n"
        )
        moves = [
            _move("thesis", "une phrase", 0),
            _move("mechanism", "une autre phrase", text.index("une autre")),
        ]
        one = read_document("d0", _state(text, moves))
        two = read_document(
            "d1", _state("une phrase.\n", [_move("thesis", "une phrase", 0)])
        )
        render([one, two], threshold=3)
        out = capsys.readouterr().out
        assert "record=0" in out
        assert "text=1" in out
        assert "below the threshold of 3" in out
