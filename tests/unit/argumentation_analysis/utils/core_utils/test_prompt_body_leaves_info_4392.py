"""#4392 — the body of a prompt leaves the INFO level.

Measured on 01/01, on a run of the web app's report page served by the local
model only: the API server's log grew to 2.4 MB for 130 model calls, because
``LoggingHttpTransport`` wrote every request out in full at INFO — the
analysed text included — with no flag to stop it.

What these tests hold:

- at INFO, a real request through the production chain writes the request
  line, the method, the address and the status, and no body;
- a marked probe — the text a visitor submits — is in no INFO record;
- at DEBUG the body is written: the path a diagnosis needs stays;
- the key of the request is in no record, at any level;
- what reaches the wire is the same at both levels.

The wire is an ``httpx.MockTransport`` put where the chain takes
``httpx.AsyncHTTPTransport``; the chain is the one ``create_llm_service``
hands to the SDK, and its resilient twin.
"""

import json
import logging
from typing import Any, Callable, Dict, List

import httpx
import pytest

from argumentation_analysis.core.utils import network_utils
from argumentation_analysis.core.utils.network_utils import network_breaker

LOGGER = "argumentation_analysis.core.utils.network_utils"
_COMPLETIONS_URL = "http://127.0.0.1:3912/v1/chat/completions"
#: The text a visitor submits, as a prompt carries it.
_PROBE = "PROBE-4392-le-texte-du-visiteur"
_KEY = "sk-probe-4392-never-in-a-log-line"
_REQUEST_LINE = "--- RAW HTTP REQUEST (LLM Service) ---"
_RESPONSE_LINE = "--- RAW HTTP RESPONSE (LLM Service) ---"

#: The two builders whose transport chain carries the logging layer.
_BUILDERS: Dict[str, Callable[[], httpx.AsyncClient]] = {
    "sdk_facing": network_utils.get_sdk_facing_async_client,
    "resilient": network_utils.get_resilient_async_client,
}


@pytest.fixture(autouse=True)
def _reset_breaker():
    network_breaker.close()
    yield
    network_breaker.close()


def _payload() -> Dict[str, Any]:
    return {
        "model": "m",
        "messages": [
            {"role": "system", "content": "Tu analyses un argument."},
            {"role": "user", "content": f"Analyse ceci : {_PROBE}."},
        ],
    }


async def _call(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    builder: Callable[[], httpx.AsyncClient],
    level: int,
    content: bytes = None,
) -> List[httpx.Request]:
    """One request through the chain, at the level asked; returns what the wire saw."""
    seen: List[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            200,
            json={
                "id": "chatcmpl-probe",
                "object": "chat.completion",
                "created": 0,
                "model": "m",
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": "lu"},
                        "finish_reason": "stop",
                    }
                ],
            },
        )

    monkeypatch.setattr(
        httpx,
        "AsyncHTTPTransport",
        lambda *args, **kwargs: httpx.MockTransport(handle),
    )
    client = builder()
    try:
        with caplog.at_level(level, logger=LOGGER):
            if content is None:
                response = await client.post(
                    _COMPLETIONS_URL,
                    json=_payload(),
                    headers={"Authorization": f"Bearer {_KEY}"},
                )
            else:
                response = await client.post(
                    _COMPLETIONS_URL,
                    content=content,
                    headers={"Content-Type": "application/octet-stream"},
                )
    finally:
        await client.aclose()
    assert response.status_code == 200
    assert len(seen) == 1
    return seen


def _lines(caplog: pytest.LogCaptureFixture) -> List[str]:
    """The lines the module's logger wrote, in order."""
    return [record.getMessage() for record in caplog.records if record.name == LOGGER]


