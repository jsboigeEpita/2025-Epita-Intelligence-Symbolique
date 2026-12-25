"""#4099 — a confirmation that states no reason is not a verdict.

The model can send ``confirm_fallacy`` with ``node_pk`` alone. The tool then
fills the rest itself, ``matches=True`` included (a default the recorded
cassettes need), and the walk filed « confirmed » for a call that said neither
yes nor why. Both confirmation sites of the walk now send such a call back
once; a second reply without a verdict ends the branch ``no_verdict``, and the
funnel counts both.

Every reply here is scripted: no model, no network, no key, no corpus. Each
request is read in the wire format the OpenAI connector would send, so a second
ask that the API would refuse (a ``tool`` message with no ``tool_calls``
before it) fails here rather than in a paid run.
"""

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional
from unittest.mock import MagicMock, create_autospec

from semantic_kernel.connectors.ai.open_ai import OpenAIChatCompletion
from semantic_kernel.contents import (
    AuthorRole,
    ChatHistory,
    ChatMessageContent,
    FunctionCallContent,
)
from semantic_kernel.kernel import Kernel

from argumentation_analysis.orchestration.walk_outcomes import WalkRecord
from argumentation_analysis.plugins.fallacy_workflow_plugin import (
    FallacyWorkflowPlugin,
)

LEAF_PK = "41111"
#: Depth 2, with children: a navigation node the depth gate accepts.
NODE_PK = "41"
#: Depth 1: a confirmation here is refused by MIN_CONFIRM_DEPTH.
ROOT_PK = "4"
REASON = "la conclusion est posée comme sa propre prémisse"
_ARGUMENT = "La mesure est juste puisqu'elle est juste. " * 3
_QUOTE = "La mesure est juste puisqu'elle est juste."


def _taxonomy() -> List[Dict[str, Any]]:
    """A depth-5 chain (synthetic labels)."""
    pks = ["4", "41", "411", "4111", "41111"]
    return [
        {
            "PK": pk,
            "path": ".".join(pks[: depth + 1]),
            "depth": str(depth + 1),
            "text_fr": f"Nœud témoin {depth + 1}",
            "desc_fr": "Libellé synthétique",
        }
        for depth, pk in enumerate(pks)
    ]


def _call(name: str, call_id: str = "call-1", **args: Any) -> FunctionCallContent:
    return FunctionCallContent(id=call_id, name=name, arguments=json.dumps(args))


def _bare(pk: str, call_id: str = "call-1") -> FunctionCallContent:
    return _call("confirm_fallacy", call_id, node_pk=pk)


class _Transport:
    """Scripted replies, one per request; every request kept as sent."""

    service_id = "witness-4099"

    def __init__(self, *replies: List[FunctionCallContent], wide_net: str = ""):
        self.replies = list(replies)
        self.requests: List[List[Dict[str, Any]]] = []
        self.wide_net = wide_net
        self._wire = OpenAIChatCompletion(ai_model_id="witness", api_key="witness")

    async def get_chat_message_contents(
        self, chat_history: Optional[ChatHistory] = None, **kwargs: Any
    ) -> List[ChatMessageContent]:
        assert chat_history is not None
        self.requests.append(self._wire._prepare_chat_history_for_request(chat_history))
        # A request beyond the script raises: the branch records an error.
        items: List[Any] = list(self.replies.pop(0))
        return [ChatMessageContent(role=AuthorRole.ASSISTANT, items=items)]

    async def get_chat_message_content(self, **kwargs: Any) -> str:
        """The wide net on the first call, then nothing for the one-shot."""
        reply, self.wide_net = self.wide_net, ""
        return reply or "{}"


class _RecordingState:
    def __init__(self) -> None:
        self.reading_window_status: Dict[str, Dict[str, Any]] = {}

    def record_reading_window(
        self, site: str, selection: Any, extra: Optional[Dict[str, Any]] = None
    ) -> None:
        self.reading_window_status[site] = dict(extra or {})


def _plugin(transport: _Transport, state: Any = None) -> FallacyWorkflowPlugin:
    service: Any = transport  # duck-typed: the two methods the walk calls
    return FallacyWorkflowPlugin(
        master_kernel=create_autospec(Kernel, instance=True),
        llm_service=service,
        taxonomy_data=_taxonomy(),
        reading_state=state,
    )


async def _branch(transport: _Transport, start_pk: str) -> Any:
    plugin = _plugin(transport)
    kernel, _ = plugin._create_slave_kernel()
    outcomes: List[Dict[str, Any]] = []
    finding = await plugin._explore_single_branch(
        argument_text=_ARGUMENT,
        start_pk=start_pk,
        slave_kernel=kernel,
        slave_settings=MagicMock(),
        outcomes=outcomes,
    )
    return finding, outcomes[-1]


