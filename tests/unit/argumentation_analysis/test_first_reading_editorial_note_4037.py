"""#4037 — an editor's bracketed note is never the speaker's thesis, mechanism or pillar.

Measured on the recorded states of c24-c27b: on the panel's third document
(``d3``) the first reading recorded 34 moves over five cycles and 25 of them
quote a passage that lies entirely inside one of the document's three
bracketed notes — the mechanism in all five cycles, every pillar in four.
The fallacy records already had a rule for this (``unit_editorial_span``,
``move_author="editorial"``, #3741); ``defining_moves`` had none.

Witnesses, one per point of the decision:

1. the door (``_keep``): a note's quote is filed ``move_author="editorial"``
   with no slot, counted in ``editorial_moves``, and a slot lost that way is
   named in ``dropped_slots``; a quote crossing the note's edge keeps its
   slot; short notation (``[sic]``, ``[1]``) marks nothing;
2. the prompt: the editorial paragraph rides ONLY when the document carries
   a bracketed note of the length ``editorial_span_for`` recognises — a
   document without one keeps the exact old prompt (the recorded cassettes);
3. the readers: the note's move is context about the document, never the
   speaker's — Act II's prompt and the persona header print « note de
   l'édition », and the seams that ask for the thesis read the speaker's
   moves (``speaker_moves``).

Fixtures are invented sentences: no corpus text, no source name, no id.
"""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import pytest

from argumentation_analysis.agents.core import reading as reading_package
from argumentation_analysis.agents.core.reading import first_reading as fr

_NOTE_HEAD = (
    "[Note de l'editeur : le debut du manuscrit manque, le texte commence au "
    "milieu d'une phrase.]"
)
_NOTE_STAGE = (
    "[Le public se leve et applaudit longuement avant que l'orateur ne "
    "reprenne la parole.]"
)
_NOTE_HEAD_QUOTE = "le debut du manuscrit manque, le texte commence"
_NOTE_STAGE_QUOTE = "Le public se leve et applaudit longuement"
_SPEECH_1 = (
    "Mesdames et messieurs, la reforme que je defends est juste, car elle "
    "protege d'abord les foyers les plus modestes de ce pays."
)
_SPEECH_2 = (
    "Elle repose sur une evidence que personne ne conteste ici : le pays a "
    "les moyens de la payer sans lever un nouvel impot sur le travail."
)
_SPEECH_3 = (
    "Je le dis haut et fort, la dette n'est pas un sort que le ciel nous "
    "impose ; elle est un choix politique, et nous pouvons changer ce choix "
    "des demain."
)
# The stage note follows a speech sentence with a single space, so a quote
# can cross the note's opening edge (see the overlap witness).
_SPEECH_4 = "Je conclus ici. " + _NOTE_STAGE
_OVERLAP_QUOTE = "Je conclus ici. [Le public se leve"

_DOC = "\n\n".join([_NOTE_HEAD, _SPEECH_1, _SPEECH_2, _SPEECH_3, _SPEECH_4])

# A document whose brackets are notation only: every bracket is shorter than
# EDITORIAL_SPAN_MIN_CHARS (20), so no editorial note is recognised.
_NOTATION_DOC = (
    "La reforme est juste [voir p. 112], disent les auteurs [sic]. "
    "Voir aussi la note [1]."
)


class _FakeModel:
    """One fixed reply; keeps the prompts it was handed."""

    def __init__(self, answer: str) -> None:
        self.answer = answer
        self.prompts: list[str] = []

    async def __call__(self, prompt: str) -> str:
        self.prompts.append(prompt)
        return self.answer


def _answer(payload: dict) -> str:
    return json.dumps(payload, ensure_ascii=False)


def _read(payload: dict, raw_text: str = _DOC):
    model = _FakeModel(_answer(payload))
    result = asyncio.run(
        fr.build_first_reading(SimpleNamespace(raw_text=raw_text), model)
    )
    return result, model


def _state_with(raw_text: str, state_dict: dict) -> SimpleNamespace:
    return SimpleNamespace(raw_text=raw_text, defining_moves=state_dict)


def _the_fixture_reply() -> dict:
    """Thesis on speech; mechanism and one pillar quote a bracketed note;
    one local move quotes the other note; the rest is the speaker's."""
    return {
        "thesis": {
            "reading": "La reforme est juste car elle protege les plus modestes.",
            "quote": _SPEECH_1,
        },
        "mechanism": {
            "reading": "L'editeur signale que le debut du manuscrit manque.",
            "quote": _NOTE_HEAD_QUOTE,
        },
        "pillars": [
            {
                "kind": "claim",
                "reading": "Le pilier que la note attribue au texte.",
                "quote": _NOTE_HEAD,
            },
            {
                "kind": "claim",
                "reading": "Le pays a les moyens de payer sans nouvel impot.",
                "quote": _SPEECH_2,
            },
        ],
        "moves": [
            {
                "kind": "threat",
                "reading": "La dette est presentee comme un choix politique.",
                "quote": _SPEECH_3,
            },
            {
                "kind": "claim",
                "reading": "La note decrit la salle qui applaudit.",
                "quote": _NOTE_STAGE_QUOTE,
            },
        ],
    }


