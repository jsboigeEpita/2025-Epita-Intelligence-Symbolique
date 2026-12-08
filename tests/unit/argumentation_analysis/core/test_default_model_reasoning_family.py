"""Step 2 of the model-id renewal — the default is gpt-6-luna, a reasoning family.

Born red on main (``4117826a0``, default ``gpt-5.6-luna``): every test whose id
is ``gpt-6-luna``. The others are accords — green before and after — and redden
the day the constant moves while a consumer stays behind.

What each holds:

- ``test_the_default_is_gpt_6_luna``: the constant's value.
- ``test_every_copy_carries_the_default``: the copies that move with it.
- ``test_gpt_6_is_a_reasoning_family``: the sampling policy's prefix table
  (``REASONING_MODEL_PREFIXES``), controls staying outside.
- ``test_the_family_tables_agree_on_the_default``: the prefix table, the price
  table's family reader and the substitution table name one route.
- ``test_raw_sdk_request_for_the_default_takes_the_reasoning_path``: a request
  built for the default carries no temperature/seed and no ``max_tokens``.
- ``test_extraction_window_spells_max_completion_tokens``: the #1603 spelling.
- ``test_tool_call_carries_reasoning_effort_none``: the transport's injection
  (#2324/#2387), with a non-reasoning control that receives none.

Nothing here calls a model: every client is a fake and nothing leaves the
machine. Each test owns every route variable, so no inherited ``.env`` decides
an outcome.
"""

import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from argumentation_analysis.config.settings import DEFAULT_CHAT_MODEL_ID
from argumentation_analysis.core.llm_service import (
    OBSOLETE_MODEL_SUBSTITUTIONS,
    is_reasoning_model,
)
from argumentation_analysis.core.utils import network_utils
from argumentation_analysis.evaluation.model_family import model_family

REPO_ROOT = Path(__file__).resolve().parents[4]

# Every name a route resolver reads. A test that owns all of them cannot have
# an outcome decided by an inherited .env.
_ROUTE_VARS = (
    "ANTHROPIC_API_KEY",
    "ANTHROPIC_BASE_URL",
    "ANTHROPIC_CHAT_MODEL_ID",
    "OPENROUTER_API_KEY",
    "OPENROUTER_BASE_URL",
    "OPENROUTER_CHAT_MODEL_ID",
    "OPENAI_API_KEY",
    "OPENAI_BASE_URL",
    "OPENAI_CHAT_MODEL_ID",
)

# (tracked file, the line shape the default model takes there)
_COPIES = (
    (".env.example", 'OPENAI_CHAT_MODEL_ID="{model}"'),
    (
        "argumentation_analysis/config/.env.template",
        'OPENAI_CHAT_MODEL_ID="{model}"',
    ),
    ("Dockerfile", "OPENAI_CHAT_MODEL_ID={model}"),
    ("docker-compose.yml", "OPENAI_CHAT_MODEL_ID=${{OPENAI_CHAT_MODEL_ID:-{model}}}"),
    ("CLAUDE.md", "OPENAI_CHAT_MODEL_ID={model}"),
)

_INVOKE_PATH = "argumentation_analysis.orchestration.invoke_callables"
_VALID_JSON = (
    '{"arguments": [{"text": "taxes are too high", "source_quote": "taxes"}], '
    '"claims": [], "summary": "ok"}'
)

_TOOLS = [{"type": "function", "function": {"name": "navigate", "parameters": {}}}]
_COMPLETIONS_URL = "https://api.openai.com/v1/chat/completions"
_PLAIN_MODEL = "gpt-4-turbo-2024-04-09"  # outside every reasoning prefix


def test_the_default_is_gpt_6_luna():
    assert DEFAULT_CHAT_MODEL_ID == "gpt-6-luna"


@pytest.mark.parametrize(("relative", "shape"), _COPIES)
def test_every_copy_carries_the_default(relative, shape):
    """Accord: a copy that names another model cuts the fleet in two (#2377)."""
    text = (REPO_ROOT / relative).read_text(encoding="utf-8")
    assert shape.format(model=DEFAULT_CHAT_MODEL_ID) in text


@pytest.mark.parametrize(
    "model_id",
    ["gpt-6-luna", "gpt-6", "openai/gpt-6-luna", DEFAULT_CHAT_MODEL_ID],
    ids=["gpt-6-luna", "gpt-6", "openai/gpt-6-luna", "the-default"],
)
def test_gpt_6_is_a_reasoning_family(model_id):
    assert is_reasoning_model(model_id)


@pytest.mark.parametrize(
    "model_id", ["gpt-4.1", "gpt-4o", "claude-haiku-5-5", "some-local-model", ""]
)
def test_the_controls_stay_outside_the_family(model_id):
    assert not is_reasoning_model(model_id)


def test_the_family_tables_agree_on_the_default():
    """Accord: prefix table, family reader and substitution table, one route."""
    assert is_reasoning_model(DEFAULT_CHAT_MODEL_ID)
    assert model_family(DEFAULT_CHAT_MODEL_ID) == "openai"
    assert model_family(f"openai/{DEFAULT_CHAT_MODEL_ID}") == "openai"
    assert OBSOLETE_MODEL_SUBSTITUTIONS["gpt-5-mini"] == DEFAULT_CHAT_MODEL_ID


