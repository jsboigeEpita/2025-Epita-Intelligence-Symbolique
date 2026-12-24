"""#3545 — the conclusion query's census: an empty ``inferences`` says WHY.

Measured cause before this witness existed (cycles c19–c22, ten recorded states
per cycle): the merged pool held 1 302–1 440 units per cycle, the lexical marker
rule kept 4/3/4/5 of them, and **0 of 317 selected units** satisfied it — 16 of
5 501 over the whole population. The query ran, translated nothing marked, and
returned the empty list; nothing in the state distinguished that gate from "the
spans did not translate" or "the solver never answered". Three weeks of reading
the zero as a designed absence is the defect this census removes.

The census (``_empty_conclusion_census`` / ``_FOL_CONCLUSION_STOPS``) is a
sibling payload key on the FOL output and on its state entry:

* counts of the chain — ``units``, ``marked``, ``spans_submitted``,
  ``spans_with_formula``, ``untranslated``, ``signature_errors``, ``minted``;
* ONE word naming the first gate that emptied ``inferences`` (``stop``), plus
  ``error_type`` (the exception CLASS, never its text) on ``unavailable``.

Counts and a closed word only: no unit text, no formula, no solver message
(#2168, and the export scrub of ``inferences[*].message`` stays intact).

Born red on ``main``: the symbols do not exist there (collection error). The
unit texts below are invented for the test; no corpus document is read.
"""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from argumentation_analysis.core.shared_state import UnifiedAnalysisState
from argumentation_analysis.orchestration.invoke_callables import (
    _FOL_CONCLUSION_STOPS,
    _empty_conclusion_census,
    _fol_entailment_inferences,
    _invoke_fol_reasoning,
)
from argumentation_analysis.orchestration.selection import SelectableUnit

# ── Planted material (invented, tests only) ──────────────────────────────────

_PREMISES_SPAN = "Every licensed pilot passed the medical. Dana is a licensed pilot."
_CONCLUSION_SPAN = "Dana passed the medical."
_MARKED_TEXT = f"{_PREMISES_SPAN} So {_CONCLUSION_SPAN}"

#: Two units shaped like the c22 population: multi-sentence, a marker that only
#: occurs MID-sentence ("…, so …") — the rule needs a sentence-INITIAL one.
_UNMARKED_A = "Dana flies the night route. The route is long, so delays are likely."
_UNMARKED_B = "Dana holds a licence. The paperwork is complete."

_REPLIES = {
    " ".join(_PREMISES_SPAN.split()): "PassedMedical(dana)",
    " ".join(_CONCLUSION_SPAN.split()): "PassedMedical(dana)",
}


def _unit(unit_id: str, text: str) -> SelectableUnit:
    return SelectableUnit(unit_id=unit_id, text=text)


def _fold(text: str) -> str:
    return " ".join(str(text).split())


def _translator_factory(replies: dict):
    """A ``NLToLogicTranslator`` double: asked text → its formula, or nothing."""

    class _Batch:
        def __init__(self, translations):
            self.translations = translations

    def _factory(*_args, **_kwargs):
        translator = MagicMock()

        async def _translate_batch(texts, **_kwargs):
            items = []
            for text in texts:
                formula = replies.get(_fold(text), "")
                items.append(
                    SimpleNamespace(
                        original_text=str(text),
                        formula=formula,
                        is_valid=bool(formula),
                        validation_message="",
                    )
                )
            return _Batch(items)

        translator.translate_batch = _translate_batch
        translator.translate = AsyncMock(
            return_value=SimpleNamespace(
                formula="", is_valid=False, validation_message="unused"
            )
        )
        return translator

    return _factory


class _RecordingHandler:
    def __init__(self, answer=True):
        self.answer = answer
        self.queries: list = []

    def execute_fol_query(self, belief_set, query):
        self.queries.append((str(belief_set), str(query)))
        return self.answer, "recording handler"