def _fixture_payload() -> dict:
    result, _model = _read(_the_fixture_reply())
    assert result.status == "ok", result.error
    return result.to_state()


# ---------------------------------------------------------------------------
# Witness 1 — the door: the note's moves carry the mark, no slot, and are
# counted; the speaker's moves are untouched.
# ---------------------------------------------------------------------------


class TestTheDoorFilesAnEditorialNoteAsEditorial:
    def test_the_note_mechanism_and_pillar_carry_the_mark_and_no_slot(self):
        payload = _fixture_payload()
        moves = payload["moves"]
        editorial = [m for m in moves if m.get("move_author") == "editorial"]
        # the mechanism and the two note-quoting entries: pillar + local move
        assert len(editorial) == 3, [m.get("quote") for m in editorial]
        for move in editorial:
            assert "slot" not in move, move
            assert move["move_author"] == "editorial"
        editorials_quotes = {m["quote"] for m in editorial}
        assert editorials_quotes == {
            _NOTE_HEAD_QUOTE,
            _NOTE_HEAD,
            _NOTE_STAGE_QUOTE,
        }
        # counted, never dropped in silence
        assert payload["editorial_moves"] == 3

    def test_the_speaker_moves_keep_their_slots_and_no_author_key(self):
        payload = _fixture_payload()
        by_slot = {m["slot"]: m for m in payload["moves"] if m.get("slot")}
        assert set(by_slot) == {"thesis", "pillar"}
        assert by_slot["thesis"]["quote"] == _SPEECH_1
        assert by_slot["pillar"]["quote"] == _SPEECH_2
        for move in payload["moves"]:
            if move.get("move_author") != "editorial":
                assert "move_author" not in move, move
        # the local speech move keeps its ordinary record, byte for byte
        local = next(m for m in payload["moves"] if m["quote"] == _SPEECH_3)
        assert local == {
            "kind": "threat",
            "reading": "La dette est presentee comme un choix politique.",
            "quote": _SPEECH_3,
            "offset": _DOC.index(_SPEECH_3),
            "basis": "first_reading",
        }

    def test_the_slots_the_note_took_are_named_in_dropped_slots(self):
        payload = _fixture_payload()
        assert payload["dropped_slots"] == [
            {"slot": "mechanism", "reason": "editorial_note"},
            {"slot": "pillar", "reason": "editorial_note"},
        ]

    def test_the_note_names_the_lost_slot_in_plain_french(self):
        note = fr.first_reading_note(_state_with(_DOC, _fixture_payload()))
        assert (
            "mécanisme : aucun geste retenu (citation prise dans une note de "
            "l'édition)" in note
        )
        assert (
            "pilier de la thèse : aucun geste retenu (citation prise dans une "
            "note de l'édition)" in note
        )

    def test_the_record_without_a_note_stays_byte_identical(self):
        """The control: an unmarked reading carries no new key anywhere."""
        payload = _fixture_payload()
        clean = {
            "thesis": {
                "reading": "La reforme est juste car elle protege les plus modestes.",
                "quote": _SPEECH_1,
            },
            "mechanism": {
                "reading": "Le pays a les moyens de payer sans nouvel impot.",
                "quote": _SPEECH_2,
            },
            "pillars": [
                {
                    "kind": "claim",
                    "reading": "La dette est un choix politique.",
                    "quote": _SPEECH_3,
                }
            ],
            "moves": [],
        }
        result, _model = _read(clean)
        state = result.to_state()
        assert "editorial_moves" not in state
        assert "dropped_slots" not in state
        assert [list(m) for m in state["moves"]] == [
            ["kind", "reading", "quote", "offset", "basis", "slot"],
            ["kind", "reading", "quote", "offset", "basis", "slot"],
            ["kind", "reading", "quote", "offset", "basis", "slot"],
        ]
        assert payload["editorial_moves"] == 3


class TestTheThesisQuotedFromANoteIsLostAsASlot:
    def test_the_thesis_from_a_note_holds_no_slot_and_is_counted(self):
        reply = _the_fixture_reply()
        reply["thesis"] = {
            "reading": "L'editeur declare que le debut du manuscrit manque.",
            "quote": _NOTE_HEAD_QUOTE,
        }
        result, _model = _read(reply)
        payload = result.to_state()
        theses = [m for m in payload["moves"] if m["kind"] == "thesis"]
        assert len(theses) == 1
        thesis = theses[0]
        assert thesis.get("move_author") == "editorial"
        assert "slot" not in thesis, thesis
        assert payload["dropped_slots"][0] == {
            "slot": "thesis",
            "reason": "editorial_note",
        }
        assert payload["editorial_moves"] == 4
        note = fr.first_reading_note(_state_with(_DOC, payload))
        assert (
            "thèse centrale : aucun geste retenu (citation prise dans une note "
            "de l'édition)" in note
        )