@pytest.mark.parametrize("builder", sorted(_BUILDERS))
async def test_at_info_the_line_the_address_and_the_status_are_written(
    monkeypatch, caplog, builder
):
    """INFO keeps what carries no content: the operational part of the log."""
    await _call(monkeypatch, caplog, _BUILDERS[builder], logging.INFO)

    lines = _lines(caplog)
    assert _REQUEST_LINE in lines
    assert f"  Method: POST" in lines
    assert f"  URL: {_COMPLETIONS_URL}" in lines
    assert _RESPONSE_LINE in lines
    assert "  Status Code: 200" in lines


@pytest.mark.parametrize("builder", sorted(_BUILDERS))
async def test_at_info_no_body_is_written(monkeypatch, caplog, builder):
    """The negative, on a real request: the body's line is not there."""
    await _call(monkeypatch, caplog, _BUILDERS[builder], logging.INFO)

    lines = _lines(caplog)
    assert lines, "the transport wrote nothing: level not measured"
    assert not [line for line in lines if "Body (JSON):" in line]
    assert not [line for line in lines if line.strip().startswith("Body:")]


@pytest.mark.parametrize("builder", sorted(_BUILDERS))
async def test_at_info_the_submitted_text_is_in_no_line(monkeypatch, caplog, builder):
    """The visitor's text, as a prompt carries it, stays out of the INFO log."""
    await _call(monkeypatch, caplog, _BUILDERS[builder], logging.INFO)

    lines = _lines(caplog)
    assert lines, "the transport wrote nothing: level not measured"
    assert not [line for line in lines if _PROBE in line]
    assert not [line for line in lines if "Tu analyses un argument" in line]


@pytest.mark.parametrize("builder", sorted(_BUILDERS))
async def test_at_debug_the_body_is_written_whole(monkeypatch, caplog, builder):
    """The debug path stays: the body is the evidence a diagnosis looks for."""
    await _call(monkeypatch, caplog, _BUILDERS[builder], logging.DEBUG)

    lines = _lines(caplog)
    bodies = [line for line in lines if "Body (JSON):" in line]
    assert len(bodies) == 1
    assert _PROBE in bodies[0]
    # The same JSON, pretty-printed: what left, not a summary of it.
    written = json.loads(bodies[0].split("Body (JSON):", 1)[1])
    assert written == _payload()


@pytest.mark.parametrize("builder", sorted(_BUILDERS))
@pytest.mark.parametrize("level", [logging.INFO, logging.DEBUG])
async def test_the_key_is_in_no_line_whatever_the_level(
    monkeypatch, caplog, builder, level
):
    """Unchanged rule: no key, key fingerprint or credential in a logged line."""
    await _call(monkeypatch, caplog, _BUILDERS[builder], level)

    lines = _lines(caplog)
    assert lines, "the transport wrote nothing: level not measured"
    assert not [line for line in lines if _KEY in line]
    assert not [line for line in lines if "Authorization" in line]


@pytest.mark.parametrize("builder", sorted(_BUILDERS))
@pytest.mark.parametrize("level", [logging.INFO, logging.DEBUG])
async def test_what_reaches_the_wire_does_not_depend_on_the_level(
    monkeypatch, caplog, builder, level
):
    """The log level moves a line, never a byte of the request."""
    seen = await _call(monkeypatch, caplog, _BUILDERS[builder], level)

    assert json.loads(seen[0].content) == _payload()
    assert seen[0].headers["Authorization"] == f"Bearer {_KEY}"


@pytest.mark.parametrize("builder", sorted(_BUILDERS))
async def test_a_body_that_is_not_json_is_named_at_debug_only(
    monkeypatch, caplog, builder
):
    """The notice of a non-JSON body carries no content; it follows the body."""
    await _call(
        monkeypatch, caplog, _BUILDERS[builder], logging.INFO, content=b"\x00\x01probe"
    )

    assert not [line for line in _lines(caplog) if "non-JSON" in line]

    caplog.clear()
    await _call(
        monkeypatch, caplog, _BUILDERS[builder], logging.DEBUG, content=b"\x00\x01probe"
    )

    assert [line for line in _lines(caplog) if "non-JSON" in line]
