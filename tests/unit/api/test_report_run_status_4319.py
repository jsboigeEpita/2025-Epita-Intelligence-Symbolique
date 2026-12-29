"""#4319 — the page asks for a report, gets an identifier, and reads the state.

The model is a double at the replay seam and the workflow is three stub
phases: no network, no paid call, no JVM. The document is synthetic and names
nothing.

What the issue asks of the route:

- the request answers at once with the identifier of the run;
- the state route gives the phases done out of the total, then the report or
  the named reason there is none;
- a second read — after a dropped connection — finds the same report;
- a run that fails leaves its named reason at the same address;
- the result stays readable for the stated time after the end;
- the run emits its progress on the channel the analysis pipeline emitted
  nothing on;
- a request that asks for no report is refused by name, and costs no billed
  unit (#2820).
"""

import json
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import openai
import pytest
from fastapi.testclient import TestClient

from api import proposal_service
from api.proposal_service import ReportRunStore
from argumentation_analysis.core.capability_registry import (
    CapabilityRegistry,
    ComponentType,
)
from argumentation_analysis.orchestration import invoke_callables, unified_pipeline
from argumentation_analysis.orchestration.workflow_dsl import WorkflowBuilder
from argumentation_analysis.reporting.restitution import reference_reading
from argumentation_analysis.services import llm_cache, websocket_manager

DOCUMENT = "Alpha grows slowly. " * 4 + "Beta needs sunlight. " * 4
MAP_HEADING = "## Le document, mouvement par mouvement"
ACT_TITLES = (
    "Acte I — Mise en situation",
    "Acte II — Récit dialectique",
    "Acte III — Conclusion actionnable",
)

#: The retention the route states — an hour after the end of the run.
STATED_TIME = 3600


class _Clock:
    """A clock the test moves: the stated time is what the test says."""

    def __init__(self) -> None:
        self.now = datetime(2026, 12, 29, 12, 0, 0)

    def __call__(self) -> datetime:
        return self.now

    def advance(self, seconds: int) -> None:
        self.now += timedelta(seconds=seconds)


class _Channel:
    """The channel, recorded: what the run emits, in order."""

    def __init__(self) -> None:
        self.events = []

    async def broadcast_status(self, session_id, status, detail=""):
        self.events.append(("status", session_id, status, detail))

    async def broadcast_phase_result(
        self, session_id, phase_name, result, phase_index=0, total_phases=0
    ):
        self.events.append(
            ("phase", session_id, phase_name, result, phase_index, total_phases)
        )

    async def broadcast_error(self, session_id, error):
        self.events.append(("error", session_id, error))


@pytest.fixture(autouse=True)
def doubled_model(monkeypatch):
    """A model that answers the reading's question, and is recorded."""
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
        rows = [
            {
                "debut": sentence,
                "citation": sentence,
                "fait": "Presente une plante.",
                "these": None,
                "raisons": [],
            }
            for sentence in ("Alpha grows slowly.", "Beta needs sunlight.")
        ]
        answer = {
            "these_d_ensemble": "Both plants need care.",
            "mouvements": rows[: 1 if "<document>" in prompt else 2],
        }
        message = SimpleNamespace(content="Voici : " + json.dumps(answer))
        return SimpleNamespace(choices=[SimpleNamespace(message=message)])

    monkeypatch.setattr(llm_cache, "cached_raw_chat_completion_sync", send)
    return seen


@pytest.fixture(autouse=True)
def state_with_acts(monkeypatch):
    """The state the pipeline builds itself carries the three acts."""
    from argumentation_analysis.core import shared_state

    class _State(shared_state.UnifiedAnalysisState):
        def __init__(self, text):
            super().__init__(text)
            self.act1_framing = "First act."
            self.act2_narrative = "Second act."
            self.act3_conclusion = "Third act."

    monkeypatch.setattr(shared_state, "UnifiedAnalysisState", _State)


