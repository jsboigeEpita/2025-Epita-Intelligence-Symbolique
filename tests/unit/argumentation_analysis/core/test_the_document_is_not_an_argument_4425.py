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
"""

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


class TestTheDocumentIsNotAnArgument:
    """A unit whose text IS the document never becomes an argument."""

    def test_the_unit_that_is_the_document_is_not_written(self):
        state = _write([{"text": DOCUMENT, "source_quote": DOCUMENT}])
        assert state.identified_arguments == {}, (
            "the document was minted as an argument: "
            f"{list(state.identified_arguments.values())}"
        )

    def test_the_refusal_says_both_lengths(self):
        document = "  " + DOCUMENT + "\n"
        state = _write(
            [{"text": DOCUMENT, "source_quote": DOCUMENT}], document=document
        )
        tasks = " ".join(str(t) for t in state.analysis_tasks.values())
        assert "the document itself" in tasks, "the refusal is silent"
        assert f"unit {len(DOCUMENT)} chars" in tasks, tasks
        assert f"document {len(document)} chars" in tasks, tasks

    def test_the_refusal_is_counted_by_class(self):
        state = _write([{"text": DOCUMENT, "source_quote": DOCUMENT}])
        tasks = " ".join(str(t) for t in state.analysis_tasks.values())
        assert "the_document_itself=1" in tasks, tasks

    def test_the_bare_string_shape_is_refused_too(self):
        state = _write([DOCUMENT])
        assert state.identified_arguments == {}
        tasks = " ".join(str(t) for t in state.analysis_tasks.values())
        assert "the document itself" in tasks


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
