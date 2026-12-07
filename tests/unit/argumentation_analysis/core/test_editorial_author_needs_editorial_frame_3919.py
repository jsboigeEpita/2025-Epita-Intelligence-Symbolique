# -*- coding: utf-8 -*-
"""#3919 — `editorial` needs an editorial frame, at the door and at the readers.

#3741 ruled what to do ON a bracketed note: the unstated author is the note's,
never the speaker's. It did not rule the other direction, so a model that read
a third-person description as the apparatus's gloss could file ``editorial`` on
a unit lying in plain dialogue — and every reader printed « NOTE : geste de
l'appareil du texte ». Measured on panel cycle 25, doc_D, judge z2: the record
kept ``editorial`` with an empty label, the render named the apparatus, while
the unit's offset lay in none of its document's bracketed spans and the speaker
tag of its turn was a participant's.

The rule is symmetric and lives where every writer lands (``add_fallacy``):
a stated ``editorial`` whose unit is not entirely inside a note is not
storable. It gives way to the unit's own extraction (the provenance author)
when that one states an author, and stays absent with a named reason
otherwise — never the legacy ``speaker`` default. ``None`` (the fact is not
measurable on this state) keeps today's pair: a zero is not a measurement.

A pre-existing record (the recorded states) still stores ``editorial``; the
readers therefore apply the same rule from the document's own fact, so the
NOTE clause disappears with the value it was printed from.

Synthetic texts only: no source name, no corpus word.
"""

from types import SimpleNamespace

import pytest

from argumentation_analysis.core.fallacy_attribution import (
    MOVE_AUTHOR_REFUSED_AUTHOR_ABSENT,
    MOVE_AUTHOR_REFUSED_PROVENANCE_KEPT,
    MOVE_AUTHOR_REFUSALS,
    author_pair_on_document,
    move_author_on_frame,
    move_author_refusal_of,
    unit_editorial_note,
)
from argumentation_analysis.core.shared_state import RhetoricalAnalysisState

# ---------------------------------------------------------------------------
# Two synthetic documents: the same unit, in plain dialogue and inside a note.
# ---------------------------------------------------------------------------

_UNIT = "votre raisonnement ne tient pas, vous répétez une objection déjà réfutée"
_PLAIN = "L'orateur s'avance vers la tribune.\n\n" "ADVERSAIRE : " + _UNIT + ".\n"

_NOTE_UNIT = "ce passage reprend une objection déjà réfutée"
_NOTE = (
    "ADVERSAIRE : première réplique.\n\n"
    "[Le traducteur signale que " + _NOTE_UNIT + " dans la première édition.]\n"
)

_NOTE_CLAUSE = "NOTE : geste de l'appareil du texte"
_CHARACTER_CLAUSE = "PERSONNAGE : geste commis par un personnage de la fiction"


def _plain_state(move_author="character"):
    """A real state: the unit sits in plain dialogue, its extraction says who."""
    state = RhetoricalAnalysisState(_PLAIN)
    arg_id = state.add_argument(
        _UNIT,
        producer="llm_extract",
        offset=_PLAIN.find(_UNIT),
        move_author=move_author,
    )
    return state, arg_id


# ---------------------------------------------------------------------------
# The pair rule, as a pure function: the closed vocabulary and its reasons.
# ---------------------------------------------------------------------------


