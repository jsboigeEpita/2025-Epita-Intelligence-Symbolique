"""#4425 — the whole text is not one of the arguments.

The visit of the three pages (01/01) found, on the Spectacular tab, a unit
of 1 710 characters and 262 words: the document itself, its accents
stripped. The tab showed fifteen rows where the report's annex counted
fourteen, and every per-argument figure downstream could carry the
document as its own argument.

The rule is applied where the units enter the state, and it is derived
from the text's OWN length: a unit that covers the whole document IS the
document. A unit that quotes a long passage of the document without being
the document stays.

The rule reads the WHOLE extraction (review of #4453). The unit that is the
document is refused when the extraction mints at least one other unit — the
document is never listed beside the arguments it holds — and kept when it is
the only one, because a text of one sentence is at once the document and its
argument. The log says which of the two happened.
"""

import pytest

from argumentation_analysis.core.shared_state import UnifiedAnalysisState

DOCUMENT = (
    "Le peuple decide de son sort et nul ne lui dicte sa voie. "
    "Les institutions savent que la loi se discute et se compte. "
    "Quand la rue parle, elle parle au nom de ceux qui n'ont pas de voix."
)

UNIT_ONE = "Le peuple decide de son propre sort"
UNIT_TWO = "La loi se discute et se compte"
PASSAGE_ONE = "Le peuple decide de son sort et nul ne lui dicte sa voie"
PASSAGE_TWO = "Les institutions savent que la loi se discute et se compte"

ONE_SENTENCE = "La loi se discute et se compte."
TWO_SENTENCES = "La loi se discute. Elle se compte ensuite."
FIRST_SENTENCE = "La loi se discute."

SHAPES = ["dictionary", "bare string"]
REFUSED_LINE = "[extraction_refused] unit is the document itself"
KEPT_LINE = "[extraction_kept] the only unit of the extraction is the document itself"


def _unit(text, shape, quote=None):
    """The same unit on the two shapes the extractor hands over."""
    if shape == "bare string":
        return text
    unit = {"text": text}
    if quote is not None:
        unit["source_quote"] = quote
    return unit


def _stored(text, shape, quote=None):
    """What the state holds for that unit, once it is minted."""
    if shape == "bare string" or quote is None:
        return text
    return f'{text} [quote: "{quote[:100]}"]'


def _write(arguments, document=DOCUMENT):
    """The extraction writer's own door: what the extractor hands over."""
    from argumentation_analysis.orchestration.state_writers import (
        _write_fact_extraction_to_state,
    )

    state = UnifiedAnalysisState(document)
    _write_fact_extraction_to_state(
        {"arguments": arguments, "extraction_status": "ok"}, state, {}
    )
    return state


def _said(state):
    """Everything the writer wrote in the run's log."""
    return " ".join(str(t) for t in state.analysis_tasks.values())


class TestTheDocumentIsNotAnArgument:
    """Beside the arguments it holds, the document is never one of them."""

    def test_the_unit_that_is_the_document_is_not_written(self):
        state = _write(
            [
                {"text": DOCUMENT, "source_quote": DOCUMENT},
                {"text": UNIT_ONE, "source_quote": PASSAGE_ONE},
            ]
        )
        texts = list(state.identified_arguments.values())
        assert len(texts) == 1, f"the tab shows {len(texts)} rows: {texts}"
        assert DOCUMENT not in texts[0], "the document was minted as an argument"

    def test_the_refusal_says_both_lengths(self):
        document = "  " + DOCUMENT + "\n"
        state = _write(
            [
                {"text": UNIT_ONE, "source_quote": PASSAGE_ONE},
                {"text": DOCUMENT, "source_quote": DOCUMENT},
            ],
            document=document,
        )
        said = _said(state)
        assert REFUSED_LINE in said, "the refusal is silent"
        assert f"unit {len(DOCUMENT)} chars" in said, said
        assert f"document {len(document)} chars" in said, said

    def test_the_refusal_is_counted_by_class(self):
        state = _write(
            [
                {"text": DOCUMENT, "source_quote": DOCUMENT},
                {"text": UNIT_ONE, "source_quote": PASSAGE_ONE},
            ]
        )
        assert "the_document_itself=1" in _said(state), _said(state)

    def test_the_bare_string_shape_is_refused_too(self):
        state = _write([DOCUMENT, UNIT_ONE])
        assert list(state.identified_arguments.values()) == [UNIT_ONE]
        assert REFUSED_LINE in _said(state), "the refusal is silent"

    @pytest.mark.parametrize("document_first", [True, False])
    def test_the_order_does_not_matter(self, document_first):
        # The document may come first in the list, before the others are
        # known: the decision is the same as when it comes last.
        the_document = {"text": DOCUMENT, "source_quote": DOCUMENT}
        the_other = {"text": UNIT_ONE, "source_quote": PASSAGE_ONE}
        arguments = (
            [the_document, the_other] if document_first else [the_other, the_document]
        )
        state = _write(arguments)
        texts = list(state.identified_arguments.values())
        assert len(texts) == 1 and DOCUMENT not in texts[0], texts
        said = _said(state)
        assert "the_document_itself=1" in said, said
        assert KEPT_LINE not in said, said


