"""#4156: Watson's Tweety tools are offered to the model and report what they computed.

The kernel, the agent, the prompt rendering, the Tweety parser and the PL solver
are the production objects; only the HTTP transport of the OpenAI client is
replaced. The classes that need the parser skip when the JVM is unavailable.
"""

import json
from typing import Any, Dict, List

import httpx
import pytest
from openai import AsyncOpenAI
from semantic_kernel import Kernel
from semantic_kernel.connectors.ai.open_ai import OpenAIChatCompletion
from semantic_kernel.contents.chat_history import ChatHistory

from argumentation_analysis.agents.core.logic.watson_logic_assistant import (
    WatsonLogicAssistant,
    WatsonTools,
)

pytestmark = [pytest.mark.jpype, pytest.mark.tweety]


@pytest.fixture(scope="module")
def jvm() -> None:
    try:
        from argumentation_analysis.core import jvm_setup
        from argumentation_analysis.agents.core.logic.tweety_initializer import (
            TweetyInitializer,
        )

        jvm_setup.initialize_jvm()
        TweetyInitializer().ensure_jvm_and_components_are_ready()
        ready = TweetyInitializer.is_jvm_ready()
    except Exception:
        ready = False
    if not ready:
        pytest.skip("JVM/Tweety unavailable")


def completion(message: Dict[str, Any], finish_reason: str) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "id": "offline",
            "object": "chat.completion",
            "created": 0,
            "model": "offline",
            "choices": [
                {"index": 0, "finish_reason": finish_reason, "message": message}
            ],
        },
    )


class ToolCallingModel:
    """Calls ``execute_query`` on the first request, then answers in text."""

    def __init__(self) -> None:
        self.requests: List[Dict[str, Any]] = []

    def handle(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        self.requests.append(body)
        if len(self.requests) == 1 and body.get("tools"):
            arguments = {"belief_set_content": "A\nA => B", "query": "B"}
            call = {
                "id": "call_1",
                "type": "function",
                "function": {
                    "name": "WatsonTools-execute_query",
                    "arguments": json.dumps(arguments),
                },
            }
            return completion(
                {"role": "assistant", "content": None, "tool_calls": [call]},
                "tool_calls",
            )
        return completion({"role": "assistant", "content": "B en découle."}, "stop")


def watson_on(model: ToolCallingModel) -> WatsonLogicAssistant:
    client = AsyncOpenAI(
        api_key="offline",
        base_url="http://127.0.0.1:9/v1",
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(model.handle)),
    )
    kernel = Kernel()
    kernel.add_service(
        OpenAIChatCompletion(
            service_id="chat", ai_model_id="offline", async_client=client
        )
    )
    return WatsonLogicAssistant(kernel=kernel, service_id="chat")


async def test_the_model_is_offered_the_two_tools_and_gets_the_solver_answer(
    jvm: None,
) -> None:
    model = ToolCallingModel()
    history = ChatHistory()
    history.add_user_message("Est-ce que B découle de A et de A => B ?")

    reply = await watson_on(model).invoke_custom(history)

    offered = {tool["function"]["name"] for tool in model.requests[0]["tools"]}
    assert offered == {"WatsonTools-validate_formula", "WatsonTools-execute_query"}
    returned = [
        message["content"]
        for message in model.requests[1]["messages"]
        if message["role"] == "tool"
    ]
    assert returned == ["Résultat de l'inférence: True."]
    assert reply.content == "B en découle."


async def test_no_tool_is_offered_when_tweety_cannot_run(
    monkeypatch: pytest.MonkeyPatch, jvm: None
) -> None:
    model = ToolCallingModel()
    watson = watson_on(model)
    monkeypatch.setattr(WatsonTools, "is_available", property(lambda self: False))
    history = ChatHistory()
    history.add_user_message("Est-ce que B découle de A ?")

    await watson.invoke_custom(history)

    assert "tools" not in model.requests[0]


def test_a_semicolon_separates_two_formulas(jvm: None) -> None:
    """Passed through, ``A;A => B`` is read as one formula over the atom ``A_``."""
    assert WatsonTools().execute_query("A;A => B", "B").endswith("True.")


def test_a_knowledge_base_line_the_parser_refuses_is_named(jvm: None) -> None:
    result = WatsonTools().execute_query("A\n(B", "A")

    assert result.startswith("ERREUR:")
    assert "(B" in result


def analyse(constraints: str) -> Dict[str, Any]:
    result = WatsonTools().formal_step_by_step_analysis("Qui ?", constraints)
    report: Dict[str, Any] = json.loads(result[result.index("{") :])
    return report


@pytest.mark.parametrize("text", ["A B", "La maison rouge est à gauche"])
def test_names_without_an_operator_are_not_a_formula(jvm: None, text: str) -> None:
    """Tweety joins them into one atom; the solver cannot read them (#4157)."""
    assert WatsonTools().validate_formula(text) is False

    report = analyse(text)

    assert report["constraints"]["accepted"] == []
    assert report["validation"]["consistency_check"] == "not_run"


@pytest.mark.parametrize(
    "constraints, verdict",
    [
        ("A\n!A", "inconsistent"),
        ("A\nA => B", "consistent"),
        ("A\n(B", "not_run"),
        ("", "not_run"),
    ],
)
def test_consistency_is_the_solver_verdict_or_not_run(
    jvm: None, constraints: str, verdict: str
) -> None:
    validation = analyse(constraints)["validation"]

    assert validation == {
        "consistency_check": verdict,
        "completeness_check": "not_run",
        "soundness_check": "not_run",
    }


def test_the_analysis_invents_no_conflict_and_no_verdict(jvm: None) -> None:
    text = WatsonTools().formal_step_by_step_analysis("Qui ?", "A\nB\nC\nD\nE")

    for invented in ("Conflit", "PASSED", "VERIFIED", "CONFIRMED", "confidence"):
        assert invented not in text
