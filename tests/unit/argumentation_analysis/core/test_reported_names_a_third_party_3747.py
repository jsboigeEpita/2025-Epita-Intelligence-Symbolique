"""#3747 — a ``reported`` answer that brings no third party does not stand.

The extraction states the unit is the speaker's; the fallacy walk answers
``reported`` and names nobody, or names the speaker himself. ``reported``
means words a third party holds, so that answer contradicts itself, and the
reader was told the speaker does not commit a move he states in his own name.

Replayed on the recorded states of nine draws (c25 to c28e, 1454 fallacy
records): 53 such pairs, 41 fall here, 12 keep the name they carry.

Invented names and filler, no corpus text. No JVM, no LLM, no network.
"""

import pytest

from argumentation_analysis.core import fallacy_attribution as fa
from argumentation_analysis.core.shared_state import UnifiedAnalysisState
from argumentation_analysis.orchestration.state_writers import (
    _write_stakes_to_state,
)
from argumentation_analysis.reporting.restitution.speaker_record import (
    designates_the_speaker,
)

UNIT = "le rapporteur concède que son chiffre vaut pour une année"
RAW = "La séance est ouverte.\n\nORATEUR : " + UNIT + ".\n"
NOTE = (
    "ORATEUR : première réplique.\n\n"
    "[Le traducteur signale que " + UNIT + " dans la première édition.]\n"
)

NO_THIRD_PARTY = "reported_refused_no_third_party"
LABEL_IS_SPEAKER = "reported_refused_label_is_speaker"


def _state(raw=RAW, unit_author="speaker", speaker="Dupont"):
    state = UnifiedAnalysisState(raw)
    if speaker:
        state.source_metadata = {"speaker": speaker}
    unit = state.add_argument(
        UNIT, producer="llm_extract", offset=raw.find(UNIT), move_author=unit_author
    )
    return state, unit


def _record(state, unit, author="reported", label=None):
    fallacy_id = state.add_fallacy(
        "Appel à la personne",
        "Une justification synthétique du geste.",
        target_arg_id=unit,
        move_author=author,
        move_author_label=label,
    )
    return state.identified_fallacies[fallacy_id]


def _stakes(*speakers, others=()):
    return {
        "stakes": [],
        "stakeholders": [{"name": n, "role": "speaker"} for n in speakers]
        + [{"name": n, "role": "opponent"} for n in others],
    }


class TestTheDoor:
    @pytest.mark.parametrize("label", [None, "", "   "])
    def test_no_third_party_named_keeps_the_speaker(self, label):
        record = _record(*_state(), label=label)
        assert record["move_author"] == "speaker"
        assert record["move_author_refusal"] == NO_THIRD_PARTY
        assert "move_author_label" not in record

    @pytest.mark.parametrize(
        "label", ["Dupont", "dupont", "l'auteur", "L’orateur du texte", "the speaker"]
    )
    def test_the_speaker_is_not_his_own_third_party(self, label):
        record = _record(*_state(), label=label)
        assert record["move_author"] == "speaker"
        assert record["move_author_refusal"] == LABEL_IS_SPEAKER
        assert "move_author_label" not in record

    @pytest.mark.parametrize(
        "label",
        ["Martin", "les partisans de Dupont", "Dupont et Martin", "les auteurs cités"],
    )
    def test_a_named_third_party_keeps_the_disagreement(self, label):
        """The control: the walk keeps its right to disagree (#3966)."""
        record = _record(*_state(), label=label)
        assert record["move_author"] == "reported"
        assert record["move_author_label"] == label
        assert "move_author_refusal" not in record

    def test_what_the_walk_answered_stays_on_the_record(self):
        """The disagreement is still said and counted: the refusal moves the
        stored author, never the trace of the answer."""
        assert _record(*_state())["author_disagreement"] == {
            "unit_stated": "speaker",
            "answered": "reported",
        }

    @pytest.mark.parametrize("unit_author", [None, "reported", "character"])
    def test_a_unit_not_stated_as_the_speakers_is_left_alone(self, unit_author):
        record = _record(*_state(unit_author=unit_author))
        assert record["move_author"] == "reported"
        assert "move_author_refusal" not in record

    @pytest.mark.parametrize("author", ["character", "audience"])
    def test_only_reported_is_read(self, author):
        assert _record(*_state(), author=author)["move_author"] == author

    def test_inside_a_note_the_speaker_is_not_put_back(self):
        """#3741 — in the apparatus's note the extraction's ``speaker`` is
        itself the wrong value: there is nothing there to keep."""
        record = _record(*_state(raw=NOTE))
        assert record["move_author"] == "reported"
        assert "move_author_refusal" not in record


