# -*- coding: utf-8 -*-
"""
#4486 — the number of turns a phase asks for is the number of turns it gets.

``_run_phase`` builds the real ``AgentGroupChat`` of Semantic Kernel and
counts the answers the chat yields. The loop of the library runs
``for _ in range(self.termination_strategy.maximum_iterations)`` and, given no
strategy, the default is **five** (semantic-kernel 1.44.0,
``agents/group_chat/agent_group_chat.py``). So a phase that asked for seven or
ten turns got five, and our own ``turn >= max_turns`` exit was never reached
above five: the limit we passed had an effect only below five.

The tests here run the real ``AgentGroupChat`` with real ``ChatCompletionAgent``
s that answer through a chat service without a model. No double replaces the
loop of the library, and no model is called.
"""

import ast
from pathlib import Path

import pytest
from semantic_kernel.agents import ChatCompletionAgent
from semantic_kernel.connectors.ai.chat_completion_client_base import (
    ChatCompletionClientBase,
)
from semantic_kernel.contents.chat_message_content import ChatMessageContent
from semantic_kernel.kernel import Kernel

from argumentation_analysis.orchestration.analysis_runner_v2 import AnalysisRunnerV2
from argumentation_analysis.orchestration.conversational_executor import (
    GroupChatTurnStrategy,
)
from argumentation_analysis.orchestration.conversational_orchestrator import _run_phase
from tests.support.tree_walk import iter_tracked_files

PROJECT_ROOT = Path(__file__).resolve().parents[4]
PROD_ROOT = PROJECT_ROOT / "argumentation_analysis"

# Long enough not to read as stagnation: the convergence check ends a phase
# whose last two answers are empty or shorter than ten characters.
_ANSWER = "An answer of a comfortable length, which says nothing in particular."

# The three places that build a group chat (read from the source by the guard
# below; a fourth one must be declared there too).
_GROUP_CHAT_SITES = (
    "orchestration/conversational_orchestrator.py",
    "orchestration/analysis_runner_v2.py",
    "orchestration/conversational_executor.py",
)


class _AnsweringChat(ChatCompletionClientBase):
    """Answers every request with a counted line of text. No model is called."""

    calls: int = 0
    answer: str = _ANSWER

    async def _inner_get_chat_message_contents(self, chat_history, settings):
        self.calls += 1
        return [
            ChatMessageContent(
                role="assistant",
                content=f"{self.answer} {self.calls}",
                ai_model_id=self.ai_model_id,
            )
        ]


def _room(names=("Speaker",), answer=_ANSWER):
    """A chat service and the agents that answer through it."""
    service = _AnsweringChat(ai_model_id="fake-4486", service_id="fake", answer=answer)
    kernel = Kernel()
    kernel.add_service(service)
    agents = [
        ChatCompletionAgent(
            service=service,
            kernel=kernel,
            name=name,
            instructions="Answer in one sentence.",
        )
        for name in names
    ]
    return service, agents


def _turns(messages):
    """The turn numbers of the chat's own answers.

    A re-prompt inside a turn carries the turn it belongs to, and the summary
    of the growth validation carries none: neither is a turn of the phase.
    """
    return [m["turn"] for m in messages if "turn" in m and "re_prompt" not in m]