class TestAShortTextKeepsItsArgument:
    """A text of one sentence is at once the document and its argument."""

    @pytest.mark.parametrize("shape", SHAPES)
    def test_a_text_of_one_sentence_keeps_its_only_argument(self, shape):
        state = _write(
            [_unit(ONE_SENTENCE, shape, quote=ONE_SENTENCE)], document=ONE_SENTENCE
        )
        stored = list(state.identified_arguments.values())
        assert stored == [_stored(ONE_SENTENCE, shape, quote=ONE_SENTENCE)], stored
        said = _said(state)
        assert KEPT_LINE in said, "the log does not say the unit was kept"
        assert f"unit {len(ONE_SENTENCE)} chars" in said, said
        assert f"document {len(ONE_SENTENCE)} chars" in said, said
        assert REFUSED_LINE not in said, said
        assert "the_document_itself" not in said, said

    @pytest.mark.parametrize("shape", SHAPES)
    def test_a_reasoning_of_two_sentences_keeps_its_only_argument(self, shape):
        # Two sentences that form one reasoning: the extraction mints them
        # as a single unit, which is the document.
        state = _write(
            [_unit(TWO_SENTENCES, shape, quote=TWO_SENTENCES)], document=TWO_SENTENCES
        )
        stored = list(state.identified_arguments.values())
        assert stored == [_stored(TWO_SENTENCES, shape, quote=TWO_SENTENCES)], stored
        assert KEPT_LINE in _said(state), _said(state)

    def test_the_document_beside_one_of_its_sentences_is_refused(self):
        # The same text of two sentences, with the extraction minting one of
        # them on its own: the document is listed beside an argument, so it
        # is the defect of the visit — refused; the sentence stays.
        state = _write(
            [
                {"text": TWO_SENTENCES, "source_quote": TWO_SENTENCES},
                {"text": FIRST_SENTENCE, "source_quote": FIRST_SENTENCE},
            ],
            document=TWO_SENTENCES,
        )
        stored = list(state.identified_arguments.values())
        assert stored == [_stored(FIRST_SENTENCE, "dictionary", quote=FIRST_SENTENCE)]
        assert REFUSED_LINE in _said(state), _said(state)

    def test_the_log_says_which_of_the_two_happened(self):
        kept = _said(_write([DOCUMENT]))
        refused = _said(_write([DOCUMENT, UNIT_ONE]))
        assert KEPT_LINE in kept and REFUSED_LINE not in kept, kept
        assert KEPT_LINE not in refused and REFUSED_LINE in refused, refused

    def test_a_second_copy_of_the_document_is_refused(self):
        # The corner the decision does not name: minted twice, the text
        # would be listed twice — one copy is kept, the other is refused
        # and counted.
        state = _write([DOCUMENT, {"text": DOCUMENT, "source_quote": DOCUMENT}])
        assert list(state.identified_arguments.values()) == [DOCUMENT]
        said = _said(state)
        assert KEPT_LINE in said, said
        assert "the_document_itself=1" in said, said

    def test_a_scene_line_is_not_kept_and_the_log_does_not_say_it_was(self):
        # The unit that is kept is offered like any other: a text that the
        # form gate refuses (#3584 — a scene line carries no proposition) is
        # not minted, and nothing claims it was kept.
        scene_line = "[Le public se leve.]"
        state = _write(
            [{"text": scene_line, "source_quote": scene_line}], document=scene_line
        )
        assert state.identified_arguments == {}
        said = _said(state)
        assert KEPT_LINE not in said, said
        assert "bracket_only=1" in said, said

    def test_a_text_of_one_question_keeps_its_only_unit(self):
        # Read in the code, not guessed: a question is not one of the forms
        # the gate refuses — it keeps its force (#3491). A text that is one
        # question keeps its only unit.
        question = "La loi se discute-t-elle ?"
        state = _write(
            [{"text": question, "source_quote": question}], document=question
        )
        assert len(state.identified_arguments) == 1
        assert KEPT_LINE in _said(state), _said(state)


