"""#3936 DoD item 4 — every site that pins the cap answers a model that refuses its spelling.

Items 1–3 (#3947) routed the fallacy workflow. Four sites still sent the cap
and let the 400 out: the three acts of the restitution and the
counter-argument agent. Each is routed through ``call_with_cap_refusal``
here, and each has its own witness: a double that refuses ONE spelling of
the cap and answers the other, and the site reaches an answer.

The acts are driven the way #3658 drives them (``test_act_cut_and_ceiling_3658``):
a kernel standing in for ``semantic_kernel.Kernel`` at the call site, and the
act's builder replaced so the witness holds the very ``_llm`` the act wired.
The weave, its gates and its writers are not under test here.

No network, no key, no corpus: the counter call is SK's own
``OpenAIChatCompletion`` with its one method replaced.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any, Callable, Dict, List

import pytest
from semantic_kernel import Kernel
from semantic_kernel.connectors.ai.open_ai import (
    OpenAIChatCompletion,
    OpenAIChatPromptExecutionSettings,
)

import argumentation_analysis.core.llm_service as llm_service
import argumentation_analysis.orchestration.invoke_callables as ic
import argumentation_analysis.reporting.restitution.act1_framing_plugin as act1
import argumentation_analysis.reporting.restitution.act2_narrative_plugin as act2
import argumentation_analysis.reporting.restitution.act3_conclusion_plugin as act3
from argumentation_analysis.agents.core.counter_argument.counter_agent import (
    CounterArgumentAgent,
)
from argumentation_analysis.agents.core.counter_argument.definitions import (
    CounterArgumentType,
    RhetoricalStrategy,
)

# The measured refusal (08/12, #3936), verbatim in its decisive words.
REFUSAL = (
    "Error code: 400 - {'error': {'message': \"Unsupported parameter: "
    "'max_tokens' is not supported with this model. Use "
    "'max_completion_tokens' instead.\", 'param': 'max_tokens', "
    "'code': 'unsupported_parameter'}}"
)

SYNTHETIC_TEXT = (
    "Le conseil municipal affirme que la nouvelle ligne de tramway réduira "
    "les embouteillages de moitié, parce que les habitants abandonneront "
    "leur voiture dès l'ouverture."
)

ACT_REPLY = (
    "Le texte met en avant un chiffre précis : la moitié des embouteillages "
    "aurait disparu. L'argument repose sur une seule cause et sur un "
    "comportement attendu des habitants. La conclusion va donc plus loin que "
    "ce que les prémisses portent."
)

COUNTER_REPLY = "Un contre-argument synthétique, appuyé sur une source."

CAP = 8192


def _carried(settings: Any) -> Dict[str, Any]:
    """What a request carried when it left — never what its answer was."""
    return {
        "max_tokens": getattr(settings, "max_tokens", None),
        "max_completion_tokens": getattr(settings, "max_completion_tokens", None),
    }


def _assert_refused_then_answered(seen: List[Dict[str, Any]], cap: int) -> None:
    assert len(seen) == 2, seen
    assert seen[0]["max_tokens"] == cap, seen
    assert seen[0]["max_completion_tokens"] is None, seen
    assert seen[1]["max_tokens"] is None, seen
    assert seen[1]["max_completion_tokens"] == cap, seen


# ---------------------------------------------------------------------------
# the three acts
# ---------------------------------------------------------------------------


class _RefusingKernel:
    """Stands in for ``semantic_kernel.Kernel`` at the act call sites.

    Its one service refuses ``max_tokens`` and answers the other spelling —
    the measured endpoint. ``refuse_both`` is the model that refuses
    everything: the retry must stay bounded. The settings are the class the
    OpenAI chat connector hands the acts (measured, ``test_cap_refusal_3936``).
    """

    seen: List[Dict[str, Any]] = []
    refuse_both: bool = False

    def __init__(self, *args, **kwargs) -> None:
        pass

    def add_service(self, service) -> None:  # noqa: D401 - nothing to do
        pass

    def get_prompt_execution_settings_from_service_id(self, service_id):
        return OpenAIChatPromptExecutionSettings()

    async def invoke_prompt(self, **kwargs):
        _RefusingKernel.seen.append(_carried(kwargs["settings"]))
        if self.refuse_both or getattr(kwargs["settings"], "max_tokens", None):
            raise RuntimeError(REFUSAL)
        return ACT_REPLY


_RESULT = SimpleNamespace(
    narrative=ACT_REPLY,
    status="woven",
    gate_verdict=None,
    degraded={},
    degraded_reasons={},
    read_license={},
    # act1's own carriers; empty is the honest value and each invoke reads them.
    interpretive_question="",
    announced_checks=[],
    conclusion="",
)

ACTS = [
    ("act1_framing", ic._invoke_act1_framing, act1, "build_act1_framing"),
    ("act2_narrative", ic._invoke_act2_narrative, act2, "build_act2_narrative"),
    ("act3_conclusion", ic._invoke_act3_conclusion, act3, "build_act3_conclusion"),
]


def _wired_llm(
    monkeypatch, invoke, module, builder_name, *, reset: bool = True
) -> Callable:
    """Run the act once and hand back the very ``_llm`` it wired."""
    monkeypatch.setattr("semantic_kernel.Kernel", _RefusingKernel)
    monkeypatch.setattr(llm_service, "create_llm_service", lambda **_: object())
    monkeypatch.setattr(ic, "_ACT_MAX_TOKENS", CAP)
    if reset:
        _RefusingKernel.seen = []
    _RefusingKernel.refuse_both = False
    wired: List[Callable] = []

    async def builder(state, llm_callable=None):
        wired.append(llm_callable)
        return _RESULT

    monkeypatch.setattr(module, builder_name, builder)
    asyncio.run(invoke("un texte", {}))
    assert wired and wired[0] is not None, "no LLM callable was wired"
    return wired[0]


class TestTheThreeActsAnswer:
    @pytest.mark.parametrize(
        ("name", "invoke", "module", "builder"),
        [a for a in ACTS],
        ids=[a[0] for a in ACTS],
    )
    def test_an_act_whose_model_refuses_the_cap_spelling_reaches_an_answer(
        self, monkeypatch, name, invoke, module, builder
    ):
        llm = _wired_llm(monkeypatch, invoke, module, builder)

        answer = asyncio.run(llm("un prompt"))

        assert answer == ACT_REPLY, f"{name}: the refusal still reads as a mute model"
        _assert_refused_then_answered(_RefusingKernel.seen, CAP)

    @pytest.mark.parametrize(
        ("name", "invoke", "module", "builder"), ACTS, ids=[a[0] for a in ACTS]
    )
    def test_the_calls_that_follow_do_not_pay_the_refusal_again(
        self, monkeypatch, name, invoke, module, builder
    ):
        """Settings are built anew on every call: without the record, each
        call of the act would be refused once before being answered."""
        llm = _wired_llm(monkeypatch, invoke, module, builder)

        first = asyncio.run(llm("un prompt"))
        second = asyncio.run(llm("un autre prompt"))

        assert first == ACT_REPLY and second == ACT_REPLY
        # refused, answered, then answered straight away
        assert len(_RefusingKernel.seen) == 3, _RefusingKernel.seen
        assert _RefusingKernel.seen[2]["max_tokens"] is None, _RefusingKernel.seen
        assert _RefusingKernel.seen[2]["max_completion_tokens"] == CAP

    @pytest.mark.parametrize(
        ("name", "invoke", "module", "builder"), ACTS, ids=[a[0] for a in ACTS]
    )
    def test_a_model_refusing_both_spellings_is_asked_twice_no_more(
        self, monkeypatch, name, invoke, module, builder
    ):
        """Bounded: the second refusal travels to the act's own handler."""
        llm = _wired_llm(monkeypatch, invoke, module, builder)
        _RefusingKernel.refuse_both = True

        with pytest.raises(RuntimeError, match="Unsupported parameter"):
            asyncio.run(llm("un prompt"))

        assert len(_RefusingKernel.seen) == 2, _RefusingKernel.seen
        assert _RefusingKernel.seen[0]["max_tokens"] == CAP
        assert _RefusingKernel.seen[1]["max_completion_tokens"] == CAP

        # and it is not flipped back on the call that follows
        with pytest.raises(RuntimeError, match="Unsupported parameter"):
            asyncio.run(llm("un prompt"))
        assert _RefusingKernel.seen[2]["max_completion_tokens"] == CAP
        assert _RefusingKernel.seen[2]["max_tokens"] is None

    def test_the_record_is_per_act_invocation(self, monkeypatch):
        """A second invocation of the act is a second measure: it does not
        inherit the spelling the first one settled on."""
        first_llm = _wired_llm(monkeypatch, *ACTS[0][1:])
        asyncio.run(first_llm("un prompt"))
        assert len(_RefusingKernel.seen) == 2

        second_llm = _wired_llm(monkeypatch, *ACTS[0][1:], reset=False)
        asyncio.run(second_llm("un prompt"))

        seen = _RefusingKernel.seen
        assert len(seen) == 4, seen
        # the fresh record starts over, on the spelling the settings declare
        assert seen[2]["max_tokens"] == CAP, seen
        assert seen[3]["max_completion_tokens"] == CAP, seen


