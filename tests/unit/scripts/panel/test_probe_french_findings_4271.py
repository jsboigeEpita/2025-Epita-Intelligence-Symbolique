"""Offline controls for the #4271 paired probe."""

import asyncio
import io
import json
from datetime import datetime, timezone

import pytest

from scripts.panel import probe_french_findings_4271 as probe


@pytest.fixture(autouse=True)
def isolated_environment(monkeypatch):
    import dotenv

    monkeypatch.setattr(probe.os, "environ", dict(probe.os.environ))
    monkeypatch.setattr(
        dotenv, "dotenv_values", lambda _: {"OPENAI_API_KEY": "test-local-key"}
    )


class Daytime(datetime):
    @classmethod
    def now(cls, tz=None):
        return cls(2026, 12, 29, 10, 0, tzinfo=timezone.utc)


class Nighttime(datetime):
    @classmethod
    def now(cls, tz=None):
        return cls(2026, 12, 29, 2, 0, tzinfo=timezone.utc)


def test_refuses_night_before_touching_route(monkeypatch):
    monkeypatch.setattr(probe, "datetime", Nighttime)
    monkeypatch.setenv("OPENAI_BASE_URL", "original")
    with pytest.raises(RuntimeError, match="day window"):
        probe.configure_local_route("local-model")
    assert probe.os.environ["OPENAI_BASE_URL"] == "original"


def test_local_route_clears_external_routes_and_cache(monkeypatch):
    monkeypatch.setattr(probe, "datetime", Daytime)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "other")
    monkeypatch.setenv("OPENROUTER_API_KEY", "other")
    monkeypatch.setenv("OPENAI_ORG_ID", "private")
    monkeypatch.setenv("HTTPS_PROXY", "http://outside")
    monkeypatch.setenv("LLM_CACHE_MODE", "replay")
    probe.configure_local_route("local-model")
    assert "ANTHROPIC_API_KEY" not in probe.os.environ
    assert "OPENROUTER_API_KEY" not in probe.os.environ
    assert "OPENAI_ORG_ID" not in probe.os.environ
    assert "HTTPS_PROXY" not in probe.os.environ
    assert probe.os.environ["OPENAI_BASE_URL"] == "http://192.168.0.47:5002/v1"
    assert probe.os.environ["OPENAI_API_KEY"] == "test-local-key"
    assert probe.os.environ["LLM_CACHE_MODE"] == "off"


def test_missing_local_key_fails_before_mutating_environment(monkeypatch):
    import dotenv

    monkeypatch.setattr(probe, "datetime", Daytime)
    monkeypatch.setattr(dotenv, "dotenv_values", lambda _: {})
    monkeypatch.setenv("OPENAI_BASE_URL", "original")
    with pytest.raises(RuntimeError, match="local model API key"):
        probe.configure_local_route("local-model")
    assert probe.os.environ["OPENAI_BASE_URL"] == "original"


@pytest.mark.asyncio
async def test_records_ten_units_and_serializes_model_calls(monkeypatch):
    import openai
    import semantic_kernel
    from argumentation_analysis.core import llm_service
    from argumentation_analysis.orchestration import invoke_callables
    from argumentation_analysis.plugins import fallacy_workflow_plugin

    monkeypatch.setattr(probe, "datetime", Daytime)
    active = 0
    peak = 0

    class FakeKernel:
        def add_service(self, service):
            pass

    class FakePlugin:
        def __init__(self, **kwargs):
            pass

        async def _llm_call_with_cap_refusal(self, call, settings, label):
            return await call(settings)

        async def run_guided_analysis(self, **kwargs):
            async def call(_):
                nonlocal active, peak
                active += 1
                peak = max(peak, active)
                await asyncio.sleep(0)
                active -= 1
                return "ok"

            await asyncio.gather(
                self._llm_call_with_cap_refusal(call, None, "a"),
                self._llm_call_with_cap_refusal(call, None, "b"),
            )
            return json.dumps({"fallacies": [{"taxonomy_pk": "test"}]})

    class FakeClient:
        def __init__(self, **kwargs):
            pass

        async def close(self):
            pass

    async def counters(client, model, targets, **kwargs):
        return [{"counter_argument": "Réponse."}]

    monkeypatch.setattr(semantic_kernel, "Kernel", FakeKernel)
    monkeypatch.setattr(llm_service, "create_llm_service", lambda **kwargs: object())
    monkeypatch.setattr(
        llm_service,
        "resolve_chat_endpoint",
        lambda: ("local", "http://192.168.0.47:5002/v1", "local-model"),
    )
    monkeypatch.setattr(fallacy_workflow_plugin, "FallacyWorkflowPlugin", FakePlugin)
    monkeypatch.setattr(invoke_callables, "_generate_counters_for_targets", counters)
    monkeypatch.setattr(openai, "AsyncOpenAI", FakeClient)
    output = io.StringIO()
    result = await probe.run("local-model", output)
    assert peak == 1
    assert result["completed"] is True
    assert len(result["records"]) == 10
    assert all(record["counters"] for record in result["records"])
    assert json.loads(output.getvalue()) == result


@pytest.mark.asyncio
async def test_real_plugin_wiring_with_network_calls_replaced(monkeypatch):
    import openai
    from argumentation_analysis.orchestration import invoke_callables
    from argumentation_analysis.plugins.fallacy_workflow_plugin import (
        FallacyWorkflowPlugin,
    )

    monkeypatch.setattr(probe, "datetime", Daytime)

    async def descent(self, **kwargs):
        return json.dumps({"fallacies": []})

    async def counters(*args, **kwargs):
        return []

    class FakeClient:
        def __init__(self, **kwargs):
            pass

        async def close(self):
            pass

    monkeypatch.setattr(FallacyWorkflowPlugin, "run_guided_analysis", descent)
    monkeypatch.setattr(invoke_callables, "_generate_counters_for_targets", counters)
    monkeypatch.setattr(openai, "AsyncOpenAI", FakeClient)
    result = await probe.run("local-model", io.StringIO())
    assert result["completed"] is True
    assert len(result["records"]) == 10
    assert all("descent_error" not in record for record in result["records"])