class TestTheRuleItself:
    def test_off_a_note_the_provenance_author_replaces_the_stated_note_author(self):
        assert move_author_on_frame("editorial", "", "character", False) == (
            "character",
            "",
            MOVE_AUTHOR_REFUSED_PROVENANCE_KEPT,
        )

    def test_off_a_note_with_no_stated_author_the_field_stays_absent(self):
        author, label, refusal = move_author_on_frame("editorial", "", "", False)
        assert (author, label) == ("", "")
        assert refusal == MOVE_AUTHOR_REFUSED_AUTHOR_ABSENT

    def test_a_stated_speaker_provenance_is_kept_not_the_default(self):
        """The provenance stated it; the door never invents the fallback."""
        assert move_author_on_frame("editorial", "", "speaker", False) == (
            "speaker",
            "",
            MOVE_AUTHOR_REFUSED_PROVENANCE_KEPT,
        )

    def test_an_editorial_provenance_replaces_nothing(self):
        assert move_author_on_frame("editorial", "", "editorial", False) == (
            "",
            "",
            MOVE_AUTHOR_REFUSED_AUTHOR_ABSENT,
        )

    def test_a_different_stated_author_travels_unchanged(self):
        assert move_author_on_frame("reported", "l'opposant", "character", False) == (
            "reported",
            "l'opposant",
            "",
        )

    def test_on_a_note_the_3741_rule_still_runs(self):
        assert move_author_on_frame("speaker", "", "", True) == ("editorial", "", "")
        assert move_author_on_frame("", "", "", True) == ("editorial", "", "")
        assert move_author_on_frame("reported", "tiers", "", True) == (
            "reported",
            "tiers",
            "",
        )

    def test_an_unmeasured_frame_keeps_todays_pair(self):
        assert move_author_on_frame("editorial", "", "character", None) == (
            "editorial",
            "",
            "",
        )

    def test_an_unknown_author_is_still_an_absence(self):
        assert move_author_on_frame("nonsense", "", "character", False) == ("", "", "")
        assert move_author_on_frame("nonsense", "", "character", None) == ("", "", "")

    def test_the_refusal_reader_only_knows_the_closed_vocabulary(self):
        for value in MOVE_AUTHOR_REFUSALS:
            assert move_author_refusal_of({"move_author_refusal": value}) == value
        assert move_author_refusal_of({"move_author_refusal": "other"}) == ""
        assert move_author_refusal_of({}) == ""


class TestTheDocumentFact:
    def test_a_unit_in_plain_dialogue_is_outside_every_note(self):
        state, arg_id = _plain_state()
        assert unit_editorial_note(state, arg_id) is False

    def test_a_unit_inside_a_bracketed_note_is_inside(self):
        state = RhetoricalAnalysisState(_NOTE)
        arg_id = state.add_argument(
            _NOTE_UNIT,
            producer="llm_extract",
            offset=_NOTE.find(_NOTE_UNIT),
        )
        assert unit_editorial_note(state, arg_id) is True

    def test_a_state_that_cannot_answer_says_so(self):
        empty = RhetoricalAnalysisState("")
        assert unit_editorial_note(empty, "arg_1") is None
        state, arg_id = _plain_state()
        state.argument_provenance[arg_id].pop("offset")
        assert unit_editorial_note(state, arg_id) is None


# ---------------------------------------------------------------------------
# The door: `add_fallacy` cannot store `editorial` off a note.
# ---------------------------------------------------------------------------


class TestTheDoorRefusesEditorialOffANote:
    def test_the_provenance_author_is_what_the_record_keeps(self):
        """Born red: the head that fixes it stores `editorial` today."""
        state, arg_id = _plain_state(move_author="character")
        fallacy_id = state.add_fallacy(
            "Appel à la personne",
            "Une justification synthétique du geste.",
            target_arg_id=arg_id,
            move_author="editorial",
        )
        record = state.identified_fallacies[fallacy_id]
        assert record["move_author"] == "character"
        assert record["move_author_refusal"] == MOVE_AUTHOR_REFUSED_PROVENANCE_KEPT
        assert "move_author_label" not in record

    def test_without_a_stated_author_the_field_is_absent_and_named(self):
        state, arg_id = _plain_state(move_author=None)
        fallacy_id = state.add_fallacy(
            "Appel à la personne",
            "Une justification synthétique du geste.",
            target_arg_id=arg_id,
            move_author="editorial",
        )
        record = state.identified_fallacies[fallacy_id]
        assert "move_author" not in record
        assert record["move_author_refusal"] == MOVE_AUTHOR_REFUSED_AUTHOR_ABSENT

    def test_on_a_note_the_author_is_stored_as_stated(self):
        """The control: the value is the document's there, green on both sides."""
        state = RhetoricalAnalysisState(_NOTE)
        arg_id = state.add_argument(
            _NOTE_UNIT,
            producer="llm_extract",
            offset=_NOTE.find(_NOTE_UNIT),
        )
        fallacy_id = state.add_fallacy(
            "Appel à la personne",
            "Une justification synthétique du geste.",
            target_arg_id=arg_id,
            move_author="editorial",
        )
        record = state.identified_fallacies[fallacy_id]
        assert record["move_author"] == "editorial"
        assert "move_author_refusal" not in record

    def test_an_unmeasurable_state_keeps_the_stated_value(self):
        """A zero is not a measurement: no raw text, no refusal (#3029)."""
        state = RhetoricalAnalysisState("")
        arg_id = state.add_argument("Une unité.", producer="llm_extract")
        fallacy_id = state.add_fallacy(
            "Appel à la personne",
            "Une justification synthétique du geste.",
            target_arg_id=arg_id,
            move_author="editorial",
        )
        record = state.identified_fallacies[fallacy_id]
        assert record["move_author"] == "editorial"
        assert "move_author_refusal" not in record

    def test_a_writer_lands_on_the_same_door(self):
        """The pipeline writer carries no copy of the rule: it reaches it."""
        from argumentation_analysis.orchestration.state_writers import (
            _write_hierarchical_fallacy_to_state,
        )

        state, arg_id = _plain_state(move_author="character")
        _write_hierarchical_fallacy_to_state(
            {
                "fallacies": [
                    {
                        "type": "Appel à la personne",
                        "explanation": "Une justification synthétique du geste.",
                        "target_argument_id": arg_id,
                        "move_author": "editorial",
                    }
                ]
            },
            state,
            {},
        )
        (record,) = state.identified_fallacies.values()
        assert record["move_author"] == "character"
        assert record["move_author_refusal"] == MOVE_AUTHOR_REFUSED_PROVENANCE_KEPT


