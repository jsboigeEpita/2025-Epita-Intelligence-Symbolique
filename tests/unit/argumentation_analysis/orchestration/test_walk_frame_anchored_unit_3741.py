"""#3741 mechanism 2 — the per-argument walk never saw an anchored unit's
frame, so neither #3742's editorial note nor its refusal reached the units the
first reading supplied.

Measured, free, on the panel's kept states (counts and key names only): an
anchored unit (``reading_N``, #3518) has no ``argument_provenance`` entry —
its position rides the unit the ONE producer builds — and the walk's frame
reader resolved the unit through provenance alone. Every anchored unit
therefore walked with an EMPTY frame: rebuilt with the unit's own offset the
same frame carried ``editorial_annotation``, so #3742's instruction, #3428's
premise window and #3557's speaker tag were all silent on exactly the units
the inventory supplied. On doc_D of the recorded cycle the two anchored units
were then filed as the speaker's own move.

Two mechanisms, one producer rule each:

* routing — a position reader reads the anchored unit's own record when
  provenance does not carry the id, so the frame (and the coverage route's
  frame) reaches ``reading_N`` as it reaches ``arg_N``;
* the author — the closed vocabulary gains ``editorial``, the one value that
  says "the apparatus of the text", and a detection confirmed on an editorial
  frame whose author is silent or ``speaker`` is stored as the note's. A
  party the note QUOTES travels unchanged: the instruction asks for a
  judgment, it does not veto (the #3742 witness stands).

Born red on ``main``:

* the frame is ``{}`` for every anchored unit, so the editorial part and the
  instruction are absent from the walk's prompt;
* the coverage route returns ``None`` for an anchored unit's id;
* the vocabulary has no ``editorial`` value, so silence reads as ``speaker``
  and the confirmed record stores the speaker's move.

The new symbols are imported INSIDE the tests that exercise them (#3390's
convention): on ``main`` this file collects and the witnesses redden on their
assertions, never on a collection error that would prove nothing.

Privacy: invented filler, opaque ids (``reading_N``, ``arg_1``), no corpus
text. Deterministic: no JVM, no network, the descent's LLM is mocked (#1097).
"""

import json
from types import SimpleNamespace
from unittest.mock import MagicMock, create_autospec

import pytest
from semantic_kernel import Kernel
from semantic_kernel.contents import FunctionCallContent

# --- fixture: one extracted unit, one note and one turn, both anchored ------


#: The apparatus's own voice, synthetic — no corpus word, no source name.
APPARATUS = "APPAREIL:"
UNIT = "La phrase qui ouvre le propos annonce la these du jour"
NOTE_QUOTE = "le passage qui suit a ete reconstitue a partir de deux copies"
NOTE = (
    "[Note de l'editeur sur la transcription : "
    f"{NOTE_QUOTE}, et les versions publiees divergent sur la ponctuation.]"
)
MOVE_TURN_QUOTE = "La replique qui repond refuse l'accusation et en nomme l'auteur"
DOC = f"PREMIER ORATEUR: {UNIT}. " f"{NOTE} " f"SECOND ORATEUR: {MOVE_TURN_QUOTE}."

LEAF_PK = "431"


def _state():
    """The minimal state both producers read: an extraction unit with its
    provenance, and two named moves the extraction never cut."""
    return SimpleNamespace(
        raw_text=DOC,
        identified_arguments={"arg_1": UNIT},
        argument_provenance={
            "arg_1": {
                "producer": "llm_extract",
                "offset": DOC.index(UNIT),
                "source_quote": UNIT,
            }
        },
        defining_moves={
            "moves": [
                {"kind": "claim", "offset": DOC.index(NOTE_QUOTE), "quote": NOTE_QUOTE},
                {
                    "kind": "claim",
                    "offset": DOC.index(MOVE_TURN_QUOTE),
                    "quote": MOVE_TURN_QUOTE,
                },
            ]
        },
    )


def _anchored_by_text(state=None):
    """The producer's units, keyed by their text — the ids are derived, never
    hardcoded: the fixture must not guess the producer's index."""
    from argumentation_analysis.orchestration.selection import (
        anchored_units_for_named_moves,
        merged_population_units,
    )

    state = state if state is not None else _state()
    units = anchored_units_for_named_moves(state, merged_population_units(state))
    return {unit.text: unit for unit in units}


def _taxonomy():
    return [
        {
            "PK": pk,
            "path": path,
            "depth": str(depth),
            "text_fr": text_fr,
            "text_en": text_fr,
            "desc_fr": desc,
            "desc_en": desc,
            "Famille": "test",
            "Sous-Famille": text_fr,
            "nom_vulgarisé": text_fr,
            "example_fr": "",
            "example_en": "",
        }
        for depth, path, pk, text_fr, desc in [
            (1, "4", "4", "Erreur de raisonnement", "root"),
            (2, "4.3", "43", "Autorite", "sub"),
            (3, "4.3.1", LEAF_PK, "Appel a l'autorite", "Invoquer qui parle."),
        ]
    ]


