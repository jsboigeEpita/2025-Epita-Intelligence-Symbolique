"""One factor moves every time limit that surrounds a model call.

The limits were set on hosted models. On the model served on the seat (about 35
tokens a second, a few slots for every phase) they cut phases, and a cut phase
reads like a missing analysis. ``LLM_WALL_CLOCK_SCALE`` moves them together.

Three things are held here: without the setting nothing changes; with it the
phase budget, what the transport derives from it and the calls inside the phase
all move; and a limit written tomorrow as a bare number on the pipeline's path
is refused by name.
"""

import ast
import asyncio
from pathlib import Path

import pytest

import argumentation_analysis
from argumentation_analysis.config.settings import settings
from argumentation_analysis.core.capability_registry import CapabilityRegistry
from argumentation_analysis.core.utils import network_utils
from argumentation_analysis.core.wall_clock import (
    WALL_CLOCK_SCALE_ENV,
    scaled,
    wall_clock_scale,
)
from argumentation_analysis.orchestration.workflow_dsl import (
    PhaseStatus,
    WorkflowBuilder,
    WorkflowExecutor,
)

PACKAGE = Path(argumentation_analysis.__file__).resolve().parent

#: Where the pipeline waits for a model under a limit of its own.
PIPELINE_WAITS = (
    "orchestration/workflow_dsl.py",
    "orchestration/invoke_callables.py",
    "plugins/fallacy_workflow_plugin.py",
    "reporting/**/*.py",
    "agents/core/**/*.py",
    "orchestration/conversation_orchestrator.py",
)
#: A wait that surrounds no model call keeps its own limit.
NO_MODEL_BEHIND = {("invoke_callables.py", "_DUNG_TIMEOUT_S")}
#: Its two regimes return through ``scaled`` (tested below).
SCALED_AT_ITS_SOURCE = {("invoke_callables.py", "_limit_s")}


@pytest.fixture(autouse=True)
def _no_setting(monkeypatch):
    monkeypatch.delenv(WALL_CLOCK_SCALE_ENV, raising=False)


class TestTheSetting:
    @pytest.mark.parametrize("raw", [None, "", "  ", "1", "1.0"])
    def test_without_it_a_limit_is_untouched(self, monkeypatch, raw):
        if raw is not None:
            monkeypatch.setenv(WALL_CLOCK_SCALE_ENV, raw)
        assert wall_clock_scale() == 1.0
        assert scaled(180) == 180 and isinstance(scaled(180), int)
        assert scaled(0.05) == 0.05

    def test_with_it_a_limit_moves(self, monkeypatch):
        monkeypatch.setenv(WALL_CLOCK_SCALE_ENV, "12.5")
        assert scaled(180) == 2250.0

    @pytest.mark.parametrize("raw", ["ten", "0", "-2", "nan", "inf"])
    def test_a_value_that_means_nothing_stops_the_run(self, monkeypatch, raw):
        monkeypatch.setenv(WALL_CLOCK_SCALE_ENV, raw)
        with pytest.raises(ValueError, match=WALL_CLOCK_SCALE_ENV):
            scaled(180)


def _run_slow_phase(budget: float, seconds: float):
    """One phase of ``seconds`` under ``budget``; its result, and what it saw."""
    seen = {}

    async def _slow(text, ctx):
        seen["published"] = network_utils.phase_attempt_budget.get()
        await asyncio.sleep(seconds)
        return {"ok": True}

    registry = CapabilityRegistry()
    registry.register_service("slow", object, capabilities=["slow_cap"], invoke=_slow)
    workflow = (
        WorkflowBuilder("w")
        .add_phase("slow", capability="slow_cap", optional=True, timeout_seconds=budget)
        .build()
    )
    results = asyncio.run(WorkflowExecutor(registry).execute(workflow, "text"))
    return results["slow"], seen


class TestThePhaseBudget:
    def test_a_slow_phase_is_cut_without_the_setting(self):
        result, seen = _run_slow_phase(0.1, 0.4)
        assert result.status != PhaseStatus.COMPLETED
        assert "exceeded its 0.1s budget" in result.error
        assert seen["published"] == 0.1

    def test_the_same_phase_completes_with_it(self, monkeypatch):
        monkeypatch.setenv(WALL_CLOCK_SCALE_ENV, "30")
        result, seen = _run_slow_phase(0.1, 0.4)
        assert result.status == PhaseStatus.COMPLETED, result.error
        assert seen["published"] == pytest.approx(3.0)

    def test_the_failure_names_the_budget_that_was_really_held(self, monkeypatch):
        monkeypatch.setenv(WALL_CLOCK_SCALE_ENV, "2")
        result, _ = _run_slow_phase(0.1, 0.6)
        assert "exceeded its 0.2s budget" in result.error