# ---------------------------------------------------------------------------
# Witness 2 — the prompt carries the editorial paragraph only on a document
# that has such a note; a document without one keeps the exact old prompt.
# ---------------------------------------------------------------------------


class TestTheEditorialParagraphRidesOnlyWithANote:
    def test_the_document_with_a_note_carries_the_paragraph(self):
        _result, model = _read(_the_fixture_reply())
        prompt = model.prompts[0]
        assert "the voice of the editor or the translator, not of the speaker" in prompt
        assert (
            "The thesis, the mechanism, the pillars and the moves quote the" in prompt
        )
        # placed inside the instructions — right before the hard rules, after
        # the task steps and before the answer shape, never in the document
        assert prompt.index("3. Then EVERY argument") < prompt.index("square brackets")
        assert prompt.index("square brackets") < prompt.index("Hard rules:")
        assert prompt.index("Hard rules:") < prompt.index("Answer in French")
        assert prompt.index("Answer in French") < prompt.index(_DOC)

    def test_a_document_without_a_note_keeps_the_exact_old_prompt(self):
        from argumentation_analysis.core.reading_window import inventory_budget

        prompt = fr.build_first_reading_prompt(_SPEECH_1 + " " + _SPEECH_2)
        bound = reading_package.pillar_budget(len(_SPEECH_1 + " " + _SPEECH_2))
        assert prompt == fr.FIRST_READING_PROMPT.format(
            max_moves=inventory_budget(len(_SPEECH_1 + " " + _SPEECH_2)),
            max_pillars=bound,
            pillar_bound=reading_package.pillar_prose(bound),
            excerpt=_SPEECH_1 + " " + _SPEECH_2,
        )
        assert "square brackets" not in prompt

    def test_the_document_test_is_the_same_scan_and_the_same_floor(self):
        assert fr.document_has_editorial_note(_DOC) is True
        assert fr.document_has_editorial_note(_NOTATION_DOC) is False
        assert fr.document_has_editorial_note("") is False
        assert fr.document_has_editorial_note(_SPEECH_1) is False
        # a span just under the floor is not a note; at the floor it is
        under = "x" * (fr.EDITORIAL_SPAN_MIN_CHARS - 3)
        at_floor = "x" * (fr.EDITORIAL_SPAN_MIN_CHARS - 2)
        assert len(under) + 2 == fr.EDITORIAL_SPAN_MIN_CHARS - 1
        assert fr.document_has_editorial_note(f"a [{under}] b") is False
        assert fr.document_has_editorial_note(f"a [{at_floor}] b") is True


# ---------------------------------------------------------------------------
# Witness 3 — short notation marks nothing.
# ---------------------------------------------------------------------------


class TestShortNotationMarksNothing:
    def test_a_document_of_notation_only_gets_no_paragraph(self):
        prompt = fr.build_first_reading_prompt(_NOTATION_DOC)
        assert "square brackets" not in prompt

    def test_a_quote_inside_a_short_bracket_keeps_its_slot(self):
        reply = {
            "thesis": {"reading": "Un renvoi de page.", "quote": "voir p. 112"},
            "moves": [],
        }
        result, _model = _read(reply, raw_text=_NOTATION_DOC)
        payload = result.to_state()
        assert "editorial_moves" not in payload
        thesis = payload["moves"][0]
        assert thesis["slot"] == "thesis"
        assert "move_author" not in thesis


# ---------------------------------------------------------------------------
# Witness 4 — a quote crossing the note's edge keeps its slot.
# ---------------------------------------------------------------------------


class TestAQuoteCrossingTheNoteEdgeKeepsItsSlot:
    def test_an_overlap_is_not_entirely_inside(self):
        reply = {
            "thesis": {"reading": "La these du locuteur.", "quote": _SPEECH_1},
            "mechanism": {
                "reading": "L'editeur note le debut manquant.",
                "quote": _NOTE_HEAD_QUOTE,
            },
            "pillars": [
                {
                    "kind": "claim",
                    "reading": "Une phrase qui franchit le crochet.",
                    "quote": _OVERLAP_QUOTE,
                }
            ],
            "moves": [],
        }
        result, _model = _read(reply)
        payload = result.to_state()
        # the note-only quote is marked (the door read it) ...
        assert payload["editorial_moves"] == 1
        # ... while the quote that starts in the speech and ends inside the
        # note's bracket keeps its slot and its unmarked record
        pillar = next(m for m in payload["moves"] if m["quote"] == _OVERLAP_QUOTE)
        assert pillar["slot"] == "pillar"
        assert "move_author" not in pillar
        assert payload["dropped_slots"] == [
            {"slot": "mechanism", "reason": "editorial_note"}
        ]