def _plugin():
    from argumentation_analysis.plugins.fallacy_workflow_plugin import (
        FallacyWorkflowPlugin,
    )

    return FallacyWorkflowPlugin(
        master_kernel=create_autospec(Kernel, instance=True),
        llm_service=MagicMock(),
        taxonomy_data=_taxonomy(),
    )


def _slave_kernel_stub():
    class _FakePlugin:
        def __contains__(self, name):
            return True

        def __getitem__(self, name):
            return MagicMock()

    kernel = create_autospec(Kernel, instance=True)
    kernel.plugins = {"Exploration": _FakePlugin()}
    return kernel


def _reply(items):
    async def _call(chat_history=None, settings=None, kernel=None, **kwargs):
        return [SimpleNamespace(items=items)]

    return _call


def _confirm_items(**author_fields):
    arguments = {
        "node_pk": LEAF_PK,
        "justification": "l'autorite est invoquee dans le passage",
        "confidence": "high",
        "matches": True,
    }
    arguments.update(author_fields)
    return [
        FunctionCallContent(name="confirm_fallacy", arguments=json.dumps(arguments))
    ]


async def _walk(plugin, frame, argument_text):
    return await plugin._explore_single_branch(
        argument_text=argument_text,
        start_pk=LEAF_PK,
        slave_kernel=_slave_kernel_stub(),
        slave_settings=MagicMock(),
        document_frame=frame,
    )


async def _walk_prompt(plugin, frame, argument_text):
    seen = []

    async def _call(chat_history=None, settings=None, kernel=None, **kwargs):
        seen.append("\n".join(m.content or "" for m in chat_history.messages))
        return [
            SimpleNamespace(
                items=[
                    FunctionCallContent(
                        name="conclude_no_fallacy",
                        arguments=json.dumps({"reason": "rien a confirmer"}),
                    )
                ]
            )
        ]

    plugin.llm_service.get_chat_message_contents = _call
    await _walk(plugin, frame, argument_text)
    return seen[-1]


# --- routing: the walk's frame reader places an anchored unit ----------------


