"""#4339 — the debate page asks for a run, gets an identifier, reads its state.

The debate phase is a stub and the model is a double at the replay seam: no
network, no paid call, no JVM. The text is synthetic and names nothing.

What the issue asks of the route:

- the request answers at once with the identifier of the run;
- the state route gives the phases done out of the total, then the exchanges
  the debate wrote — read from the state the run built, because the summarised
  snapshot the synchronous route returns carries only their count;
- a field the run does not have is told absent, never filled: the run records
  no speaker and no score per argument;
- the state never carries the text the run was given, and neither does it
  carry the transcript's topic, which is the first hundred characters of it;
- a run that fails leaves its named reason at the same address;
- the result stays readable for the stated time after the end;
- one store for both: a report run is not readable at the debate's address,
  and a debate run is not readable at the report's.
"""

import json
from datetime import datetime, timedelta
from types import SimpleNamespace
from typing import Any, Dict, List, Tuple
from unittest.mock import AsyncMock, patch

import openai
import pytest
from fastapi.testclient import TestClient
from httpx import Response

from api import auth, proposal_service
from api.proposal_models import CustomWorkflowRequest
from api.proposal_service import ReportRunStore
from argumentation_analysis.core.capability_registry import (
    CapabilityRegistry,
    ComponentType,
)
from argumentation_analysis.orchestration import invoke_callables, unified_pipeline
from argumentation_analysis.orchestration.workflow_dsl import WorkflowBuilder
from argumentation_analysis.services import llm_cache, websocket_manager

#: A synthetic subject: it names nothing and quotes nothing.
DOCUMENT = "Les bibliotheques de quartier devraient rester ouvertes le soir. " * 3

#: The two exchanges the stubbed debate phase writes. They are the engine's
#: own shape: what one side defends, what the other answers.
POINT = (
    "L'ouverture du soir rendrait le lieu de travail le plus fiable pour les etudiants."
)
REBUTTAL = "Cette affluence rendrait le silence impossible et les etudiants migreraient chez eux."

#: The retention the route states — an hour after the end of the run.
STATED_TIME = 3600


class _Clock:
    """A clock the test moves: the stated time is what the test says."""

    def __init__(self) -> None:
        self.now = datetime(2026, 12, 30, 9, 0, 0)

    def __call__(self) -> datetime:
        return self.now

    def advance(self, seconds: int) -> None:
        self.now += timedelta(seconds=seconds)


class _Channel:
    """The channel, recorded: what the run emits, in order."""

    def __init__(self) -> None:
        self.events: List[Tuple[Any, ...]] = []

    async def broadcast_status(
        self, session_id: str, status: str, detail: str = ""
    ) -> None:
        self.events.append(("status", session_id, status, detail))

    async def broadcast_phase_result(
        self,
        session_id: str,
        phase_name: str,
        result: Any,
        phase_index: int = 0,
        total_phases: int = 0,
    ) -> None:
        self.events.append(
            ("phase", session_id, phase_name, result, phase_index, total_phases)
        )

    async def broadcast_error(self, session_id: str, error: str) -> None:
        self.events.append(("error", session_id, error))


