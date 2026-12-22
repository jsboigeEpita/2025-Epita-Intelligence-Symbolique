"""#4054 asks 1-2 — the bipolar supports question is asked PER PASSAGE.

Before: one open question for the whole frame, about five edges whatever the
frame size, and a passage the model never looked at read exactly like a
passage with no support. Now the reply carries one entry per inventory
passage, each edge carries the words of the text that show it, and the
result carries the denominator: asked, examined, with support, not examined,
and the edges dropped per reason.

Offline, invented text only (no corpus, no real names). No JVM, no LLM.
"""

from __future__ import annotations

import json
import sys
import types
from typing import Any, Dict, List, Optional

import pytest

import argumentation_analysis.orchestration.structured_arg_translator as sat
from argumentation_analysis.orchestration import invoke_callables as ic
from argumentation_analysis.orchestration.state_writers import (
    _write_bipolar_to_state,
)

# -- Invented fixture --------------------------------------------------------

_ARG1 = "The bridge toll pays for the maintenance of the bridge."
_ARG2 = "Maintenance keeps the bridge open in winter."
_ARG3 = "The toll is unpopular with drivers."
_ARG4 = "Popularity does not change the budget."
_INVENTORY = [_ARG1, _ARG2, _ARG3, _ARG4]
_DOC = " ".join(_INVENTORY) + " It’s the council’s ledger that records every transfer."


def _entry(target: str, rests: Optional[List[Dict[str, str]]] = None) -> Dict[str, Any]:
    return {"target": target, "rests_on": rests or []}


def _patch_llm(
    monkeypatch: pytest.MonkeyPatch, payload: Any, finish: str = "stop"
) -> None:
    """Stand in for the LLM call: the payload, stamped with a finish reason."""
    stamped = payload
    if isinstance(payload, dict) and finish:
        stamped = dict(payload)
        stamped[sat._FINISH_REASON_KEY] = finish

    async def _fake(input_text: str, arguments: List[str], relation_kind: str):
        return stamped

    async def _fake_check(document, units, pairs, keep_label):
        # #4059: these #4054 tests pin the per-passage denominator; the shared
        # relation check (tested in test_translator_input_4059.py) accepts each
        # proposed support by returning its expected label.
        return ["reason"] * len(pairs)

    monkeypatch.setattr(sat, "_llm_extract_relations", _fake)
    monkeypatch.setattr(sat, "_check_relation_pairs", _fake_check)


async def _translate(
    payload: Any, doc: str = _DOC, finish: str = "stop", monkeypatch=None
):
    _patch_llm(monkeypatch, payload, finish)
    return await sat.translate_to_bipolar_supports(doc, _INVENTORY)


# -- ask 1: one entry per passage gives the edges AND the denominator -------


