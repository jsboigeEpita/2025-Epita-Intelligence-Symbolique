"""#4059 — whole input, same-passage supports, and one shared relation check.

Offline, invented text only (no corpus, no real names). No JVM, no LLM: every
test drives the real translators / relation check / phase invokes with
``_guarded_chat_completion`` stubbed.
"""

from __future__ import annotations

import json
import sys
import types
from types import SimpleNamespace
from typing import Any, Dict, List

import pytest

import argumentation_analysis.orchestration.invoke_callables as ic
import argumentation_analysis.orchestration.structured_arg_translator as sat


def _resp(content: str, finish: str = "stop") -> SimpleNamespace:
    return SimpleNamespace(
        choices=[
            SimpleNamespace(
                message=SimpleNamespace(content=content),
                finish_reason=finish,
            )
        ]
    )


def _patch_llm(
    monkeypatch: pytest.MonkeyPatch,
    extraction_reply: Any,
    check_reply: Any = "reason",
    *,
    extraction_finish: str = "stop",
    check_finish: str = "stop",
) -> List[Dict[str, Any]]:
    """Stub the dependency (guarded completion), not the function under test.

    The extraction call gets ``extraction_reply``; the relation-check call
    (recognised by its verbatim system prompt) gets ``check_reply``: either a
    string/JSON reply, a list of labels spread over the batch, or a callable
    taking the user content.  Returns the recorded calls (messages + kwargs).
    """
    calls: List[Dict[str, Any]] = []

    async def _guarded(client: Any, **kwargs: Any) -> Any:
        messages = kwargs.get("messages") or []
        system = messages[0]["content"] if messages else ""
        user = messages[1]["content"] if len(messages) > 1 else ""
        calls.append({"system": system, "user": user, "kwargs": kwargs})
        if system.startswith("You read a document"):
            if callable(check_reply):
                content = check_reply(user)
            elif isinstance(check_reply, str) and check_reply not in {
                "reason",
                "reversed",
                "same",
                "topic",
                "against",
                "none",
            }:
                content = check_reply
            elif isinstance(check_reply, dict):
                content = json.dumps(check_reply)
            else:
                if isinstance(check_reply, str):
                    labels = [check_reply]
                else:
                    labels = list(check_reply) if check_reply is not None else []
                count = user.count("(A) ")
                pairs = []
                for index in range(1, count + 1):
                    label = (
                        labels[index - 1]
                        if index - 1 < len(labels)
                        else (labels[-1] if labels else None)
                    )
                    if label is not None:
                        pairs.append(
                            {"n": index, "rel": label, "why": "invented check"}
                        )
                content = json.dumps({"pairs": pairs})
            return _resp(content, finish=check_finish)
        content = (
            extraction_reply
            if isinstance(extraction_reply, str)
            else json.dumps(extraction_reply)
        )
        return _resp(content, finish=extraction_finish)

    monkeypatch.setattr(ic, "_guarded_chat_completion", _guarded)
    monkeypatch.setattr(ic, "_get_openai_client", lambda: (object(), "stub-model"))
    monkeypatch.setattr(ic, "_get_determinism_params", lambda *a, **k: {})
    monkeypatch.setattr(
        sat, "resolved_json_response_format", lambda *a, **k: (None, "")
    )
    return calls


# -- witness 1: whole input, whole frame, whole passages ---------------------

_RELATION_MARKER = (
    "The bridge authority recorded this comparison in the closing section."
)
_LONG_ARG25 = (
    "The east option works better during rush hour according to the morning "
    "count conducted at the northern toll gate by the traffic office and the "
    "inspectors on duty."
)
_LONG_ARG30 = (
    "The west option works better during rush hour according to the evening "
    "count conducted at the southern toll gate by the traffic office and the "
    "inspectors on duty."
)


