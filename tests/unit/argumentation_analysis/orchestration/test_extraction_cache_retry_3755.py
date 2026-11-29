"""A rejected extraction recording must not turn retries into cache hits."""

from types import SimpleNamespace

import pytest
from openai.types.chat import ChatCompletion, ChatCompletionMessage
from openai.types.chat.chat_completion import Choice

from argumentation_analysis.orchestration.invoke_callables import (
    _extraction_call_one_window,
)
from argumentation_analysis.services.llm_cache import reset_raw_cache


def response(content):
    return ChatCompletion(
        id="synthetic",
        object="chat.completion",
        created=1,
        model="m",
        choices=[
            Choice(
                index=0,
                message=ChatCompletionMessage(role="assistant", content=content),
                finish_reason="stop",
            )
        ],
    )


@pytest.mark.asyncio
async def test_record_retry_replaces_same_key_and_replays_offline(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("LLM_CACHE_DIR", str(tmp_path))
    monkeypatch.setenv("LLM_CACHE_MODE", "record")
    reset_raw_cache()
    calls = []

    async def create(**kwargs):
        calls.append(kwargs)
        return response(
            "not json" if len(calls) == 1 else '{"arguments": ["synthetic"]}'
        )

    client = SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=create))
    )

    def flags():
        return {"use_json_mode": False, "use_max_tokens": False, "last_reason": ""}

    try:
        data = await _extraction_call_one_window(
            client, "m", {}, "system", None, "text", flags()
        )
        assert data == {"arguments": ["synthetic"]}
        assert len(calls) == 2
        assert calls[0] == calls[1]
        assert "cache_refresh" not in calls[0]
        monkeypatch.setenv("LLM_CACHE_MODE", "replay")
        again = await _extraction_call_one_window(
            client, "m", {}, "system", None, "text", flags()
        )
        assert again == data
        assert len(calls) == 2
    finally:
        reset_raw_cache()


@pytest.mark.asyncio
async def test_replay_ignores_refresh_after_rejected_response(tmp_path, monkeypatch):
    from argumentation_analysis.services.llm_cache import cached_raw_chat_completion

    monkeypatch.setenv("LLM_CACHE_DIR", str(tmp_path))
    monkeypatch.setenv("LLM_CACHE_MODE", "record")
    reset_raw_cache()
    calls = []

    async def create(**kwargs):
        calls.append(kwargs)
        return response("not json")

    client = SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=create))
    )
    try:
        await cached_raw_chat_completion(
            client,
            model="m",
            messages=[
                {"role": "system", "content": "system"},
                {"role": "user", "content": "text"},
            ],
        )
        monkeypatch.setenv("LLM_CACHE_MODE", "replay")
        flags = {"use_json_mode": False, "use_max_tokens": False, "last_reason": ""}
        assert (
            await _extraction_call_one_window(
                client, "m", {}, "system", None, "text", flags
            )
            is None
        )
        assert len(calls) == 1
        assert "attempt=3" in flags["last_reason"]
    finally:
        reset_raw_cache()
