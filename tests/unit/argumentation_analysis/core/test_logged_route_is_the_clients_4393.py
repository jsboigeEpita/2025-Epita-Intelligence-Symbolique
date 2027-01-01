"""#4393 — the line that names the route tells the address the client holds.

Measured on 01/01, on the API started with its route on a loopback relay
(``OPENAI_BASE_URL=http://127.0.0.1:3912/v1``): the client of the service
that ``create_llm_service()`` built held the relay's address, and the line
it wrote said ``endpoint=https://api.openai.com/v1``. At the end of a
57-minute run the log held 37 lines ``LLM config resolved``: 4 with the
hard-coded address, 33 with the relay's — two lines of one module, two
answers.

What these tests hold:

- the line and the client hold one address, with ``OPENAI_BASE_URL`` set
  and with it unset;
- the two lines of the module agree;
- an empty ``OPENAI_BASE_URL`` means the default for the client too;
- the key is in no line;
- the default is spelled once in the module.

No network: building the service opens nothing.
"""

import inspect
import logging
import re
from typing import Any, List, Optional, Tuple

import pytest

from argumentation_analysis.core import llm_service
from argumentation_analysis.core.llm_service import (
    create_llm_service,
    resolve_chat_endpoint,
)

_LOGGER = "Orchestration.LLM"
_LINE = "LLM config resolved"
#: The measured route: a relay on the loopback.
_RELAY = "http://127.0.0.1:3912/v1"
#: The other provider of the module, whose branch is also measured.
_ROUTER = "https://openrouter.example/v1"
_DEFAULT = "https://api.openai.com/v1"
_KEY = "sk-probe-4393-never-in-a-log-line"
#: Every other route the service reads: absent, so the plain one is measured.
_OTHER_ROUTES = (
    "OPENROUTER_API_KEY",
    "OPENROUTER_BASE_URL",
    "ANTHROPIC_API_KEY",
    "ANTHROPIC_CHAT_MODEL_ID",
    "ANTHROPIC_BASE_URL",
    "AZURE_OPENAI_API_KEY",
    "OPENAI_ORG_ID",
    "LLM_EXPECTED_ROUTE",
)


def _plain_route(monkeypatch: pytest.MonkeyPatch, base_url: Optional[str]) -> None:
    """A plain OpenAI route: one key, one model, and the address asked."""
    for var in _OTHER_ROUTES:
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", _KEY)
    monkeypatch.setenv("OPENAI_CHAT_MODEL_ID", "swift-1.5-27b")
    monkeypatch.setenv("LLM_CACHE_MODE", "off")
    if base_url is None:
        monkeypatch.delenv("OPENAI_BASE_URL", raising=False)
    else:
        monkeypatch.setenv("OPENAI_BASE_URL", base_url)


def _lines(caplog: pytest.LogCaptureFixture) -> List[str]:
    return [
        record.getMessage()
        for record in caplog.records
        if record.name == _LOGGER and _LINE in record.getMessage()
    ]


def _address(line: str) -> str:
    found = re.search(r"endpoint=(\S+)", line)
    assert found, f"the line names no endpoint: {line}"
    return found.group(1)


def _client_address(service: Any) -> str:
    """The address of the ``AsyncOpenAI`` the service drives, as ``main`` read it."""
    inner = getattr(service, "_inner", service)
    client = getattr(inner, "client", None)
    assert client is not None, "the service holds no client: nothing measured"
    return str(client.base_url).rstrip("/")


async def _build(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    base_url: Optional[str],
) -> Tuple[str, List[str]]:
    """Build the service on a plain route; close what it opened."""
    _plain_route(monkeypatch, base_url)
    return await _build_line_and_client(monkeypatch, caplog)


async def _build_line_and_client(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> Tuple[str, List[str]]:
    """Build the service on the route the environment already holds."""
    with caplog.at_level(logging.INFO, logger=_LOGGER):
        service = create_llm_service(force_authentic=True)
    try:
        return _client_address(service), _lines(caplog)
    finally:
        inner = getattr(service, "_inner", service)
        client = getattr(inner, "client", None)
        if client is not None:
            await client.close()


@pytest.mark.parametrize(
    "raw_address, expected",
    [(_RELAY, _RELAY), (None, _DEFAULT)],
    ids=["relay", "unset"],
)
async def test_the_line_and_the_client_hold_one_address(
    monkeypatch, caplog, raw_address, expected
):
    address, lines = await _build(monkeypatch, caplog, raw_address)

    assert len(lines) == 1, "one build, one line"
    assert _address(lines[0]) == expected
    assert address == expected
    assert "source=OPENAI_API_KEY" in lines[0]


async def test_the_two_lines_of_the_module_agree(monkeypatch, caplog):
    """The measured disagreement: the service's line and the resolver's."""
    _plain_route(monkeypatch, _RELAY)
    with caplog.at_level(logging.INFO, logger=_LOGGER):
        resolved = resolve_chat_endpoint()
        service = create_llm_service(force_authentic=True)
    try:
        address = _client_address(service)
    finally:
        await getattr(service, "client").close()

    lines = _lines(caplog)
    assert len(lines) == 2, "the resolver writes one line, the service another"
    assert {_address(line) for line in lines} == {_RELAY}
    assert resolved[1] == _RELAY
    assert address == _RELAY


async def test_an_empty_address_means_the_default_for_the_client_too(
    monkeypatch, caplog
):
    """Measured on ``main`` (openai 3.3.0): an empty ``OPENAI_BASE_URL`` left
    the client with no address at all, while the line said the default."""
    address, lines = await _build(monkeypatch, caplog, "")

    assert _address(lines[0]) == _DEFAULT
    assert address == _DEFAULT
    assert "OPENAI_BASE_URL is set to an empty string" in caplog.text


async def test_the_key_is_in_no_line(monkeypatch, caplog):
    address, lines = await _build(monkeypatch, caplog, _RELAY)

    assert lines, "the build wrote no line: nothing measured"
    assert "key=present" in lines[0]
    written = [record.getMessage() for record in caplog.records]
    assert not [line for line in written if _KEY in line]


def test_the_default_address_is_spelled_once():
    """Resolved in one place: the module holds one spelling of the default."""
    source = inspect.getsource(llm_service)

    assert source.count(_DEFAULT) == 1
    assert llm_service._OPENAI_BASE_URL_DEFAULT == _DEFAULT


async def test_the_openrouter_line_and_client_hold_one_address(monkeypatch, caplog):
    """A guard, green on ``main`` too: the branch this change also touched.

    Its fallback literal named the OpenAI address, never fired, and is gone
    (#4393): the line and the client must keep holding the same address.
    """
    _plain_route(monkeypatch, _RELAY)
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-4393-never-in-a-log-line")
    monkeypatch.setenv("OPENROUTER_BASE_URL", _ROUTER)

    address, lines = await _build_line_and_client(monkeypatch, caplog)

    assert len(lines) == 1, "one build, one line"
    assert _address(lines[0]) == _ROUTER
    assert address == _ROUTER
    assert "source=OPENROUTER_API_KEY+OPENROUTER_BASE_URL" in lines[0]
    assert "sk-or-4393" not in caplog.text
