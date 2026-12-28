"""#4239 — the spend is counted per MODEL REQUEST, not per kernel call.

SK 1.44 runs the auto-invoke loop INSIDE the connector
(``ChatCompletionClientBase.get_chat_message_contents``): a kernel call that
lets the model ask for a tool issues SEVERAL model requests, and only the LAST
one's usage reaches the caller. The accounting therefore under-counted — the
#3378 conversational pass recorded 422 calls for 799 model requests, and 28 %
of the prompt tokens never reached the counter.

These witnesses drive the PRODUCTION factory (``create_llm_service``) over a
scripted transport: the model asks for a tool, the kernel runs it, the model is
called again — TWO model requests, ONE kernel call. The counter must show two.

No LLM and no network: the transport answers from a scripted pair of payloads.
"""

import json
from typing import Any, Dict, List

import httpx
import pytest
from openai import AsyncOpenAI
from semantic_kernel import Kernel
from semantic_kernel.connectors.ai.function_choice_behavior import (
    FunctionChoiceBehavior,
)
from semantic_kernel.connectors.ai.open_ai import OpenAIChatPromptExecutionSettings
from semantic_kernel.contents.chat_history import ChatHistory
from semantic_kernel.contents.chat_message_content import ChatMessageContent
from semantic_kernel.functions import kernel_function

# ─── Fakes ──────────────────────────────────────────────────────────────


class _ScriptedTransport(httpx.AsyncBaseTransport):
    """Answers the model requests of one kernel call.

    The first request asks for a tool; the second — the one SK issues after the
    kernel ran that tool — carries the answer. The tool name is read back from
    the request, so the witness does not hard-code what SK sends.
    """

    def __init__(self, *, tool_call: bool = True) -> None:
        self.tool_call = tool_call
        self.bodies: List[Dict[str, Any]] = []

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        body = json.loads((await request.aread()).decode("utf-8"))
        self.bodies.append(body)
        model = body.get("model") or "fake-model"
        if self.tool_call and len(self.bodies) == 1:
            name = body["tools"][0]["function"]["name"]
            payload: Dict[str, Any] = {
                "id": "chatcmpl-4239-1",
                "object": "chat.completion",
                "created": 0,
                "model": model,
                "choices": [
                    {
                        "index": 0,
                        "message": {
                            "role": "assistant",
                            "content": None,
                            "tool_calls": [
                                {
                                    "id": "call_4239",
                                    "type": "function",
                                    "function": {"name": name, "arguments": "{}"},
                                }
                            ],
                        },
                        "finish_reason": "tool_calls",
                    }
                ],
                "usage": {
                    "prompt_tokens": 100,
                    "completion_tokens": 12,
                    "total_tokens": 112,
                },
            }
        else:
            payload = {
                "id": f"chatcmpl-4239-{len(self.bodies)}",
                "object": "chat.completion",
                "created": 0,
                "model": model,
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": "fait"},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {
                    "prompt_tokens": 120,
                    "completion_tokens": 5,
                    "total_tokens": 125,
                },
            }
        return httpx.Response(200, json=payload, request=request)


class _ProbePlugin:
    """The one kernel function the scripted model asks for."""

    @kernel_function(description="Rend la sonde.")
    def probe(self) -> str:
        return "42"


# ─── The production service, on the scripted transport ─────────────────


def _service(monkeypatch, transport: _ScriptedTransport):
    """The service the factory builds, with the transport scripted."""
    from argumentation_analysis.core import llm_service as llm_service_module

    def _fake_async_openai(**kwargs: Any) -> AsyncOpenAI:
        kwargs.pop("http_client", None)
        return AsyncOpenAI(
            api_key=kwargs.get("api_key") or "sk-test-4239-not-a-real-key",
            http_client=httpx.AsyncClient(transport=transport),
        )

    monkeypatch.setattr(llm_service_module, "AsyncOpenAI", _fake_async_openai)
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-4239-not-a-real-key")
    # An empty key is not a key: the OpenRouter route stays off whatever the
    # seat's .env carries.
    monkeypatch.setenv("OPENROUTER_API_KEY", "")
    monkeypatch.setenv("OPENROUTER_BASE_URL", "")
    monkeypatch.setenv("LLM_CACHE_MODE", "off")
    return llm_service_module.create_llm_service(
        service_id="test-4239",
        model_id="fake-model-4239",
        force_authentic=True,
    )


async def _drive(service) -> None:
    """One kernel call: the model may ask for the tool, the kernel runs it."""
    settings = OpenAIChatPromptExecutionSettings(
        function_choice_behavior=FunctionChoiceBehavior(
            auto_invoke_kernel_functions=True
        ),
    )
    history = ChatHistory(
        messages=[ChatMessageContent(role="user", content="question")]
    )
    kernel = Kernel()
    kernel.add_plugin(_ProbePlugin(), plugin_name="probe")
    await service.get_chat_message_contents(
        chat_history=history,
        settings=settings,
        kernel=kernel,
    )


@pytest.fixture()
def usage_counter():
    from argumentation_analysis.services.llm_cache import (
        get_usage_stats,
        reset_usage_stats,
    )

    reset_usage_stats()
    yield get_usage_stats
    reset_usage_stats()


# ─── The witnesses ──────────────────────────────────────────────────────


async def test_a_kernel_call_of_two_model_requests_records_two(
    usage_counter, monkeypatch
):
    """The defect: one kernel call, two model requests — the counter showed one.

    The transport proves the model was really asked twice; the counter must
    agree, tokens included: 100 + 120 prompt tokens, not the last request's 120.
    """
    transport = _ScriptedTransport()
    service = _service(monkeypatch, transport)

    await _drive(service)

    assert len(transport.bodies) == 2, "le modèle n'a pas été sollicité deux fois"
    stats = usage_counter()["(unattributed)"]
    assert stats["calls"] == 2, (
        f"deux requêtes modèle, {stats['calls']} appel(s) compté(s) : "
        "le compteur compte l'appel du noyau, pas la requête"
    )
    assert (
        stats["prompt_tokens"] == 220
    ), f"220 jetons de prompt attendus (100 + 120), mesurés {stats['prompt_tokens']}"


async def test_a_kernel_call_of_one_model_request_records_one(
    usage_counter, monkeypatch
):
    """The control: a kernel call that issues ONE request still records one.

    The repair counts requests, not calls — a run that asks once must not be
    inflated.
    """
    transport = _ScriptedTransport(tool_call=False)
    service = _service(monkeypatch, transport)

    await _drive(service)

    assert len(transport.bodies) == 1
    stats = usage_counter()["(unattributed)"]
    assert stats["calls"] == 1
    assert stats["prompt_tokens"] == 120
