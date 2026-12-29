"""#4203 — the setting that builds the argument map's reader on the pipeline route.

The model is replaced at the replay seam: no network, synthetic text.
"""

import asyncio
import json
import threading
import time
from types import SimpleNamespace

import openai
import pytest

from argumentation_analysis.core.capability_registry import CapabilityRegistry
from argumentation_analysis.core.shared_state import UnifiedAnalysisState
from argumentation_analysis.orchestration import invoke_callables
from argumentation_analysis.orchestration.unified_pipeline import (
    read_argument_map,
    run_unified_analysis,
)
from argumentation_analysis.orchestration.workflow_dsl import WorkflowBuilder
from argumentation_analysis.reporting.restitution import (
    pipeline_adapter,
    reference_reading,
)
from argumentation_analysis.services import llm_cache

DOCUMENT = "Alpha grows slowly. " * 4 + "Beta needs sunlight. " * 4
MAP_HEADING = "## Le document, mouvement par mouvement"


def _reading(count):
    rows = [
        {
            "debut": sentence,
            "citation": sentence,
            "fait": "Présente une plante.",
            "these": None,
            "raisons": [],
        }
        for sentence in ("Alpha grows slowly.", "Beta needs sunlight.")
    ]
    return {"these_d_ensemble": "Both plants need care.", "mouvements": rows[:count]}


def _run(context=None, render=True):
    state = UnifiedAnalysisState(DOCUMENT)
    state.act1_framing = "First act."
    state.act2_narrative = "Second act."
    state.act3_conclusion = "Third act."
    workflow = (
        WorkflowBuilder("test")
        .add_phase("missing", capability="not_registered", optional=True)
        .build()
    )
    return asyncio.run(
        run_unified_analysis(
            DOCUMENT,
            registry=CapabilityRegistry(),
            custom_workflow=workflow,
            state=state,
            render_restitution=render,
            context=context,
        )
    )


@pytest.fixture
def route(monkeypatch):
    """A configured route whose calls are recorded instead of sent."""
    seen = SimpleNamespace(model="swift-1.5-27b", clients=[], calls=[])
    monkeypatch.delenv(reference_reading.ARGUMENT_MAP_ENV_VAR, raising=False)
    monkeypatch.setattr(
        invoke_callables,
        "_resolve_llm_route",
        lambda: ("test-key", "http://route.invalid/v1", seen.model, "openai"),
    )
    monkeypatch.setattr(
        openai, "OpenAI", lambda **kwargs: seen.clients.append(kwargs) or "client"
    )

    def send(client, **kwargs):
        seen.calls.append(kwargs)
        prompt = kwargs["messages"][0]["content"]
        answer = _reading(1 if "<document>" in prompt else 2)
        message = SimpleNamespace(content="Voici : " + json.dumps(answer))
        return SimpleNamespace(choices=[SimpleNamespace(message=message)])

    monkeypatch.setattr(llm_cache, "cached_raw_chat_completion_sync", send)
    return seen


def test_off_keeps_the_ordinary_report_and_makes_no_call(route, monkeypatch):
    """``off`` is the control: the report of the day, byte for byte."""
    monkeypatch.setenv(reference_reading.ARGUMENT_MAP_ENV_VAR, "off")
    original = pipeline_adapter.render_spectacular_restitution
    renders = []

    def render(*args, **kwargs):
        rendered = original(*args, **kwargs)
        renders.append((kwargs, rendered.markdown))
        return rendered

    monkeypatch.setattr(pipeline_adapter, "render_spectacular_restitution", render)
    result = _run()
    assert route.clients == [] and route.calls == []
    assert "argument_map_status" not in result
    assert [kwargs for kwargs, _ in renders] == [{}]
    assert result["restitution_report"].markdown == renders[0][1]


def test_the_card_is_the_default_arm(route, monkeypatch):
    """#4203 (item 329) — an unset setting means ``on``: the card is read."""
    result = _run()
    assert route.calls
    assert result["argument_map_status"] == "completed"
    assert MAP_HEADING in result["restitution_report"].markdown


@pytest.mark.parametrize("how", ["environment", "context"])
def test_on_reads_the_map_on_the_pipeline_route(route, monkeypatch, how):
    context = None
    if how == "environment":
        monkeypatch.setenv(reference_reading.ARGUMENT_MAP_ENV_VAR, "on")
    else:
        context = {"argument_map": "on"}
    result = _run(context)
    assert result["argument_map_status"] == "completed"
    assert MAP_HEADING in result["restitution_report"].markdown
    assert [(c["api_key"], c["base_url"]) for c in route.clients] == [
        ("test-key", "http://route.invalid/v1")
    ]
    # The document, then its one long movement: the measured settings.
    assert [(c["model"], c["temperature"], c["max_tokens"]) for c in route.calls] == [
        ("swift-1.5-27b", 0.2, 20000),
        ("swift-1.5-27b", 0.2, 12000),
    ]


def test_a_reasoning_model_gets_its_cap_and_no_temperature(route):
    route.model = "gpt-6-luna"
    _run({"argument_map": "on"})
    assert [c["max_completion_tokens"] for c in route.calls] == [20000, 12000]
    assert not any("temperature" in c or "max_tokens" in c for c in route.calls)


def test_without_a_route_the_ordinary_report_is_kept(route, monkeypatch):
    monkeypatch.setattr(
        invoke_callables, "_resolve_llm_route", lambda: ("", None, "", "")
    )
    result = _run({"argument_map": "on"})
    assert result["argument_map_status"] == "failed"
    assert MAP_HEADING not in result["restitution_report"].markdown
    assert route.calls == []


