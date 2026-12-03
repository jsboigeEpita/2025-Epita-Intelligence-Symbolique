"""#3718 — a cap carried in ``extension_data`` is part of the SK cassette key.

#3685 taught ``_serialize_settings`` to read ``max_completion_tokens``, but only
as a declared attribute. SK's kernel converts a site's settings to
``OpenAIChatPromptExecutionSettings`` before the wrapper keys them, and on that
class the cap is a declared field — so the production sites were covered. Base
class settings handed straight to the wrapper skip that conversion: the cap
stays in ``extension_data``, ``getattr`` reads ``None``, and the key is the
uncapped key — the #3685 collision returns with no signal.

The witnesses pin both sides: a base-class cap changes the key (born red on
``main``), and the Chat subclass keeps the key it had (#3685's cassettes stay
valid). The wrapper witness drives the real record/replay path on a tmp
diskcache. Fakes only — no network, no key, zero spend.
"""

import asyncio

import pytest
from semantic_kernel.connectors.ai.chat_completion_client_base import (
    ChatCompletionClientBase,
)
from semantic_kernel.connectors.ai.open_ai import (
    OpenAIChatPromptExecutionSettings,
    OpenAIPromptExecutionSettings,
)
from semantic_kernel.contents.chat_history import ChatHistory
from semantic_kernel.contents.chat_message_content import ChatMessageContent

from argumentation_analysis.services.llm_cache import (
    LLMCacheMiss,
    OFF,
    RECORD,
    REPLAY,
    CachedChatCompletion,
    _serialize_settings,
    compute_cache_key,
)

FIELD = "max_completion_tokens"
CAP = 2000
SERVICE_ID = "chat_completion"


def _base(**overrides):
    """The settings a new site might hand-build: the base class, cap in
    ``extension_data`` — exactly the shape the kernel conversion skips."""
    return OpenAIPromptExecutionSettings(**overrides)


def _chat(**overrides):
    """The settings #3685 measured on the production chain: the cap is a
    declared field."""
    return OpenAIChatPromptExecutionSettings(**overrides)


def _history() -> ChatHistory:
    return ChatHistory(messages=[ChatMessageContent(role="user", content="q")])


class _CaptureInner(ChatCompletionClientBase):
    def __init__(self) -> None:
        super().__init__(service_id=SERVICE_ID, ai_model_id="loopback-model")

    async def get_chat_message_contents(self, chat_history, settings=None, **kwargs):
        return [ChatMessageContent(role="assistant", content="réponse")]


def _call(cache_dir, mode, settings):
    async def run() -> list:
        wrapper = CachedChatCompletion(
            inner=_CaptureInner(), cache_dir=cache_dir, mode=mode
        )
        try:
            return await wrapper.get_chat_message_contents(
                chat_history=_history(), settings=settings
            )
        finally:
            wrapper.close()

    return asyncio.run(run())


@pytest.fixture(autouse=True)
def _off(monkeypatch):
    monkeypatch.setenv("LLM_CACHE_MODE", OFF)
    from argumentation_analysis.services import llm_cache

    llm_cache._raw_cache = None
    for name in (
        llm_cache._REASONING_EFFORT_ENV,
        llm_cache._ANTHROPIC_THINKING_ENV,
        llm_cache._ENABLE_THINKING_ENV,
    ):
        monkeypatch.delenv(name, raising=False)
    yield llm_cache


class TestACapInExtensionData:
    def test_the_base_class_keeps_the_cap_in_extension_data(self):
        """The premise, measured: on the base class the cap is not a declared
        attribute, so only ``extension_data`` carries it."""
        settings = _base(**{FIELD: CAP})
        assert settings.extension_data[FIELD] == CAP
        assert getattr(settings, FIELD, None) is None

    def test_the_key_reads_a_cap_carried_in_extension_data(self):
        """Born red on ``main``: the capped and the uncapped base-class call
        shared one key, so one cassette answered both."""
        capped = compute_cache_key(_history(), _base(**{FIELD: CAP}))
        uncapped = compute_cache_key(_history(), _base())
        assert capped != uncapped

    def test_the_settings_block_names_the_cap(self):
        assert _serialize_settings(_base(**{FIELD: CAP}))[FIELD] == CAP

    def test_the_chat_subclass_key_is_unchanged(self):
        """Key-neutral: the Cap the kernel declares and the same cap carried in
        ``extension_data`` are one request, so they key identically — and the
        #3685 cassettes keep their keys."""
        assert _serialize_settings(_base(**{FIELD: CAP})) == _serialize_settings(
            _chat(**{FIELD: CAP})
        )
        assert compute_cache_key(
            _history(), _base(**{FIELD: CAP})
        ) == compute_cache_key(_history(), _chat(**{FIELD: CAP}))

    def test_the_wrapper_keys_a_capped_base_class_call_apart(self, tmp_path):
        """The real record/replay path: a base-class cap recorded, then replayed
        uncapped, must miss — as it does for the Chat subclass since #3685."""
        _call(tmp_path, RECORD, _base(**{FIELD: CAP}))
        _call(tmp_path, REPLAY, _base(**{FIELD: CAP}))
        with pytest.raises(LLMCacheMiss):
            _call(tmp_path, REPLAY, _base())
