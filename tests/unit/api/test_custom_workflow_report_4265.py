"""#4265 (item 349) — the REST route can return the readable report.

The route is the served one; the model is a double at the replay seam and the
workflow is one empty phase: no network, no paid call. The document is
synthetic and names nothing.

What the issue asks of the route:

- the report is asked for explicitly, off by default (the acts and the map
  cost model calls);
- the response carries the report, and the argument map it carries;
- a call that fails is named, and the report survives it;
- a report that could not be written is named too;
- the option is refused by name on the modes that cannot honour it — and a
  refused request costs no billed unit (#2820).
"""

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import openai
import pytest
from fastapi.testclient import TestClient

from argumentation_analysis.core.capability_registry import CapabilityRegistry
from argumentation_analysis.orchestration import invoke_callables, unified_pipeline
from argumentation_analysis.orchestration.workflow_dsl import WorkflowBuilder
from argumentation_analysis.reporting.restitution import reference_reading
from argumentation_analysis.services import llm_cache

DOCUMENT = "Alpha grows slowly. " * 4 + "Beta needs sunlight. " * 4
MAP_HEADING = "## Le document, mouvement par mouvement"
ACT_TITLES = (
    "Acte I — Mise en situation",
    "Acte II — Récit dialectique",
    "Acte III — Conclusion actionnable",
)


class RefusedReading(RuntimeError):
    """A refused call — the type and the status are what the cause names."""

    status_code = 401


def _reading(count):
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
    return {"these_d_ensemble": "Both plants need care.", "mouvements": rows[:count]}


@pytest.fixture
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
        answer = _reading(1 if "<document>" in prompt else 2)
        message = SimpleNamespace(content="Voici : " + json.dumps(answer))
        return SimpleNamespace(choices=[SimpleNamespace(message=message)])

    monkeypatch.setattr(llm_cache, "cached_raw_chat_completion_sync", send)
    return seen


@pytest.fixture
def one_empty_phase(monkeypatch):
    """One optional phase, no capability behind it: the DAG does nothing."""
    workflow = (
        WorkflowBuilder("light")
        .add_phase("noop", capability="not_registered", optional=True)
        .build()
    )
    monkeypatch.setattr(
        unified_pipeline, "setup_registry", lambda *a, **k: CapabilityRegistry()
    )
    monkeypatch.setattr(
        unified_pipeline, "get_workflow_catalog", lambda: {"light": workflow}
    )


@pytest.fixture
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


def _post(payload):
    from api.main import app

    client = TestClient(app, raise_server_exceptions=False)
    return client.post("/api/workflow/custom", json=payload)


class TestTheReportIsReturned:
    def test_the_route_returns_the_report_and_the_map(
        self, doubled_model, one_empty_phase, state_with_acts
    ):
        """The three acts and the argument map reach the caller."""
        response = _post({"text": DOCUMENT, "workflow": "light", "render_report": True})
        assert response.status_code == 200
        report = response.json()["report"]
        assert report["status"] == "written"
        for title in ACT_TITLES:
            assert title in report["text"]
        assert MAP_HEADING in report["text"]
        assert report["argument_map_status"] == "completed"
        assert report["argument_map_cause"] is None

    def test_without_the_option_no_report_is_returned(
        self, doubled_model, one_empty_phase, state_with_acts
    ):
        """The option is off by default, and costs nothing: no call at all."""
        response = _post({"text": DOCUMENT, "workflow": "light"})
        assert response.status_code == 200
        assert response.json()["report"] is None
        assert doubled_model.calls == []

    def test_the_conversational_mode_asks_its_engine_for_the_report(self):
        """The conversational engine renders the report it is asked for."""
        engine = AsyncMock(
            return_value={
                "workflow_name": "conversational",
                "restitution_report": SimpleNamespace(
                    markdown="## Acte I — Mise en situation\n\nun acte."
                ),
            }
        )
        with patch(
            "argumentation_analysis.orchestration.conversational_orchestrator."
            "run_conversational_analysis",
            new=engine,
        ):
            response = _post(
                {
                    "text": DOCUMENT,
                    "workflow": "light",
                    "orchestration_mode": "conversational",
                    "render_report": True,
                }
            )
        assert response.status_code == 200
        assert engine.call_args.kwargs["render_restitution"] is True
        report = response.json()["report"]
        assert report["status"] == "written"
        assert "Acte I" in report["text"]


