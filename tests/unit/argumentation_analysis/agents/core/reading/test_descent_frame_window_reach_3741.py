"""#3741 — the frame's ``before`` part reaches back by whole sentences, up
to the existing cap.

Measured on panel cycle 25 (labels, counts and character lengths only): on
one anchored unit the ``before`` part held one sentence of 37 characters,
while the claim's ground lay 4 to 6 sentences back (258 to 382 characters)
— inside the cap, outside the window — and two findings of the
missing-premise family reported that ground as missing. What bound was the
reach in sentences, not the cap: 37 of 600 characters were spent.

The lever, and nothing else:

* ``before`` takes the whole sentences before the unit's sentence, nearest
  first, while the side stays under ``FRAME_CONTEXT_MAX_CHARS``;
* the cap does not change, and the cut falls on a sentence start — no
  sentence is cut to fit;
* no prompt sentence changes: #3742's premise instruction already rides on
  any ``before`` part, and the ground now reaches it through the frame
  block;
* the one #3428 cut that stands: when even the nearest sentence is longer
  than the cap, the cap keeps the tail adjacent to the unit.

Born red on the pre-lever tree at the assertions: the window stopped at the
start of the previous sentence, so a ground two sentences back stayed out
of the frame. The bound (« a sentence that would carry the side past the
cap does not enter ») is green on both trees by nature — the pre-lever
window never over-reached — and stays here so the reach cannot grow past
the cap later.

Privacy: invented filler, opaque ids, no corpus text. Deterministic: no
JVM, no model call, no network.
"""

from types import SimpleNamespace

import pytest

UNIT = "la conclusion s'impose d'elle-meme sans qu'aucune preuve nouvelle soit apportee"

#: Three sentences, then the unit's own. Each opens on a proper name nothing
#: else in the document carries, so a witness can say WHICH sentence rides.
GROUND = "Le rapport Adelcourt etablit trois chiffres que personne ne conteste ici."
BRIDGE = (
    "Ces trois chiffres suffisent a etablir la comparaison annoncee dans le propos."
)
TURN = "Aucun des passages cites plus haut ne sera repris mot pour mot dans la suite."

#: The unit OPENS its sentence: ``before`` is whole sentences and nothing else.
DOC_SENTENCE_START = (
    f"{GROUND} {BRIDGE} {TURN} {UNIT}. Une derniere phrase referme le document."
)

#: The unit starts MID-sentence: the opening of its own sentence rides after
#: the whole ones, as before the lever.
OPENING = "Pour qui accepte ce qui precede,"
DOC_MID_SENTENCE = f"{GROUND} {BRIDGE} {TURN} {OPENING} {UNIT}. Une derniere phrase referme le document."

#: The measured shape: the c25 pair sat on an ANCHORED unit (``reading_N``),
#: a claim the extraction never cut.
DOC_ANCHORED = (
    f"{GROUND} {BRIDGE} {TURN} {UNIT.capitalize()}. "
    "Une derniere phrase referme le document."
)
CLAIM = UNIT.capitalize()


def _sentence(marker: str, length: int) -> str:
    """One sentence of exactly ``length`` characters, opening on ``marker``
    — invented filler, so the cap can be placed to the character."""
    head = f"{marker} "
    body = (head + "un mot invente " * 100)[: length - 1].rstrip()
    return body.ljust(length - 1, "x") + "."


def _frame_for(doc: str, unit: str, offset: "int | None" = None):
    """The REAL producer's frame (lazy import: the witness reads the
    production code, not a copy of its output)."""
    from argumentation_analysis.agents.core.reading.first_reading import (
        document_frame_for_unit,
    )

    return document_frame_for_unit(
        SimpleNamespace(raw_text=doc),
        unit_text=unit,
        offset=doc.index(unit) if offset is None else offset,
    )


def _bound_document(far: str, near: str) -> str:
    return f"{far} {near} {UNIT}. Fin."


# --- the reach ----------------------------------------------------------------