# --- witness 1: the bare call files nothing -----------------------------------


async def test_a_bare_confirmation_at_the_leaf_files_nothing() -> None:
    transport = _Transport([_bare(LEAF_PK)], [_bare(LEAF_PK, "call-2")])
    finding, outcome = await _branch(transport, LEAF_PK)

    assert finding is None, f"filed without a reason: {finding}"
    assert outcome["action"] == "no_verdict"
    assert len(transport.requests) == 2, "asked again once, and only once"
    assert outcome["confirmations_asked_again"] == 1
    assert outcome["confirmation_without_verdict"] is True


async def test_a_bare_confirmation_in_navigation_files_nothing() -> None:
    transport = _Transport([_bare(NODE_PK)], [_bare(NODE_PK, "call-2")])
    finding, outcome = await _branch(transport, NODE_PK)

    assert finding is None, f"filed without a reason: {finding}"
    assert outcome["action"] == "no_verdict"
    assert len(transport.requests) == 2
    assert outcome["confirmations_asked_again"] == 1
    assert outcome["confirmation_without_verdict"] is True


async def test_a_second_reply_without_a_call_is_no_verdict_either() -> None:
    transport = _Transport([_bare(LEAF_PK)], [])
    finding, outcome = await _branch(transport, LEAF_PK)

    assert finding is None
    assert outcome["action"] == "no_verdict"
    assert len(transport.requests) == 2


async def test_a_blank_justification_is_no_reason() -> None:
    blank = _call("confirm_fallacy", node_pk=LEAF_PK, matches=True, justification="  ")
    transport = _Transport([blank], [_bare(LEAF_PK, "call-2")])
    finding, outcome = await _branch(transport, LEAF_PK)

    assert finding is None
    assert outcome["action"] == "no_verdict"


# --- witness 2: a reason on the second ask files the finding ------------------


async def test_the_reason_given_at_the_second_ask_files_the_leaf() -> None:
    reasoned = _call("confirm_fallacy", "call-2", node_pk=LEAF_PK, justification=REASON)
    transport = _Transport([_bare(LEAF_PK)], [reasoned])
    finding, outcome = await _branch(transport, LEAF_PK)

    assert finding is not None and finding.taxonomy_pk == LEAF_PK
    assert finding.explanation == REASON
    assert outcome["action"] == "confirmed"
    assert len(transport.requests) == 2, "exactly one extra call"
    assert outcome["confirmations_asked_again"] == 1
    assert "confirmation_without_verdict" not in outcome


async def test_the_reason_given_at_the_second_ask_files_the_node() -> None:
    reasoned = _call("confirm_fallacy", "call-2", node_pk=NODE_PK, justification=REASON)
    transport = _Transport([_bare(NODE_PK)], [reasoned])
    finding, outcome = await _branch(transport, NODE_PK)

    assert finding is not None and finding.taxonomy_pk == NODE_PK
    assert finding.explanation.startswith(REASON)
    assert len(transport.requests) == 2
    assert "confirmation_without_verdict" not in outcome


async def test_the_second_ask_is_a_request_the_api_accepts() -> None:
    transport = _Transport([_bare(LEAF_PK)], [_bare(LEAF_PK, "call-2")])
    await _branch(transport, LEAF_PK)

    first, second = transport.requests
    assert second[: len(first)] == first, "the question itself is unchanged"
    assistant, tool, ask = second[len(first) :]
    assert assistant["role"] == "assistant"
    assert [c["id"] for c in assistant["tool_calls"]] == ["call-1"]
    assert tool["role"] == "tool" and tool["tool_call_id"] == "call-1"
    assert ask["role"] == "user"
    assert "the reason and the verdict are both missing" in str(ask["content"])


async def test_a_refusal_at_the_second_ask_is_a_verdict() -> None:
    no = _call(
        "confirm_fallacy",
        "call-2",
        node_pk=LEAF_PK,
        matches=False,
        justification="la prémisse est distincte",
    )
    transport = _Transport([_bare(LEAF_PK)], [no])
    finding, outcome = await _branch(transport, LEAF_PK)

    assert finding is None
    assert outcome["action"] == "refused"
    assert "confirmation_without_verdict" not in outcome


async def test_in_navigation_the_second_reply_may_move_deeper() -> None:
    """The navigation prompt offers ``confirm_fallacy`` as a way to explore a
    node; a model that meant that can say so, and the walk goes on."""
    move = _call("explore_branch", "call-2", node_pk="411")
    reasoned = _call("confirm_fallacy", "call-3", node_pk="411", justification=REASON)
    transport = _Transport([_bare("411")], [move], [reasoned])
    finding, outcome = await _branch(transport, NODE_PK)

    assert finding is not None and finding.taxonomy_pk == "411"
    assert outcome["confirmations_asked_again"] == 1
    assert "confirmation_without_verdict" not in outcome