async def _census_of(units, replies=None, handler=None):
    census: dict = {}
    with patch(
        "argumentation_analysis.services.nl_to_logic.NLToLogicTranslator",
        _translator_factory(dict(replies or {})),
    ):
        records = await _fol_entailment_inferences(
            units, fol_handler=handler, stats=census
        )
    return records, census


# ── The five stops the query itself can name ─────────────────────────────────


async def test_no_marked_unit_names_the_lexical_rule():
    """The c22 shape: a marker exists, never sentence-initial ⇒ no record.

    Positive control lives in ``test_minted`` (the same rule keeps a
    sentence-initial marker), so the zero below is the rule's, not the
    translator's.
    """
    records, census = await _census_of(
        [_unit("arg_1", _UNMARKED_A), _unit("arg_2", _UNMARKED_B)]
    )
    assert records == []
    assert census["stop"] == "no_marked_unit"
    assert census["units"] == 2
    assert census["marked"] == 0
    assert census["spans_submitted"] == 0


async def test_spans_untranslated_names_the_translator():
    records, census = await _census_of([_unit("arg_1", _MARKED_TEXT)], replies={})
    assert records == []
    assert census["stop"] == "spans_untranslated"
    assert census["marked"] == 1
    assert census["spans_submitted"] == 2
    assert census["spans_with_formula"] == 0
    assert census["untranslated"] == 1


async def test_signature_error_names_the_premise_signature():
    from argumentation_analysis.agents.core.logic.fol_logic_agent import (
        FOLLogicAgent,
    )

    with patch.object(
        FOLLogicAgent,
        "extract_fol_metadata",
        side_effect=RuntimeError("planted signature failure"),
    ):
        records, census = await _census_of(
            [_unit("arg_1", _MARKED_TEXT)], replies=_REPLIES
        )
    assert records == []
    assert census["stop"] == "signature_error"
    assert census["signature_errors"] == 1
    assert census["untranslated"] == 0


async def test_minted_names_success_and_counts_the_chain():
    handler = _RecordingHandler(answer=True)
    records, census = await _census_of(
        [_unit("arg_1", _MARKED_TEXT)], replies=_REPLIES, handler=handler
    )
    assert census["stop"] == "minted"
    assert census["units"] == 1
    assert census["marked"] == 1
    assert census["spans_submitted"] == 2
    assert census["spans_with_formula"] == 2
    assert census["minted"] == 1
    assert records[0]["verdict"] == "entailed"
    assert handler.queries, "the census says minted but the solver saw nothing"


async def test_query_symbols_are_declared_without_asserting_the_query():
    handler = _RecordingHandler(answer=False)
    replies = {
        _PREMISES_SPAN: "Flies(ada)",
        _CONCLUSION_SPAN: "Flies(ben)",
    }
    records, census = await _census_of(
        [_unit("arg_1", _MARKED_TEXT)], replies=replies, handler=handler
    )
    assert census["stop"] == "minted"
    kb, query = handler.queries[0]
    assert "ben" in kb.splitlines()[0]
    assert "type(Flies(thing))" in kb
    assert "Flies(ada)" in kb.splitlines()
    assert query == "Flies(ben)"
    assert query not in kb.splitlines()
    assert records[0]["verdict"] == "not_entailed"


async def test_empty_selection_names_no_unit():
    records, census = await _census_of([])
    assert records == []
    assert census["stop"] == "no_unit"
    assert census["units"] == 0