@pytest.fixture
def seat_on_the_default(monkeypatch):
    """A seat that declares one OpenAI key and asks for sampling params.

    No model id anywhere: the route the resolvers render is the default.
    """
    for name in _ROUTE_VARS:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.delenv("LLM_FORCE_SAMPLING_PARAMS", raising=False)
    monkeypatch.setenv("LLM_DETERMINISTIC_MODE", "1")
    monkeypatch.setenv("LLM_TEMPERATURE", "0.3")
    monkeypatch.setenv("LLM_SEED", "7")


class _FakeCompletions:
    def __init__(self, captured):
        self._captured = captured

    async def create(self, **kwargs):
        self._captured.update(kwargs)
        content = '{"fallacies": []}'
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=content))]
        )


class _FakeChat:
    def __init__(self, captured):
        self.completions = _FakeCompletions(captured)


async def test_raw_sdk_request_for_the_default_takes_the_reasoning_path(
    seat_on_the_default, monkeypatch
):
    """Accord: the default gets what gpt-5.6-luna got (#1936), nothing else.

    ``LLMFallacyDetector`` builds its request through the raw-SDK client and
    consults ``get_determinism_params`` with the model it will call. Green on
    a default of either family only while the prefix table knows that default.
    """
    captured = {}
    fake = type(
        "FakeAsyncOpenAI",
        (),
        {"__init__": lambda self, **kw: setattr(self, "chat", _FakeChat(captured))},
    )
    monkeypatch.setattr("openai.AsyncOpenAI", fake)

    from argumentation_analysis.adapters.french_fallacy_adapter import (
        LLMFallacyDetector,
    )

    detector = LLMFallacyDetector(confidence_threshold=0.4)
    await detector.detect_async("Un texte quelconque, sans sophisme.")
    assert not detector.last_degraded, "the fake client call must succeed"

    assert captured["model"] == DEFAULT_CHAT_MODEL_ID
    assert "temperature" not in captured
    assert "seed" not in captured
    assert "max_tokens" not in captured
    assert captured.get("max_completion_tokens")


async def test_extraction_window_spells_max_completion_tokens():
    """Accord (#1603): the cap of the default is ``max_completion_tokens``."""
    from argumentation_analysis.orchestration.invoke_callables import (
        _EXTRACTION_MAX_TOKENS,
        _invoke_fact_extraction,
    )

    response = SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=_VALID_JSON))]
    )
    with (
        patch(
            f"{_INVOKE_PATH}._get_openai_client",
            return_value=(MagicMock(), DEFAULT_CHAT_MODEL_ID),
        ),
        patch(
            f"{_INVOKE_PATH}._guarded_chat_completion",
            new=AsyncMock(return_value=response),
        ) as call,
        patch(f"{_INVOKE_PATH}._get_determinism_params", return_value={}),
    ):
        result = await _invoke_fact_extraction("some text", {"_state_object": None})

    assert result["extraction_status"] == "ok"
    kwargs = call.call_args.kwargs
    assert kwargs.get("max_completion_tokens") == _EXTRACTION_MAX_TOKENS
    assert "max_tokens" not in kwargs


class _WireCapture(httpx.AsyncBaseTransport):
    """Fake wire transport: keeps the request THAT LEFT, for the test to read."""

    last_request = None

    async def handle_async_request(self, request):
        type(self).last_request = request
        return httpx.Response(200, json={"id": "resp"}, request=request)


@pytest.fixture(autouse=True)
def _reset_breaker():
    network_utils.network_breaker.close()
    yield
    network_utils.network_breaker.close()


async def _wire_body(monkeypatch, payload):
    """Push ``payload`` through the production transport chain; read the wire."""
    monkeypatch.setattr(httpx, "AsyncHTTPTransport", _WireCapture)
    client = network_utils.get_resilient_async_client()
    try:
        await client.post(_COMPLETIONS_URL, json=payload)
        wire = await _WireCapture.last_request.aread()
        return json.loads(wire.decode("utf-8"))
    finally:
        await client.aclose()


@pytest.mark.parametrize(
    "model_id", ["gpt-6-luna", DEFAULT_CHAT_MODEL_ID], ids=["gpt-6-luna", "the-default"]
)
async def test_tool_call_carries_reasoning_effort_none(monkeypatch, model_id):
    """A tool call on the default leaves with ``reasoning_effort: none``."""
    body = await _wire_body(
        monkeypatch, {"model": model_id, "messages": [], "tools": _TOOLS}
    )
    assert body.get("reasoning_effort") == "none"


async def test_tool_call_on_a_control_model_carries_no_effort(monkeypatch):
    """The capture can fail: a model outside the family receives no injection."""
    body = await _wire_body(
        monkeypatch, {"model": _PLAIN_MODEL, "messages": [], "tools": _TOOLS}
    )
    assert "reasoning_effort" not in body