# ---------------------------------------------------------------------------
# the counter-argument agent
# ---------------------------------------------------------------------------


def _counter_agent_whose_model_refuses(
    monkeypatch,
) -> "tuple[CounterArgumentAgent, List[Dict[str, Any]]]":
    seen: List[Dict[str, Any]] = []
    kernel = Kernel()
    kernel.add_service(
        OpenAIChatCompletion(
            service_id="synthetic", ai_model_id="synthetic", api_key="not-a-secret"
        )
    )
    monkeypatch.setattr(ic, "_PHASE_MAX_TOKENS", CAP)

    async def refusing_completion(_service, **kwargs):
        seen.append(_carried(kwargs["settings"]))
        if getattr(kwargs["settings"], "max_tokens", None):
            raise RuntimeError(REFUSAL)
        return [SimpleNamespace(content=COUNTER_REPLY)]

    monkeypatch.setattr(
        OpenAIChatCompletion, "get_chat_message_contents", refusing_completion
    )
    return CounterArgumentAgent(kernel=kernel), seen


async def _generate(agent: CounterArgumentAgent) -> str:
    argument = agent.parser.parse_argument(SYNTHETIC_TEXT)
    vulnerabilities = agent.parser.identify_vulnerabilities(argument)
    return await agent._generate_via_kernel(
        argument,
        vulnerabilities,
        CounterArgumentType.DIRECT_REFUTATION,
        RhetoricalStrategy.SOCRATIC_QUESTIONING,
    )


