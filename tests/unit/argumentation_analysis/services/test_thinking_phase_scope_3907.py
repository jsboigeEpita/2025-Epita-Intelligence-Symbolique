"""#3907 — the thinking pin applies to the phases it was measured on.

Measured (R1269, paired draws of the extraction phase alone, Haiku on the
Anthropic key): the panel's header document is classified
``non_argumentative`` in 6 draws of 6 at the endpoint default, and in 0 of
12 under ``LLM_ANTHROPIC_THINKING=disabled``. The R1224 probe chose
``disabled`` for the ACTS; the knob being run-wide, the c24 launcher carried
it to every analysis phase, and the pipeline then wrote a thesis the
document does not contain (severe, both judge families).

``LLM_ANTHROPIC_THINKING_PHASES`` names where the pin applies. These
witnesses pin:

- inside a listed phase the pin rides both funnels, exactly as before;
- inside an unlisted phase, and outside any phase, nothing is injected —
  the call is the one an unset pin makes;
- without a scope the pin stays run-wide (every cycle before the scope);
- a scope with no pin, or naming no phase, fails loud;
- a typo'd pin still fails at the FIRST call, even from an unlisted phase;
- the scope is stamped in the manifest and is one of the acting pins.

Fakes only (loopback captures, no network, no key) — zero spend.
"""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from semantic_kernel.connectors.ai.chat_completion_client_base import (
    ChatCompletionClientBase,
)
from semantic_kernel.connectors.ai.completion_usage import CompletionUsage
from semantic_kernel.contents.chat_history import ChatHistory
from semantic_kernel.contents.chat_message_content import ChatMessageContent

from argumentation_analysis.services import llm_cache
from argumentation_analysis.services.llm_cache import (
    OFF,
    CachedChatCompletion,
    anthropic_thinking_override,
    anthropic_thinking_scope,
    llm_usage_phase,
)

HAIKU = "claude-haiku-5-5"
ACTS = "act1_framing,act2_narrative,act3_conclusion"


class _CaptureSKInner(ChatCompletionClientBase):
    """SK inner capturing the settings object each call carried."""

    def __init__(self, model: str = HAIKU) -> None:
        super().__init__(service_id="cap", ai_model_id=model)
        self._captured = []

    @property
    def captured(self):
        return self._captured

    async def get_chat_message_contents(self, chat_history, settings=None, **kwargs):
        self._captured.append(settings)
        msg = ChatMessageContent(role="assistant", content="réponse")
        msg.metadata = {"usage": CompletionUsage(prompt_tokens=1, completion_tokens=1)}
        return [msg]


class _CaptureRawClient:
    """Loopback raw client capturing the kwargs each create() received."""

    def __init__(self):
        self.captured = {}
        create = AsyncMock(side_effect=self._capture)
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=create))

    async def _capture(self, **kwargs):
        self.captured.update(kwargs)
        return SimpleNamespace(
            usage=SimpleNamespace(prompt_tokens=1, completion_tokens=1),
            choices=[SimpleNamespace(message=SimpleNamespace(content="r"))],
        )


def _sk_settings():
    from semantic_kernel.connectors.ai.open_ai import (
        OpenAIChatPromptExecutionSettings,
    )

    return OpenAIChatPromptExecutionSettings()


def _run(coro):
    return asyncio.get_event_loop_policy().new_event_loop().run_until_complete(coro)


async def _raw_in(phase, client):
    from argumentation_analysis.services.llm_cache import cached_raw_chat_completion

    if phase is None:
        await cached_raw_chat_completion(client, model=HAIKU, messages=[])
        return
    with llm_usage_phase(phase):
        await cached_raw_chat_completion(client, model=HAIKU, messages=[])


async def _sk_in(phase, inner, settings):
    wrapper = CachedChatCompletion(inner=inner, mode=OFF)
    history = ChatHistory(messages=[ChatMessageContent(role="user", content="q")])
    with llm_usage_phase(phase):
        await wrapper.get_chat_message_contents(chat_history=history, settings=settings)


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    monkeypatch.setenv("LLM_CACHE_MODE", OFF)
    for var in (
        "LLM_REASONING_EFFORT",
        "LLM_ANTHROPIC_THINKING",
        "LLM_ANTHROPIC_THINKING_BUDGET",
        "LLM_ANTHROPIC_THINKING_PHASES",
    ):
        monkeypatch.delenv(var, raising=False)
    llm_cache._raw_cache = None
    yield