def test_an_explicit_reader_wins_over_the_setting(route):
    prompts = []

    def reader(prompt):
        prompts.append(prompt)
        return _reading(1 if "<document>" in prompt else 2)

    result = _run({"argument_map": "on", "argument_map_reader": reader})
    assert result["argument_map_status"] == "completed"
    assert len(prompts) == 2
    assert route.clients == [] and route.calls == []


def test_on_without_a_report_makes_no_call(route):
    result = _run({"argument_map": "on"}, render=False)
    assert route.clients == [] and route.calls == []
    assert "argument_map_status" not in result


def test_an_unknown_value_is_refused_at_setup(route):
    with pytest.raises(ValueError, match="expected one of off, on"):
        _run({"argument_map": "yes"})
    assert route.calls == []


@pytest.mark.parametrize("reader, render", [("not callable", True), (_reading, False)])
def test_an_unusable_reader_is_refused_before_the_first_phase(reader, render):
    ran = []

    async def phase(text, context):
        ran.append(text)
        return {}

    registry = CapabilityRegistry()
    registry.register_agent("probe", str, capabilities=["probe"], invoke=phase)
    workflow = WorkflowBuilder("test").add_phase("probe", capability="probe").build()
    with pytest.raises(ValueError, match="requires restitution"):
        asyncio.run(
            run_unified_analysis(
                DOCUMENT,
                registry=registry,
                custom_workflow=workflow,
                state=UnifiedAnalysisState(DOCUMENT),
                render_restitution=render,
                context={"argument_map_reader": reader},
            )
        )
    assert ran == []


def test_the_reader_runs_off_the_event_loop(route):
    threads = []

    def reader(prompt):
        threads.append(threading.current_thread())
        return _reading(1 if "<document>" in prompt else 2)

    _run({"argument_map_reader": reader})
    assert threads and threading.main_thread() not in threads


class _Refused(Exception):
    status_code = 401


@pytest.mark.parametrize(
    "answer, cause",
    [
        (_Refused("echo of Alpha grows slowly."), "_Refused (HTTP 401)"),
        (TimeoutError("Beta needs sunlight."), "TimeoutError"),
        ({"mouvements": []}, "fewer than 1 readable movement(s) in the answer"),
    ],
)
def test_a_failed_reading_names_its_cause_without_the_text(answer, cause):
    def reader(prompt):
        if isinstance(answer, Exception):
            raise answer
        return answer

    with pytest.raises(ValueError) as refused:
        reference_reading.read_reference(DOCUMENT, reader)
    message = str(refused.value)
    assert f"(last cause: {cause})" in message
    assert "Alpha" not in message and "Beta" not in message


@pytest.mark.parametrize(
    "content, cause", [("", "empty answer"), ("Sorry, no.", "no JSON object")]
)
def test_the_route_tells_an_empty_answer_from_a_wrong_one(
    route, monkeypatch, content, cause
):
    message = SimpleNamespace(content=content)
    monkeypatch.setattr(
        llm_cache,
        "cached_raw_chat_completion_sync",
        lambda client, **kwargs: SimpleNamespace(
            choices=[SimpleNamespace(message=message)]
        ),
    )
    document_reader, _ = invoke_callables._make_argument_map_readers()
    with pytest.raises(ValueError, match=cause):
        reference_reading.read_reference(DOCUMENT, document_reader)


# --- #4257: a reading with its own limit -------------------------------------


def test_an_unbounded_reading_sends_no_per_call_timeout(route):
    """The report route has no limit: its calls are what they were."""
    _run({"argument_map": "on"})
    assert route.calls and not any("timeout" in call for call in route.calls)


def _settle_readings() -> None:
    """Let the reading threads a test abandoned end, so the spinning-thread
    watcher of #3171 has nothing left to measure."""
    for thread in threading.enumerate():
        if thread.name == "argument-map-reading":
            thread.join(timeout=10)


def test_a_bounded_reading_gives_each_call_the_time_it_has_left(route):
    """#4257 — the limit reaches every call: none can outlive it."""
    state = UnifiedAnalysisState(DOCUMENT)
    outcome = asyncio.run(read_argument_map(state, limit=120))
    assert outcome["argument_map_status"] == "completed"
    times = [call["timeout"] for call in route.calls]
    assert len(times) >= 2
    # The seat's monotonic clock may stand still between two calls.
    assert times == sorted(times, reverse=True)
    # ``(now + 120) - now`` is not 120 on a float clock: the gate read
    # 120.00000000000023 when the clock stood still.
    assert all(0 < left <= 120 + 1e-6 for left in times)


def test_a_spent_deadline_refuses_before_sending(route, monkeypatch):
    sent = []
    monkeypatch.setattr(
        llm_cache,
        "cached_raw_chat_completion_sync",
        lambda client, **kwargs: sent.append(kwargs),
    )
    document_reader, _ = invoke_callables._make_argument_map_readers(
        deadline=time.monotonic() - 1
    )
    with pytest.raises(TimeoutError, match="time is spent"):
        document_reader("Un prompt.")
    assert sent == []


def test_a_reading_cut_by_its_limit_is_abandoned_and_named(route, monkeypatch):
    """The reading returns at its limit; nothing is placed on the state."""
    answered = llm_cache.cached_raw_chat_completion_sync

    def slow(client, **kwargs):
        time.sleep(0.8)
        return answered(client, **kwargs)

    monkeypatch.setattr(llm_cache, "cached_raw_chat_completion_sync", slow)
    state = UnifiedAnalysisState(DOCUMENT)
    started = time.perf_counter()
    try:
        outcome = asyncio.run(read_argument_map(state, limit=0.2))
        elapsed = time.perf_counter() - started
    finally:
        _settle_readings()
    assert elapsed < 0.7
    assert outcome == {
        "argument_map_status": "failed",
        "argument_map_cause": "TimeoutError",
    }
    assert not hasattr(state, "argument_map_reading")
