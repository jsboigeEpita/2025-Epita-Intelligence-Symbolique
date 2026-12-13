# -*- coding: utf-8 -*-
"""#3741, mechanism 2 by an anchored unit — the door measures its frame too.

`unit_editorial_note` (#3919) is the document fact the state's door
(`add_fallacy`) and the readers (`author_pair_on_document`) ask: does the
document put the unit entirely inside a bracketed note? It placed the unit
through `argument_provenance` alone. An anchored unit (`reading_N`, #3518) has
no provenance entry — its position rides the unit the ONE producer builds —
so the fact read "not measurable" for every anchored unit, the pair travelled
unchanged through the door, and a note's sentence stayed filed as the
speaker's own move.

Measured, free, on the recorded states of panel cycle 26 (labels and counts
only): 165 fallacy records, 20 targeting an anchored unit, the door's frame
unmeasured on all 20. On d3 the record `fallacy_2` targets `reading_4`, whose
anchor lies inside a note, and stores `speaker`. #3874 had routed the WALK's
frame to anchored units; this door kept no route of its own.

The unit is now placed the way the walk places it: provenance first, else the
anchored unit's own record. Same door, same document fact, whichever producer
cut the unit — so #3741's rule (a silent or `speaker` answer on a note is the
note's) and #3919's (a stated `editorial` off a note is refused) both reach
`reading_N`. A state that cannot place the unit still reads "not measurable":
a zero is not a measurement.

Born red on `main`, on behaviour: the fact is `None` for an anchored unit,
the door stores `speaker` for a move inside a note, and the readers print no
NOTE clause for it.

Synthetic texts only: no source name, no corpus word.
"""

from types import SimpleNamespace

import pytest

from argumentation_analysis.core.fallacy_attribution import (
    MOVE_AUTHOR_REFUSED_AUTHOR_ABSENT,
    author_pair_on_document,
    unit_editorial_note,
)
from argumentation_analysis.core.shared_state import RhetoricalAnalysisState

# ---------------------------------------------------------------------------
# One synthetic document: an extracted unit, a note, a turn. Two anchored
# units — one inside the note, one in plain dialogue.
# ---------------------------------------------------------------------------

_UNIT = "votre raisonnement ne tient pas, vous répétez une objection déjà réfutée"
_NOTE_QUOTE = "ce passage reprend une objection déjà réfutée dans la première édition"
_TURN_QUOTE = "la réplique qui répond refuse l'accusation et en nomme l'auteur"
_DOC = (
    "L'orateur s'avance vers la tribune.\n\n"
    "PREMIER ORATEUR : " + _UNIT + ".\n\n"
    "[Le traducteur signale que "
    + _NOTE_QUOTE
    + " et que les versions publiées divergent.]\n\n"
    "SECOND ORATEUR : " + _TURN_QUOTE + ".\n"
)

_NOTE_CLAUSE = "NOTE : geste de l'appareil du texte"
_JUSTIFICATION = "Une justification synthétique du geste."


def _moves():
    """The first reading's two named moves — the anchors of the two passages."""
    return {
        "moves": [
            {"kind": "claim", "offset": _DOC.index(_NOTE_QUOTE), "quote": _NOTE_QUOTE},
            {"kind": "claim", "offset": _DOC.index(_TURN_QUOTE), "quote": _TURN_QUOTE},
        ]
    }


def _view():
    """The minimal state both producers read, as the walk's witness builds it."""
    return SimpleNamespace(
        raw_text=_DOC,
        identified_arguments={"arg_1": _UNIT},
        argument_provenance={
            "arg_1": {
                "producer": "llm_extract",
                "offset": _DOC.index(_UNIT),
                "source_quote": _UNIT,
            }
        },
        defining_moves=_moves(),
    )


def _anchored_by_text(state=None):
    """The producer's units, keyed by their text — the ids are derived, never
    hardcoded: the fixture must not guess the producer's index."""
    from argumentation_analysis.orchestration.selection import (
        anchored_units_for_named_moves,
        merged_population_units,
    )

    state = state if state is not None else _view()
    units = anchored_units_for_named_moves(state, merged_population_units(state))
    return {unit.text: unit for unit in units}


def _door_state():
    """A real state: the extraction's unit, and the reading's two moves.

    The extracted unit states its extent (``source_quote``): with an UNKNOWN
    extent a lone unit would own every passage of the text as the nearest
    start before it, and the producer would anchor nothing — the fixture
    would carry no anchored unit at all.
    """
    state = RhetoricalAnalysisState(_DOC)
    state.add_argument(
        _UNIT, producer="llm_extract", offset=_DOC.index(_UNIT), source_quote=_UNIT
    )
    state.defining_moves = _moves()
    return state


def _add(state, quote, **author_fields):
    """Through the state's own door, on the anchored unit that carries ``quote``."""
    unit = _anchored_by_text(state)[quote]
    fallacy_id = state.add_fallacy(
        "Appel à la personne",
        _JUSTIFICATION,
        target_arg_id=unit.unit_id,
        **author_fields,
    )
    return state.identified_fallacies[fallacy_id]