class TestTheScopeDecidesWhereThePinRides:
    def test_inside_a_listed_phase_the_pin_rides_the_raw_path(self, monkeypatch):
        monkeypatch.setenv("LLM_ANTHROPIC_THINKING", "disabled")
        monkeypatch.setenv("LLM_ANTHROPIC_THINKING_PHASES", ACTS)
        client = _CaptureRawClient()
        _run(_raw_in("act2_narrative", client))
        assert client.captured["extra_body"]["thinking"] == {"type": "disabled"}

    def test_inside_a_listed_phase_the_pin_rides_the_sk_path(self, monkeypatch):
        monkeypatch.setenv("LLM_ANTHROPIC_THINKING", "disabled")
        monkeypatch.setenv("LLM_ANTHROPIC_THINKING_PHASES", ACTS)
        inner = _CaptureSKInner()
        _run(_sk_in("act3_conclusion", inner, _sk_settings()))
        assert inner.captured[0].extra_body["thinking"] == {"type": "disabled"}

    def test_an_unlisted_phase_runs_at_the_endpoint_default_raw(self, monkeypatch):
        """The measured case: the extraction is not an act, so the pin chosen
        for the acts must not reach it — the request is the unset one."""
        monkeypatch.setenv("LLM_ANTHROPIC_THINKING", "disabled")
        monkeypatch.setenv("LLM_ANTHROPIC_THINKING_PHASES", ACTS)
        client = _CaptureRawClient()
        _run(_raw_in("extract", client))
        assert "thinking" not in (client.captured.get("extra_body") or {})

    def test_an_unlisted_phase_runs_at_the_endpoint_default_sk(self, monkeypatch):
        monkeypatch.setenv("LLM_ANTHROPIC_THINKING", "disabled")
        monkeypatch.setenv("LLM_ANTHROPIC_THINKING_PHASES", ACTS)
        inner = _CaptureSKInner()
        _run(_sk_in("first_reading", inner, _sk_settings()))
        assert "thinking" not in (getattr(inner.captured[0], "extra_body", None) or {})

    def test_a_call_outside_any_phase_runs_at_the_default(self, monkeypatch):
        """No phase is not a listed phase: an unattributed call is never
        pinned by a scope."""
        monkeypatch.setenv("LLM_ANTHROPIC_THINKING", "disabled")
        monkeypatch.setenv("LLM_ANTHROPIC_THINKING_PHASES", ACTS)
        client = _CaptureRawClient()
        _run(_raw_in(None, client))
        assert "thinking" not in (client.captured.get("extra_body") or {})

    def test_the_phase_is_read_per_call(self, monkeypatch):
        """Same run, two phases: one pinned, one not — the scope is a
        per-call reading, never latched by the first call."""
        monkeypatch.setenv("LLM_ANTHROPIC_THINKING", "disabled")
        monkeypatch.setenv("LLM_ANTHROPIC_THINKING_PHASES", ACTS)
        with llm_usage_phase("extract"):
            assert anthropic_thinking_override(HAIKU) is None
        with llm_usage_phase("act2_narrative"):
            assert anthropic_thinking_override(HAIKU) == {"type": "disabled"}
        with llm_usage_phase("quality"):
            assert anthropic_thinking_override(HAIKU) is None


class TestWithoutAScopeThePinStaysRunWide:
    def test_no_scope_pins_every_phase(self, monkeypatch):
        """Control: the behaviour every cycle before #3907 ran under."""
        monkeypatch.setenv("LLM_ANTHROPIC_THINKING", "disabled")
        for phase in ("extract", "act2_narrative", None):
            client = _CaptureRawClient()
            _run(_raw_in(phase, client))
            assert client.captured["extra_body"]["thinking"] == {"type": "disabled"}

    @pytest.mark.parametrize("blank", ["", "   "])
    def test_a_blank_scope_is_no_scope(self, monkeypatch, blank):
        monkeypatch.setenv("LLM_ANTHROPIC_THINKING_PHASES", blank)
        assert anthropic_thinking_scope() is None

    def test_neither_pin_nor_scope_injects_nothing(self):
        client = _CaptureRawClient()
        _run(_raw_in("act2_narrative", client))
        assert "extra_body" not in client.captured