@pytest.fixture(autouse=True)
def doubled_model(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """A model that would answer, and is counted: the run must not need it."""
    seen = SimpleNamespace(model="swift-1.5-27b", clients=[], calls=[])
    monkeypatch.setattr(
        invoke_callables,
        "_resolve_llm_route",
        lambda: ("test-key", "http://route.invalid/v1", seen.model, "openai"),
    )
    monkeypatch.setattr(
        openai, "OpenAI", lambda **kwargs: seen.clients.append(kwargs) or "client"
    )

    def send(client: Any, **kwargs: Any) -> Any:
        seen.calls.append(kwargs)
        message = SimpleNamespace(content="{}")
        return SimpleNamespace(choices=[SimpleNamespace(message=message)])

    monkeypatch.setattr(llm_cache, "cached_raw_chat_completion_sync", send)
    return seen


@pytest.fixture(autouse=True)
def debate_phase(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """One phase, served by a stub, that writes what a debate writes.

    The stub returns the shape the engine's own phase returns, and the real
    state writer turns it into a transcript: the exchanges are the ones the
    engine stores, not the ones the test made up.
    """
    holder = SimpleNamespace(output=None)

    def _output() -> Dict[str, Any]:
        return {
            "winner": "Agent B",
            "llm_debate_assessment": {
                "key_exchanges": [
                    {"agent_a_point": POINT, "agent_b_rebuttal": REBUTTAL},
                ]
            },
            "debate_quality": 4,
            "debate_quality_source": "llm",
        }

    holder.output = _output()

    async def _invoke(_input: Any, _ctx: Dict[str, Any]) -> Dict[str, Any]:
        output: Dict[str, Any] = holder.output
        return output

    registry = CapabilityRegistry()
    registry.register(
        "stub_debate",
        ComponentType.SERVICE,
        capabilities=["adversarial_debate"],
        invoke=_invoke,
    )
    workflow = (
        WorkflowBuilder("debate_tournament")
        .add_phase("debate_rounds", capability="adversarial_debate")
        .build()
    )
    monkeypatch.setattr(unified_pipeline, "setup_registry", lambda *a, **k: registry)
    monkeypatch.setattr(
        unified_pipeline,
        "get_workflow_catalog",
        lambda: {"debate_tournament": workflow},
    )
    return holder


@pytest.fixture(autouse=True)
def harness(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """A fresh store, watched: every progress the run publishes is recorded."""
    clock = _Clock()
    run_store = ReportRunStore(retention_seconds=STATED_TIME, clock=clock)
    seen: List[Any] = []
    original = run_store.set_progress

    def watched(run_id: str, phases_done: int, phases_total: int) -> None:
        original(run_id, phases_done, phases_total)
        seen.append(run_store.debate_state(run_id))

    monkeypatch.setattr(run_store, "set_progress", watched)
    monkeypatch.setattr(proposal_service, "_report_run_store", run_store)
    return SimpleNamespace(store=run_store, seen=seen, clock=clock)


@pytest.fixture(autouse=True)
def channel(monkeypatch: pytest.MonkeyPatch) -> _Channel:
    """The channel the run emits on, recorded."""
    recorder = _Channel()
    monkeypatch.setattr(websocket_manager, "get_websocket_manager", lambda: recorder)
    return recorder


def _client() -> TestClient:
    from api.main import app

    return TestClient(app, raise_server_exceptions=False)


def _start(**extra: Any) -> Response:
    payload: Dict[str, Any] = {"text": DOCUMENT}
    payload.update(extra)
    return _client().post("/api/debate/runs", json=payload)


def _read(run_id: str) -> Response:
    return _client().get(f"/api/debate/runs/{run_id}")


def _report_request() -> CustomWorkflowRequest:
    """A report run's request — the other kind, in the same store."""
    return CustomWorkflowRequest.model_validate(
        {"text": DOCUMENT, "workflow": "spectacular", "render_report": True}
    )


class TestTheRequestAnswersAtOnce:
    def test_the_request_answers_with_the_identifier_of_the_run(
        self, harness: SimpleNamespace
    ) -> None:
        response = _start()
        assert response.status_code == 202
        accepted = response.json()
        assert accepted["status"] == "queued"
        assert accepted["run_id"]
        assert accepted["websocket"] == f"/ws/analysis/{accepted['run_id']}"
        assert accepted["retention_seconds"] == STATED_TIME

    def test_the_workflow_is_not_a_parameter_of_the_request(
        self, harness: SimpleNamespace
    ) -> None:
        """The page draws one debate; a body naming another is refused."""
        response = _start(workflow="spectacular")
        assert response.status_code == 422

    def test_a_request_that_asks_for_no_text_is_refused(
        self, harness: SimpleNamespace
    ) -> None:
        response = _client().post("/api/debate/runs", json={"text": ""})
        assert response.status_code == 422

    def test_a_refused_request_costs_no_billed_unit(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """#2820 — the budget counts accepted requests: a refusal spends none."""
        monkeypatch.delenv("SHIELD_ALLOW_ANONYMOUS", raising=False)
        monkeypatch.setenv("SHIELD_ENDPOINT_TOKEN", "test-token")
        monkeypatch.setenv("BILLED_REQUEST_BUDGET", "1")
        monkeypatch.setattr(auth, "_budget_used", 0)
        refused = _client().post(
            "/api/debate/runs",
            json={"text": ""},
            headers={"X-Shield-Token": "test-token"},
        )
        assert refused.status_code == 422
        assert auth._budget_used == 0


class TestTheStateCarriesTheDebate:
    def test_the_state_moves_through_the_phases(
        self, harness: SimpleNamespace, channel: _Channel
    ) -> None:
        _start()
        assert harness.seen, "the run published no progress"
        counts = [(state.phases_done, state.phases_total) for state in harness.seen]
        assert counts == [(1, 1)]
        assert all(state.status == "running" for state in harness.seen)

    def test_the_state_carries_the_exchanges_the_debate_wrote(
        self, harness: SimpleNamespace, channel: _Channel
    ) -> None:
        """The exchanges are read from the state the run built."""
        run_id = _start().json()["run_id"]
        state = _read(run_id).json()
        assert state["status"] == "completed"
        debate = state["debate"]
        assert debate["status"] == "written"
        assert debate["transcripts"] == 1
        assert len(debate["exchanges"]) == 1
        exchange = debate["exchanges"][0]
        assert exchange["point"] == POINT
        assert exchange["rebuttal"] == REBUTTAL
        assert debate["winner"] == "Agent B"
        assert debate["quality"] == 4
        assert debate["quality_source"] == "llm"

    def test_the_fields_the_run_does_not_have_are_told_absent(
        self, harness: SimpleNamespace, channel: _Channel
    ) -> None:
        """No speaker, no score per argument: told absent, never filled."""
        run_id = _start().json()["run_id"]
        debate = _read(run_id).json()["debate"]
        assert debate["speakers"] is None
        assert debate["scores"] is None

    def test_the_state_never_carries_the_text_of_the_request(
        self, harness: SimpleNamespace, channel: _Channel
    ) -> None:
        """The state is the debate and the progress — the request's own text is
        not part of it, and neither is the transcript's topic, which is the
        first hundred characters of that text."""
        run_id = _start().json()["run_id"]
        state = _read(run_id).json()
        assert set(state) == {
            "run_id",
            "status",
            "phases_done",
            "phases_total",
            "debate",
            "error",
            "started_at",
            "completed_at",
            "expires_at",
            "retention_seconds",
        }
        assert "text" not in state
        assert "topic" not in json.dumps(state)
        assert DOCUMENT not in json.dumps(state)

    def test_a_debate_run_writes_no_report(
        self, harness: SimpleNamespace, channel: _Channel
    ) -> None:
        """The page draws the exchanges; the three acts are not asked for."""
        run_id = _start().json()["run_id"]
        state = _read(run_id).json()
        assert "report" not in state


class TestTheFailureIsNamed:
    def test_a_failed_run_leaves_its_named_reason_at_the_same_address(
        self, harness: SimpleNamespace
    ) -> None:
        with patch(
            "argumentation_analysis.orchestration.unified_pipeline."
            "run_unified_analysis",
            new=AsyncMock(side_effect=RuntimeError("boom")),
        ):
            run_id = _start().json()["run_id"]

        state = _read(run_id).json()
        assert state["status"] == "failed"
        assert state["error"] == "the run failed (RuntimeError)"
        assert state["debate"]["status"] == "not_written"
        assert state["debate"]["cause"] == "the run failed (RuntimeError)"

    def test_a_debate_that_wrote_no_exchange_is_named(
        self,
        harness: SimpleNamespace,
        channel: _Channel,
        debate_phase: SimpleNamespace,
    ) -> None:
        """The phase completed, and the state holds no exchange: said, not shown
        as an empty debate."""
        debate_phase.output = {"winner": None}
        run_id = _start().json()["run_id"]
        debate = _read(run_id).json()["debate"]
        assert debate["status"] == "not_written"
        assert debate["cause"]
        assert debate["exchanges"] == []


class TestTheStatedTime:
    def test_the_result_stays_readable_for_the_stated_time(
        self, harness: SimpleNamespace, channel: _Channel
    ) -> None:
        run_id = _start().json()["run_id"]
        harness.clock.advance(STATED_TIME - 1)
        readable = _read(run_id)
        assert readable.status_code == 200
        assert readable.json()["expires_at"] is not None

        harness.clock.advance(2)
        assert _read(run_id).status_code == 404

    def test_the_text_leaves_the_process_when_the_run_ends(
        self, harness: SimpleNamespace, channel: _Channel
    ) -> None:
        """The run needed the text; its reader does not."""
        _start()
        for run in harness.store._runs.values():
            assert run.request is None


class TestOneStoreForBoth:
    def test_a_report_run_is_not_readable_at_the_debate_address(
        self, harness: SimpleNamespace
    ) -> None:
        report_run = harness.store.create(_report_request())
        assert _read(report_run.run_id).status_code == 404

    def test_a_debate_run_is_not_readable_at_the_report_address(
        self, harness: SimpleNamespace, channel: _Channel
    ) -> None:
        run_id = _start().json()["run_id"]
        assert _client().get(f"/api/report/runs/{run_id}").status_code == 404

    def test_both_kinds_live_in_the_same_store(
        self, harness: SimpleNamespace, channel: _Channel
    ) -> None:
        report_run = harness.store.create(_report_request())
        debate_run = _start().json()["run_id"]
        assert set(harness.store._runs) == {report_run.run_id, debate_run}


class TestTheChannelCarriesTheRun:
    def test_the_run_emits_its_progress_on_the_channel(
        self, harness: SimpleNamespace, channel: _Channel
    ) -> None:
        run_id = _start().json()["run_id"]
        assert channel.events[0] == ("status", run_id, "running", "debate_tournament")
        phases = [event for event in channel.events if event[0] == "phase"]
        assert [(event[2], event[4], event[5]) for event in phases] == [
            ("debate_rounds", 0, 1),
        ]
        assert channel.events[-1] == ("status", run_id, "completed", "")

    def test_the_channel_carries_no_passage_of_the_text(
        self, harness: SimpleNamespace, channel: _Channel
    ) -> None:
        _start()
        assert DOCUMENT not in json.dumps(
            [event for event in channel.events], default=str
        )