def _long_document_and_frame() -> tuple[str, List[str]]:
    filler = " ".join(
        f"Background note {i} mentions weather, parking and fees without any "
        "bearing on the route comparison."
        for i in range(1, 90)
    )
    document = filler + " " + _RELATION_MARKER + " " + _LONG_ARG25 + " " + _LONG_ARG30
    args: List[str] = []
    for i in range(1, 31):
        if i == 25:
            args.append(_LONG_ARG25)
        elif i == 30:
            args.append(_LONG_ARG30)
        else:
            args.append(
                f"Neutral passage {i}: the meeting reviewed a schedule item "
                "and added background details that do not connect to any other "
                "passage in this invented example text."
            )
    return document, args


class TestWholeInputWitness:
    async def test_second_half_relation_between_passages_25_and_30_reaches_prompt(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """DoD witness (red on 58e089602 and f2e325538): the document is
        longer than 3,000 characters, the relation sits in its second half
        between passages 25 and 30, and all three reach the prompt whole."""
        document, args = _long_document_and_frame()
        assert len(document) > 3000
        assert document.index(_RELATION_MARKER) > 3000
        assert len(_LONG_ARG25) > 140 and len(_LONG_ARG30) > 140
        calls = _patch_llm(
            monkeypatch,
            {
                "attacks": [
                    {"source": "arg25", "target": "arg30", "rationale": "invented"}
                ]
            },
            check_reply="against",
        )
        out = await sat.translate_to_dung_attacks(document, args)
        prompt = calls[0]["user"]
        document_section, inventory_section = prompt.split(
            "Arguments (id → text):\n", 1
        )
        assert _RELATION_MARKER in document_section
        assert _LONG_ARG25 in inventory_section
        assert _LONG_ARG30 in inventory_section
        assert out.relations == [[_LONG_ARG25, _LONG_ARG30]]
        assert out.counts["document_chars"] == len(document)
        assert out.counts["chars_sent"] == len(document)
        assert out.counts["document_cut"] is False
        assert out.counts["frame_units"] == 30
        assert out.counts["units_offered"] == 30


# -- witness 2: a passage and its own summary never make a support edge ------

_PASSAGE_TEXT = (
    "The council approved the library budget after the public hearing closed."
)
_PASSAGE_DOC = _PASSAGE_TEXT + " Other unrelated business followed the vote."
_SUMMARY_LABEL = (
    "Council summary: the library budget was approved after the public hearing "
    '[quote: "The council approved the library budget after the public hearing closed"]'
)


class TestSamePassageWitness:
    async def test_passage_and_its_summary_make_no_support_edge(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """DoD witness (red on 58e089602): overlapping spans are one passage,
        dropped under their own count even when the check labels it reason."""
        payload = {
            "passages": [
                {
                    "target": "arg2",
                    "rests_on": [
                        {"source": "arg1", "quote": _PASSAGE_TEXT},
                    ],
                },
                {"target": "arg1", "rests_on": []},
            ]
        }
        _patch_llm(monkeypatch, payload, check_reply="reason")
        out = await sat.translate_to_bipolar_supports(
            _PASSAGE_DOC, [_PASSAGE_TEXT, _SUMMARY_LABEL]
        )
        assert out.relations == []
        assert out.cause == sat.CAUSE_NO_GENUINE_RELATIONS
        c = out.counts
        assert c["pairs_proposed"] == 1
        assert c["same_passage"] == 1
        assert c["dropped"]["same_passage"] == 1
        assert c["pairs_checked"] == 0
        assert c["pairs_kept"] == 0
        assert c["pairs_unchecked"] == 0

    async def test_unplaceable_units_are_never_same_passage(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        payload = {
            "passages": [
                {
                    "target": "arg2",
                    "rests_on": [{"source": "arg1", "quote": _PASSAGE_TEXT}],
                },
                {"target": "arg1", "rests_on": []},
            ]
        }
        _patch_llm(monkeypatch, payload, check_reply="reason")
        labels = [
            "An abstract label that does not occur in the invented document.",
            "Another abstract label absent from the invented document.",
        ]
        out = await sat.translate_to_bipolar_supports(_PASSAGE_DOC, labels)
        assert out.relations == [[labels[0], labels[1]]]
        assert out.counts["same_passage"] == 0
        assert out.counts["pairs_kept"] == 1
        assert out.counts["pairs_checked"] == 1

    def test_overlap_rule_is_at_least_half_of_the_shorter_span(self) -> None:
        assert sat._spans_overlap((0, 100), (60, 160)) is False
        assert sat._spans_overlap((0, 100), (50, 150)) is True
        assert sat._spans_overlap(None, (0, 100)) is False


# -- witness 3: a proposed attack labelled reason enters no graph ------------


def _two_claim_doc() -> tuple[str, List[str]]:
    args = [
        "The east route saves time during peak hours.",
        "The west route avoids the toll during peak hours.",
    ]
    return " ".join(args), args


class TestRelationCheckWitnesses:
    async def test_attack_labelled_reason_enters_no_graph_and_is_counted(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """DoD witness (red on 58e089602): the checker's answer is the gate."""
        doc, args = _two_claim_doc()
        calls = _patch_llm(
            monkeypatch,
            {
                "attacks": [
                    {"source": "arg1", "target": "arg2", "rationale": "invented"}
                ]
            },
            check_reply="reason",
        )
        out = await sat.translate_to_dung_attacks(doc, args)
        assert out.relations == []
        assert out.cause == sat.CAUSE_NO_GENUINE_RELATIONS
        c = out.counts
        assert c["pairs_proposed"] == 1
        assert c["pairs_checked"] == 1
        assert c["pairs_kept"] == 0
        assert c["pairs_unchecked"] == 0
        assert c["refused_by_label"]["reason"] == 1
        assert sum(c["refused_by_label"].values()) == 1
        assert len(calls) == 2  # extraction + the one shared check

    @pytest.mark.parametrize("axis", ["weighted", "aspic"])
    async def test_other_pairwise_attacks_apply_the_same_check(
        self, monkeypatch: pytest.MonkeyPatch, axis: str
    ) -> None:
        doc, args = _two_claim_doc()
        if axis == "weighted":
            payload = {
                "attacks": [
                    {
                        "source": "arg1",
                        "target": "arg2",
                        "weight": 0.8,
                        "rationale": "invented",
                    }
                ]
            }
            _patch_llm(monkeypatch, payload, check_reply="reason")
            out = await sat.translate_to_weighted_attacks(doc, args)
        else:
            payload = {
                "contradictions": [
                    {"attacker": "arg1", "target": "arg2", "rationale": "invented"}
                ]
            }
            _patch_llm(monkeypatch, payload, check_reply="reason")
            out = await sat.translate_to_aspic_rules(doc, args)
        assert out.relations == []
        assert out.cause == sat.CAUSE_NO_GENUINE_RELATIONS
        assert out.counts["pairs_checked"] == 1
        assert out.counts["refused_by_label"]["reason"] == 1

    async def test_supports_keep_reason_and_drop_reversed_never_flipped(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        doc, args = _two_claim_doc()
        payload = {
            "passages": [
                {
                    "target": "arg2",
                    "rests_on": [
                        {
                            "source": "arg1",
                            "quote": args[0],
                        }
                    ],
                },
                {"target": "arg1", "rests_on": []},
            ]
        }
        _patch_llm(monkeypatch, payload, check_reply="reversed")
        out = await sat.translate_to_bipolar_supports(doc, args)
        assert out.relations == []  # never flipped into [arg2, arg1]
        assert out.cause == sat.CAUSE_NO_GENUINE_RELATIONS
        assert out.counts["refused_by_label"]["reversed"] == 1
        assert out.counts["pairs_checked"] == 1

    async def test_unchecked_pairs_are_counted_and_cause_check_failed(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        doc, args = _two_claim_doc()
        _patch_llm(
            monkeypatch,
            {
                "attacks": [
                    {"source": "arg1", "target": "arg2", "rationale": "invented"}
                ]
            },
            check_reply="{}",  # the reply omits every number
        )
        out = await sat.translate_to_dung_attacks(doc, args)
        assert out.relations == []
        assert out.cause == sat.CAUSE_TRANSLATOR_FAILED
        assert out.error == "relation_check_failed"
        assert out.counts["pairs_unchecked"] == 1
        assert out.counts["pairs_checked"] == 0

    async def test_an_unchecked_pair_stays_out_of_the_graph_while_kept_pairs_enter(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        doc, args = _two_claim_doc()

        def _first_only(user: str) -> str:
            return json.dumps(
                {
                    "pairs": [
                        {"n": 1, "rel": "against", "why": "invented check"},
                    ]
                }
            )

        _patch_llm(
            monkeypatch,
            {
                "attacks": [
                    {"source": "arg1", "target": "arg2", "rationale": "invented"},
                    {"source": "arg2", "target": "arg1", "rationale": "invented"},
                ]
            },
            check_reply=_first_only,
        )
        out = await sat.translate_to_dung_attacks(doc, args)
        assert out.relations == [[args[0], args[1]]]
        assert out.cause == sat.CAUSE_EVALUATED
        assert out.counts["pairs_proposed"] == 2
        assert out.counts["pairs_checked"] == 1
        assert out.counts["pairs_kept"] == 1
        assert out.counts["pairs_unchecked"] == 1


# -- coordinator leftovers: wrapper, truncation, malformed entry --------------


class TestCoordinatorLeftovers:
    def test_wrapper_removed_legacy_validator_exported(self) -> None:
        assert not hasattr(sat, "_validate_supports")
        assert callable(sat._validate_supports_legacy)

    async def test_per_passage_cut_zero_kept_with_unexamined_is_reply_truncated(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Coordinator item 2 (red on 58e089602): truncated=True, zero kept
        edges and passages_not_examined>0 is a translation failure."""
        _patch_llm(
            monkeypatch,
            {"passages": [{"target": "arg1", "rests_on": []}]},
            extraction_finish="length",
        )
        out = await sat.translate_to_bipolar_supports(
            _PASSAGE_DOC, [_PASSAGE_TEXT, _SUMMARY_LABEL]
        )
        assert out.relations == []
        assert out.cause == sat.CAUSE_TRANSLATOR_FAILED
        assert out.error == "reply_truncated"
        assert out.counts["truncated"] is True
        assert out.counts["passages_not_examined"] == 1

    @pytest.mark.parametrize(
        "name,fn,args,doc",
        [
            (
                "aba",
                sat.translate_to_aba_contraries,
                ["Alpha invented statement.", "Beta invented statement."],
                "Alpha invented statement. Beta invented statement.",
            ),
            (
                "aspic",
                sat.translate_to_aspic_rules,
                ["Alpha invented statement.", "Beta invented statement."],
                "Alpha invented statement. Beta invented statement.",
            ),
            (
                "setaf",
                sat.translate_to_setaf_attacks,
                ["Alpha invented statement.", "Beta invented statement."],
                "Alpha invented statement. Beta invented statement.",
            ),
            (
                "weighted",
                sat.translate_to_weighted_attacks,
                ["Alpha invented statement.", "Beta invented statement."],
                "Alpha invented statement. Beta invented statement.",
            ),
            (
                "dung",
                sat.translate_to_dung_attacks,
                ["Alpha invented statement.", "Beta invented statement."],
                "Alpha invented statement. Beta invented statement.",
            ),
            (
                "delp",
                sat.translate_to_delp_program,
                ["Alpha invented statement.", "Beta invented statement."],
                "Alpha invented statement. Beta invented statement.",
            ),
        ],
    )
    async def test_cut_reply_on_each_other_translator_is_reply_truncated(
        self,
        monkeypatch: pytest.MonkeyPatch,
        name: str,
        fn: Any,
        args: List[str],
        doc: str,
    ) -> None:
        """Coordinator item 3 (red on 58e089602), one witness per translator."""
        _patch_llm(monkeypatch, "{}", extraction_finish="length")
        out = await fn(doc, args)
        assert out.cause == sat.CAUSE_TRANSLATOR_FAILED, name
        assert out.error == "reply_truncated", name

    async def test_malformed_entry_in_middle_is_skipped_and_later_entries_read(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Coordinator item 4: replacing the skip's ``continue`` by ``break``
        turns this test red (later support and its counts disappear)."""
        payload = {
            "passages": [
                {"target": "arg1", "rests_on": []},
                "not-a-dict",
                {
                    "target": "arg2",
                    "rests_on": [{"source": "arg1", "quote": _PASSAGE_TEXT}],
                },
                17,
                {"target": "arg3", "rests_on": []},
            ]
        }
        labels = [
            _PASSAGE_TEXT,
            "A distinct second invented statement about the same budget.",
            "A distinct third invented statement about the same budget.",
        ]
        _patch_llm(monkeypatch, payload, check_reply="reason")
        out = await sat.translate_to_bipolar_supports(_PASSAGE_DOC, labels)
        assert out.relations == [[labels[0], labels[1]]]
        assert out.counts["entries_in_reply"] == 3
        assert out.counts["pairs_proposed"] == 1
        assert out.counts["pairs_kept"] == 1
        assert out.counts["pairs_unchecked"] == 0


# -- ask 3: the shared relation check in isolation ---------------------------


_VERBATIM_SYSTEM = (
    "You read a document, then a numbered list of pairs of statements drawn from it, (A) and (B). For each pair say how A "
    "relates to B in this document:\n"
    "- reason: the document gives A as a reason, a cause, a piece of evidence or a premise for B, or A plainly makes B "
    "more believable in the argument the document builds;\n"
    "- reversed: it is B that is given as a reason for A, not A for B;\n"
    "- same: A and B say the same thing in other words;\n"
    "- topic: they share a subject or stand near each other, but neither is a reason for the other;\n"
    "- against: A counts against B;\n"
    "- none: they have nothing to do with each other.\n"
    "Be strict: two statements of one speaker on one subject are 'topic' unless one really bears on the other. Do not "
    'judge whether the document is right. Answer with only a JSON object: {"pairs": [{"n": number, "rel": '
    '"reason|reversed|same|topic|against|none", "why": "at most 15 words"}]}. Every number appears once.'
)


class TestRelationCheckModule:
    def test_system_and_user_layout_are_verbatim(self) -> None:
        from argumentation_analysis.orchestration import relation_check as rc

        assert rc.SYSTEM == _VERBATIM_SYSTEM
        assert rc.BATCH_SIZE == 20
        ask = rc._ask(
            "DOC",
            {"a": "Alpha", "b": "Beta"},
            [("a", "b"), ("b", "a")],
        )
        assert ask == (
            "DOCUMENT\n<<<\nDOC\n>>>\n\nPAIRS\n"
            "1. (A) Alpha\n   (B) Beta\n"
            "2. (A) Beta\n   (B) Alpha"
        )

    async def test_batches_of_twenty_and_same_call_shape(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from argumentation_analysis.orchestration import relation_check as rc

        calls: List[Dict[str, Any]] = []

        async def _guarded(client: Any, **kwargs: Any) -> Any:
            calls.append(kwargs)
            user = kwargs["messages"][1]["content"]
            count = user.count("(A) ")
            content = json.dumps(
                {
                    "pairs": [
                        {"n": i, "rel": "reason", "why": "invented"}
                        for i in range(1, count + 1)
                    ]
                }
            )
            return _resp(content)

        monkeypatch.setattr(ic, "_guarded_chat_completion", _guarded)
        monkeypatch.setattr(ic, "_get_openai_client", lambda: (object(), "stub-model"))
        monkeypatch.setattr(ic, "_get_determinism_params", lambda *a, **k: {"seed": 1})
        monkeypatch.setattr(ic, "_PHASE_MAX_TOKENS", 4321)
        strict = {
            "type": "json_schema",
            "json_schema": {
                "name": rc.RELATION_CHECK_SCHEMA_NAME,
                "strict": True,
                "schema": rc.RELATION_CHECK_SCHEMA,
            },
        }
        monkeypatch.setattr(
            rc, "resolved_json_response_format", lambda name, schema: (strict, "base")
        )
        units = {f"u{i}": f"Unit text {i}" for i in range(21)}
        pairs = [(f"u{i}", f"u{i + 1}") for i in range(20)] + [("u0", "u20")]
        labels = await rc.check_relation_pairs("Whole document text.", units, pairs)
        assert labels == ["reason"] * 21
        assert [c["messages"][1]["content"].count("(A) ") for c in calls] == [20, 1]
        for call in calls:
            assert call["messages"][0]["content"] == _VERBATIM_SYSTEM
            assert call["max_tokens"] == 4321
            assert call["response_format"] == strict
            assert call["seed"] == 1

    async def test_missing_number_and_cut_reply_leave_pairs_unchecked(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from argumentation_analysis.orchestration import relation_check as rc

        replies = [
            {"pairs": [{"n": 1, "rel": "same", "why": "invented"}]},
            {"pairs": [{"n": 1, "rel": "topic", "why": "invented"}]},
        ]

        async def _guarded(client: Any, **kwargs: Any) -> Any:
            content = json.dumps(replies.pop(0))
            return _resp(content)

        monkeypatch.setattr(ic, "_guarded_chat_completion", _guarded)
        monkeypatch.setattr(ic, "_get_openai_client", lambda: (object(), "stub-model"))
        monkeypatch.setattr(ic, "_get_determinism_params", lambda *a, **k: {})
        monkeypatch.setattr(rc, "resolved_json_response_format", lambda *a: (None, ""))
        units = {"a": "Alpha", "b": "Beta"}
        labels = await rc.check_relation_pairs("Doc.", units, [("a", "b"), ("b", "a")])
        assert labels == ["same", None]

        async def _cut(client: Any, **kwargs: Any) -> Any:
            return _resp("{}", finish="length")

        monkeypatch.setattr(ic, "_guarded_chat_completion", _cut)
        labels = await rc.check_relation_pairs("Doc.", units, [("a", "b")])
        assert labels == [None]

    async def test_failed_batch_does_not_erase_another_batch(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from argumentation_analysis.orchestration import relation_check as rc

        calls = {"n": 0}

        async def _guarded(client: Any, **kwargs: Any) -> Any:
            calls["n"] += 1
            if calls["n"] == 2:
                raise RuntimeError("invented transport failure")
            return _resp(
                json.dumps(
                    {
                        "pairs": [
                            {"n": i, "rel": "against", "why": "invented"}
                            for i in range(1, 21)
                        ]
                    }
                )
            )

        monkeypatch.setattr(ic, "_guarded_chat_completion", _guarded)
        monkeypatch.setattr(ic, "_get_openai_client", lambda: (object(), "stub-model"))
        monkeypatch.setattr(ic, "_get_determinism_params", lambda *a, **k: {})
        monkeypatch.setattr(rc, "resolved_json_response_format", lambda *a: (None, ""))
        units = {f"u{i}": f"Unit text {i}" for i in range(21)}
        pairs = [(f"u{i}", f"u{i + 1}") for i in range(20)] + [("u0", "u20")]
        labels = await rc.check_relation_pairs("Doc.", units, pairs)
        assert labels[:20] == ["against"] * 20
        assert labels[20] is None


# -- ask 5: counts ride result, phase output, and the four state entries -----


def _assert_counts_shape(counts: Dict[str, Any], *, length: int) -> None:
    for key in (
        "document_chars",
        "chars_sent",
        "document_cut",
        "frame_units",
        "units_offered",
        "pairs_proposed",
        "same_passage",
        "pairs_checked",
        "pairs_kept",
        "refused_by_label",
        "pairs_unchecked",
        "finish_reason",
        "truncated",
    ):
        assert key in counts, key
    assert counts["document_chars"] == length
    assert counts["chars_sent"] == length
    assert counts["document_cut"] is False
    assert counts["frame_units"] == 2
    assert counts["units_offered"] == 2
    assert counts["finish_reason"] == "stop"
    assert counts["truncated"] is False
    assert set(counts["refused_by_label"]) == {
        "reason",
        "reversed",
        "same",
        "topic",
        "against",
        "none",
    }
    assert all(isinstance(v, int) for v in counts["refused_by_label"].values())


def _fake_module(monkeypatch: pytest.MonkeyPatch, name: str, **attrs: Any) -> None:
    module = types.ModuleType(name)
    for key, value in attrs.items():
        setattr(module, key, value)
    monkeypatch.setitem(sys.modules, name, module)


class TestCountsReachOutputAndState:
    async def test_bipolar_counts_result_phase_output_and_entry(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        doc, args = _two_claim_doc()
        payload = {
            "passages": [
                {
                    "target": "arg2",
                    "rests_on": [{"source": "arg1", "quote": args[0]}],
                },
                {"target": "arg1", "rests_on": []},
            ]
        }
        _patch_llm(monkeypatch, payload, check_reply="reason")

        class _BipolarHandler:
            def analyze_bipolar_framework(self, args_, attacks, supports, fw_type):
                return {
                    "extensions": [list(args_)],
                    "statistics": {},
                    "supports": [list(s) for s in supports],
                }

        _fake_module(
            monkeypatch,
            "argumentation_analysis.agents.core.logic.bipolar_handler",
            BipolarHandler=_BipolarHandler,
        )
        out = await ic._invoke_bipolar(doc, {"arguments": args})
        _assert_counts_shape(out["supports_counts"], length=len(doc))
        assert out["supports_counts"]["pairs_kept"] == 1
        assert doc not in json.dumps(out["supports_counts"])

        from argumentation_analysis.core.shared_state import UnifiedAnalysisState
        from argumentation_analysis.orchestration.state_writers import (
            _write_bipolar_to_state,
        )

        state = UnifiedAnalysisState("invented text")
        _write_bipolar_to_state(out, state, {})
        entry_counts = state.bipolar_results[-1]["supports_counts"]
        assert entry_counts["pairs_kept"] == 1
        assert doc not in json.dumps(entry_counts)

    async def test_dung_counts_result_phase_output_and_entry(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        doc, args = _two_claim_doc()
        _patch_llm(
            monkeypatch,
            {
                "attacks": [
                    {"source": "arg1", "target": "arg2", "rationale": "invented"}
                ]
            },
            check_reply="against",
        )

        class _AFHandler:
            def __init__(self, initializer: Any) -> None:
                self.initializer = initializer

            def analyze_multi_semantics(self, arguments, attacks, semantics):
                return {"extensions": {sem: [list(arguments)] for sem in semantics}}

        def _ready_initializer() -> object:
            return object()

        _fake_module(
            monkeypatch,
            "argumentation_analysis.agents.core.logic.af_handler",
            AFHandler=_AFHandler,
            SEMANTICS_REASONERS={"grounded": None, "preferred": None},
        )
        _fake_module(
            monkeypatch,
            "argumentation_analysis.agents.core.logic.tweety_initializer",
            ready_initializer=_ready_initializer,
            TweetyInitializer=object,
        )
        out = await ic._invoke_dung_extensions(doc, {"arguments": args})
        _assert_counts_shape(out["dung_counts"], length=len(doc))
        assert out["dung_counts"]["pairs_kept"] == 1
        assert doc not in json.dumps(out["dung_counts"])

        from argumentation_analysis.core.shared_state import UnifiedAnalysisState
        from argumentation_analysis.orchestration.state_writers import (
            _write_dung_extensions_to_state,
        )

        state = UnifiedAnalysisState("invented text")
        _write_dung_extensions_to_state(out, state, {})
        assert state.dung_frameworks
        assert any("dung_counts" in entry for entry in state.dung_frameworks.values())
        entry = next(e for e in state.dung_frameworks.values() if "dung_counts" in e)
        assert entry["dung_counts"]["pairs_kept"] == 1
        assert doc not in json.dumps(entry["dung_counts"])

    async def test_weighted_counts_result_phase_output_and_entry(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        doc, args = _two_claim_doc()
        _patch_llm(
            monkeypatch,
            {
                "attacks": [
                    {
                        "source": "arg1",
                        "target": "arg2",
                        "weight": 0.8,
                        "rationale": "invented",
                    }
                ]
            },
            check_reply="against",
        )

        class _WeightedHandler:
            def __init__(self, initializer: Any) -> None:
                self.initializer = initializer

            def analyze_weighted_framework(self, arguments, attacks, semantics):
                return {"extensions": [list(arguments)], "statistics": {}}

        _fake_module(
            monkeypatch,
            "argumentation_analysis.agents.core.logic.weighted_handler",
            WeightedHandler=_WeightedHandler,
        )
        _fake_module(
            monkeypatch,
            "argumentation_analysis.agents.core.logic.tweety_initializer",
            ready_initializer=lambda: object(),
            TweetyInitializer=object,
        )
        out = await ic._invoke_weighted(doc, {"arguments": args})
        _assert_counts_shape(out["weighted_counts"], length=len(doc))
        assert out["weighted_counts"]["pairs_kept"] == 1
        assert doc not in json.dumps(out["weighted_counts"])

        from argumentation_analysis.core.shared_state import UnifiedAnalysisState
        from argumentation_analysis.orchestration.state_writers import (
            _write_weighted_to_state,
        )

        state = UnifiedAnalysisState("invented text")
        _write_weighted_to_state(out, state, {})
        entry = next(
            e for e in state.dung_frameworks.values() if "weighted_counts" in e
        )
        assert entry["weighted_counts"]["pairs_kept"] == 1
        assert doc not in json.dumps(entry["weighted_counts"])

    async def test_aspic_counts_result_phase_output_and_entry(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        doc, args = _two_claim_doc()
        _patch_llm(
            monkeypatch,
            {
                "contradictions": [
                    {"attacker": "arg1", "target": "arg2", "rationale": "invented"}
                ]
            },
            check_reply="against",
        )

        class _ASPICHandler:
            def analyze_aspic_framework(self, strict, defeasible, axioms=None):
                return {
                    "extensions": [["arg_1"]],
                    "statistics": {},
                    "attacks": [],
                }

        _fake_module(
            monkeypatch,
            "argumentation_analysis.agents.core.logic.aspic_handler",
            ASPICHandler=_ASPICHandler,
        )
        out = await ic._invoke_aspic(doc, {"arguments": args})
        _assert_counts_shape(out["aspic_counts"], length=len(doc))
        assert out["aspic_counts"]["pairs_kept"] == 1
        assert doc not in json.dumps(out["aspic_counts"])

        from argumentation_analysis.core.shared_state import UnifiedAnalysisState
        from argumentation_analysis.orchestration.state_writers import (
            _write_aspic_to_state,
        )

        state = UnifiedAnalysisState("invented text")
        _write_aspic_to_state(out, state, {})
        entry = state.aspic_results[-1]
        assert entry["aspic_counts"]["pairs_kept"] == 1
        assert doc not in json.dumps(entry["aspic_counts"])
