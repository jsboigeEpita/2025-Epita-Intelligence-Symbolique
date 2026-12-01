"""A rejected extraction recording must not turn retries into cache hits."""

import asyncio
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


@pytest.mark.asyncio
async def test_concurrent_refreshes_last_completion_wins(tmp_path, monkeypatch):
    from argumentation_analysis.services.llm_cache import cached_raw_chat_completion

    monkeypatch.setenv("LLM_CACHE_DIR", str(tmp_path))
    monkeypatch.setenv("LLM_CACHE_MODE", "record")
    reset_raw_cache()
    started = asyncio.Event()
    release = asyncio.Event()
    calls = 0

    async def create(**kwargs):
        nonlocal calls
        calls += 1
        if calls == 1:
            started.set()
            await release.wait()
            return response("first-started-last-finished")
        return response("second-started-first-finished")

    client = SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=create))
    )
    request = {"model": "m", "messages": [{"role": "user", "content": "text"}]}
    try:
        slow = asyncio.create_task(
            cached_raw_chat_completion(client, cache_refresh=True, **request)
        )
        await started.wait()
        fast = await cached_raw_chat_completion(client, cache_refresh=True, **request)
        release.set()
        first = await slow
        monkeypatch.setenv("LLM_CACHE_MODE", "replay")
        replay = await cached_raw_chat_completion(client, **request)
        assert calls == 2
        assert fast.choices[0].message.content == "second-started-first-finished"
        assert first.choices[0].message.content == "first-started-last-finished"
        assert replay.choices[0].message.content == "first-started-last-finished"
    finally:
        reset_raw_cache()


@pytest.mark.asyncio
async def test_refresh_network_failure_preserves_previous_recording(
    tmp_path, monkeypatch
):
    from argumentation_analysis.services.llm_cache import cached_raw_chat_completion

    monkeypatch.setenv("LLM_CACHE_DIR", str(tmp_path))
    monkeypatch.setenv("LLM_CACHE_MODE", "record")
    reset_raw_cache()
    calls = 0

    async def create(**kwargs):
        nonlocal calls
        calls += 1
        if calls == 1:
            return response("old")
        raise RuntimeError("synthetic network failure")

    client = SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=create))
    )
    request = {"model": "m", "messages": [{"role": "user", "content": "text"}]}
    try:
        await cached_raw_chat_completion(client, **request)
        with pytest.raises(RuntimeError, match="synthetic network failure"):
            await cached_raw_chat_completion(client, cache_refresh=True, **request)
        monkeypatch.setenv("LLM_CACHE_MODE", "replay")
        assert (await cached_raw_chat_completion(client, **request)).choices[
            0
        ].message.content == "old"
        assert calls == 2
    finally:
        reset_raw_cache()


@pytest.mark.asyncio
async def test_refresh_write_failure_keeps_old_recording(tmp_path, monkeypatch, caplog):
    import argumentation_analysis.services.llm_cache as cache_module

    monkeypatch.setenv("LLM_CACHE_DIR", str(tmp_path))
    monkeypatch.setenv("LLM_CACHE_MODE", "record")
    reset_raw_cache()
    calls = 0

    async def create(**kwargs):
        nonlocal calls
        calls += 1
        return response("old" if calls == 1 else "new")

    client = SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=create))
    )
    request = {"model": "m", "messages": [{"role": "user", "content": "text"}]}
    try:
        await cache_module.cached_raw_chat_completion(client, **request)
        real_cache = cache_module.get_raw_cache()

        def fail_set(key, value):
            raise OSError("synthetic write failure")

        proxy = SimpleNamespace(get=real_cache.get, set=fail_set)
        with monkeypatch.context() as patch:
            patch.setattr(cache_module, "get_raw_cache", lambda: proxy)
            fresh = await cache_module.cached_raw_chat_completion(
                client, cache_refresh=True, **request
            )
        assert fresh.choices[0].message.content == "new"
        assert "passed through unrecorded" in caplog.text
        monkeypatch.setenv("LLM_CACHE_MODE", "replay")
        replay = await cache_module.cached_raw_chat_completion(client, **request)
        assert replay.choices[0].message.content == "old"
        assert calls == 2
    finally:
        reset_raw_cache()


@pytest.mark.asyncio
async def test_refresh_does_not_follow_a_changed_request(tmp_path, monkeypatch):
    """A refresh is about one request, not about the loop.

    Attempt 1 draws an unparseable reply under request A. Attempt 2 resends A
    and the endpoint rejects a parameter of A, so the loop drops it. Attempt 3
    is a different request, B, whose own cassette was never rejected: it must
    be served from the cache, not re-drawn and overwritten (#3755).
    """
    from argumentation_analysis.services.llm_cache import cached_raw_chat_completion

    monkeypatch.setenv("LLM_CACHE_DIR", str(tmp_path))
    monkeypatch.setenv("LLM_CACHE_MODE", "record")
    reset_raw_cache()
    request_b = {
        "model": "m",
        "messages": [
            {"role": "system", "content": "system"},
            {"role": "user", "content": "text"},
        ],
    }
    calls = []

    async def create(**kwargs):
        calls.append(kwargs)
        if "response_format" not in kwargs:
            # The first live reply for B is the committed cassette; a later
            # one is a re-draw that must never happen.
            return response(
                '{"arguments": ["cassette"]}'
                if sum("response_format" not in c for c in calls) == 1
                else '{"arguments": ["re-drawn"]}'
            )
        if len(calls) == 2:
            return response("not json")
        raise RuntimeError("response_format is not supported by this endpoint")

    client = SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=create))
    )
    try:
        await cached_raw_chat_completion(client, **request_b)
        flags = {"use_json_mode": True, "use_max_tokens": False, "last_reason": ""}
        data = await _extraction_call_one_window(
            client, "m", {}, "system", {"type": "json_object"}, "text", flags
        )
        assert data == {"arguments": ["cassette"]}
        assert len(calls) == 3
        assert flags["use_json_mode"] is False
        monkeypatch.setenv("LLM_CACHE_MODE", "replay")
        replay = await cached_raw_chat_completion(client, **request_b)
        assert replay.choices[0].message.content == '{"arguments": ["cassette"]}'
    finally:
        reset_raw_cache()