class TestTheSpeakerIsNamedLater:
    """A document whose metadata records no speaker: his name comes from the
    stakes extractor, which may end before or after the fallacy walk."""

    def test_the_stakes_writer_rereads_the_records(self):
        state, unit = _state(speaker=None)
        own, other = (_record(state, unit, label=n) for n in ("Dupont", "Martin"))
        assert (own["move_author"], other["move_author"]) == ("reported", "reported")
        stakes = _stakes("Jean Dupont", others=["Paul Martin"])
        _write_stakes_to_state(stakes, state, {})
        assert own["move_author"] == "speaker"
        assert own["move_author_refusal"] == LABEL_IS_SPEAKER
        assert "move_author_label" not in own
        assert (other["move_author"], other["move_author_label"]) == (
            "reported",
            "Martin",
        )

    def test_the_other_order_gives_the_same_record(self):
        first, unit_1 = _state(speaker=None)
        _write_stakes_to_state(_stakes("Jean Dupont"), first, {})
        before = _record(first, unit_1, label="Dupont")
        second, unit_2 = _state(speaker=None)
        after = _record(second, unit_2, label="Dupont")
        _write_stakes_to_state(_stakes("Jean Dupont"), second, {})
        assert before == after

    def test_settling_twice_moves_nothing_more(self):
        state, unit = _state(speaker=None)
        _record(state, unit, label="Dupont")
        state.stakes_and_stakeholders = _stakes("Jean Dupont")
        assert fa.settle_reported_moves(state) == 1
        assert fa.settle_reported_moves(state) == 0


class TestTheReaderOfAnOlderState:
    def test_a_record_stored_before_the_rule_reads_right(self):
        state, unit = _state()
        record = _record(state, unit, label="Martin")
        record.update({"move_author": "reported", "move_author_label": "Dupont"})
        assert fa.author_pair_on_document(state, record) == ("speaker", "")

    def test_the_named_third_party_still_prints(self):
        state, unit = _state()
        record = _record(state, unit, label="Martin")
        assert fa.author_pair_on_document(state, record) == ("reported", "Martin")


class TestWhoTheLabelDesignates:
    def test_the_fuller_name_of_a_recorded_surname(self):
        state, _unit = _state()
        state.stakes_and_stakeholders = _stakes("Jean Dupont")
        assert designates_the_speaker("Jean Dupont", state)
        assert designates_the_speaker("Jean", state)
        assert not designates_the_speaker("Paul Dupont", state)

    def test_a_character_is_not_the_recorded_author_of_the_play(self):
        """The stakes extractor files a play's characters as speakers: beside
        a recorded author they are other voices, never the speaker."""
        state, _unit = _state(speaker="Jean Dupont")
        state.stakes_and_stakeholders = _stakes("Gaspard", "Colombe")
        assert not designates_the_speaker("Gaspard", state)

    def test_with_no_speaker_named_only_the_texts_own_voice_counts(self):
        state, _unit = _state(speaker=None)
        assert designates_the_speaker("l'auteur", state)
        assert not designates_the_speaker("Dupont", state)
        assert not designates_the_speaker("", state)


def test_the_reasons_are_in_the_closed_vocabulary():
    for reason in (NO_THIRD_PARTY, LABEL_IS_SPEAKER):
        assert fa.normalize_move_author_refusal(reason) == reason