# ---------------------------------------------------------------------------
# Witness 5 — Act II (and Act III) never present the note's move as the
# speaker's.
# ---------------------------------------------------------------------------


class TestActTwoNeverPresentsTheNoteAsTheSpeakers:
    def _prompt(self) -> str:
        from argumentation_analysis.reporting.restitution.act2_narrative_plugin import (
            build_act2_evidence,
            build_act2_prompt,
        )

        payload = _fixture_payload()
        state = SimpleNamespace(defining_moves=payload, raw_text=_DOC)
        return build_act2_prompt(build_act2_evidence(state))

    def test_the_note_line_is_labelled_and_no_slot_is_claimed(self):
        prompt = self._prompt()
        lines = [line for line in prompt.splitlines() if "note de l'édition" in line]
        assert lines, prompt
        mechanism_line = next(
            line for line in prompt.splitlines() if "L'editeur signale" in line
        )
        assert "note de l'édition" in mechanism_line
        assert "mécanisme" not in mechanism_line
        assert "thèse centrale" not in mechanism_line
        assert "pilier" not in mechanism_line

    def test_the_writer_is_told_what_the_lines_are(self):
        """The slots a note took are the record's count, not the writer's
        (#4322): ``test_the_note_names_the_lost_slot_in_plain_french``."""
        prompt = self._prompt()
        assert "3 ligne(s) relèvent d'une note de l'édition" in prompt
        assert "citation prise dans une note de l'édition" not in prompt

    def test_act_three_reads_the_same_block(self):
        from argumentation_analysis.reporting.restitution.act3_conclusion_plugin import (
            build_act3_evidence,
            build_act3_prompt,
        )

        payload = _fixture_payload()
        state = SimpleNamespace(defining_moves=payload, raw_text=_DOC)
        prompt = build_act3_prompt(build_act3_evidence(state))
        mechanism_line = next(
            line for line in prompt.splitlines() if "L'editeur signale" in line
        )
        assert "note de l'édition" in mechanism_line
        assert "mécanisme" not in mechanism_line


# ---------------------------------------------------------------------------
# The readers follow the rule: one accessor, the seam readers, the context.
# ---------------------------------------------------------------------------


