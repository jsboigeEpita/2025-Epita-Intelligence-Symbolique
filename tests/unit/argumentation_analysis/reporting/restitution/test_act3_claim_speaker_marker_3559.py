"""#3559 — Act III's claim lines carry the turn's speaker tag (synthetic).

On c7 the conclusion gave one party the words the document gives to
another: the claims block named no party per line, and the descent's own
tag rule mis-read a turn whose tag a stage direction precedes. This
witness pins, with invented texts only:

* ``voice_of_unit`` (#4435) reads the label of the unit's turn — including
  when leading bracketed stage directions precede it — and gives no voice
  to a passage inside a bracketed note;
* the descent's frame (#3557) reads that stage-direction-led tag too;
* the assembled Act III prompt marks a speaker's or a character's claim
  line, never a reported move's line, and carries the QUI DIT QUOI rule only
  when the document marks who speaks.

Enforcement is marker + conditional instruction alone: the review of the
first cut showed a quotation/rebuttal trigger cannot discriminate a
legitimate contestation from a faulty attribution without a verb list,
so no post-weave check rides (marker-only, per the issue's own answer).

Privacy: invented parties, invented text, no corpus sentence.
"""

from __future__ import annotations

from types import SimpleNamespace

from argumentation_analysis.agents.core.reading.first_reading import (
    document_frame_for_unit,
)
from argumentation_analysis.core.document_voices import voice_of_unit
from argumentation_analysis.reporting.restitution.act3_conclusion_plugin import (
    build_act3_evidence,
    build_act3_prompt,
)

DOC = (
    "[Setting note, invented. The moderator opens with a stage direction.] "
    "\n\n"
    "PREMIER ORATEUR: La citerne déborde dès la première averse. "
    "[Il se tourne vers la table]\n\n"
    "SECOND ORATEUR: Le premier prétend que la citerne déborde. "
    "\n\n"
    "[Annexe descriptive : on y lit les slogans inventés « Rassemblement "
    "d'abord » et « Justice partout », sans retranscription des tours.] "
)


def _state(**fields) -> SimpleNamespace:
    base = dict(
        identified_arguments={},
        identified_fallacies={},
        argument_quality_scores={},
        counter_arguments=[],
        dung_frameworks={},
        fol_analysis_results=[],
        propositional_analysis_results=[],
        modal_analysis_results=[],
        narrative_synthesis="",
        governance_decisions=[],
        debate_transcripts=[],
        raw_text="",
        argument_provenance={},
    )
    base.update(fields)
    return SimpleNamespace(**base)


def _two_party_state() -> SimpleNamespace:
    """arg_1 = first voice's own reply; arg_2 = reported move (second
    voice's rendering, tag preceded by a stage direction); arg_3 = a
    slogan sitting inside the bracketed annex (its own sentence carries
    no tag)."""
    off_reply = DOC.index("PREMIER ORATEUR:") + len("PREMIER ORATEUR: ")
    off_reported = DOC.index("Le premier prétend")
    off_slogan = DOC.index("Rassemblement")
    return _state(
        raw_text=DOC,
        identified_arguments={
            "arg_1": "La citerne déborde dès la première averse.",
            "arg_2": "Le premier orateur présente la citerne comme débordante.",
            "arg_3": "Le slogan « Rassemblement d'abord » est invoqué.",
        },
        argument_provenance={
            "arg_1": {
                "offset": off_reply,
                "source_quote": "La citerne déborde dès la première averse.",
                "move_author": "speaker",
            },
            "arg_2": {
                "offset": off_reported,
                "source_quote": "Le premier prétend que la citerne déborde.",
                "move_author": "reported",
            },
            "arg_3": {
                "offset": off_slogan,
                "source_quote": "Rassemblement d'abord",
                "move_author": "speaker",
            },
        },
    )


class TestTheVoiceOfAUnit:
    def test_label_opening_the_units_own_sentence(self):
        assert voice_of_unit(_two_party_state(), "arg_1") == "PREMIER ORATEUR"

    def test_label_a_stage_direction_precedes_reads(self):
        assert voice_of_unit(_two_party_state(), "arg_2") == "SECOND ORATEUR"

    def test_a_slogan_inside_a_note_inherits_no_voice(self):
        """The bracketed annex is not what the voice of the turn says."""
        assert voice_of_unit(_two_party_state(), "arg_3") == ""

    def test_missing_offset_or_raw_text_reads_nothing(self):
        state = _two_party_state()
        state.argument_provenance["arg_1"]["offset"] = None
        assert voice_of_unit(state, "arg_1") == ""
        state = _two_party_state()
        state.raw_text = ""
        assert voice_of_unit(state, "arg_1") == ""


class TestTheDescentFrameReadsTheStageDirectionLedTag:
    def test_frame_speaker_after_directions(self):
        st = _two_party_state()
        p = st.argument_provenance["arg_2"]
        frame = document_frame_for_unit(
            st,
            unit_text=st.identified_arguments["arg_2"],
            offset=p["offset"],
            source_quote=p["source_quote"],
        )
        assert frame.get("speaker") == "SECOND ORATEUR"

    def test_frame_without_directions_unchanged(self):
        st = _two_party_state()
        p = st.argument_provenance["arg_1"]
        frame = document_frame_for_unit(
            st,
            unit_text=st.identified_arguments["arg_1"],
            offset=p["offset"],
            source_quote=p["source_quote"],
        )
        assert frame.get("speaker") == "PREMIER ORATEUR"


class TestTheAct3PromptCarriesTheMarker:
    def test_speakers_own_claim_line_is_marked(self):
        ev = build_act3_evidence(_two_party_state())
        assert ev.claim_speakers.get("arg_1") == "PREMIER ORATEUR"
        prompt = build_act3_prompt(ev)
        assert "  - α (dit par Premier Orateur) : " in prompt
        assert "QUI DIT QUOI" in prompt

    def test_a_characters_claim_line_is_marked(self):
        """#4435 — in a play every unit is a character's."""
        state = _two_party_state()
        state.argument_provenance["arg_1"]["move_author"] = "character"
        ev = build_act3_evidence(state)
        assert ev.claim_speakers.get("arg_1") == "PREMIER ORATEUR"

    def test_reported_move_line_is_never_marked(self):
        ev = build_act3_evidence(_two_party_state())
        assert "arg_2" not in ev.claim_speakers

    def test_slogan_inside_directions_is_never_marked(self):
        ev = build_act3_evidence(_two_party_state())
        assert "arg_3" not in ev.claim_speakers

    def test_no_tag_document_has_neither_marker_nor_rule(self):
        st = _state(
            raw_text="Une seule voix tient un propos suivi, sans étiquette. "
            "Elle avance une raison puis une autre.",
            identified_arguments={
                "arg_1": "La voix avance une raison puis une autre.",
            },
            argument_provenance={
                "arg_1": {"offset": 0, "move_author": "speaker"},
            },
        )
        ev = build_act3_evidence(st)
        assert ev.claim_speakers == {}
        prompt = build_act3_prompt(ev)
        assert "(dit par" not in prompt
        assert "QUI DIT QUOI" not in prompt