class TestTheFailureIsNamed:
    def test_a_failed_call_is_named_and_the_report_survives(
        self, monkeypatch, doubled_model, one_empty_phase, state_with_acts
    ):
        """A refused reading costs the map, never the report — and is named.

        ``doubled_model`` gives the route: on a seat without keys the reading
        would otherwise stop before the call, for another cause.
        """

        def refuse(client, **kwargs):
            raise RefusedReading("refused (HTTP 401)")

        monkeypatch.setattr(llm_cache, "cached_raw_chat_completion_sync", refuse)
        response = _post({"text": DOCUMENT, "workflow": "light", "render_report": True})
        assert response.status_code == 200
        report = response.json()["report"]
        assert report["status"] == "written"
        assert report["argument_map_status"] == "failed"
        assert "RefusedReading" in report["argument_map_cause"]
        assert "401" in report["argument_map_cause"]

    def test_a_report_that_could_not_be_written_is_named(
        self, monkeypatch, doubled_model, one_empty_phase, state_with_acts
    ):
        """The cause of a broken render travels with the result, by type."""
        from argumentation_analysis.reporting.restitution import pipeline_adapter

        def boom(*args, **kwargs):
            raise ValueError("the state cannot be read")

        monkeypatch.setattr(pipeline_adapter, "render_spectacular_restitution", boom)
        response = _post({"text": DOCUMENT, "workflow": "light", "render_report": True})
        assert response.status_code == 200
        report = response.json()["report"]
        assert report["status"] == "not_written"
        assert report["text"] is None
        assert report["cause"] == "ValueError"


class TestTheOptionIsRefusedByName:
    def test_a_mode_that_writes_no_report_is_refused(self):
        """The refusal names the option and the mode — nothing runs."""
        engine = AsyncMock()
        with patch(
            "argumentation_analysis.orchestration.unified_pipeline."
            "run_unified_analysis",
            new=engine,
        ):
            response = _post(
                {
                    "text": DOCUMENT,
                    "workflow": "light",
                    "orchestration_mode": "hierarchical",
                    "render_report": True,
                }
            )
        assert response.status_code == 422
        detail = json.dumps(response.json()["detail"], ensure_ascii=False)
        assert "render_report" in detail
        assert "hierarchical" in detail
        engine.assert_not_awaited()

    def test_the_conversational_workflow_under_the_pipeline_mode_is_refused(self):
        """That workflow runs the conversational engine, which is not asked."""
        response = _post(
            {
                "text": DOCUMENT,
                "workflow": "conversational",
                "orchestration_mode": "pipeline",
                "render_report": True,
            }
        )
        assert response.status_code == 422
        detail = json.dumps(response.json()["detail"], ensure_ascii=False)
        assert "render_report" in detail
        assert "conversational" in detail

    @pytest.mark.parametrize(
        ("mode", "asked_for_the_report"),
        [("conversational", True), ("pipeline", False)],
    )
    def test_the_conversational_workflow_follows_the_mode(
        self, mode, asked_for_the_report
    ):
        """One workflow, two modes. The conversational mode calls its engine
        itself and hands it the option; the pipeline mode cannot, and refuses."""
        engine = AsyncMock(
            return_value={
                "workflow_name": "conversational",
                "restitution_report": SimpleNamespace(markdown="un acte."),
            }
        )
        with patch(
            "argumentation_analysis.orchestration.conversational_orchestrator."
            "run_conversational_analysis",
            new=engine,
        ):
            response = _post(
                {
                    "text": DOCUMENT,
                    "workflow": "conversational",
                    "orchestration_mode": mode,
                    "render_report": True,
                }
            )
        if asked_for_the_report:
            assert response.status_code == 200
            assert engine.call_args.kwargs["render_restitution"] is True
            assert response.json()["report"]["status"] == "written"
        else:
            assert response.status_code == 422
            engine.assert_not_awaited()

    def test_a_refused_request_costs_no_billed_unit(self, monkeypatch):
        """#2820 — the budget counts accepted requests: a refusal spends none."""
        from api import auth

        monkeypatch.setattr(auth, "_budget_used", 0)
        monkeypatch.setenv("BILLED_REQUEST_BUDGET", "1")
        refused = _post(
            {
                "text": DOCUMENT,
                "workflow": "light",
                "orchestration_mode": "hierarchical",
                "render_report": True,
            }
        )
        assert refused.status_code == 422
        assert auth._budget_used == 0, (
            "#4265: a refused request kept its reserved unit — the budget counts "
            "accepted cost-bearing requests, and this one ran nothing"
        )