class TestTheReadersReadTheSpeakersMovesOnly:
    def _state(self) -> SimpleNamespace:
        return _state_with(_DOC, _fixture_payload())

    def test_speaker_moves_drops_the_editorial_ones_and_keeps_the_order(self):
        state = self._state()
        all_moves = fr.defining_moves(state)
        speakers = fr.speaker_moves(state)
        assert len(all_moves) == 6
        assert len(speakers) == 3
        assert [m["quote"] for m in speakers] == [_SPEECH_1, _SPEECH_2, _SPEECH_3]
        assert [m["offset"] for m in speakers] == sorted(m["offset"] for m in speakers)
        editorial = [m for m in all_moves if fr.is_editorial_move(m)]
        assert len(editorial) == 3

    def test_unmarked_moves_are_all_the_speakers(self):
        state = SimpleNamespace(
            defining_moves={
                "moves": [
                    {
                        "kind": "claim",
                        "reading": "un geste",
                        "quote": _SPEECH_3,
                        "offset": _DOC.index(_SPEECH_3),
                    }
                ]
            }
        )
        assert fr.speaker_moves(state) == fr.defining_moves(state)
        assert fr.is_editorial_move({"move_author": "reported"}) is False
        assert fr.is_editorial_move("not a dict") is False

    def test_priority_spans_and_budget_read_the_speakers_moves(self):
        state = self._state()
        spans = fr.defining_move_spans(state)
        note_span = (
            0,
            len(_NOTE_HEAD),
        )
        assert note_span not in spans
        assert spans == [
            (m["offset"], m["offset"] + len(m["quote"]))
            for m in fr.speaker_moves(state)
        ]
        budget = fr.examined_unit_budget(state)
        from argumentation_analysis.core.reading_window import (
            per_argument_unit_budget,
        )

        assert budget == min(
            fr.inventory_budget(len(_DOC)),
            max(per_argument_unit_budget(len(_DOC)), 3),
        )

    def test_the_descent_carries_no_concession_quoted_from_a_note(self):
        """A concession the note makes is not a statement the speaker holds."""
        reply = {
            "thesis": {"reading": "La these.", "quote": _SPEECH_1},
            "moves": [
                {
                    "kind": "concession",
                    "reading": "La note concede que la salle applaudit.",
                    "quote": _NOTE_STAGE_QUOTE,
                },
                {
                    "kind": "concession",
                    "reading": "Le locuteur concede un point.",
                    "quote": _SPEECH_2,
                },
            ],
        }
        result, _model = _read(reply)
        payload = result.to_state()
        # The unit is the speech sentence right before the stage note: the
        # note's concession starts one character after its end, so without
        # the door it rides as the document's « adjacent » statement.
        speech_tail = "Je conclus ici."
        state = SimpleNamespace(
            raw_text=_DOC,
            defining_moves=payload,
            argument_provenance={
                "arg_1": {
                    "offset": _DOC.index(speech_tail),
                    "source_quote": speech_tail,
                },
                "arg_2": {
                    "offset": _DOC.index(_SPEECH_1),
                    "source_quote": _SPEECH_1,
                },
            },
            identified_arguments={
                "arg_1": speech_tail,
                "arg_2": _SPEECH_1,
            },
        )
        assert (
            fr.document_statements_for_unit(
                state, state.argument_provenance["arg_1"], unit_text=speech_tail
            )
            == []
        )
        # the speaker's own concession still rides, from outside the unit
        carried = fr.document_statements_for_unit(
            state, state.argument_provenance["arg_2"], unit_text=_SPEECH_1
        )
        assert [s["quote"] for s in carried] == [_SPEECH_2]

    def test_cross_passage_never_receives_an_editorial_move(self):
        """cross_passage.py is left untouched: a move without a slot is already
        outside its population, so the door is enough (witnessed here)."""
        from argumentation_analysis.agents.core.reading.cross_passage import (
            _slot_entries,
        )

        state = self._state()
        slots = _slot_entries(state)
        assert [e["slot"] for e in slots] == ["thesis", "pillar"]
        assert {e["quote"] for e in slots} == {_SPEECH_1, _SPEECH_2}
        # a state whose ONLY slot-bearing move would have been the note
        reply = {
            "thesis": {
                "reading": "L'editeur declare le debut manquant.",
                "quote": _NOTE_HEAD_QUOTE,
            },
            "moves": [],
        }
        result, _model = _read(reply)
        assert _slot_entries(SimpleNamespace(defining_moves=result.to_state())) == []

    def test_the_coverage_review_asks_no_thesis_from_a_note(self):
        from argumentation_analysis.agents.core.reading.coverage_review import (
            _thesis_quote,
        )

        assert _thesis_quote(self._state()) == _SPEECH_1
        reply = {
            "thesis": {
                "reading": "L'editeur declare le debut manquant.",
                "quote": _NOTE_HEAD_QUOTE,
            },
            "moves": [],
        }
        result, _model = _read(reply)
        assert _thesis_quote(SimpleNamespace(defining_moves=result.to_state())) == ""

    def test_the_semantic_query_and_thesis_seam_skip_the_note(self):
        from argumentation_analysis.orchestration.invoke_callables import (
            _semantic_query_from_state,
        )
        from argumentation_analysis.services.semantic_retrieval import _thesis_part

        assert (
            _thesis_part(self._state())
            == f"{_SPEECH_1} — La reforme est juste car elle protege les plus modestes."
        )
        query, reason = _semantic_query_from_state(self._state())
        assert reason == ""
        assert _NOTE_HEAD_QUOTE not in query
        # a state whose only thesis-kind move is the note's names no thesis
        reply = {
            "thesis": {
                "reading": "L'editeur declare le debut manquant.",
                "quote": _NOTE_HEAD_QUOTE,
            },
            "moves": [
                {
                    "kind": "claim",
                    "reading": "Un geste du locuteur.",
                    "quote": _SPEECH_3,
                }
            ],
        }
        result, _model = _read(reply)
        only_note_thesis = SimpleNamespace(defining_moves=result.to_state())
        assert _thesis_part(only_note_thesis) == ""
        query, reason = _semantic_query_from_state(only_note_thesis)
        assert query == ""
        assert "no thesis or mechanism move" in reason

    def test_the_persona_header_names_the_note_and_never_the_speaker(self):
        from argumentation_analysis.core.reading_window import (
            _anchors_header_lines,
            persona_reading,
        )

        state = self._state()
        moves = fr.defining_moves(state)
        lines = _anchors_header_lines(moves)
        note_lines = [line for line in lines if "note de l'édition" in line]
        assert len(note_lines) == 3, lines
        for line in note_lines:
            assert line.startswith("- [note de l'édition] position ")
            assert "[thèse centrale]" not in line
            assert "[mécanisme]" not in line
            assert "[pilier de la thèse" not in line
        # the persona still gets the note's passage as context
        excerpt, _selection, _extra = persona_reading(_DOC, moves)
        assert "note de l'édition" in excerpt
        assert "L'editeur signale" in excerpt

    def test_the_synthesis_briefing_labels_the_note_line(self):
        from argumentation_analysis.agents.core.synthesis.deep_synthesis_agent import (
            DeepSynthesisAgent,
        )

        state = self._state()
        briefing = DeepSynthesisAgent.build_artifact_briefing(state)
        lines = [
            line
            for line in briefing.splitlines()
            if "[artifact:defining_moves." in line
        ]
        assert len(lines) == 6
        note_lines = [line for line in lines if "NOTE DE L'ÉDITION" in line]
        assert len(note_lines) == 3, lines
        for line in note_lines:
            assert "un contexte sur le document, pas un geste du locuteur" in line
            assert "geste du texte, pas un verdict" not in line
        speaker_lines = [line for line in lines if "NOTE DE L'ÉDITION" not in line]
        for line in speaker_lines:
            assert (
                "LECTURE PREMIÈRE — geste du texte, pas un verdict d'instrument" in line
            )

    def test_the_production_writer_carries_the_mark_and_the_counts(self):
        """The writer used to rebuild the record from five keys and drop every
        producer-side optional key: measured on c24-c27b, 50 recorded states
        carry no ``dropped_slots``, no ``malformed_moves`` and no
        ``editorial_moves``."""
        from argumentation_analysis.orchestration.state_writers import (
            _write_first_reading_to_state,
        )

        payload = _fixture_payload()
        state = SimpleNamespace(raw_text=_DOC, defining_moves={})
        _write_first_reading_to_state(payload, state, {})
        record = state.defining_moves
        assert record["editorial_moves"] == 3
        assert record["dropped_slots"] == [
            {"slot": "mechanism", "reason": "editorial_note"},
            {"slot": "pillar", "reason": "editorial_note"},
        ]
        assert [m.get("move_author") for m in record["moves"]].count("editorial") == 3
        # a reading with none of them keeps the five-key record
        clean = {
            "moves": [],
            "dropped_quotes": 0,
            "status": "ok",
            "read_scope": {"whole_document": True},
        }
        clean_state = SimpleNamespace(raw_text="", defining_moves={})
        _write_first_reading_to_state(clean, clean_state, {})
        assert set(clean_state.defining_moves) == {
            "moves",
            "dropped_quotes",
            "status",
            "read_scope",
            "basis",
        }