async def test_the_census_counts_submitted_spans_not_distinct_texts():
    """Two marked units sharing a premise span: 4 spans submitted, 4 with a
    formula, 2 records minted.

    The key says ``spans_with_formula``: a span is a submission, so the shared
    premise counts once per unit that submits it. Counting the DISTINCT texts
    instead (the cross-review's measured finding) reads 3 here and tells the
    panel a span was lost when none was.
    """
    shared_premises = (
        "Every licensed pilot passed the medical. Dana is a licensed pilot."
    )
    unit_a = _unit("arg_1", f"{shared_premises} So Dana passed the medical.")
    unit_b = _unit("arg_2", f"{shared_premises} Therefore Dana holds a badge.")
    replies = {
        _fold(shared_premises): "LicensedPilot(dana)",
        "Dana passed the medical.": "PassedMedical(dana)",
        "Dana holds a badge.": "HoldsBadge(dana)",
    }
    handler = _RecordingHandler(answer=True)
    records, census = await _census_of(
        [unit_a, unit_b], replies=replies, handler=handler
    )

    assert census["marked"] == 2
    assert census["spans_submitted"] == 4
    assert census["spans_with_formula"] == 4
    assert census["minted"] == 2
    assert len(records) == 2
    assert [record["verdict"] for record in records] == ["no_verdict", "no_verdict"]
    assert all(
        record["reason"] == "query_predicate_absent_from_premises" for record in records
    )
    assert handler.queries == [], "disjoint queries must not reach the solver"


def test_the_stop_vocabulary_is_closed():
    assert "no_marked_unit" in _FOL_CONCLUSION_STOPS
    with pytest.raises(ValueError):
        _empty_conclusion_census("typo_is_not_a_gate")


# ── The phase: every return path carries the census ──────────────────────────

_PATCH_CLIENT = (
    "argumentation_analysis.orchestration.invoke_callables._get_openai_client"
)


def _planted_state() -> UnifiedAnalysisState:
    raw = "Every licensed pilot passed the medical. Dana is a licensed pilot. So Dana passed the medical."
    state = UnifiedAnalysisState(raw)
    state.identified_arguments = {"arg_1": _MARKED_TEXT}
    state.argument_provenance = {"arg_1": {"producer": "extract", "offset": 0}}
    return state


def _context(state: UnifiedAnalysisState) -> dict:
    return {
        "_state_object": state,
        "source_metadata": {"opaque_id": "corpus_witness"},
        "phase_extract_output": {"arguments": [{"text": _MARKED_TEXT}]},
    }


class _FakeBridge:
    def __init__(self, handler):
        self._handler = handler
        self.initializer = MagicMock()

    @property
    def fol_handler(self):
        return self._handler

    def check_consistency(self, _belief_set, _logic_type):
        return True, "fake bridge: consistent"


async def test_the_early_return_names_no_formula():
    """No arm translated anything ⇒ the query is not reached; counts measured."""
    state = _planted_state()
    with patch(
        "argumentation_analysis.services.nl_to_logic.NLToLogicTranslator",
        _translator_factory({}),
    ), patch(_PATCH_CLIENT, return_value=(None, "")):
        result = await _invoke_fol_reasoning(_MARKED_TEXT, _context(state))
    census = result["conclusion_query"]
    assert result["inferences"] == []
    assert census["stop"] == "no_formula"
    assert census["units"] == 1
    assert census["marked"] == 1, "the marker count is measured before leaving"


async def test_the_main_return_carries_the_census():
    """Formulas exist, no unit carries the marker ⇒ the c22 verdict path."""
    state = UnifiedAnalysisState(f"{_UNMARKED_A} {_UNMARKED_B}")
    state.identified_arguments = {"arg_1": _UNMARKED_A, "arg_2": _UNMARKED_B}
    state.argument_provenance = {
        "arg_1": {"producer": "extract", "offset": 0},
        "arg_2": {"producer": "extract", "offset": len(_UNMARKED_A) + 1},
    }
    replies = {
        _fold(_UNMARKED_A): "FliesNightRoute(dana)",
        _fold(_UNMARKED_B): "HoldsLicence(dana)",
        _fold(_MARKED_TEXT): "LicensedPilot(dana)",
    }
    with patch(
        "argumentation_analysis.services.nl_to_logic.NLToLogicTranslator",
        _translator_factory(replies),
    ), patch(_PATCH_CLIENT, return_value=(None, "")), patch(
        "argumentation_analysis.agents.core.logic.tweety_bridge.TweetyBridge",
        lambda *a, **k: _FakeBridge(_RecordingHandler()),
    ):
        result = await _invoke_fol_reasoning(
            f"{_UNMARKED_A} {_UNMARKED_B}",
            {
                "_state_object": state,
                "source_metadata": {"opaque_id": "corpus_witness"},
                "phase_extract_output": {
                    "arguments": [{"text": _UNMARKED_A}, {"text": _UNMARKED_B}]
                },
            },
        )
    assert result.get("consistent") is True, "positive control: the verdict path ran"
    census = result["conclusion_query"]
    assert census["stop"] == "no_marked_unit"
    assert census["units"] == 2
    assert result["inferences"] == []