@pytest.fixture(autouse=True)
def three_stub_phases(monkeypatch):
    """Three phases served by stubs: the DAG runs, and its checkpoint moves."""

    async def _invoke(_input, _ctx):
        return {"read": True}

    registry = CapabilityRegistry()
    for name in ("read", "argue", "map"):
        registry.register(
            f"stub_{name}",
            ComponentType.SERVICE,
            capabilities=[f"cap_{name}"],
            invoke=_invoke,
        )
    workflow = (
        WorkflowBuilder("spectacular")
        .add_phase("read", capability="cap_read")
        .add_phase("argue", capability="cap_argue", depends_on=["read"])
        .add_phase("map", capability="cap_map", depends_on=["argue"])
        .build()
    )
    monkeypatch.setattr(unified_pipeline, "setup_registry", lambda *a, **k: registry)
    monkeypatch.setattr(
        unified_pipeline, "get_workflow_catalog", lambda: {"spectacular": workflow}
    )


@pytest.fixture(autouse=True)
def harness(monkeypatch):
    """A fresh store, watched: every progress the run publishes is recorded."""
    clock = _Clock()
    run_store = ReportRunStore(retention_seconds=STATED_TIME, clock=clock)
    seen = []
    original = run_store.set_progress

    def watched(run_id, phases_done, phases_total):
        original(run_id, phases_done, phases_total)
        seen.append(run_store.state(run_id))

    monkeypatch.setattr(run_store, "set_progress", watched)
    monkeypatch.setattr(proposal_service, "_report_run_store", run_store)
    return SimpleNamespace(store=run_store, seen=seen, clock=clock)


@pytest.fixture(autouse=True)
def channel(monkeypatch):
    """The channel the run emits on, recorded."""
    recorder = _Channel()
    monkeypatch.setattr(websocket_manager, "get_websocket_manager", lambda: recorder)
    return recorder


def _client() -> TestClient:
    from api.main import app

    return TestClient(app, raise_server_exceptions=False)


def _start(**extra):
    payload = {"text": DOCUMENT, "workflow": "spectacular", "render_report": True}
    payload.update(extra)
    return _client().post("/api/report/runs", json=payload)


def _read(run_id: str):
    return _client().get(f"/api/report/runs/{run_id}")


class TestTheRequestAnswersAtOnce:
    def test_the_request_answers_with_the_identifier_of_the_run(self, harness):
        response = _start()
        assert response.status_code == 202
        accepted = response.json()
        assert accepted["status"] == "queued"
        assert accepted["run_id"]
        assert accepted["websocket"] == f"/ws/analysis/{accepted['run_id']}"
        assert accepted["retention_seconds"] == STATED_TIME

    def test_the_request_that_asks_for_no_report_is_refused(self, harness):
        response = _start(render_report=False)
        assert response.status_code == 422
        detail = json.dumps(response.json()["detail"], ensure_ascii=False)
        assert "render_report" in detail

    def test_a_refused_request_costs_no_billed_unit(self, monkeypatch):
        """#2820 — the budget counts accepted requests: a refusal spends none."""
        from api import auth

        monkeypatch.delenv("SHIELD_ALLOW_ANONYMOUS", raising=False)
        monkeypatch.setenv("SHIELD_ENDPOINT_TOKEN", "test-token")
        monkeypatch.setenv("BILLED_REQUEST_BUDGET", "1")
        monkeypatch.setattr(auth, "_budget_used", 0)
        refused = _client().post(
            "/api/report/runs",
            json={
                "text": DOCUMENT,
                "workflow": "spectacular",
                "render_report": False,
            },
            headers={"X-Shield-Token": "test-token"},
        )
        assert refused.status_code == 422
        assert auth._budget_used == 0


