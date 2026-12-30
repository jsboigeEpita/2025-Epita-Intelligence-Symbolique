"""#4347 — the « Spectacular » tab draws the run the visitor asked for.

The tab used to draw an invented analysis: a state that no run had built, a
badge that said so in English, and a tab that stayed open when the API was
down because it needed nothing from it.

It now draws the report run the analysis page already started (#4319): the
same identifier, the same in-memory store, the same stated reading time —
**no second run and no new paid call**. What the route must do, and what this
file measures:

- the sections come from the state the run built, and each one says what it
  holds;
- an empty section names its cause — the phase did not run, it failed, or it
  ran and found nothing — never a zero in place of an absence;
- what leaves is the **closed list** of the fields, and nothing else;
- the text the run was given does not come back, and no internal identifier
  does either;
- a run of the other kind (a debate) answers 404, as does one whose stated
  time has passed, as does a run this process never opened.

The model is a double at the replay seam: no network, no paid call, no JVM.
The document is synthetic and names nothing.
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

from api import proposal_service
from api.proposal_models import CustomWorkflowRequest
from api.proposal_service import ReportRunStore
from api.spectacular_service import SECTION_SPECS
from argumentation_analysis.core.capability_registry import (
    CapabilityRegistry,
    ComponentType,
)
from argumentation_analysis.orchestration import invoke_callables, unified_pipeline
from argumentation_analysis.orchestration.workflow_dsl import WorkflowBuilder
from argumentation_analysis.services import llm_cache, websocket_manager

#: A synthetic document: it names nothing and quotes nothing.
DOCUMENT = "Les bibliotheques de quartier devraient rester ouvertes le soir. " * 3

#: The claim the stubbed extraction writes — the run's own words.
CLAIM = "Les bibliotheques de quartier devraient rester ouvertes le soir."

#: The retention the route states — an hour after the end of the run.
STATED_TIME = 3600

#: The closed list, as the reader names it: the fields that may leave.
CLOSED_FIELDS = {field.key for spec in SECTION_SPECS for field in spec.fields}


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
def phases(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """Two phases, served by stubs: the extraction, and a quality that may fail.

    The stubs return the shape the engine's own phases return, and the real
    state writers turn it into the state: what the tab draws is what the
    engine wrote, not what the test made up.
    """
    holder = SimpleNamespace(
        extraction={"claims": [{"text": CLAIM}]}, quality_fails=False
    )

    async def _extract(_input: Any, ctx: Dict[str, Any]) -> Dict[str, Any]:
        # The engine's phases write into the state themselves; the stub does
        # the same, so the tab draws what the run wrote.
        state = ctx.get("_state_object") or ctx.get("unified_state")
        if state is not None:
            for claim in holder.extraction.get("claims", []):
                state.add_argument(
                    claim["text"], producer="llm_extract", source_quote=claim["text"]
                )
        extraction: Dict[str, Any] = holder.extraction
        return extraction

    async def _quality(_input: Any, _ctx: Dict[str, Any]) -> Dict[str, Any]:
        if holder.quality_fails:
            raise RuntimeError("boom")
        return {"scores": {}}

    registry = CapabilityRegistry()
    registry.register(
        "stub_extraction",
        ComponentType.SERVICE,
        capabilities=["fact_extraction"],
        invoke=_extract,
    )
    registry.register(
        "stub_quality",
        ComponentType.SERVICE,
        capabilities=["argument_quality"],
        invoke=_quality,
    )
    workflow = (
        WorkflowBuilder("spectacular_analysis")
        .add_phase("extract", capability="fact_extraction")
        .add_phase("quality", capability="argument_quality", optional=True)
        .build()
    )
    monkeypatch.setattr(unified_pipeline, "setup_registry", lambda *a, **k: registry)
    monkeypatch.setattr(
        unified_pipeline,
        "get_workflow_catalog",
        lambda: {"spectacular": workflow},
    )
    return holder


@pytest.fixture(autouse=True)
def harness(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """A fresh store, with a clock the test moves."""
    clock = _Clock()
    run_store = ReportRunStore(retention_seconds=STATED_TIME, clock=clock)
    monkeypatch.setattr(proposal_service, "_report_run_store", run_store)
    return SimpleNamespace(store=run_store, clock=clock)


@pytest.fixture(autouse=True)
def channel(monkeypatch: pytest.MonkeyPatch) -> _Channel:
    """The channel the run emits on, recorded."""
    recorder = _Channel()
    monkeypatch.setattr(websocket_manager, "get_websocket_manager", lambda: recorder)
    return recorder


def _client() -> TestClient:
    from api.main import app

    return TestClient(app, raise_server_exceptions=False)


def _start_report() -> Response:
    """The run the analysis page starts (#4319)."""
    return _client().post(
        "/api/report/runs",
        json={"text": DOCUMENT, "workflow": "spectacular", "render_report": True},
    )


def _start_debate() -> Response:
    """The other kind of run (#4339)."""
    return _client().post("/api/debate/runs", json={"text": DOCUMENT})


def _read(run_id: str) -> Response:
    return _client().get(f"/api/spectacular/runs/{run_id}")


def _section(state: Dict[str, Any], key: str) -> Dict[str, Any]:
    return next(section for section in state["sections"] if section["key"] == key)


class TestTheTabDrawsTheRun:
    def test_the_route_answers_the_sections_of_the_run(
        self, harness: SimpleNamespace
    ) -> None:
        run_id = _start_report().json()["run_id"]
        response = _read(run_id)
        assert response.status_code == 200
        state = response.json()
        assert state["run_id"] == run_id
        assert state["status"] == "completed"
        assert state["sections"]

    def test_the_tab_reads_the_run_the_page_started(
        self, harness: SimpleNamespace
    ) -> None:
        """One run, one identifier: the tab reads the report's own run."""
        run_id = _start_report().json()["run_id"]
        report = _client().get(f"/api/report/runs/{run_id}").json()
        spectacular = _read(run_id).json()
        assert spectacular["run_id"] == report["run_id"]
        assert spectacular["started_at"] == report["started_at"]

    def test_a_section_shows_what_the_run_wrote(self, harness: SimpleNamespace) -> None:
        """The extraction section carries the run's own words."""
        run_id = _start_report().json()["run_id"]
        section = _section(_read(run_id).json(), "extraction")
        assert section["status"] == "written"
        arguments = next(f for f in section["fields"] if f["key"] == "arguments")
        assert arguments["value"] == [{"Argument": CLAIM}]
        claims = next(f for f in section["fields"] if f["key"] == "revendications")
        assert claims["value"] == [{"Revendication": CLAIM}]


class TestTheClosedList:
    def test_only_the_named_fields_leave(self, harness: SimpleNamespace) -> None:
        run_id = _start_report().json()["run_id"]
        state = _read(run_id).json()
        for section in state["sections"]:
            for field in section["fields"]:
                assert field["key"] in CLOSED_FIELDS
            assert set(section) <= {
                "key",
                "title",
                "status",
                "cause",
                "fields",
            }

    def test_the_state_carries_no_other_field(self, harness: SimpleNamespace) -> None:
        """The response model is the list: nothing outside it is answered."""
        run_id = _start_report().json()["run_id"]
        state = _read(run_id).json()
        assert set(state) == {
            "run_id",
            "status",
            "phases_done",
            "phases_total",
            "sections",
            "error",
            "started_at",
            "completed_at",
            "expires_at",
            "retention_seconds",
        }

    def test_the_submitted_text_does_not_come_back(
        self, harness: SimpleNamespace
    ) -> None:
        """The state holds the text; the answer does not carry it whole."""
        run_id = _start_report().json()["run_id"]
        body = json.dumps(_read(run_id).json())
        assert "raw_text" not in body
        assert DOCUMENT not in body

    def test_no_internal_identifier_reaches_the_page(
        self, harness: SimpleNamespace
    ) -> None:
        """No ``arg_3``, no field name: a passage is shown by its words."""
        run_id = _start_report().json()["run_id"]
        body = json.dumps(_read(run_id).json())
        assert "arg_1" not in body
        assert "task_1" not in body
        assert CLAIM in body


class TestAnAbsenceIsNamed:
    def test_a_phase_that_did_not_run_is_named(self, harness: SimpleNamespace) -> None:
        """The run carries no such phase: the section says so."""
        run_id = _start_report().json()["run_id"]
        section = _section(_read(run_id).json(), "dung")
        assert section["status"] == "phase_not_run"
        assert section["fields"] == []

    def test_a_phase_that_ran_and_found_nothing_is_named(
        self, harness: SimpleNamespace, phases: SimpleNamespace
    ) -> None:
        """The phase ran, and wrote nothing: said, not shown as a zero."""
        phases.extraction = {}
        run_id = _start_report().json()["run_id"]
        section = _section(_read(run_id).json(), "extraction")
        assert section["status"] == "empty"
        assert section["fields"] == []

    def test_a_phase_that_failed_names_its_cause(
        self, harness: SimpleNamespace, phases: SimpleNamespace
    ) -> None:
        """The failure is named by its phase and its typed sense."""
        phases.quality_fails = True
        run_id = _start_report().json()["run_id"]
        section = _section(_read(run_id).json(), "qualite")
        assert section["status"] == "failed"
        # The phase is named by what it feeds, in French — never by its name
        # in the engine, never by the message of the failure.
        assert "Qualité" in section["cause"]
        assert "boom" not in section["cause"]
        assert "quality" not in section["cause"]

    def test_a_failed_run_leaves_its_named_reason(
        self, harness: SimpleNamespace
    ) -> None:
        with patch(
            "argumentation_analysis.orchestration.unified_pipeline."
            "run_unified_analysis",
            new=AsyncMock(side_effect=RuntimeError("boom")),
        ):
            run_id = _start_report().json()["run_id"]
        state = _read(run_id).json()
        assert state["status"] == "failed"
        assert state["error"] == "the run failed (RuntimeError)"


class TestTheOtherRuns:
    def test_a_debate_run_is_not_readable_at_this_address(
        self, harness: SimpleNamespace
    ) -> None:
        run_id = _start_debate().json()["run_id"]
        assert _read(run_id).status_code == 404

    def test_a_run_this_process_never_opened_answers_404(
        self, harness: SimpleNamespace
    ) -> None:
        assert _read("00000000000000000000000000000000").status_code == 404

    def test_the_result_stops_being_readable_after_the_stated_time(
        self, harness: SimpleNamespace
    ) -> None:
        run_id = _start_report().json()["run_id"]
        harness.clock.advance(STATED_TIME - 1)
        assert _read(run_id).status_code == 200
        harness.clock.advance(2)
        assert _read(run_id).status_code == 404

    def test_the_run_in_progress_is_readable(self, harness: SimpleNamespace) -> None:
        """A tab opened during the run reads what has been written so far."""
        run = harness.store.create(
            CustomWorkflowRequest.model_validate(
                {"text": DOCUMENT, "workflow": "spectacular", "render_report": True}
            )
        )
        harness.store.start(run.run_id)
        harness.store.set_spectacular_material(
            run.run_id,
            SimpleNamespace(identified_arguments={"arg_1": CLAIM}),
            [
                {
                    "phase_name": "extract",
                    "status": "completed",
                    "capability": "fact_extraction",
                    "error_kind": "",
                }
            ],
        )
        state = harness.store.spectacular_run_state(run.run_id)
        assert state is not None
        assert state.status == "running"
        section = next(s for s in state.sections if s.key == "extraction")
        assert section.status == "written"
        assert section.fields[0].value == [{"Argument": CLAIM}]