class TestTheWalkFrameReachesAnAnchoredUnit:
    """``_document_frame_for_unit`` — the reader the per-argument walk calls."""

    def test_the_fixture_produces_the_two_anchored_units(self):
        """Positive control of the fixture: an empty derivation would make
        every witness below vacuous (a zero is not a measurement)."""
        anchored = _anchored_by_text()
        assert len(anchored) == 2, sorted(anchored)
        assert all(unit.unit_id.startswith("reading_") for unit in anchored.values())
        assert all(
            unit.unit_id not in _state().argument_provenance
            for unit in anchored.values()
        )

    def test_an_anchored_unit_in_a_note_carries_the_editorial_part(self):
        """Born red on ``main``: the frame was ``{}`` — provenance carries no
        ``reading_N`` entry, so the note never reached the walk."""
        from argumentation_analysis.orchestration.invoke_callables import (
            _document_frame_for_unit,
        )

        unit = _anchored_by_text()[NOTE_QUOTE]
        frame = _document_frame_for_unit(_state(), unit.unit_id, unit.text)
        assert frame.get("editorial_annotation"), (
            "the anchored unit's frame is empty: #3742's editorial note cannot "
            "reach a unit the walk actually examines"
        )
        assert frame.get("before"), "the frame lost the sentence before the unit"

    def test_an_anchored_unit_outside_a_note_gets_its_frame_too(self):
        """The routing is not the editorial case alone: #3428's premise window
        and #3557's tag ride the same reader."""
        from argumentation_analysis.orchestration.invoke_callables import (
            _document_frame_for_unit,
        )

        unit = _anchored_by_text()[MOVE_TURN_QUOTE]
        frame = _document_frame_for_unit(_state(), unit.unit_id, unit.text)
        assert frame.get("after"), "the frame is empty outside a note too"
        assert "editorial_annotation" not in frame

    def test_the_extracted_units_frame_is_unchanged(self):
        """Control, green on both sides: provenance still decides first, and
        the frame is the producer's own output byte for byte."""
        from argumentation_analysis.agents.core.reading.first_reading import (
            document_frame_for_unit,
        )
        from argumentation_analysis.orchestration.invoke_callables import (
            _document_frame_for_unit,
        )

        state = _state()
        entry = state.argument_provenance["arg_1"]
        expected = document_frame_for_unit(
            state,
            unit_text=UNIT,
            offset=entry["offset"],
            source_quote=entry["source_quote"],
        )
        assert _document_frame_for_unit(state, "arg_1", UNIT) == expected

    def test_an_id_no_move_produces_keeps_the_empty_frame(self):
        """A ``reading_N`` the reading did not record, and an id no door
        knows, both stay unplaced — the pre-#3428 prompt, byte for byte."""
        from argumentation_analysis.orchestration.invoke_callables import (
            _document_frame_for_unit,
        )

        assert _document_frame_for_unit(_state(), "reading_99", "peu importe") == {}
        assert _document_frame_for_unit(_state(), "arg_2", "absente") == {}
        assert _document_frame_for_unit(None, "reading_0", "sans etat") == {}

    async def test_the_walks_prompt_carries_the_editorial_instruction(self):
        """The end-to-end witness: the frame the WALK receives — not one
        rebuilt by the test — carries the part that makes the clause ride."""
        from argumentation_analysis.orchestration.invoke_callables import (
            _document_frame_for_unit,
        )

        unit = _anchored_by_text()[NOTE_QUOTE]
        frame = _document_frame_for_unit(_state(), unit.unit_id, unit.text)
        prompt = await _walk_prompt(_plugin(), frame, unit.text)
        assert "EDITORIAL ANNOTATION" in prompt, (
            "the walk's prompt for an anchored unit carries no editorial case: "
            "the frame the walk built is not the frame the producer fills"
        )
        assert "move_author='editorial'" in prompt

    def test_the_coverage_route_places_an_anchored_unit(self):
        """The third frame consumer (#3492 ask 5): the coverage review's rows
        include anchored units, and its route read
        ``identified_arguments`` only — so it returned ``None`` there."""
        from argumentation_analysis.orchestration.invoke_callables import (
            _coverage_document_frame,
        )

        unit = _anchored_by_text()[NOTE_QUOTE]
        frame = _coverage_document_frame(
            SimpleNamespace(unit_id=unit.unit_id), _state()
        )
        assert frame, "the coverage route has no frame for an anchored unit"
        assert frame.get("editorial_annotation")

    def test_the_coverage_route_still_refuses_an_unknown_id(self):
        """Control: the fallback places the units the producers know, not
        arbitrary ids — a frame guessed around an unknown passage would be
        worse than none (#1019)."""
        from argumentation_analysis.orchestration.invoke_callables import (
            _coverage_document_frame,
        )

        assert (
            _coverage_document_frame(SimpleNamespace(unit_id="reading_99"), _state())
            is None
        )
        assert _coverage_document_frame(SimpleNamespace(unit_id=""), _state()) is None


# --- the author: a note's move is not the speaker's --------------------------


class TestTheAuthorOnAnEditorialFrame:
    """``_move_author_pair_on_frame`` — the pair every detection site reads
    once a frame rides (#3180's answer, read on the frame)."""

    def _pair(self, payload, parts):
        from argumentation_analysis.plugins.fallacy_workflow_plugin import (
            _move_author_pair_on_frame,
        )

        return _move_author_pair_on_frame(payload, parts)

    EDITORIAL = {"editorial_annotation": "note de l'editeur"}
    ORDINARY = {"before": "une phrase avant l'unite"}

    def test_silence_on_an_editorial_frame_is_the_notes(self):
        """Born red on ``main``: silence read as ``speaker`` — the default
        that filed the two anchored units as the orator's own move."""
        assert self._pair({}, self.EDITORIAL) == ("editorial", "")

    def test_a_stated_speaker_on_an_editorial_frame_is_the_notes(self):
        """``speaker`` is never a storable answer on a note: the note belongs
        to no participant, whatever the model answered."""
        assert self._pair({"move_author": "speaker"}, self.EDITORIAL) == (
            "editorial",
            "",
        )
        assert self._pair(
            {"move_author": "speaker", "move_author_label": "l'orateur"},
            self.EDITORIAL,
        ) == ("editorial", "")

    def test_an_invalid_value_on_an_editorial_frame_is_the_notes(self):
        """An out-of-vocabulary answer is silence (#1019), and silence on a
        note is the note's."""
        assert self._pair({"move_author": "le traducteur"}, self.EDITORIAL) == (
            "editorial",
            "",
        )

    @pytest.mark.parametrize("author", ["reported", "character", "audience"])
    def test_a_quoted_party_on_an_editorial_frame_keeps_its_author(self, author):
        """The note may QUOTE a participant (a slogan, a reported line): those
        words are that participant's, and the instruction says so. Only
        ``speaker`` and silence are the note's."""
        payload = {"move_author": author, "move_author_label": "un tiers"}
        assert self._pair(payload, self.EDITORIAL) == (author, "un tiers")

    def test_without_the_editorial_part_nothing_moves(self):
        """Control, green on both sides: every other frame — and every
        no-frame walk — reads exactly as ``_move_author_pair`` did."""
        from argumentation_analysis.plugins.fallacy_workflow_plugin import (
            _move_author_pair,
        )

        for payload in (
            {},
            {"move_author": "speaker"},
            {"move_author": "reported", "move_author_label": "un tiers"},
            {"move_author": "le traducteur"},
        ):
            assert self._pair(payload, self.ORDINARY) == _move_author_pair(payload)
            assert self._pair(payload, {}) == _move_author_pair(payload)