class TestWhatIsDerived:
    def test_one_attempt_of_the_transport_moves_with_the_budget(self, monkeypatch):
        assert network_utils.compose_attempt_deadline(180.0) == 80.0
        monkeypatch.setenv(WALL_CLOCK_SCALE_ENV, "10")
        assert network_utils.compose_attempt_deadline(scaled(180.0)) == 890.0

    def test_the_resilient_clients_wait_longer(self, monkeypatch):
        default = settings.network.default_timeout
        assert network_utils.get_resilient_async_client().timeout.read == default
        monkeypatch.setenv(WALL_CLOCK_SCALE_ENV, "10")
        for build in (
            network_utils.get_resilient_async_client,
            network_utils.get_sdk_facing_async_client,
        ):
            assert build().timeout.read == default * 10

    def test_the_sdk_client_does_not_ask_twice_while_a_slow_answer_comes(
        self, monkeypatch
    ):
        def read_limit(**kwargs):
            client = network_utils.build_async_openai_client(
                api_key="sk-dummy-not-a-key", base_url="http://127.0.0.1:9/v1", **kwargs
            )
            return getattr(client.timeout, "read", client.timeout)

        assert read_limit() == 600
        monkeypatch.setenv(WALL_CLOCK_SCALE_ENV, "10")
        assert read_limit() == 6000
        assert read_limit(timeout=7.0) == 7.0, "a caller's own limit is kept"

    def test_the_neural_reading_limit_moves_in_both_regimes(self, monkeypatch):
        from argumentation_analysis.orchestration.invoke_callables import (
            _neural_reading_limit_s,
        )

        before = {
            r: _neural_reading_limit_s(200_000, r) for r in ("funnel", "one_shot")
        }
        monkeypatch.setenv(WALL_CLOCK_SCALE_ENV, "4")
        for regime, seconds in before.items():
            assert _neural_reading_limit_s(200_000, regime) == seconds * 4


def _run_slow_agent(limit: float, seconds: float):
    """One real-mode agent of ``seconds`` under ``limit`` (#4238)."""
    from argumentation_analysis.orchestration.conversation_orchestrator import (
        AnalysisState,
        ConversationLogger,
        ConversationOrchestrator,
    )

    async def _slow(agent_key, agent, text):
        await asyncio.sleep(seconds)
        return {"fallacies": []}

    orchestrator = ConversationOrchestrator.__new__(ConversationOrchestrator)
    orchestrator.conv_logger = ConversationLogger()
    orchestrator.state = AnalysisState()
    orchestrator._invoke_real_agent = _slow
    return asyncio.run(
        orchestrator._run_real_agent("informal", object(), "text", timeout=limit)
    )


class TestTheRealConversationAgent:
    def test_a_slow_agent_is_cut_without_the_setting(self):
        assert _run_slow_agent(0.1, 0.4) == {"error": "timeout"}

    def test_the_same_agent_completes_with_it(self, monkeypatch):
        monkeypatch.setenv(WALL_CLOCK_SCALE_ENV, "30")
        assert "error" not in _run_slow_agent(0.1, 0.4)


def _unscaled_waits(name: str, source: str):
    """``(file, expression)`` of each ``wait_for`` whose limit is not scaled."""
    found = []
    for node in ast.walk(ast.parse(source)):
        if not (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "wait_for"
        ):
            continue
        limit = next(
            (k.value for k in node.keywords if k.arg == "timeout"),
            node.args[1] if len(node.args) > 1 else None,
        )
        if isinstance(limit, ast.Call) and getattr(limit.func, "id", None) == "scaled":
            continue
        found.append((name, ast.unparse(limit) if limit is not None else "none"))
    return found


class TestNoLimitIsLeftOut:
    def test_the_scan_sees_a_bare_number(self):
        source = "async def f():\n    await asyncio.wait_for(g(), timeout=30.0)\n"
        assert _unscaled_waits("x.py", source) == [("x.py", "30.0")]
        assert not _unscaled_waits("x.py", source.replace("30.0", "scaled(30.0)"))

    def test_every_wait_on_the_pipelines_path_is_scaled(self):
        files = [p for pattern in PIPELINE_WAITS for p in PACKAGE.glob(pattern)]
        assert len(files) > 100
        left = {
            wait
            for p in files
            for wait in _unscaled_waits(p.name, p.read_text(encoding="utf-8-sig"))
        }
        assert left == NO_MODEL_BEHIND | SCALED_AT_ITS_SOURCE