class TestThePhaseGetsTheTurnsItAsks:
    async def test_ten_turns_asked_ten_answers_given(self):
        """The synthesis phase asks ten turns; it gets ten."""
        service, agents = _room()
        messages = await _run_phase(
            agents,
            "Analyse this text.",
            max_turns=10,
            phase_name="Synthesis & Debate",
        )
        assert _turns(messages) == list(range(1, 11)), messages
        assert service.calls == 10

    async def test_three_turns_asked_three_answers_given(self):
        """A limit below the default of the library is honoured as well."""
        service, agents = _room()
        messages = await _run_phase(
            agents,
            "Analyse this text.",
            max_turns=3,
            phase_name="Synthesis & Debate",
        )
        assert _turns(messages) == [1, 2, 3], messages
        assert service.calls == 3

    async def test_a_phase_that_converges_stops_early(self):
        """The limit is a ceiling, not a target: a phase whose answers stagnate
        stops on the third one."""
        service, agents = _room(answer="ok")
        messages = await _run_phase(
            agents,
            "Analyse this text.",
            max_turns=10,
            phase_name="Synthesis & Debate",
        )
        assert _turns(messages) == [1, 2, 3], messages
        assert service.calls == 3

    async def test_a_re_prompt_inside_a_turn_is_not_a_turn(self):
        """The re-prompt of the growth validation is another request to the
        agent that spoke; it does not advance the turn, and it does not
        shorten the phase."""
        service, agents = _room(names=("ProjectManager", "ExtractAgent"))
        messages = await _run_phase(
            agents,
            "Analyse this text.",
            max_turns=10,
            phase_name="Extraction & Detection",
            enable_growth_validation=True,
            growth_re_prompt_limit=2,
        )
        assert _turns(messages) == list(range(1, 11)), messages
        re_prompts = [m for m in messages if "re_prompt" in m]
        # Two per turn, and none on the last turn: the phase leaves there.
        assert len(re_prompts) == 18, re_prompts
        assert {m["turn"] for m in re_prompts} == set(range(1, 10))
        assert service.calls == 10 + 18
        summary = [m for m in messages if m.get("type") == "growth_validation"]
        assert [s["re_prompt_count"] for s in summary] == [18], summary


class TestTheOtherGroupChats:
    async def test_the_turn_strategy_applies_the_limit_it_declares(self):
        """``GroupChatTurnStrategy`` declares 25 iterations; the chat it builds
        used to run the library's default of five."""
        service, agents = _room(names=("One", "Two"))
        strategy = GroupChatTurnStrategy(agents=agents, maximum_iterations=7)
        messages = await strategy._run_sk_native("Start", {})
        assert len(messages) == 7, messages
        assert service.calls == 7

    async def test_the_v2_runner_applies_the_limit_it_declares(self):
        """``AnalysisRunnerV2`` asks five turns today; the limit it declares
        must be the limit the chat applies."""
        service, agents = _room(names=("One", "Two"))
        runner = AnalysisRunnerV2()
        runner.agents = {agent.name: agent for agent in agents}
        runner.chat_history.add_user_message("Start")
        await runner._execute_conversation_phase("phase_1", ["One", "Two"], max_turns=7)
        assert runner.tour_counter == 7
        assert service.calls == 7


def _group_chat_calls():
    """``module -> the keyword names of each call`` for every call that builds
    the library's ``AgentGroupChat``, read from the tracked sources.

    The compatibility class of ``cluedo_extended_orchestrator`` carries the
    same name but is no group chat: it asks each of its agents once, in
    sequence, and has no loop to bound.
    """
    sites = {}
    for py in sorted(iter_tracked_files(PROD_ROOT)):
        tree = ast.parse(py.read_text(encoding="utf-8-sig"), filename=str(py))
        rel = py.relative_to(PROD_ROOT).as_posix()
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            if not (
                (isinstance(func, ast.Name) and func.id == "AgentGroupChat")
                or (isinstance(func, ast.Attribute) and func.attr == "AgentGroupChat")
            ):
                continue
            sites.setdefault(rel, []).append({kw.arg for kw in node.keywords})
    return sites


class TestNoGroupChatIsBuiltWithoutALimit:
    """The limit travels on the termination strategy: the loop of the library
    is ``range(maximum_iterations)``, so a chat built without one runs its
    default of five whatever the caller asked."""

    @pytest.mark.parametrize("module", _GROUP_CHAT_SITES)
    def test_the_site_of_the_issue_passes_the_limit(self, module):
        sites = _group_chat_calls()
        assert module in sites, sorted(sites)
        for keywords in sites[module]:
            assert (
                "termination_strategy" in keywords
            ), f"{module}: a group chat is built without a limit: {sorted(keywords)}"

    def test_no_other_group_chat_is_built_without_a_limit(self):
        sites = _group_chat_calls()
        assert (
            sites
        ), "the census read nothing: the three sites of the issue are not found"
        for module, keywords_list in sites.items():
            for keywords in keywords_list:
                assert (
                    "termination_strategy" in keywords
                ), f"{module}: a group chat is built without a limit: {sorted(keywords)}"