class TestAScopeThatCommandsNothingFailsLoud:
    def test_a_scope_without_a_pin_is_refused(self, monkeypatch):
        monkeypatch.setenv("LLM_ANTHROPIC_THINKING_PHASES", ACTS)
        with llm_usage_phase("act2_narrative"):
            with pytest.raises(ValueError, match="LLM_ANTHROPIC_THINKING_PHASES"):
                anthropic_thinking_override(HAIKU)

    def test_a_scope_naming_no_phase_is_refused(self, monkeypatch):
        monkeypatch.setenv("LLM_ANTHROPIC_THINKING", "disabled")
        monkeypatch.setenv("LLM_ANTHROPIC_THINKING_PHASES", " , ,")
        with pytest.raises(ValueError, match="names no phase"):
            anthropic_thinking_override(HAIKU)

    def test_a_typo_fails_at_the_first_call_even_unlisted(self, monkeypatch):
        """Validation precedes the scope: a typo'd pin must not let the
        unlisted phases spend before a listed one discovers it."""
        monkeypatch.setenv("LLM_ANTHROPIC_THINKING", "disabeld")
        monkeypatch.setenv("LLM_ANTHROPIC_THINKING_PHASES", ACTS)
        client = SimpleNamespace(
            chat=SimpleNamespace(completions=SimpleNamespace(create=MagicMock()))
        )
        from argumentation_analysis.services.llm_cache import (
            cached_raw_chat_completion_sync,
        )

        with llm_usage_phase("extract"):
            with pytest.raises(ValueError, match="LLM_ANTHROPIC_THINKING"):
                cached_raw_chat_completion_sync(client, model=HAIKU, messages=[])
        client.chat.completions.create.assert_not_called()

    def test_a_typo_in_the_budget_fails_even_unlisted(self, monkeypatch):
        monkeypatch.setenv("LLM_ANTHROPIC_THINKING", "enabled")
        monkeypatch.setenv("LLM_ANTHROPIC_THINKING_PHASES", ACTS)
        with llm_usage_phase("extract"):
            with pytest.raises(ValueError, match="measured budget"):
                anthropic_thinking_override(HAIKU)


class TestTheScopeIsRecordedWhereThePinsAre:
    def test_the_manifest_stamps_the_scope(self, monkeypatch):
        from argumentation_analysis.evaluation.env_manifest import _probe_overrides

        monkeypatch.setattr(
            "argumentation_analysis.evaluation.env_manifest._route_state",
            lambda: {"anthropic": True},
        )
        monkeypatch.setenv("LLM_ANTHROPIC_THINKING", "disabled")
        monkeypatch.setenv("LLM_ANTHROPIC_THINKING_PHASES", ACTS)
        pinned = _probe_overrides()["pinned_overrides"]
        assert pinned["LLM_ANTHROPIC_THINKING_PHASES"] == ACTS
        assert pinned["LLM_ANTHROPIC_THINKING"] == "disabled"

    @pytest.mark.parametrize(
        "route,pin",
        [({"anthropic": True}, None), ({"anthropic": False}, "disabled")],
    )
    def test_a_scope_that_scopes_nothing_carries_its_verdict(
        self, monkeypatch, route, pin
    ):
        from argumentation_analysis.evaluation.env_manifest import _probe_overrides

        monkeypatch.setattr(
            "argumentation_analysis.evaluation.env_manifest._route_state",
            lambda: route,
        )
        if pin:
            monkeypatch.setenv("LLM_ANTHROPIC_THINKING", pin)
        monkeypatch.setenv("LLM_ANTHROPIC_THINKING_PHASES", ACTS)
        entry = _probe_overrides()["pinned_overrides"]["LLM_ANTHROPIC_THINKING_PHASES"]
        assert entry["value"] == ACTS
        assert "not applied" in entry["verdict"]

    def test_the_scope_is_an_acting_pin_recorded_by_value(self):
        from scripts.panel import act_pins

        assert "LLM_ANTHROPIC_THINKING_PHASES" in act_pins.ACTING_PINS
        env = {
            "LLM_ANTHROPIC_THINKING": "disabled",
            "LLM_ANTHROPIC_THINKING_PHASES": ACTS,
        }
        block = act_pins.record(act_pins.env_pins(env))
        assert block["pins"]["LLM_ANTHROPIC_THINKING_PHASES"] == ACTS
        unscoped = act_pins.record(
            act_pins.env_pins({"LLM_ANTHROPIC_THINKING": "disabled"})
        )
        assert unscoped["pins"]["LLM_ANTHROPIC_THINKING_PHASES"] is None