# ---------------------------------------------------------------------------
# Witness 6 (#4037 review) — the same words in the speech and in a note:
# every occurrence is read, never the first position alone.
# ---------------------------------------------------------------------------

_SHARED_QUOTE = "la justice sociale n'est pas un luxe mais une dette"
_NOTE_WITH_SHARED = (
    "[Note de l'editeur : l'expression "
    + _SHARED_QUOTE
    + " vient d'un discours precedent.]"
)
_SPEECH_WITH_SHARED = (
    "Je le repete devant vous : " + _SHARED_QUOTE + ", et je le ferai voter."
)
_DOC_SPEECH_THEN_NOTE = "\n\n".join(
    [_SPEECH_1, _SPEECH_WITH_SHARED, _NOTE_WITH_SHARED, _SPEECH_2]
)
_DOC_NOTE_THEN_SPEECH = "\n\n".join(
    [_NOTE_WITH_SHARED, _SPEECH_1, _SPEECH_WITH_SHARED, _SPEECH_2]
)
_DOC_MIXED_AND_EDITORIAL = "\n\n".join(
    [_NOTE_HEAD, _SPEECH_1, _SPEECH_WITH_SHARED, _NOTE_WITH_SHARED]
)
_TWICE_SPEECH_DOC = "\n\n".join([_SPEECH_1, _SPEECH_3, _SPEECH_2, _SPEECH_3, _SPEECH_4])
# Whitespace pass: the note carries the reply's words exactly; the speech
# carries them across a line break.
_WS_QUOTE = "la reforme protege les foyers modestes"
_WS_NOTE = (
    "[Note de l'editeur : la formule la reforme protege les foyers modestes "
    "resume la promesse.]"
)
_WS_SPEECH = "Je le dis : la reforme\nprotege les foyers modestes, voila tout."
_WS_DOC = "\n\n".join([_WS_NOTE, _WS_SPEECH, _SPEECH_1])
# Fold pass: the note carries the reply's words exactly; the speech carries
# them with a typographic apostrophe and capitals.
_FOLD_QUOTE = "l'avenir se decide maintenant"
_FOLD_NOTE = (
    "[Note de l'editeur : la formule l'avenir se decide maintenant revient "
    "dans le texte.]"
)
_FOLD_SPEECH = "Je le dis : L’AVENIR SE DECIDE MAINTENANT, ici et pas demain."
_FOLD_DOC = "\n\n".join([_FOLD_NOTE, _FOLD_SPEECH, _SPEECH_1])