def _legacy_state(quote, move_author):
    """A state carrying a record as the recorded cycles do: stored, not asked."""
    state = _door_state()
    unit = _anchored_by_text(state)[quote]
    state.identified_fallacies["fallacy_1"] = {
        "type": "Appel à la personne",
        "justification": _JUSTIFICATION,
        "target_argument_id": unit.unit_id,
        "move_author": move_author,
        "move_author_label": "",
    }
    return state


# ---------------------------------------------------------------------------
# The document fact: an anchored unit is placed, so it is measured.
# ---------------------------------------------------------------------------


class TestTheDocumentFactPlacesAnAnchoredUnit:
    def test_the_fixture_produces_the_two_anchored_units(self):
        """Positive control of the fixture: an empty derivation would make
        every witness below vacuous (a zero is not a measurement)."""
        anchored = _anchored_by_text()
        assert sorted(anchored) == sorted([_NOTE_QUOTE, _TURN_QUOTE])
        assert all(unit.unit_id.startswith("reading_") for unit in anchored.values())
        assert all(
            unit.unit_id not in _view().argument_provenance
            for unit in anchored.values()
        )

    def test_an_anchored_unit_inside_a_note_is_inside(self):
        """Born red on ``main``: the fact was ``None`` — provenance carries no
        ``reading_N`` entry, so the door read the frame as never measured."""
        unit = _anchored_by_text()[_NOTE_QUOTE]
        assert unit_editorial_note(_view(), unit.unit_id) is True, (
            "the frame of an anchored unit inside a note is not measured: "
            "the door cannot tell #3741's rule to run"
        )

    def test_an_anchored_unit_outside_every_note_is_outside(self):
        """Born red on ``main`` for the same reason: measured, not assumed."""
        unit = _anchored_by_text()[_TURN_QUOTE]
        assert unit_editorial_note(_view(), unit.unit_id) is False

    def test_the_same_passage_is_measured_the_same_way_whichever_producer_cut_it(
        self,
    ):
        """The DoD: the frame of an anchored unit is the frame of an extracted
        one. The note's passage, cut by the extraction, reads identically."""
        extracted = RhetoricalAnalysisState(_DOC)
        arg_id = extracted.add_argument(
            _NOTE_QUOTE, producer="llm_extract", offset=_DOC.index(_NOTE_QUOTE)
        )
        anchored = _anchored_by_text()[_NOTE_QUOTE]
        assert unit_editorial_note(extracted, arg_id) is True
        assert unit_editorial_note(extracted, arg_id) == unit_editorial_note(
            _view(), anchored.unit_id
        )

    def test_the_extracted_unit_is_measured_as_before(self):
        """Control, green on both sides: provenance still decides first."""
        view = _view()
        assert unit_editorial_note(view, "arg_1") is False

    def test_an_id_no_producer_carries_is_not_a_measurement(self):
        """Control: a ``reading_N`` the reading never recorded, and an id no
        producer knows, stay unmeasured — the pre-#3741 answer, byte for byte."""
        assert unit_editorial_note(_view(), "reading_99") is None
        assert unit_editorial_note(_view(), "arg_2") is None
        assert unit_editorial_note(_view(), "") is None
        assert unit_editorial_note(_view(), None) is None

    def test_a_state_without_raw_text_is_not_a_measurement(self):
        """A zero is not a measurement: no text, no frame (#3029)."""
        view = _view()
        view.raw_text = ""
        assert (
            unit_editorial_note(view, _anchored_by_text()[_NOTE_QUOTE].unit_id) is None
        )

    def test_a_malformed_state_still_reads_as_unplaced(self, caplog):
        """A state whose field cannot be read is not a measurement and never
        raises on the write path: the warning names the field."""

        class _Unreadable(SimpleNamespace):
            @property
            def defining_moves(self):
                raise ValueError("defining_moves illisible")

        state = _Unreadable(**vars(_view()))
        assert (
            unit_editorial_note(state, _anchored_by_text()[_NOTE_QUOTE].unit_id) is None
        )
        assert "anchored unit note unavailable" in caplog.text

    def test_a_defect_of_the_producer_raises_instead_of_being_hidden(self, monkeypatch):
        """Anything but a malformed state is a defect of the reader itself: a
        blanket catch would file a broken producer under "no note"."""
        import argumentation_analysis.orchestration.selection as selection

        def _broken(state, unit_id):
            raise RuntimeError("producteur cassé")

        monkeypatch.setattr(selection, "anchored_unit_record", _broken)
        with pytest.raises(RuntimeError, match="producteur cassé"):
            unit_editorial_note(_view(), _anchored_by_text()[_NOTE_QUOTE].unit_id)


# ---------------------------------------------------------------------------
# The door: `add_fallacy` asks the document for an anchored unit too.
# ---------------------------------------------------------------------------