# ── The writer and the export ────────────────────────────────────────────────


def _census() -> dict:
    return {
        "units": 3,
        "marked": 0,
        "spans_submitted": 0,
        "spans_with_formula": 0,
        "untranslated": 0,
        "signature_errors": 0,
        "minted": 0,
        "stop": "no_marked_unit",
    }


def test_the_writer_hangs_the_census_on_the_entry():
    from argumentation_analysis.orchestration.state_writers import (
        _write_fol_to_state,
    )

    census = _census()
    state = UnifiedAnalysisState("text")
    _write_fol_to_state(
        {
            "formulas": [],
            "consistent": None,
            "inferences": [],
            "confidence": 0.0,
            "conclusion_query": census,
        },
        state,
        {},
    )
    entry = state.fol_analysis_results[-1]
    assert entry["conclusion_query"] == census

    # Absent census ⇒ no key: an entry written by an older producer must not
    # grow an empty one that would read as a measurement.
    _write_fol_to_state(
        {"formulas": [], "consistent": None, "inferences": [], "confidence": 0.0},
        state,
        {},
    )
    assert "conclusion_query" not in state.fol_analysis_results[-1]


async def test_the_conversational_path_hangs_it_too():
    """``_run_formal_logic_from_state`` appends its entry without the writer;
    the census must still reach it (the panel compares that engine)."""
    from argumentation_analysis.orchestration import invoke_callables as ic

    census = _census()
    state = UnifiedAnalysisState("text")
    state.identified_arguments = {"arg_1": _UNMARKED_A}

    async def _no_pl(_text, _context):
        return {"formulas": []}

    async def _fol(_text, _context):
        return {
            "formulas": ["FliesNightRoute(dana)"],
            "consistent": True,
            "inferences": [],
            "confidence": 0.8,
            "conclusion_query": census,
        }

    with patch.object(ic, "_invoke_propositional_logic", _no_pl), patch.object(
        ic, "_invoke_fol_reasoning", _fol
    ):
        result = await ic._run_formal_logic_from_state(state, "text")
    assert result["fol_added"] == 1, "positive control: the entry was written"
    assert state.fol_analysis_results[-1]["conclusion_query"] == census


def test_the_census_survives_sanitization_unchanged():
    """Counts and a closed word carry no text: the scrub leaves them intact."""
    from argumentation_analysis.evaluation.sanitize_state import sanitize_state

    census = _census()
    sanitized = sanitize_state(
        {
            "fol_analysis_results": [
                {
                    "formulas": [],
                    "consistent": True,
                    "confidence": 0.5,
                    "inferences": [{"verdict": "no_verdict", "message": "solver diag"}],
                    "conclusion_query": census,
                }
            ]
        }
    )
    entry = sanitized["fol_analysis_results"][0]
    assert entry["conclusion_query"] == census
    assert "message" not in entry["inferences"][0], "the scrub still drops it"


def test_the_census_carries_no_text_leaf():
    """Shape guard: every value is an int, plus one closed word (and the class
    name on ``unavailable``). A string finding its way in would be corpus text
    on an export surface."""
    census = _empty_conclusion_census("unavailable")
    census["error_type"] = "RuntimeError"
    for key, value in census.items():
        if key == "stop":
            assert value in _FOL_CONCLUSION_STOPS
        elif key == "error_type":
            assert value.isidentifier()
        else:
            assert isinstance(value, int) and not isinstance(value, bool), key
