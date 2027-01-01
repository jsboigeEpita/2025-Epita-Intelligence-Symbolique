"""#4424 — the passage beside an argument is not cut mid-word.

The visit of the three pages (01/01) measured, on the Spectacular tab: 14
passages beside the arguments, five of them exactly 100 characters long, all
stopping without punctuation — one of them on an article whose noun is
missing. The cut is in the DATA: the state writer keeps 100 characters of
the quote (``state_writers.py``), and the tab's reader showed that copy as
the passage. A passage is what lets a reader check the analysis against the
text; one that stops mid-word reads as the end of the document's own
sentence.

The repair is on the READER side: the state keeps the quote in full (the
provenance carries it), and the page shows the document's words to the end of
the sentence — or, where the text is not at hand, a cut that says so.
"""

from argumentation_analysis.core.shared_state import UnifiedAnalysisState

#: A sentence long enough to be cut at 100 characters, and it goes on.
LONG_SENTENCE = (
    "Les institutions savent que la loi se discute et se compte, et que "
    "chaque voix compte dans la discussion qui s'ouvre sur le sort de la "
    "collectivité."
)
#: What the writer keeps: the first 100 characters of the quote.
CUT_TAIL = LONG_SENTENCE[:100]
STATEMENT = "La loi se discute et se compte"

#: A text the reader cannot reach: the resolver finds nothing.
NO_TEXT = ""


def _written_state(document, quote=LONG_SENTENCE):
    """A state as the extraction writer leaves it: the unit's text carries
    the cut, the provenance carries the quote in full."""
    from argumentation_analysis.orchestration.state_writers import (
        _write_fact_extraction_to_state,
    )

    state = UnifiedAnalysisState(document)
    _write_fact_extraction_to_state(
        {
            "arguments": [{"text": STATEMENT, "source_quote": quote}],
            "extraction_status": "ok",
        },
        state,
        {},
    )
    return state


class TestThePassageIsNotCut:
    """The passage the page shows ends at the end of the sentence."""

    def test_the_passage_ends_at_the_end_of_the_sentence(self):
        from api.spectacular_service import _read_extraction

        state = _written_state(LONG_SENTENCE)
        items = _read_extraction(state)["arguments"]
        assert len(items) == 1
        passage = items[0]["passage"]
        assert (
            passage == LONG_SENTENCE
        ), f"the passage stops before the sentence ends: {passage!r}"

    def test_the_stored_tail_is_unchanged(self):
        """The repair is on the reader: the other readers of the stored
        tail (the descent) read it exactly as before."""
        state = _written_state(LONG_SENTENCE)
        stored = state.identified_arguments["arg_1"]
        assert stored.endswith(f'[quote: "{CUT_TAIL}"]'), stored
        assert len(CUT_TAIL) == 100

    def test_without_the_text_the_cut_says_so(self):
        from api.spectacular_service import _read_extraction

        state = _written_state(NO_TEXT)
        items = _read_extraction(state)["arguments"]
        passage = items[0]["passage"]
        assert passage.startswith(CUT_TAIL), passage
        assert passage != CUT_TAIL, "the cut is not said"
        assert passage.rstrip().endswith("]"), passage


class TestTheControl:
    """A quote the writer did not cut is shown as it came."""

    def test_a_whole_quote_is_shown_as_it_came(self):
        from api.spectacular_service import _read_extraction

        short = "La loi se discute et se compte."
        state = _written_state(short, quote=short)
        items = _read_extraction(state)["arguments"]
        passage = items[0]["passage"]
        assert passage == short, passage
        assert "]" not in passage, "a cut that did not happen was signalled"