class TestTheControl:
    """A unit that quotes a long passage without being the document stays."""

    def test_a_long_passage_stays(self):
        state = _write([{"text": UNIT_ONE, "source_quote": PASSAGE_ONE}])
        assert len(state.identified_arguments) == 1
        assert PASSAGE_ONE in list(state.identified_arguments.values())[0]

    def test_a_unit_of_the_same_length_that_is_not_the_document_stays(self):
        # The rule reads the text's own length: a unit that happens to be as
        # long as the document is not that document.
        twin = DOCUMENT.replace("Le peuple", "La patrie")
        assert len(twin) == len(DOCUMENT)
        state = _write([{"text": twin, "source_quote": PASSAGE_TWO}])
        assert (
            len(state.identified_arguments) == 1
        ), "the rule refused on a length, not on the document"

    def test_the_rule_follows_the_document_it_is_given(self):
        other = "Un texte sans rapport avec celui de l unites."
        state = _write([{"text": DOCUMENT, "source_quote": DOCUMENT}], document=other)
        assert (
            len(state.identified_arguments) == 1
        ), "the rule refused a unit that is not the document it was given"

    def test_a_document_that_is_not_text_refuses_nothing(self):
        # Found by the neighbour sweep (01/01): a state whose document is not
        # a string — a state under test, or one written before its text is
        # set — crashed the writer. The rule reads text only; what it cannot
        # read, it does not refuse.
        from unittest.mock import MagicMock

        from argumentation_analysis.orchestration.state_writers import (
            _unit_is_the_document,
            _write_fact_extraction_to_state,
        )

        assert _unit_is_the_document("real arg", MagicMock()) is False
        assert _unit_is_the_document("real arg", None) is False
        assert _unit_is_the_document(None, DOCUMENT) is False

        state = MagicMock()
        state.extracts = []
        _write_fact_extraction_to_state(
            {
                "arguments": [{"text": "real arg"}],
                "claims": [],
                "extraction_method": "llm",
                "extraction_status": "ok",
                "summary": "done",
            },
            state,
            {},
        )
        said = " ".join(str(call.args[0]) for call in state.add_task.call_args_list)
        assert "the document itself" not in said, said


class TestTheTabAndTheAnnexAgree:
    """The two surfaces that counted differently now count the same units."""

    def test_the_tab_and_the_annex_count_the_same_units(self):
        from api.spectacular_service import _read_extraction
        from argumentation_analysis.reporting.restitution.appendix import (
            _provenance_counts,
        )
        from argumentation_analysis.reporting.restitution.state_adapter import (
            state_to_appendix_mapping,
        )

        state = _write(
            [
                {"text": DOCUMENT, "source_quote": DOCUMENT},
                {"text": UNIT_ONE, "source_quote": PASSAGE_ONE},
                {"text": UNIT_TWO, "source_quote": PASSAGE_TWO},
            ]
        )
        rows = _read_extraction(state)["arguments"]
        counts = _provenance_counts(state_to_appendix_mapping(state))
        assert len(rows) == 2, f"the tab shows {len(rows)} rows: {rows}"
        assert (
            counts["arguments_extraits"] == 2
        ), f"the annex counts {counts['arguments_extraits']}"