class TestTheBeforePartReachesBackByWholeSentences:
    """``document_frame_for_unit`` — the sentences before the unit, up to the
    cap."""

    def test_a_premise_two_sentences_back_inside_the_cap_is_in_the_before_part(self):
        """Born red on the pre-lever tree: ``before`` held the previous
        sentence alone, and the ground two sentences back stayed out of the
        frame — the measured defect of the c25 pair."""
        frame = _frame_for(DOC_SENTENCE_START, UNIT)
        assert GROUND in frame["before"], (
            "the ground two sentences back, 100-odd characters from the "
            "unit, is outside the frame: a finding may again report it as "
            "missing"
        )
        # the cut falls on a sentence start: whole sentences, in order, and
        # nothing else.
        assert frame["before"] == f"{GROUND} {BRIDGE} {TURN}"

    def test_the_units_own_sentence_opening_still_rides_after_the_whole_sentences(self):
        """A unit cut out of its sentence keeps what precedes it IN that
        sentence — after the whole sentences, as before the lever."""
        frame = _frame_for(DOC_MID_SENTENCE, UNIT)
        assert GROUND in frame["before"]
        assert frame["before"] == f"{GROUND} {BRIDGE} {TURN} {OPENING}"

    def test_the_stop_is_whole_not_a_cut_of_the_sentence_that_overflows(self):
        """Three sentences back: the two nearest fit together, the third
        would carry the side past the cap. It stays out WHOLE — the window
        holds the two nearest byte for byte, not a tail of the third."""
        far, middle, near = (
            _sentence("LOIN", 500),
            _sentence("MOYEN", 150),
            _sentence("PROCHE", 60),
        )
        frame = _frame_for(f"{far} {middle} {near} {UNIT}. Fin.", UNIT)
        assert frame["before"] == f"{middle} {near}"
        assert "LOIN" not in frame["before"]

    @pytest.mark.parametrize("far_length, far_enters", [(539, True), (540, False)])
    def test_the_cap_is_the_budget_spent_to_the_character(self, far_length, far_enters):
        """A side of exactly 600 characters fits; 601 does not. The lever
        spends the existing budget and no more."""
        from argumentation_analysis.agents.core.reading.first_reading import (
            FRAME_CONTEXT_MAX_CHARS,
        )

        far, near = _sentence("AMONT", far_length), _sentence("PROCHE", 60)
        doc = _bound_document(far, near)
        # control of the fixture, read off the document: the side that would
        # ride with the far sentence is the cap exactly, or one over it.
        side = len(doc[doc.index(far) : doc.index(UNIT)].strip())
        assert side == FRAME_CONTEXT_MAX_CHARS + (0 if far_enters else 1)
        frame = _frame_for(doc, UNIT)
        if far_enters:
            assert frame["before"] == f"{far} {near}"
        else:
            assert frame["before"] == near
            assert "AMONT" not in frame["before"]
        assert len(frame["before"]) <= FRAME_CONTEXT_MAX_CHARS

    def test_a_sentence_that_would_carry_the_side_past_the_cap_does_not_enter(self):
        """The bound, green on both trees: the nearest sentence rides, the
        one before it would overflow the cap and does not enter."""
        from argumentation_analysis.agents.core.reading.first_reading import (
            FRAME_CONTEXT_MAX_CHARS,
        )

        frame = _frame_for(
            _bound_document(_sentence("AMONT", 520), _sentence("PROCHE", 150)), UNIT
        )
        assert frame["before"] == _sentence("PROCHE", 150)
        assert "AMONT" not in frame["before"]
        assert len(frame["before"]) <= FRAME_CONTEXT_MAX_CHARS

    def test_the_cap_is_not_the_lever(self):
        """The lever is the reach in sentences, not the size: the cap stands
        where #3428 set it."""
        from argumentation_analysis.agents.core.reading.first_reading import (
            FRAME_CONTEXT_MAX_CHARS,
        )

        assert FRAME_CONTEXT_MAX_CHARS == 600


# --- what does not move -------------------------------------------------------


