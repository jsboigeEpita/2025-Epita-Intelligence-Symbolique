"""#4245 — an SK service built OUTSIDE ``argumentation_analysis`` counts too.

The census guard of #2849 walked the package only. A service built under
``scripts/`` or ``examples/`` was a plain ``OpenAIChatCompletion``: neither the
accounted service nor wrapped, so its model requests reached no counter at
all. Measured on the tree of the time: 9 such constructions, one per file.

The witnesses build the service the way a script does — directly, not through
the factory — on a scripted transport, and read the counter.

No LLM and no network: the transport answers one scripted payload.
"""

import json
from typing import Any, Callable, Dict, Iterator, List

import httpx
import pytest
from openai import AsyncOpenAI
from semantic_kernel import Kernel
from semantic_kernel.connectors.ai.open_ai import (
    OpenAIChatCompletion,
    OpenAIChatPromptExecutionSettings,
)
from semantic_kernel.contents import AuthorRole
from semantic_kernel.contents.chat_history import ChatHistory
from semantic_kernel.contents.chat_message_content import ChatMessageContent

from argumentation_analysis.services.llm_cache import (
    UNATTRIBUTED_PHASE,
    AccountedOpenAIChatCompletion,
    get_usage_stats,
    reset_usage_stats,
)

PROMPT_TOKENS = 40
COMPLETION_TOKENS = 6


class _OneAnswer(httpx.AsyncBaseTransport):
    """Answers every model request with the same scripted payload."""

    def __init__(self) -> None:
        self.requests: List[Dict[str, Any]] = []

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        body = json.loads((await request.aread()).decode("utf-8"))
        self.requests.append(body)
        payload: Dict[str, Any] = {
            "id": "chatcmpl-4245",
            "object": "chat.completion",
            "created": 0,
            "model": body.get("model") or "script-model",
            "choices": [
                {
                    "index": 0,
                    "message": {"role": "assistant", "content": "fait"},
                    "finish_reason": "stop",
                }
            ],
            "usage": {
                "prompt_tokens": PROMPT_TOKENS,
                "completion_tokens": COMPLETION_TOKENS,
                "total_tokens": PROMPT_TOKENS + COMPLETION_TOKENS,
            },
        }
        return httpx.Response(200, json=payload, request=request)


def _client_on(transport: httpx.AsyncBaseTransport) -> AsyncOpenAI:
    return AsyncOpenAI(
        api_key="sk-test-4245-not-a-real-key",
        # The SDK vendors its own httpx; the transport is the same protocol.
        http_client=httpx.AsyncClient(transport=transport),  # type: ignore[arg-type]
    )


async def _ask(service: Any) -> None:
    """One model request, as a script issues it through the service."""
    history = ChatHistory(
        messages=[ChatMessageContent(role=AuthorRole.USER, content="question")]
    )
    await service.get_chat_message_contents(
        chat_history=history,
        settings=OpenAIChatPromptExecutionSettings(),
        kernel=Kernel(),
    )


@pytest.fixture()
def usage_counter() -> Iterator[Callable[[], Dict[str, Any]]]:
    reset_usage_stats()
    yield get_usage_stats
    reset_usage_stats()


async def test_a_service_built_outside_the_factory_records_its_request(
    usage_counter: Callable[[], Dict[str, Any]],
) -> None:
    """A script builds the accounted service directly: one model request, one
    entry — 40 prompt tokens, under the model the service names."""
    transport = _OneAnswer()
    service = AccountedOpenAIChatCompletion(
        service_id="script-4245",
        ai_model_id="script-model",
        async_client=_client_on(transport),
    )

    await _ask(service)

    assert len(transport.requests) == 1, "the model was not asked"
    stats = usage_counter()
    assert stats[UNATTRIBUTED_PHASE]["calls"] == 1, (
        f"one model request, {stats[UNATTRIBUTED_PHASE]['calls']} entry(ies) "
        "counted: the service built outside the package reaches no counter"
    )
    assert stats[UNATTRIBUTED_PHASE]["prompt_tokens"] == PROMPT_TOKENS
    assert stats["models"] == {"script-model": 1}


async def test_the_plain_service_records_nothing_the_hole_this_closes(
    usage_counter: Callable[[], Dict[str, Any]],
) -> None:
    """The control, and the hole itself: the SAME request on a plain
    ``OpenAIChatCompletion`` reaches the model and no counter.

    It reddens if a plain SK service ever starts counting by another road: the
    guard of #4245 would then be closing a hole that no longer exists, which
    is worth knowing rather than keeping.
    """
    transport = _OneAnswer()
    service = OpenAIChatCompletion(
        service_id="plain-4245",
        ai_model_id="script-model",
        async_client=_client_on(transport),
    )

    await _ask(service)

    assert len(transport.requests) == 1, "the model was not asked"
    stats = usage_counter()
    # No bucket at all IS the absence: a counter that never fired has no
    # phase to show.
    recorded = stats.get(UNATTRIBUTED_PHASE, {}).get("calls", 0)
    assert recorded == 0, (
        "a plain SK service now counts its requests by another road "
        f"({recorded}): the hole #4245 closes no longer exists"
    )
