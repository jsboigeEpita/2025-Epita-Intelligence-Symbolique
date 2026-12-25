"""#4155: the Cluedo loop run for real, the model replaced by a mock transport.

The agents, the kernel, the prompt rendering, the Moriarty oracle and the
orchestrator are the production objects. Only the HTTP transport of the OpenAI
client and the Tweety bridge (no JVM needed here) are replaced.
"""

import json
from typing import Any, Dict, List
from unittest.mock import MagicMock

import httpx
import pytest
from openai import AsyncOpenAI
from semantic_kernel import Kernel
from semantic_kernel.connectors.ai.open_ai import OpenAIChatCompletion

from argumentation_analysis.orchestration.cluedo_extended_orchestrator import (
    CluedoExtendedOrchestrator,
)

#: Carries the characters that chat-history serialization escapes.
WATSON_REPLY = "Analyse de Watson : (A => B) && !C <donc> B."

CATEGORIES = (
    ("Colonel Moutarde", "Professeur Violet", "Mademoiselle Rose"),
    ("Poignard", "Chandelier", "Revolver"),
    ("Salon", "Cuisine", "Bureau"),
)


class Model:
    """Answers each request according to the system prompt it carries."""

    def __init__(self, moriarty_can_refute: bool) -> None:
        self.moriarty_can_refute = moriarty_can_refute
        self.orchestrator: Any = None
        self.requests: List[List[Dict[str, Any]]] = []
        self.suggestion: List[str] = []

    def system_of(self, messages: List[Dict[str, Any]]) -> str:
        return next((m["content"] for m in messages if m["role"] == "system"), "")

    def handle(self, request: httpx.Request) -> httpx.Response:
        messages = json.loads(request.content)["messages"]
        self.requests.append(messages)
        if self.system_of(messages) == self.orchestrator.watson_agent.instructions:
            content = WATSON_REPLY
        else:
            content = "Je suggère {} avec le {} dans le {}.".format(*self.suggest())
        return httpx.Response(
            200,
            json={
                "id": "offline",
                "object": "chat.completion",
                "created": 0,
                "model": "offline",
                "choices": [
                    {
                        "index": 0,
                        "finish_reason": "stop",
                        "message": {"role": "assistant", "content": content},
                    }
                ],
            },
        )

    def suggest(self) -> List[str]:
        """One card per category, taken from Moriarty's hand when it can refute."""
        held = set(self.orchestrator.oracle_state.get_moriarty_cards())
        picked = []
        for cards in CATEGORIES:
            in_hand = [card for card in cards if card in held]
            out_of_hand = [card for card in cards if card not in held]
            if self.moriarty_can_refute and in_hand:
                picked.append(in_hand[0])
            else:
                picked.append(out_of_hand[0])
        self.suggestion = picked
        return picked


@pytest.fixture(autouse=True)
def no_jvm(monkeypatch: pytest.MonkeyPatch) -> None:
    """The agents only need a bridge that reports a ready JVM."""
    for module in ("propositional_logic_agent", "watson_logic_assistant"):
        monkeypatch.setattr(
            f"argumentation_analysis.agents.core.logic.{module}.TweetyBridge",
            MagicMock(),
        )


async def run_loop(model: Model) -> Dict[str, Any]:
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
    orchestrator = CluedoExtendedOrchestrator(
        kernel, settings=MagicMock(), max_turns=7, max_cycles=10
    )
    model.orchestrator = orchestrator
    await orchestrator.setup_workflow()
    return await orchestrator.execute_workflow()


def messages_typed(orchestrator: Any, message_type: str) -> List[str]:
    return [
        entry["content"]
        for entry in orchestrator.oracle_state.conversation_history
        if entry["message_type"] == message_type
    ]


async def test_both_agents_reach_the_model_with_their_system_prompt() -> None:
    model = Model(moriarty_can_refute=True)
    await run_loop(model)

    sherlock = model.orchestrator.sherlock_agent.instructions
    watson = model.orchestrator.watson_agent.instructions
    systems = [model.system_of(messages) for messages in model.requests]
    assert sherlock in systems
    assert watson in systems
    assert set(systems) == {sherlock, watson}


async def test_watson_reply_is_recorded_and_reaches_the_next_request() -> None:
    model = Model(moriarty_can_refute=True)
    result = await run_loop(model)

    said = [
        entry["message"]
        for entry in result["conversation_history"]
        if entry["sender"] == "Watson"
    ]
    assert said and set(said) == {WATSON_REPLY}

    sherlock = model.orchestrator.sherlock_agent.instructions
    later = [
        message["content"]
        for messages in model.requests
        if model.system_of(messages) == sherlock
        for message in messages
    ]
    assert WATSON_REPLY in later


async def test_a_refutable_suggestion_reveals_a_card_of_moriarty() -> None:
    model = Model(moriarty_can_refute=True)
    result = await run_loop(model)

    orchestrator = model.orchestrator
    held = orchestrator.oracle_state.get_moriarty_cards()
    reveals = messages_typed(orchestrator, "revelation")
    assert reveals
    for content in reveals:
        assert any(card in content for card in held), content
    assert result["oracle_statistics"]["workflow_metrics"]["cards_revealed"] >= 1


async def test_an_unrefutable_suggestion_is_not_recorded_as_a_revelation() -> None:
    model = Model(moriarty_can_refute=False)
    result = await run_loop(model)

    held = model.orchestrator.oracle_state.get_moriarty_cards()
    assert not set(model.suggestion) & set(held)
    assert messages_typed(model.orchestrator, "revelation") == []
    assert result["oracle_statistics"]["workflow_metrics"]["cards_revealed"] == 0


async def test_an_unauthorized_query_is_reported_as_a_refusal() -> None:
    model = Model(moriarty_can_refute=True)
    await run_loop(model)

    suspect, weapon, room = model.suggestion
    answer = await model.orchestrator._force_moriarty_oracle_revelation(
        suggestion={"suspect": suspect, "arme": weapon, "lieu": room},
        suggesting_agent="Lestrade",  # no permission rule carries this name
    )

    assert answer is not None
    assert answer["type"] == "oracle_refused"
    assert answer["revealed_cards"] == []
    assert "Serait-ce la vérité" not in answer["content"]


async def test_showing_one_card_again_does_not_count_as_elimination() -> None:
    model = Model(moriarty_can_refute=True)
    await run_loop(model)

    dataset = model.orchestrator.oracle_state.cluedo_dataset
    card = dataset.get_moriarty_cards()[0]
    for _ in range(6):
        dataset.reveal_card_compatible(card, "Sherlock", "shown again")

    assert not dataset.is_game_solvable_by_elimination()
