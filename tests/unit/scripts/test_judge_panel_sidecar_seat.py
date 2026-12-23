"""The judge names its seat to the loopback sidecar, and to no provider.

The claudish lane measured on 06/12 that 24 judge requests sent through the
seat's sidecar (``127.0.0.1:3002``) reached the hub with no
``X-Claudish-Machine`` header, so the hub could not attribute them to a seat.

It measured two more on 19/12. The hub's usage registry showed the workspace
empty, because the seat alone was named. And the judge's 600 requests of the
day read 11.0 M input tokens uncached, with cache reads at 18 %: the hub
keeps a request's prompt-cache affinity for the backend only when the request
carries a session id.

No network: the HTTP client is a recording double.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import socket
import sys
from pathlib import Path
from typing import Any, Dict, List

import httpx
import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO_ROOT))

from scripts.dataset import judge_panel as jp  # noqa: E402
from tests.unit.scripts.test_judge_panel_failover_3852 import (  # noqa: E402
    _chat_body,
    _Client,
    _Response,
)
from tests.unit.scripts.test_judge_stream_3942 import (  # noqa: E402
    _StreamContext,
    _StreamResponse,
    _measured_stream,
)

#: Two synthetic documents — nothing here comes from the corpus.
_DOCUMENT = "The council met on Monday and voted the budget down."
_OTHER_DOCUMENT = "The council met on Tuesday and postponed the vote."


def _sent_headers(monkeypatch: pytest.MonkeyPatch, endpoint: Dict[str, Any]):
    sent: List[Dict[str, str]] = []

    class _Recording(_Client):
        async def post(self, url, json=None, headers=None):
            sent.append(dict(headers or {}))
            return _Response(_chat_body("deepseek-v4-pro"))

    monkeypatch.setattr(httpx, "AsyncClient", _Recording)
    asyncio.run(jp.call_judge(endpoint, "a prompt"))
    return sent[0]


def _sent_payload(
    monkeypatch: pytest.MonkeyPatch,
    endpoint: Dict[str, Any],
    prompt: str = "a prompt",
) -> Dict[str, Any]:
    """The request body ``call_judge`` posted on the plain wire."""
    sent: List[Dict[str, Any]] = []

    class _Recording(_Client):
        async def post(self, url, json=None, headers=None):
            sent.append(dict(json or {}))
            return _Response(_chat_body("deepseek-v4-pro"))

    monkeypatch.setattr(httpx, "AsyncClient", _Recording)
    asyncio.run(jp.call_judge(endpoint, prompt))
    return sent[0]


class _StreamedWire:
    """The streamed wire (#3942): records the request, answers a finished stream."""

    streamed: List[Dict[str, Any]] = []

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        pass

    async def __aenter__(self) -> "_StreamedWire":
        return self

    async def __aexit__(self, *exc: Any) -> bool:
        return False

    def stream(self, method, url, json=None, headers=None) -> "_StreamContext":
        _StreamedWire.streamed.append(dict(json or {}))
        finished = _measured_stream("deepseek-v4-pro", "A.")
        return _StreamContext(_StreamResponse(finished))


def _streamed_payload(
    monkeypatch: pytest.MonkeyPatch,
    endpoint: Dict[str, Any],
    prompt: str = "a prompt",
) -> Dict[str, Any]:
    """The request body ``call_judge`` sent over a stream."""
    _StreamedWire.streamed = []
    monkeypatch.setattr(httpx, "AsyncClient", _StreamedWire)
    record = asyncio.run(jp.call_judge(endpoint, prompt))
    assert record["status_code"] == 200
    return _StreamedWire.streamed[0]


def _endpoint(base_url: str, family: str = "deepseek") -> Dict[str, Any]:
    return {
        "family": family,
        "base_url": base_url,
        "model_id": "deepseek-v4-pro",
        "api_key": "not-a-key",
    }


def test_the_sidecar_call_names_the_declared_seat(monkeypatch) -> None:
    monkeypatch.setenv(jp.CLAUDISH_MACHINE_ENV, "MyIA-Seat-01")
    headers = _sent_headers(monkeypatch, _endpoint("http://127.0.0.1:3002/v1"))
    assert headers[jp.CLAUDISH_MACHINE_HEADER] == "myia-seat-01"


def test_without_a_declared_seat_the_hostname_names_it(monkeypatch) -> None:
    monkeypatch.delenv(jp.CLAUDISH_MACHINE_ENV, raising=False)
    monkeypatch.setattr(socket, "gethostname", lambda: "MyIA-Host-02")
    headers = _sent_headers(monkeypatch, _endpoint("http://localhost:3002/v1"))
    assert headers[jp.CLAUDISH_MACHINE_HEADER] == "myia-host-02"


def test_a_provider_route_gets_no_seat_name(monkeypatch) -> None:
    monkeypatch.setenv(jp.CLAUDISH_MACHINE_ENV, "myia-seat-01")
    headers = _sent_headers(monkeypatch, _endpoint("https://example.invalid/v1"))
    assert jp.CLAUDISH_MACHINE_HEADER not in headers
    assert headers["Authorization"] == "Bearer not-a-key"


# --- the workspace, named beside the seat -----------------------------------


def test_the_sidecar_call_names_the_declared_workspace(monkeypatch) -> None:
    monkeypatch.setenv(jp.CLAUDISH_WORKSPACE_ENV, "  Workspace-01  ")
    headers = _sent_headers(monkeypatch, _endpoint("http://127.0.0.1:3002/v1"))
    assert headers[jp.CLAUDISH_WORKSPACE_HEADER] == "Workspace-01"
    assert jp.CLAUDISH_MACHINE_HEADER in headers


def test_without_a_declared_workspace_the_checkout_names_it(
    monkeypatch, tmp_path
) -> None:
    monkeypatch.delenv(jp.CLAUDISH_WORKSPACE_ENV, raising=False)
    from argumentation_analysis.core.utils import network_utils

    monkeypatch.setattr(
        network_utils,
        "__file__",
        str(
            tmp_path
            / "Workspace-02"
            / "argumentation_analysis"
            / "core"
            / "utils"
            / "network_utils.py"
        ),
    )
    headers = _sent_headers(monkeypatch, _endpoint("http://localhost:3002/v1"))
    assert headers[jp.CLAUDISH_WORKSPACE_HEADER] == "Workspace-02"


def test_in_a_checkout_the_workspace_is_the_root_directory_name(monkeypatch) -> None:
    monkeypatch.delenv(jp.CLAUDISH_WORKSPACE_ENV, raising=False)
    headers = _sent_headers(monkeypatch, _endpoint("http://localhost:3002/v1"))
    assert headers[jp.CLAUDISH_WORKSPACE_HEADER] == REPO_ROOT.name


def test_a_provider_route_gets_no_workspace_name(monkeypatch) -> None:
    monkeypatch.setenv(jp.CLAUDISH_WORKSPACE_ENV, "workspace-01")
    headers = _sent_headers(monkeypatch, _endpoint("https://example.invalid/v1"))
    assert jp.CLAUDISH_WORKSPACE_HEADER not in headers
    assert headers["Authorization"] == "Bearer not-a-key"


@pytest.mark.parametrize(
    "route_url, expected",
    [
        ("http://127.0.0.1:3002/v1", True),
        ("http://[::1]:3002/v1", True),
        ("http://LOCALHOST:3002", True),
        ("https://api.anthropic.com/v1", False),
        ("https://openrouter.ai/api/v1", False),
        ("", False),
    ],
)
def test_only_a_loopback_route_is_named(monkeypatch, route_url, expected) -> None:
    monkeypatch.setenv(jp.CLAUDISH_MACHINE_ENV, "myia-seat-01")
    monkeypatch.setenv(jp.CLAUDISH_WORKSPACE_ENV, "workspace-01")
    headers = jp.sidecar_headers(route_url)
    named = {jp.CLAUDISH_MACHINE_HEADER, jp.CLAUDISH_WORKSPACE_HEADER}
    assert set(headers) == (named if expected else set())
    if expected:
        assert headers[jp.CLAUDISH_MACHINE_HEADER] == "myia-seat-01"
        assert headers[jp.CLAUDISH_WORKSPACE_HEADER] == "workspace-01"


@pytest.mark.parametrize(
    "url, named",
    [("http://127.0.0.1:3002/v1", True), ("https://example.invalid/v1", False)],
)
def test_shared_client_only_names_loopback(monkeypatch, url, named):
    import openai
    from argumentation_analysis.core.utils.network_utils import (
        build_async_openai_client,
    )

    received = {}

    def fake_client(**kwargs):
        received.update(kwargs)
        return kwargs

    monkeypatch.setattr(openai, "AsyncOpenAI", fake_client)
    monkeypatch.setenv(jp.CLAUDISH_MACHINE_ENV, "test-seat")
    monkeypatch.setenv(jp.CLAUDISH_WORKSPACE_ENV, "test-workspace")
    client = build_async_openai_client(base_url=url, api_key="synthetic")
    headers = received.get("default_headers", {})
    assert ("X-Claudish-Machine" in headers) == named
    assert ("X-Claudish-Workspace" in headers) == named
    if named:
        assert headers["X-Claudish-Machine"] == "test-seat"
        assert headers["X-Claudish-Workspace"] == "test-workspace"
    asyncio.run(client["http_client"].aclose())


# --- the session id: one per document, opaque --------------------------------


def test_two_prompts_on_one_document_share_a_session_id() -> None:
    first = jp.build_judge_prompt("a first reading", "a second reading", _DOCUMENT)
    again = jp.build_judge_prompt("another reading", "one more", _DOCUMENT)
    assert jp.judge_session_id(first) == jp.judge_session_id(again)


def test_two_documents_do_not_share_a_session_id() -> None:
    one = jp.build_judge_prompt("a reading", "another", _DOCUMENT)
    two = jp.build_judge_prompt("a reading", "another", _OTHER_DOCUMENT)
    assert jp.judge_session_id(one) != jp.judge_session_id(two)


def test_the_session_id_is_opaque() -> None:
    prompt = jp.build_judge_prompt("a reading", "another", _DOCUMENT)
    session_id = jp.judge_session_id(prompt)
    digest = session_id.removeprefix("judge-")
    assert len(digest) == 16
    assert all(char in "0123456789abcdef" for char in digest)
    assert "council" not in session_id


def test_the_document_is_what_follows_the_last_marker() -> None:
    """A document that carries the marker itself: its tail is the block."""
    inside = _DOCUMENT + "\n## Document\n" + _OTHER_DOCUMENT
    prompt = jp.build_judge_prompt("a reading", "another", inside)
    assert jp.judge_session_id(prompt) == jp.judge_session_id(
        "anything before\n## Document\n" + _OTHER_DOCUMENT + "\n>>>\n"
    )


def test_a_prompt_without_the_marker_is_hashed_whole() -> None:
    prompt = "no document marker in this prompt"
    expected = "judge-" + hashlib.sha256(prompt.encode("utf-8")).hexdigest()[:16]
    assert jp.judge_session_id(prompt) == expected


# --- the request: a session id on the sidecar route, today's bytes elsewhere

#: The keys of today's OpenAI-compatible request body, nothing more.
_TODAY = {"model", "messages", "max_completion_tokens"}
#: The prompt every "same session id" witness below sends.
_WITNESS_PROMPT = jp.build_judge_prompt("a reading", "another", _DOCUMENT)
#: ``metadata.user_id`` as the sidecar route must carry it: a JSON string.
_USER_ID = json.dumps({"session_id": jp.judge_session_id(_WITNESS_PROMPT)})


def test_the_sidecar_call_carries_the_session_id_as_a_json_string(monkeypatch) -> None:
    payload = _sent_payload(
        monkeypatch, _endpoint("http://127.0.0.1:3002/v1"), _WITNESS_PROMPT
    )
    assert set(payload) == _TODAY | {"metadata"}
    assert payload["messages"] == [{"role": "user", "content": _WITNESS_PROMPT}]
    assert payload["metadata"] == {"user_id": _USER_ID}
    assert isinstance(payload["metadata"]["user_id"], str)
    assert json.loads(payload["metadata"]["user_id"]) == {
        "session_id": jp.judge_session_id(_WITNESS_PROMPT)
    }


def test_a_provider_route_sends_todays_bytes(monkeypatch) -> None:
    payload = _sent_payload(monkeypatch, _endpoint("https://example.invalid/v1"))
    assert "metadata" not in payload
    assert set(payload) == _TODAY


def test_the_anthropic_family_sends_todays_bytes_on_the_sidecar(monkeypatch) -> None:
    payload = _sent_payload(
        monkeypatch, _endpoint("http://127.0.0.1:3002/v1", family="anthropic")
    )
    assert "metadata" not in payload
    assert set(payload) == {"model", "max_tokens", "messages"}


def test_a_streamed_sidecar_call_carries_the_same_session_id(monkeypatch) -> None:
    endpoint = dict(_endpoint("http://127.0.0.1:3002/v1"), stream=True)
    payload = _streamed_payload(monkeypatch, endpoint, _WITNESS_PROMPT)
    assert payload["stream"] is True
    assert payload["metadata"] == {"user_id": _USER_ID}


def test_a_streamed_provider_call_sends_todays_bytes(monkeypatch) -> None:
    endpoint = dict(_endpoint("https://example.invalid/v1"), stream=True)
    payload = _streamed_payload(monkeypatch, endpoint)
    assert "metadata" not in payload
    assert set(payload) == _TODAY | {"stream", "stream_options"}