class TestTheDoorMeasuresAnAnchoredUnit:
    def test_a_speaker_answer_on_a_note_is_stored_as_the_notes(self):
        """Born red on ``main``: the frame was never measured, so the record
        stored ``speaker`` — a note's sentence filed as the speaker's move."""
        record = _add(_door_state(), _NOTE_QUOTE, move_author="speaker")
        assert record["move_author"] == "editorial"
        assert "move_author_label" not in record

    def test_a_speakers_label_on_a_note_is_dropped(self):
        """A label names a third party, and on a note none was stated."""
        record = _add(
            _door_state(),
            _NOTE_QUOTE,
            move_author="speaker",
            move_author_label="l'orateur",
        )
        assert record["move_author"] == "editorial"
        assert "move_author_label" not in record

    def test_a_silent_answer_on_a_note_is_stored_as_the_notes(self):
        """Born red on ``main``: the field was absent — silence on a note is
        the note's, not nobody's (#3741)."""
        record = _add(_door_state(), _NOTE_QUOTE)
        assert record["move_author"] == "editorial"

    def test_a_quoted_party_on_a_note_keeps_its_author(self):
        """Control, green on both sides: the note may QUOTE a participant, and
        those words stay that participant's."""
        record = _add(
            _door_state(),
            _NOTE_QUOTE,
            move_author="reported",
            move_author_label="l'opposant",
        )
        assert record["move_author"] == "reported"
        assert record["move_author_label"] == "l'opposant"

    def test_a_stated_note_author_outside_every_note_is_refused(self):
        """Born red on ``main``: #3919's rule never reached an anchored unit,
        so a stated ``editorial`` in plain dialogue was stored as stated. The
        anchored unit carries no provenance author: the field stays absent."""
        record = _add(_door_state(), _TURN_QUOTE, move_author="editorial")
        assert "move_author" not in record
        assert record["move_author_refusal"] == MOVE_AUTHOR_REFUSED_AUTHOR_ABSENT

    def test_an_anchored_unit_outside_a_note_keeps_a_stated_speaker(self):
        """Control, green on both sides: off a note the speaker's answer is
        the speaker's — the rule is the frame's, not a blanket one."""
        record = _add(_door_state(), _TURN_QUOTE, move_author="speaker")
        assert record["move_author"] == "speaker"
        assert "move_author_refusal" not in record

    def test_the_confirmation_itself_is_never_vetoed(self):
        """The door moves the AUTHOR; the detection stands (#3742's witness)."""
        record = _add(_door_state(), _NOTE_QUOTE, move_author="speaker")
        assert record["type"] == "Appel à la personne"
        assert record["justification"] == _JUSTIFICATION


# ---------------------------------------------------------------------------
# The readers: a stored record on an anchored unit is read on the document.
# ---------------------------------------------------------------------------


class TestTheReadersAskTheDocumentForAnAnchoredUnit:
    def test_the_pair_of_a_stored_speaker_record_reads_the_note(self):
        """Born red on ``main``: the pair was the stored token, ``speaker``."""
        state = _legacy_state(_NOTE_QUOTE, "speaker")
        record = state.identified_fallacies["fallacy_1"]
        assert author_pair_on_document(state, record) == ("editorial", "")

    def test_the_pair_of_a_stored_speaker_record_off_a_note_stays(self):
        """Control, green on both sides."""
        state = _legacy_state(_TURN_QUOTE, "speaker")
        record = state.identified_fallacies["fallacy_1"]
        assert author_pair_on_document(state, record) == ("speaker", "")

    def test_the_act2_prompt_names_the_note_and_counts_no_speaker_move(self):
        """Born red on ``main``: the record entered the speaker's tally and
        the apparatus block never printed."""
        from argumentation_analysis.reporting.restitution.act2_narrative_plugin import (
            build_act2_evidence,
            build_act2_prompt,
        )

        state = _legacy_state(_NOTE_QUOTE, "speaker")
        evidence = build_act2_evidence(state)
        assert len(evidence.other_voice_fallacies) == 1
        assert evidence.fallacies_total == 0
        prompt = build_act2_prompt(evidence)
        assert _NOTE_CLAUSE in prompt

    def test_the_synthesis_briefing_names_the_note(self):
        """Born red on ``main``: the briefing line carried no apparatus
        clause for a record the door had filed as the speaker's."""
        from argumentation_analysis.agents.core.synthesis.deep_synthesis_agent import (
            DeepSynthesisAgent,
        )

        state = _legacy_state(_NOTE_QUOTE, "speaker")
        assert _NOTE_CLAUSE in DeepSynthesisAgent.build_artifact_briefing(state)


# Keep pytest's collection honest about the fixture helper being data only.
@pytest.mark.parametrize(
    "quote, inside", [(_NOTE_QUOTE, True), (_TURN_QUOTE, False), (_UNIT, False)]
)
def test_the_fixture_carries_the_question_it_claims(quote, inside):
    from argumentation_analysis.agents.core.reading.first_reading import (
        unit_editorial_span,
    )

    offset = _DOC.index(quote)
    assert offset >= 0
    assert (unit_editorial_span(_DOC, offset, quote) is not None) is inside