class TestTheWalkStoresTheNotesAuthor:
    """The end-to-end door: a confirmation the model states on an editorial
    frame is stored under the frame's author, not the speaker's."""

    def _frame(self):
        from argumentation_analysis.orchestration.invoke_callables import (
            _document_frame_for_unit,
        )

        unit = _anchored_by_text()[NOTE_QUOTE]
        return _document_frame_for_unit(_state(), unit.unit_id, unit.text)

    async def _confirmed(self, **author_fields):
        plugin = _plugin()
        plugin.llm_service.get_chat_message_contents = _reply(
            _confirm_items(**author_fields)
        )
        return await _walk(plugin, self._frame(), NOTE_QUOTE)

    @pytest.mark.asyncio
    async def test_a_speaker_answer_on_a_stated_editorial_frame_is_the_notes(self):
        """The author mechanism alone, independent of the routing: the frame
        is stated as a literal here, so this witness reddens on ``main`` for
        the vocabulary, not for an empty frame."""
        plugin = _plugin()
        plugin.llm_service.get_chat_message_contents = _reply(
            _confirm_items(move_author="speaker")
        )
        result = await _walk(
            plugin, {"editorial_annotation": "note de l'editeur"}, NOTE_QUOTE
        )
        assert result is not None
        assert result.move_author == "editorial"

    @pytest.mark.asyncio
    async def test_a_speaker_answer_is_stored_as_the_notes(self):
        result = await self._confirmed(move_author="speaker")
        assert result is not None and result.taxonomy_pk == LEAF_PK
        assert result.move_author == "editorial", (
            "a move confirmed inside an editor's note was stored as the "
            "orator's own move"
        )

    @pytest.mark.asyncio
    async def test_a_silent_answer_is_stored_as_the_notes(self):
        result = await self._confirmed()
        assert result is not None and result.taxonomy_pk == LEAF_PK
        assert result.move_author == "editorial"

    @pytest.mark.asyncio
    async def test_a_quoted_party_is_stored_as_itself(self):
        result = await self._confirmed(
            move_author="reported", move_author_label="un tiers"
        )
        assert result is not None
        assert (result.move_author, result.move_author_label) == (
            "reported",
            "un tiers",
        )

    def test_without_the_editorial_part_the_answer_is_untouched(self):
        """Control: the same speaker answer on an ordinary frame stores
        ``speaker`` — the guard is the frame's, not a blanket rule."""
        from argumentation_analysis.core.fallacy_attribution import (
            is_speaker_move,
        )

        from argumentation_analysis.plugins.fallacy_workflow_plugin import (
            _move_author_pair_on_frame,
        )

        pair = _move_author_pair_on_frame(
            {"move_author": "speaker"}, {"before": "une phrase"}
        )
        assert pair == ("speaker", "")
        assert is_speaker_move({"move_author": pair[0]})


class TestTheVocabularyNamesTheApparatus:
    """The fifth value lives where the vocabulary lives (#3390's one place)."""

    def test_editorial_joins_the_closed_vocabulary(self):
        from argumentation_analysis.core.fallacy_attribution import (
            MOVE_AUTHOR_DEFINITIONS_FR,
            MOVE_AUTHOR_EDITORIAL,
            MOVE_AUTHORS,
            is_reported_move,
            is_speaker_move,
            move_author_of,
            move_author_values,
        )

        assert MOVE_AUTHOR_EDITORIAL == "editorial"
        assert MOVE_AUTHOR_EDITORIAL in MOVE_AUTHORS
        assert move_author_values().split("|")[-1] == "editorial"
        assert set(MOVE_AUTHOR_DEFINITIONS_FR) == set(MOVE_AUTHORS)
        record = {"move_author": "editorial"}
        assert move_author_of(record) == "editorial"
        assert not is_speaker_move(record), (
            "an editorial move counted as the speaker's: every attribution "
            "count site would file the apparatus under the orator"
        )
        assert not is_reported_move(record)

    def test_the_briefing_names_the_notes_author(self):
        from argumentation_analysis.core.fallacy_attribution import (
            move_author_note,
        )

        note = move_author_note({"move_author": "editorial"})
        assert note.startswith("NOTE :")
        assert "appareil du texte" in note
        assert move_author_note({"move_author": "speaker"}) == ""