class TestTheStateMoves:
    def test_the_state_moves_through_the_phases(
        self, harness, channel, doubled_model, three_stub_phases, state_with_acts
    ):
        """Phases done out of the total, as the run goes on."""
        _start()
        assert harness.seen, "the run published no progress"
        counts = [(state.phases_done, state.phases_total) for state in harness.seen]
        assert counts == [(1, 3), (2, 3), (3, 3)]
        assert all(state.status == "running" for state in harness.seen)

    def test_the_report_arrives_with_the_three_acts_and_the_map(
        self, harness, channel, doubled_model, three_stub_phases, state_with_acts
    ):
        run_id = _start().json()["run_id"]
        state = _read(run_id).json()
        assert state["status"] == "completed"
        report = state["report"]
        assert report["status"] == "written"
        for title in ACT_TITLES:
            assert title in report["text"]
        assert MAP_HEADING in report["text"]
        assert report["argument_map_status"] == "completed"

    def test_a_second_read_after_a_dropped_connection_finds_the_report(
        self, harness, channel, doubled_model, three_stub_phases, state_with_acts
    ):
        """The connection drops and comes back: the identifier is enough."""
        run_id = _start().json()["run_id"]
        first = _read(run_id)
        # The connection is gone: another client, another connection.
        second = _read(run_id)
        assert first.status_code == 200
        assert second.status_code == 200
        assert second.json()["report"]["text"] == first.json()["report"]["text"]

    def test_the_state_never_carries_the_text_of_the_request(
        self, harness, channel, doubled_model, three_stub_phases, state_with_acts
    ):
        """The state is the report and the progress — the request's own text
        is not part of it."""
        run_id = _start().json()["run_id"]
        state = _read(run_id).json()
        assert set(state) == {
            "run_id",
            "status",
            "phases_done",
            "phases_total",
            "report",
            "error",
            "started_at",
            "completed_at",
            "expires_at",
            "retention_seconds",
        }
        assert "text" not in state


class TestTheChannelCarriesTheRun:
    def test_the_run_emits_its_progress_on_the_channel(
        self, harness, channel, doubled_model, three_stub_phases, state_with_acts
    ):
        """The wiring the issue names: the analysis pipeline emits on it."""
        run_id = _start().json()["run_id"]
        assert channel.events[0] == ("status", run_id, "running", "spectacular")
        phases = [event for event in channel.events if event[0] == "phase"]
        assert [(event[2], event[4], event[5]) for event in phases] == [
            ("read", 0, 3),
            ("argue", 1, 3),
            ("map", 2, 3),
        ]
        assert all(event[3] == {"status": "completed"} for event in phases)
        assert channel.events[-1] == ("status", run_id, "completed", "")

    def test_the_channel_carries_no_passage_of_the_text(
        self, harness, channel, doubled_model, three_stub_phases, state_with_acts
    ):
        """Names and states only: the phase's own output may quote the text."""
        _start()
        assert DOCUMENT not in json.dumps(
            [event for event in channel.events], default=str
        )


class TestTheFailureIsNamed:
    def test_a_failed_run_leaves_its_named_reason_at_the_same_address(
        self, harness, channel
    ):
        with patch(
            "argumentation_analysis.orchestration.unified_pipeline."
            "run_unified_analysis",
            new=AsyncMock(side_effect=RuntimeError("boom")),
        ):
            run_id = _start().json()["run_id"]

        state = _read(run_id).json()
        assert state["status"] == "failed"
        assert state["error"] == "the run failed (RuntimeError)"
        assert state["report"]["status"] == "not_written"
        assert state["report"]["cause"] == "the run failed (RuntimeError)"
        assert ("error", run_id, "the run failed (RuntimeError)") in channel.events
        assert channel.events[-1] == ("status", run_id, "failed", "")


class TestTheStatedTime:
    def test_the_result_stays_readable_for_the_stated_time(
        self, harness, channel, doubled_model, three_stub_phases, state_with_acts
    ):
        run_id = _start().json()["run_id"]
        harness.clock.advance(STATED_TIME - 1)
        readable = _read(run_id)
        assert readable.status_code == 200
        assert readable.json()["expires_at"] is not None

        harness.clock.advance(2)
        assert _read(run_id).status_code == 404

    def test_the_text_leaves_the_process_when_the_run_ends(
        self, harness, channel, doubled_model, three_stub_phases, state_with_acts
    ):
        """The run needed the text; its reader does not."""
        _start()
        # The process's memory, read to witness what it holds.
        for run in harness.store._runs.values():
            assert run.request is None