class TestTheCounterArgumentAnswers:
    async def test_a_counter_call_whose_model_refuses_the_cap_spelling_reaches_the_model(
        self, monkeypatch
    ):
        agent, seen = _counter_agent_whose_model_refuses(monkeypatch)

        content = await _generate(agent)

        assert content == COUNTER_REPLY
        _assert_refused_then_answered(seen, CAP)

    async def test_the_whole_generation_no_longer_falls_back_to_the_template(
        self, monkeypatch
    ):
        """Before the routing, ``_generate_content`` caught the 400 and the
        counter-argument silently read as a template."""
        agent, seen = _counter_agent_whose_model_refuses(monkeypatch)

        result = await agent.generate_counter_argument(SYNTHETIC_TEXT)

        assert result["counter_argument"].counter_content == COUNTER_REPLY
        _assert_refused_then_answered(seen, CAP)

    async def test_the_next_counter_call_starts_on_the_settled_spelling(
        self, monkeypatch
    ):
        agent, seen = _counter_agent_whose_model_refuses(monkeypatch)

        await _generate(agent)
        await _generate(agent)

        # refused, answered, then answered straight away: the agent remembers
        assert len(seen) == 3, seen
        assert seen[2]["max_tokens"] is None, seen
        assert seen[2]["max_completion_tokens"] == CAP

    async def test_a_second_refusal_travels_to_the_callers_own_handler(
        self, monkeypatch
    ):
        agent, seen = _counter_agent_whose_model_refuses(monkeypatch)

        async def refuse_both(_service, **kwargs):
            seen.append(_carried(kwargs["settings"]))
            raise RuntimeError(REFUSAL)

        monkeypatch.setattr(
            OpenAIChatCompletion, "get_chat_message_contents", refuse_both
        )

        with pytest.raises(RuntimeError, match="Unsupported parameter"):
            await _generate(agent)
        assert len(seen) == 2, seen
        assert seen[0]["max_tokens"] == CAP
        assert seen[1]["max_completion_tokens"] == CAP