# --- controls -----------------------------------------------------------------


async def test_a_reason_without_a_confidence_is_filed_as_before() -> None:
    reasoned = _call("confirm_fallacy", node_pk=LEAF_PK, justification=REASON)
    transport = _Transport([reasoned])
    finding, outcome = await _branch(transport, LEAF_PK)

    assert finding is not None and finding.explanation == REASON
    assert finding.confidence is None
    assert finding.confidence_note == "confidence absente (argument omis par le modèle)"
    assert len(transport.requests) == 1
    assert "confirmations_asked_again" not in outcome


async def test_a_confirmation_the_depth_gate_refuses_is_not_asked_again() -> None:
    """It files nothing, so it keeps the path it had: the descent goes to the
    first child, whose answer is the next request."""
    stop = _call("conclude_no_fallacy", "call-2", reason="rien ici")
    transport = _Transport([_bare(ROOT_PK)], [stop])
    finding, outcome = await _branch(transport, ROOT_PK)

    assert finding is None
    assert outcome["action"] == "concluded_no_fallacy"
    assert "confirmations_asked_again" not in outcome


async def test_the_second_ask_counts_against_the_branch_budget() -> None:
    transport = _Transport([_bare(LEAF_PK)])
    plugin = _plugin(transport)
    plugin.MAX_NAVIGATION_LLM_CALLS = 1
    kernel, _ = plugin._create_slave_kernel()
    outcomes: List[Dict[str, Any]] = []
    finding = await plugin._explore_single_branch(
        argument_text=_ARGUMENT,
        start_pk=LEAF_PK,
        slave_kernel=kernel,
        slave_settings=MagicMock(),
        outcomes=outcomes,
    )

    assert finding is None
    assert len(transport.requests) == 1
    assert outcomes[-1]["action"] == "budget"
    assert outcomes[-1]["confirmation_without_verdict"] is True
    assert "confirmations_asked_again" not in outcomes[-1]


# --- the counts a reader finds ------------------------------------------------


def _wide_net() -> str:
    return json.dumps(
        [
            {
                "fallacy_name": "Nœud témoin 5",
                "root_category": "Nœud témoin 1",
                "confidence": 0.9,
                "quote": _QUOTE,
            }
        ]
    )


async def _funnel(second: FunctionCallContent) -> Any:
    state = _RecordingState()
    transport = _Transport([_bare(LEAF_PK)], [second], wide_net=_wide_net())
    answer = json.loads(await _plugin(transport, state).run_guided_analysis(_ARGUMENT))
    assert "error" not in answer, answer
    return answer, state.reading_window_status["fallacy_descent"]


async def test_the_funnel_counts_a_confirmation_left_without_verdict() -> None:
    answer, entry = await _funnel(_bare(LEAF_PK, "call-2"))

    for holder in (answer, entry):
        assert holder["confirmations_asked_again"] == 1
        assert holder["confirmations_without_verdict"] == 1
    assert [o["action"] for o in answer["branch_outcomes"]] == ["no_verdict"]


async def test_the_funnel_counts_a_second_ask_that_was_answered() -> None:
    reasoned = _call("confirm_fallacy", "call-2", node_pk=LEAF_PK, justification=REASON)
    answer, entry = await _funnel(reasoned)

    for holder in (answer, entry):
        assert holder["confirmations_asked_again"] == 1
        assert holder["confirmations_without_verdict"] == 0
    (filed,) = answer["fallacies"]
    assert filed["explanation"].startswith(REASON)


async def test_the_unit_walk_record_keeps_both_counts() -> None:
    """The per-unit walks record no reading entry: their counts reach the state
    through ``WalkRecord``, by unit and pass."""
    answer, _ = await _funnel(_bare(LEAF_PK, "call-2"))
    record = WalkRecord()
    record.fold("arg_1", "per_argument", answer)
    expected = {"arg_1": {"per_argument": 1}}

    fields = record.fields()
    assert fields["confirmations_asked_again"] == expected
    assert fields["confirmations_without_verdict"] == expected

    read_back = WalkRecord.from_mapping(fields)
    assert read_back.fields() == fields
    read_back.merge(record)
    assert read_back.fields()["confirmations_asked_again"] == {
        "arg_1": {"per_argument": 2}
    }
    assert (
        "confirmations_asked_again" not in record.without_pass("per_argument").fields()
    )


async def test_a_walk_that_asked_nothing_again_writes_no_key() -> None:
    record = WalkRecord()
    record.fold("arg_1", "per_argument", {"branch_outcomes": [{"action": "confirmed"}]})

    assert "confirmations_asked_again" not in record.fields()
    assert "confirmations_without_verdict" not in record.fields()