# ---------------------------------------------------------------------------
# The readers: a stored `editorial` is read on the document's own fact.
# ---------------------------------------------------------------------------


def _stored_state(raw, unit, move_author="editorial"):
    """A state carrying a legacy-shaped record, as the recorded cycles do."""
    state = RhetoricalAnalysisState(raw)
    arg_id = state.add_argument(
        unit, producer="llm_extract", offset=raw.find(unit), move_author="character"
    )
    state.identified_fallacies["fallacy_1"] = {
        "type": "Appel à la personne",
        "justification": "Une justification synthétique du geste.",
        "target_argument_id": arg_id,
        "move_author": move_author,
        "move_author_label": "",
    }
    return state, arg_id


class TestTheAct2ReaderAsksTheDocument:
    def _prompt(self, state):
        from argumentation_analysis.reporting.restitution.act2_narrative_plugin import (
            build_act2_prompt,
            build_act2_evidence,
        )

        return build_act2_prompt(build_act2_evidence(state))

    def test_a_stored_editorial_outside_every_note_prints_no_note_clause(self):
        """Born red: the head that fixes it prints the apparatus clause."""
        state, _arg_id = _stored_state(_PLAIN, _UNIT)
        prompt = self._prompt(state)
        assert _NOTE_CLAUSE not in prompt
        assert _CHARACTER_CLAUSE in prompt

    def test_on_a_note_the_note_clause_is_kept(self):
        state, _arg_id = _stored_state(_NOTE, _NOTE_UNIT)
        assert _NOTE_CLAUSE in self._prompt(state)


class TestTheSynthesisReaderAsksTheDocument:
    def _briefing(self, state):
        from argumentation_analysis.agents.core.synthesis.deep_synthesis_agent import (
            DeepSynthesisAgent,
        )

        return DeepSynthesisAgent.build_artifact_briefing(state)

    def test_a_stored_editorial_outside_every_note_prints_no_note_clause(self):
        """Born red: the briefing line carries the apparatus clause today."""
        state, _arg_id = _stored_state(_PLAIN, _UNIT)
        briefing = self._briefing(state)
        assert _NOTE_CLAUSE not in briefing
        assert _CHARACTER_CLAUSE in briefing

    def test_on_a_note_the_note_clause_is_kept(self):
        state, _arg_id = _stored_state(_NOTE, _NOTE_UNIT)
        assert _NOTE_CLAUSE in self._briefing(state)


class TestTheReaderPairHelper:
    def test_the_pair_reads_the_document_not_the_stored_token(self):
        state, arg_id = _stored_state(_PLAIN, _UNIT)
        assert author_pair_on_document(
            state, state.identified_fallacies["fallacy_1"]
        ) == ("character", "")

    def test_a_silent_record_stays_silent(self):
        state = RhetoricalAnalysisState(_PLAIN)
        assert author_pair_on_document(state, {}) == ("", "")


# Keep pytest's collection honest about the fixture helper being data only.
@pytest.mark.parametrize("raw, unit", [(_PLAIN, _UNIT), (_NOTE, _NOTE_UNIT)])
def test_the_fixtures_carry_the_question_they_claim(raw, unit):
    from argumentation_analysis.agents.core.reading.first_reading import (
        unit_editorial_span,
    )

    offset = raw.find(unit)
    assert offset >= 0
    span = unit_editorial_span(raw, offset, unit)
    assert (span is not None) is (raw is _NOTE)