def _single_thesis(quote: str, raw_text: str, **extra: dict):
    """One reading whose thesis is ``quote``; no other entry unless given."""
    reply = {
        "thesis": {"reading": "La these du locuteur.", "quote": quote},
        "moves": [],
    }
    reply.update(extra)
    result, _model = _read(reply, raw_text=raw_text)
    payload = result.to_state()
    theses = [m for m in payload["moves"] if m["kind"] == "thesis"]
    assert len(theses) == 1, payload["moves"]
    return theses[0], payload, result


class TestRepeatedWordsKeepTheirSpeakerWhenTheSpeechCarriesThem:
    @pytest.mark.parametrize(
        "raw_text",
        [_DOC_SPEECH_THEN_NOTE, _DOC_NOTE_THEN_SPEECH],
        ids=["speech_then_note", "note_then_speech"],
    )
    def test_both_orders_keep_the_thesis_at_the_first_occurrence_outside_notes(
        self, raw_text: str
    ):
        thesis, payload, result = _single_thesis(_SHARED_QUOTE, raw_text)
        assert result.status == "ok"
        assert thesis["slot"] == "thesis"
        assert "move_author" not in thesis, thesis
        speech_at = raw_text.index(_SPEECH_WITH_SHARED) + _SPEECH_WITH_SHARED.index(
            _SHARED_QUOTE
        )
        note_at = raw_text.index(_NOTE_WITH_SHARED) + _NOTE_WITH_SHARED.index(
            _SHARED_QUOTE
        )
        assert thesis["offset"] == speech_at
        assert thesis["offset"] != note_at
        assert thesis["quote_also_in_note"] is True
        assert payload["quote_also_in_note_moves"] == 1
        assert "editorial_moves" not in payload
        assert [
            lost
            for lost in payload.get("dropped_slots", [])
            if lost.get("reason") == "editorial_note"
        ] == []

    @pytest.mark.parametrize(
        "raw_text",
        [_DOC_SPEECH_THEN_NOTE, _DOC_NOTE_THEN_SPEECH],
        ids=["speech_then_note", "note_then_speech"],
    )
    def test_the_note_states_the_mixed_count_and_marks_the_line(self, raw_text: str):
        _thesis, payload, _result = _single_thesis(_SHARED_QUOTE, raw_text)
        note = fr.first_reading_note(_state_with(raw_text, payload))
        assert (
            "1 ligne(s) reprennent des mots que la note de l'édition porte aussi : "
            "elles restent celles du locuteur." in note
        )
        line = next(
            line for line in note.splitlines() if f"« {_SHARED_QUOTE} »" in line
        )
        assert line.startswith("  - thèse centrale : ")
        assert "(ces mots figurent aussi dans une note de l'édition)" in line

    def test_the_readers_of_offset_read_the_recorded_speech_position(self):
        """No consumer re-derives the position: the spans and the speaker
        reader take the recorded offset, which is now the first occurrence
        outside the notes — even when the note comes first."""
        _thesis, payload, _result = _single_thesis(_SHARED_QUOTE, _DOC_NOTE_THEN_SPEECH)
        state = _state_with(_DOC_NOTE_THEN_SPEECH, payload)
        speech_at = _DOC_NOTE_THEN_SPEECH.index(
            _SPEECH_WITH_SHARED
        ) + _SPEECH_WITH_SHARED.index(_SHARED_QUOTE)
        speakers = fr.speaker_moves(state)
        assert [m["quote"] for m in speakers] == [_SHARED_QUOTE]
        assert speakers[0]["offset"] == speech_at
        assert fr.defining_move_spans(state) == [
            (speech_at, speech_at + len(_SHARED_QUOTE))
        ]

    def test_the_editorial_and_mixed_counts_share_the_same_reader_line(self):
        thesis, payload, _result = _single_thesis(
            _SHARED_QUOTE,
            _DOC_MIXED_AND_EDITORIAL,
            mechanism={
                "reading": "L'editeur note le debut manquant.",
                "quote": _NOTE_HEAD_QUOTE,
            },
        )
        assert thesis["slot"] == "thesis"
        assert thesis["quote_also_in_note"] is True
        assert payload["editorial_moves"] == 1
        assert payload["quote_also_in_note_moves"] == 1
        assert payload["dropped_slots"] == [
            {"slot": "mechanism", "reason": "editorial_note"}
        ]
        note = fr.first_reading_note(_state_with(_DOC_MIXED_AND_EDITORIAL, payload))
        lines = note.splitlines()
        counting = [
            line for line in lines if "note de l'édition" in line and "ligne(s)" in line
        ]
        assert len(counting) == 1, [l for l in lines if "ligne(s)" in l]
        assert "1 ligne(s) relèvent d'une note de l'édition" in counting[0]
        assert (
            "1 ligne(s) reprennent des mots que la note de l'édition porte aussi"
            in counting[0]
        )