class TestPerPassageDenominator:
    async def test_one_entry_per_passage_gives_edges_and_examined_count(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        payload = {
            "passages": [
                _entry("arg1"),
                _entry("arg2", [{"source": "arg1", "quote": _ARG2}]),
                _entry("arg3"),
                _entry("arg4", [{"source": "arg2", "quote": _ARG4}]),
            ]
        }
        out = await _translate(payload, monkeypatch=monkeypatch)
        assert out.cause == sat.CAUSE_EVALUATED
        assert out.relations == [[_ARG1, _ARG2], [_ARG2, _ARG4]]
        c = out.counts
        assert c["reply_shape"] == "per_passage"
        assert c["passages_asked"] == 4
        assert c["passages_examined"] == 4
        assert c["entries_in_reply"] == 4
        assert c["passages_not_examined"] == 0
        assert c["passages_with_support"] == 2
        assert c["passages_without_support"] == 2  # arg1, arg3: examined, empty
        assert c["proposed_edges"] == 2
        assert c["kept_edges"] == 2
        assert sum(c["dropped"].values()) == 0
        assert c["truncated"] is False
        assert c["finish_reason"] == "stop"

    async def test_a_missing_entry_is_not_examined_never_no_support(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """arg3 gets NO entry: it is NOT EXAMINED. It must not be counted among
        the passages that were looked at and found support-free."""
        payload = {
            "passages": [
                _entry("arg1"),
                _entry("arg2", [{"source": "arg1", "quote": _ARG2}]),
                _entry("arg4"),
            ]
        }
        out = await _translate(payload, monkeypatch=monkeypatch)
        c = out.counts
        assert c["passages_asked"] == 4
        assert c["passages_examined"] == 3
        assert c["passages_not_examined"] == 1
        assert c["passages_with_support"] == 1
        assert c["passages_without_support"] == 2  # arg1, arg4 only
        assert (
            c["passages_examined"] + c["passages_not_examined"] == c["passages_asked"]
        )

    async def test_direction_is_source_reinforces_target(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The entry is keyed by the TARGET and lists its SOURCES; the edge
        stays ``[source, target]`` = source reinforces target."""
        payload = {"passages": [_entry("arg2", [{"source": "arg1", "quote": _ARG2}])]}
        out = await _translate(payload, monkeypatch=monkeypatch)
        assert out.relations == [[_ARG1, _ARG2]]
        assert out.relations != [[_ARG2, _ARG1]]

    async def test_every_passage_examined_and_empty_is_an_analytical_result(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        payload = {"passages": [_entry(f"arg{i}") for i in range(1, 5)]}
        out = await _translate(payload, monkeypatch=monkeypatch)
        assert out.relations == []
        assert out.cause == sat.CAUSE_NO_GENUINE_RELATIONS
        assert out.counts["passages_examined"] == 4
        assert out.counts["passages_without_support"] == 4
        assert out.counts["passages_not_examined"] == 0


# -- ask 2: an edge whose quote is not in the document is dropped and counted


class TestQuoteCheckedAgainstTheDocument:
    async def test_quote_absent_from_the_document_is_dropped_and_counted(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        payload = {
            "passages": [
                _entry(
                    "arg2", [{"source": "arg1", "quote": "the ferry runs at midnight"}]
                ),
                _entry("arg4", [{"source": "arg2", "quote": _ARG4}]),
            ]
        }
        out = await _translate(payload, monkeypatch=monkeypatch)
        assert out.relations == [[_ARG2, _ARG4]]
        assert out.counts["dropped"]["quote_not_found"] == 1
        assert out.counts["proposed_edges"] == 2
        assert out.counts["kept_edges"] == 1
        assert out.counts["passages_without_support"] == 1  # arg2: looked, none kept

    async def test_quote_missing_is_its_own_reason(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        payload = {
            "passages": [
                _entry(
                    "arg2", [{"source": "arg1"}, {"source": "arg1", "quote": "   "}]
                ),
            ]
        }
        out = await _translate(payload, monkeypatch=monkeypatch)
        assert out.relations == []
        assert out.counts["dropped"]["quote_missing"] == 2
        assert out.counts["dropped"]["quote_not_found"] == 0

    async def test_quote_is_found_after_case_whitespace_and_quote_folding(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The existing rule folds case, whitespace runs, typographic
        apostrophes and quotation marks — the document's ’ and the model's '
        are one word."""
        payload = {
            "passages": [
                _entry(
                    "arg1",
                    [
                        {
                            "source": "arg4",
                            "quote": "IT'S the council's   ledger that records every transfer",
                        }
                    ],
                )
            ]
        }
        out = await _translate(payload, monkeypatch=monkeypatch)
        assert out.relations == [[_ARG4, _ARG1]]
        assert out.counts["dropped"]["quote_not_found"] == 0

    async def test_the_quote_is_checked_against_the_whole_input_text_not_the_excerpt(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A passage beyond the reading window still has its words in the
        document: the validator reads ``input_text``, never the excerpt the
        prompt showed (that would re-cut the long documents #4054 reads)."""
        from argumentation_analysis.core.reading_window import (
            LLM_EXTRACTION_WINDOW,
            selected_text,
        )

        filler = ("The clerk counts the coins. " * 200)[:3600]
        tail = "The harbour dues fund the winter pilot boat."
        doc = filler + " " + tail
        excerpt = selected_text(doc, LLM_EXTRACTION_WINDOW, "structured_arg_relations")
        assert tail not in excerpt, "fixture: the quote must fall outside the window"
        args = ["The clerk counts the coins.", "The harbour dues fund the pilot boat."]
        payload = {"passages": [_entry("arg2", [{"source": "arg1", "quote": tail}])]}
        _patch_llm(monkeypatch, payload)
        out = await sat.translate_to_bipolar_supports(doc, args)
        assert out.relations == [[args[0], args[1]]]

    def test_the_quote_check_delegates_to_the_one_existing_rule(self) -> None:
        from argumentation_analysis.reporting.restitution.quote_fidelity import (
            normalised_quote_in,
        )

        quote = "words that appear nowhere in the ledger"
        assert sat._support_quote_found(quote, _DOC) == normalised_quote_in(_DOC, quote)
        assert sat._support_quote_found(_ARG2, _DOC) == normalised_quote_in(_DOC, _ARG2)
        assert sat._support_quote_found(_ARG2, "") is False


class TestInventoryGuardsStay:
    async def test_self_support_and_unknown_ids_are_dropped_and_counted(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        payload = {
            "passages": [
                _entry("arg2", [{"source": "arg2", "quote": _ARG2}]),  # self
                _entry("arg4", [{"source": "arg9", "quote": _ARG4}]),  # unknown src
                {
                    "target": "arg7",
                    "rests_on": [{"source": "arg1", "quote": _ARG1}],
                },  # unknown tgt
            ]
        }
        out = await _translate(payload, monkeypatch=monkeypatch)
        assert out.relations == []
        assert out.counts["dropped"]["self_support"] == 1
        assert out.counts["dropped"]["unknown_id"] == 2
        assert out.counts["passages_examined"] == 2  # arg7 is not an inventory passage

    async def test_duplicate_edge_is_dropped_and_counted(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        payload = {
            "passages": [
                _entry("arg2", [{"source": "arg1", "quote": _ARG2}]),
                _entry("arg2", [{"source": "arg1", "quote": _ARG2}]),  # duplicate entry
            ]
        }
        out = await _translate(payload, monkeypatch=monkeypatch)
        assert out.relations == [[_ARG1, _ARG2]]
        assert out.counts["dropped"]["duplicate"] == 1
        assert out.counts["passages_examined"] == 1
        assert out.counts["passages_with_support"] == 1

    async def test_a_passage_whose_only_edges_were_dropped_is_examined_without_support(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Examined ≠ supported: a passage whose proposals all failed a check
        was looked at, and the honest label is « looked, none kept »."""
        payload = {
            "passages": [
                _entry("arg1", [{"source": "arg2", "quote": "not in the text at all"}])
            ]
        }
        out = await _translate(payload, monkeypatch=monkeypatch)
        assert out.relations == []
        assert out.counts["passages_examined"] == 1
        assert out.counts["passages_with_support"] == 0
        assert out.counts["passages_without_support"] == 1


# -- ask D: a cut reply says so -----------------------------------------------


class TestTruncatedReply:
    async def test_cut_with_nothing_parsed_is_a_translation_failure(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Before #4054 the cut reply parsed to {} and the axis filed
        no_genuine_relations — a fact about the text inferred from the cap."""
        out = await _translate({}, finish="length", monkeypatch=monkeypatch)
        assert out.relations == []
        assert out.cause == sat.CAUSE_TRANSLATOR_FAILED
        assert out.error == "reply_truncated"
        assert out.counts["truncated"] is True
        assert out.counts["finish_reason"] == "length"
        assert out.counts["passages_not_examined"] == 4

    async def test_cut_with_partial_entries_keeps_verified_edges_and_says_so(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        payload = {"passages": [_entry("arg2", [{"source": "arg1", "quote": _ARG2}])]}
        out = await _translate(payload, finish="length", monkeypatch=monkeypatch)
        assert out.cause == sat.CAUSE_EVALUATED
        assert out.relations == [[_ARG1, _ARG2]]
        assert out.counts["truncated"] is True
        assert out.counts["passages_examined"] == 1
        assert out.counts["passages_not_examined"] == 3

    async def test_the_finish_reason_is_read_off_the_response(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The reserved key is parked client-side by _llm_extract_relations."""
        from types import SimpleNamespace

        seen: Dict[str, Any] = {}

        async def _fake_guarded(client: Any, **kwargs: Any) -> Any:
            seen.update(kwargs)
            return SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        message=SimpleNamespace(
                            content='{"passages": [{"target": "arg1", "rests_on": []}]}'
                        ),
                        finish_reason="length",
                    )
                ]
            )

        monkeypatch.setattr(ic, "_guarded_chat_completion", _fake_guarded)
        monkeypatch.setattr(ic, "_get_openai_client", lambda: (object(), "m"))
        monkeypatch.setattr(ic, "_get_determinism_params", lambda *a, **k: {})
        monkeypatch.setattr(sat, "resolved_json_response_format", lambda *a: (None, ""))
        data = await sat._llm_extract_relations("doc", ["a", "b"], "supports")
        assert data[sat._FINISH_REASON_KEY] == "length"
        assert "passages" in data
        assert seen.get("max_tokens") == 8192  # _PHASE_MAX_TOKENS default

    def test_a_response_without_a_finish_reason_answers_unknown(self) -> None:
        from types import SimpleNamespace

        assert sat._reply_finish_reason(SimpleNamespace(choices=[])) is None
        assert sat._reply_finish_reason(object()) is None
        assert (
            sat._reply_finish_reason(
                SimpleNamespace(choices=[SimpleNamespace(finish_reason=None)])
            )
            is None
        )


# -- ask E: the legacy shape is accepted, its denominator unknown -------------


class TestLegacyShape:
    async def test_legacy_flat_list_is_kept_with_the_examined_count_unknown(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        payload = {"supports": [{"source": "arg1", "target": "arg2"}]}
        out = await _translate(payload, monkeypatch=monkeypatch)
        assert out.cause == sat.CAUSE_EVALUATED
        assert out.relations == [[_ARG1, _ARG2]]
        c = out.counts
        assert c["reply_shape"] == "legacy_flat"
        assert c["passages_examined"] is None  # unknown — never 0, never N
        assert c["passages_not_examined"] is None
        assert c["passages_with_support"] is None
        assert c["passages_asked"] == 4
        assert c["proposed_edges"] == 1
        assert c["kept_edges"] == 1

    async def test_per_passage_wins_when_both_keys_are_present(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        payload = {
            "passages": [_entry("arg1")],
            "supports": [{"source": "arg1", "target": "arg2"}],
        }
        out = await _translate(payload, monkeypatch=monkeypatch)
        assert out.relations == []
        assert out.counts["reply_shape"] == "per_passage"

    async def test_a_parsed_reply_with_neither_key_is_malformed_not_support_free(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        out = await _translate({"results": []}, monkeypatch=monkeypatch)
        assert out.cause == sat.CAUSE_NO_GENUINE_RELATIONS
        assert out.counts["reply_shape"] == "none_parsed"
        assert out.counts["passages_examined"] == 0  # a measured nothing
        assert out.counts["passages_not_examined"] == 4


# -- the prompt and its strict schema -----------------------------------------


class TestPromptAndSchema:
    def test_the_prompt_asks_per_passage_and_keeps_the_guard(self) -> None:
        import inspect

        src = inspect.getsource(sat._llm_extract_relations)
        assert "Identify SUPPORT relations between these arguments" not in src
        assert "For EACH argument of the inventory" in src
        assert "ONE entry per argument id" in src
        assert "do NOT invent relations" in src  # the shared closing sentence
        assert "`quote`" in src

    def test_the_strict_schema_is_the_per_passage_contract(self) -> None:
        name, schema = sat._STRICT_REPLY_SCHEMAS["supports"]
        assert name == "structured_arg_supports"
        assert list(schema["properties"]) == ["passages"]
        assert schema["required"] == ["passages"]
        assert schema["additionalProperties"] is False
        item = schema["properties"]["passages"]["items"]
        assert item["required"] == ["target", "rests_on"]
        assert item["additionalProperties"] is False
        edge = item["properties"]["rests_on"]["items"]
        assert edge["required"] == ["source", "quote"]
        assert edge["additionalProperties"] is False
        assert "rationale" not in edge["properties"]

    def test_the_prompt_and_the_schema_agree(self) -> None:
        """The prose shape string and the wire schema are the same contract:
        the keys the prompt names are the keys the schema requires."""
        import inspect

        src = inspect.getsource(sat._llm_extract_relations)
        start = src.index('shape = (\n            \'{"passages"')
        snippet = src[start : start + 400]
        shape = snippet.split(")")[0]
        for token in (
            '{"passages"',
            '"target": "argN"',
            '"rests_on"',
            '"source": "argM"',
            '"quote"',
        ):
            assert token in shape, token


# -- ask D: the cap covers the longer reply (a rough, executable estimate) ----


class TestTokenCapEstimate:
    def test_a_forty_passage_reply_fits_under_the_phase_cap(self) -> None:
        """Rough estimate, stated: 40 entries (the frame cap, #3050), each
        with 2 edges of a 20-word (~120 char) quote. JSON chars / 3 ≈ tokens
        (the usual English figure). The reply must leave the majority of
        ``_PHASE_MAX_TOKENS`` to the model's thinking."""
        entry = {
            "target": "arg40",
            "rests_on": [
                {"source": "arg39", "quote": "word " * 20},
                {"source": "arg38", "quote": "word " * 20},
            ],
        }
        reply = json.dumps({"passages": [entry] * 40})
        approx_tokens = len(reply) / 3
        assert approx_tokens < ic._PHASE_MAX_TOKENS * 0.5, approx_tokens


# -- the counts ride the phase output and the recorded entry (additive) ------


def _fake_bipolar_module(monkeypatch: pytest.MonkeyPatch, seen: List[Any]) -> None:
    module = types.ModuleType(
        "argumentation_analysis.agents.core.logic.bipolar_handler"
    )

    class _Handler:
        def analyze_bipolar_framework(self, args, attacks, supports, fw_type):
            seen.append(list(supports))
            # Mirrors the real handler's own echo of the supports it was given.
            return {
                "extensions": [["arg_2"]],
                "statistics": {},
                "supports": [list(s) for s in supports],
            }

    module.BipolarHandler = _Handler  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, module.__name__, module)


class _RecordingState:
    def __init__(self) -> None:
        self.bipolar_results: List[Dict[str, Any]] = []
        self.statuses: List[Dict[str, Any]] = []

    def add_bipolar_result(
        self,
        framework_type,
        arguments,
        supports,
        cycles=None,
        articulation=None,
        **kwargs,
    ):
        entry = {
            "framework_type": framework_type,
            "arguments": arguments,
            "supports": supports,
        }
        entry.update(kwargs)
        self.bipolar_results.append(entry)
        return "bipolar_1"

    def add_structured_arg_status(
        self, capability, status, degraded, reason, ext_count=0, **kw
    ):
        self.statuses.append(
            {"capability": capability, "status": status, "reason": reason}
        )


class TestCountsReachThePhaseOutputAndTheState:
    async def test_the_counts_ride_the_handler_path_output(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        seen: List[Any] = []
        _fake_bipolar_module(monkeypatch, seen)
        counts = {
            "reply_shape": "per_passage",
            "passages_asked": 2,
            "passages_examined": 1,
        }

        async def _fake(text: str, args: List[str]) -> sat.TranslationResult:
            return sat.TranslationResult(
                relations=[[_ARG1, _ARG2]], cause=sat.CAUSE_EVALUATED, counts=counts
            )

        monkeypatch.setattr(sat, "translate_to_bipolar_supports", _fake)
        result = await ic._invoke_bipolar(_DOC, {"arguments": [_ARG1, _ARG2]})
        assert result["supports"] == [["arg_1", "arg_2"]]
        assert result["supports_counts"] == counts

    async def test_the_counts_ride_a_frame_with_no_edge(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Not examined is a fact about the run: it reaches the output even
        when the translator kept nothing (the context key stays unset)."""
        seen: List[Any] = []
        _fake_bipolar_module(monkeypatch, seen)
        counts = {
            "reply_shape": "per_passage",
            "passages_examined": 0,
            "passages_asked": 2,
        }

        async def _fake(text: str, args: List[str]) -> sat.TranslationResult:
            return sat.TranslationResult(
                relations=[], cause=sat.CAUSE_NO_GENUINE_RELATIONS, counts=counts
            )

        monkeypatch.setattr(sat, "translate_to_bipolar_supports", _fake)
        ctx: Dict[str, Any] = {"arguments": [_ARG1, _ARG2]}
        result = await ic._invoke_bipolar(_DOC, ctx)
        assert "supports" not in ctx
        assert result["supports_counts"] == counts

    async def test_a_caller_supplied_graph_carries_no_counts(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        seen: List[Any] = []
        _fake_bipolar_module(monkeypatch, seen)
        ctx: Dict[str, Any] = {
            "arguments": [_ARG1, _ARG2],
            "supports": [[_ARG1, _ARG2]],
        }
        result = await ic._invoke_bipolar(_DOC, ctx)
        assert "supports_counts" not in result  # the translator never ran

    async def test_an_outcome_without_the_field_still_persists_supports(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A translator outcome that predates the field (old cassette, test
        double) must not be relabelled translator_failed by a missing attr."""
        from types import SimpleNamespace

        seen: List[Any] = []
        _fake_bipolar_module(monkeypatch, seen)

        async def _fake(text: str, args: List[str]) -> Any:
            return SimpleNamespace(
                relations=[[_ARG1, _ARG2]], cause="evaluated", error=""
            )

        monkeypatch.setattr(sat, "translate_to_bipolar_supports", _fake)
        ctx: Dict[str, Any] = {"arguments": [_ARG1, _ARG2]}
        result = await ic._invoke_bipolar(_DOC, ctx)
        assert ctx["supports"] == [["arg_1", "arg_2"]]
        assert "supports_counts" not in result

    async def test_a_non_dict_counts_attribute_is_not_published(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A ``MagicMock`` outcome answers EVERY attribute with another mock.
        Without the ``isinstance(..., dict)`` guard the recorded entry would
        carry that mock under ``supports_counts`` — a fabricated measurement,
        and one the state writer's own guard would then happily pass through.
        Born green on the guard, red on ``if outcome_counts is not None:``."""
        from types import SimpleNamespace
        from unittest.mock import MagicMock

        seen: List[Any] = []
        _fake_bipolar_module(monkeypatch, seen)
        outcome = SimpleNamespace(
            relations=[[_ARG1, _ARG2]], cause="evaluated", error="", counts=MagicMock()
        )

        async def _fake(text: str, args: List[str]) -> Any:
            return outcome

        monkeypatch.setattr(sat, "translate_to_bipolar_supports", _fake)
        result = await ic._invoke_bipolar(_DOC, {"arguments": [_ARG1, _ARG2]})
        assert result["supports"] == [["arg_1", "arg_2"]]
        assert "supports_counts" not in result

    def test_the_writer_puts_the_counts_in_the_entry(self) -> None:
        state = _RecordingState()
        counts = {"reply_shape": "per_passage", "passages_asked": 2}
        output = {
            "framework_type": "necessity",
            "arguments": ["arg_1", "arg_2"],
            "supports": [["arg_1", "arg_2"]],
            "supports_counts": counts,
            "message": "must not ride along",
        }
        _write_bipolar_to_state(output, state, {})
        entry = state.bipolar_results[-1]
        assert entry["supports_counts"] == counts
        assert "message" not in entry  # additive key only, no blanket update

    def test_the_writer_writes_nothing_when_the_counts_are_absent(self) -> None:
        state = _RecordingState()
        _write_bipolar_to_state(
            {"framework_type": "necessity", "arguments": [], "supports": []}, state, {}
        )
        assert "supports_counts" not in state.bipolar_results[-1]

    def test_the_real_state_stores_the_key_only_when_set(self) -> None:
        from argumentation_analysis.core.shared_state import UnifiedAnalysisState

        state = UnifiedAnalysisState("invented text")
        state.add_bipolar_result("necessity", ["a"], [], supports_counts={"asked": 1})
        state.add_bipolar_result("necessity", ["a"], [])
        assert state.bipolar_results[0]["supports_counts"] == {"asked": 1}
        assert "supports_counts" not in state.bipolar_results[1]