class TestWhatTheLeverLeavesAlone:
    def test_a_sentence_longer_than_the_cap_keeps_the_side_adjacent_to_the_unit(self):
        """Control, green on both trees. #3428's one cut stands: with no
        sentence boundary inside the cap, the tail adjacent to the unit
        rides, exactly as before the lever."""
        from argumentation_analysis.agents.core.reading.first_reading import (
            FRAME_CONTEXT_MAX_CHARS,
        )

        long_previous = _sentence("HORS", 700)
        frame = _frame_for(f"{long_previous} {UNIT}. Fin.", UNIT)
        assert frame["before"] == long_previous[-FRAME_CONTEXT_MAX_CHARS:]
        assert len(frame["before"]) == FRAME_CONTEXT_MAX_CHARS

    def test_the_after_part_and_the_parts_presence_do_not_move(self):
        """Control, green on both trees: ``after`` starts at the unit's end
        and runs to the end of the following sentence, the parts present
        are the same two, and a unit opening the document still has no
        ``before``."""
        frame = _frame_for(DOC_SENTENCE_START, UNIT)
        assert frame["after"] == ". Une derniere phrase referme le document."
        assert set(frame) == {"before", "after"}
        assert "before" not in _frame_for(
            f"{UNIT.capitalize()}. {TURN}", UNIT.capitalize()
        )

    def test_no_offset_still_means_no_frame(self):
        from argumentation_analysis.agents.core.reading.first_reading import (
            document_frame_for_unit,
        )

        state = SimpleNamespace(raw_text=DOC_SENTENCE_START)
        assert document_frame_for_unit(state, unit_text=UNIT, offset=None) == {}
        assert _frame_for(DOC_SENTENCE_START, UNIT, offset=True) == {}
        assert (
            _frame_for(DOC_SENTENCE_START, UNIT, offset=len(DOC_SENTENCE_START) + 5)
            == {}
        )


# --- the ground reaches the walk ----------------------------------------------


class TestTheGroundReachesTheWalk:
    def test_the_frame_block_carries_the_ground_and_the_instruction_is_3742_s(self):
        """No prompt sentence changes: the ground reaches the walk through
        the frame block, and the instruction that reads the ``before`` part
        is the one #3742 wrote. Born red on the pre-lever tree: the block's
        ``before`` line carried the previous sentence alone."""
        from argumentation_analysis.plugins.fallacy_workflow_plugin import (
            _document_frame_block,
            _document_frame_parts,
            _frame_instruction,
        )

        frame = _frame_for(DOC_SENTENCE_START, UNIT)
        parts = _document_frame_parts(frame)
        block = _document_frame_block(parts)
        assert f"- before the unit: « {GROUND} {BRIDGE} {TURN} »" in block
        assert "PREMISE IN THE FRAME" in _frame_instruction(parts)

    def test_the_walks_frame_reader_hands_an_anchored_unit_the_sentences_before_it(
        self,
    ):
        """The measured shape: the walk reads a unit's frame through the
        wrapper, and the c25 pair sat on an anchored unit. Born red on the
        pre-lever tree: the wrapper handed it the previous sentence alone."""
        from argumentation_analysis.orchestration.invoke_callables import (
            _document_frame_for_unit,
        )
        from argumentation_analysis.orchestration.selection import (
            anchored_units_for_named_moves,
            merged_population_units,
        )

        state = SimpleNamespace(
            raw_text=DOC_ANCHORED,
            identified_arguments={},
            argument_provenance={},
            defining_moves={
                "moves": [
                    {
                        "kind": "claim",
                        "offset": DOC_ANCHORED.index(CLAIM),
                        "quote": CLAIM,
                    }
                ]
            },
        )
        anchored = {
            unit.text: unit
            for unit in anchored_units_for_named_moves(
                state, merged_population_units(state)
            )
        }
        # positive control of the fixture: no anchored unit, no witness
        assert CLAIM in anchored, sorted(anchored)
        unit = anchored[CLAIM]
        assert unit.unit_id.startswith("reading_")

        frame = _document_frame_for_unit(state, unit.unit_id, unit.text)
        assert GROUND in frame["before"], (
            "the ground two sentences back is outside the frame the walk "
            "builds for an anchored unit"
        )
        assert frame["before"] == f"{GROUND} {BRIDGE} {TURN}"