class TestAQuoteSeenOnceIsUnchanged:
    def test_only_in_a_note_is_editorial_with_no_flag(self):
        payload = _fixture_payload()
        mechanism = next(m for m in payload["moves"] if m["quote"] == _NOTE_HEAD_QUOTE)
        assert mechanism["move_author"] == "editorial"
        assert "quote_also_in_note" not in mechanism
        assert "quote_also_in_note_moves" not in payload

    def test_only_in_the_speech_keeps_its_exact_record(self):
        thesis, payload, _result = _single_thesis(_SPEECH_3, _DOC)
        assert list(thesis) == ["kind", "reading", "quote", "offset", "basis", "slot"]
        assert thesis["offset"] == _DOC.index(_SPEECH_3)
        assert payload.get("quote_also_in_note_moves") is None
        note = fr.first_reading_note(_state_with(_DOC, payload))
        assert "reprennent des mots que la note" not in note
        assert "figurent aussi dans une note" not in note

    def test_two_occurrences_in_the_speech_and_none_in_a_note_take_the_first(
        self,
    ):
        thesis, payload, _result = _single_thesis(_SPEECH_3, _TWICE_SPEECH_DOC)
        assert thesis["offset"] == _TWICE_SPEECH_DOC.index(_SPEECH_3)
        assert "quote_also_in_note" not in thesis, thesis
        assert "quote_also_in_note_moves" not in payload


class TestTheExactQuoteOutranksALookAlike:
    def test_an_earlier_folded_look_alike_does_not_take_the_position(self):
        """The fold finds the capitals first; the exact words come later. The
        position stays the locator's own answer, the exact quote."""
        shouted = "Je le dis : L’AVENIR SE DECIDE MAINTENANT, ici et pas demain."
        exact = "Et je repete : l'avenir se decide maintenant, voila tout."
        raw_text = "\n\n".join([shouted, exact, _SPEECH_1])
        thesis, payload, _result = _single_thesis(_FOLD_QUOTE, raw_text)
        assert thesis["offset"] == raw_text.index(_FOLD_QUOTE)
        assert "quote_also_in_note" not in thesis
        assert "quote_also_in_note_moves" not in payload


class TestTheOtherTwoLocatorPassesReachTheSpeechToo:
    def test_whitespace_pass_reaches_the_speech_when_the_exact_pass_hits_the_note(
        self,
    ):
        thesis, payload, _result = _single_thesis(_WS_QUOTE, _WS_DOC)
        speech_at = _WS_DOC.index("la reforme\nprotege les foyers modestes")
        note_at = _WS_DOC.index(_WS_NOTE) + _WS_NOTE.index(_WS_QUOTE)
        assert thesis["offset"] == speech_at
        assert thesis["offset"] != note_at
        assert thesis["slot"] == "thesis"
        assert "move_author" not in thesis
        assert thesis["quote_also_in_note"] is True
        assert payload["quote_also_in_note_moves"] == 1
        assert "editorial_moves" not in payload

    def test_fold_pass_reaches_the_speech_when_the_exact_pass_hits_the_note(self):
        thesis, payload, _result = _single_thesis(_FOLD_QUOTE, _FOLD_DOC)
        speech_at = _FOLD_DOC.index("L’AVENIR SE DECIDE MAINTENANT")
        note_at = _FOLD_DOC.index(_FOLD_NOTE) + _FOLD_NOTE.index(_FOLD_QUOTE)
        assert thesis["offset"] == speech_at
        assert thesis["offset"] != note_at
        assert thesis["slot"] == "thesis"
        assert "move_author" not in thesis
        assert thesis["quote_also_in_note"] is True
        assert payload["quote_also_in_note_moves"] == 1
        assert "editorial_moves" not in payload

    def test_the_production_writer_carries_the_mixed_count_and_the_flag(self):
        _thesis, payload, _result = _single_thesis(_SHARED_QUOTE, _DOC_NOTE_THEN_SPEECH)
        from argumentation_analysis.orchestration.state_writers import (
            _write_first_reading_to_state,
        )

        state = SimpleNamespace(raw_text=_DOC_NOTE_THEN_SPEECH, defining_moves={})
        _write_first_reading_to_state(payload, state, {})
        record = state.defining_moves
        assert record["quote_also_in_note_moves"] == 1
        flagged = [m for m in record["moves"] if m.get("quote_also_in_note")]
        assert len(flagged) == 1 and flagged[0]["slot"] == "thesis"
        # a record without the mixed case carries no such key
        clean = {"moves": [], "dropped_quotes": 0, "status": "ok", "read_scope": {}}
        clean_state = SimpleNamespace(raw_text="", defining_moves={})
        _write_first_reading_to_state(clean, clean_state, {})
        assert "quote_also_in_note_moves" not in clean_state.defining_moves
