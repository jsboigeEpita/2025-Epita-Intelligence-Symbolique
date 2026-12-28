"""#4203 (item 329) — the card by default, and where the panel finds it.

Four claims, one per test:

1. the card is the default arm (``on``), and ``off`` keeps the report of the
   day;
2. the reading travels with the state, so the judged text — built from the
   state alone — carries the card before Act I;
3. a failed reading leaves the whole report and names its cause;
4. the panel's batch reads the card on the pipeline's route and keeps the
   reading beside the state, and the replay finds it again without a call.

Seat-free: the readers are replaced by an in-process function, no corpus, no
key, no network.
"""

from __future__ import annotations

import asyncio
import faulthandler
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List

import pytest

from argumentation_analysis.core.capability_registry import CapabilityRegistry
from argumentation_analysis.core.shared_state import UnifiedAnalysisState
from argumentation_analysis.orchestration.unified_pipeline import run_unified_analysis
from argumentation_analysis.orchestration.workflow_dsl import WorkflowBuilder
from argumentation_analysis.reporting.restitution import reference_reading

DOCUMENT = "Alpha grows slowly. " * 4 + "Beta needs sunlight. " * 4
CARD_HEADING = "### Le document, mouvement par mouvement"


def _reading(count: int = 2) -> Dict[str, Any]:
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


def _reader(prompt: str) -> Dict[str, Any]:
    return _reading(1 if "<document>" in prompt else 2)


def _run(context: Dict[str, Any] | None = None, render: bool = True):
    state = UnifiedAnalysisState(DOCUMENT)
    state.act1_framing = "First act."
    state.act2_narrative = "Second act."
    state.act3_conclusion = "Third act."
    workflow = (
        WorkflowBuilder("test")
        .add_phase("missing", capability="not_registered", optional=True)
        .build()
    )
    return state, asyncio.run(
        run_unified_analysis(
            DOCUMENT,
            registry=CapabilityRegistry(),
            custom_workflow=workflow,
            state=state,
            render_restitution=render,
            context=context,
        )
    )


# --- 1. the default arm -----------------------------------------------------


def test_the_default_arm_reads_the_card_on_the_pipeline_route(monkeypatch):
    monkeypatch.delenv(reference_reading.ARGUMENT_MAP_ENV_VAR, raising=False)
    state, result = _run({"argument_map_reader": _reader})
    assert result["argument_map_status"] == "completed"
    # The reading travels with the state: the judged text is built from the
    # state alone.
    assert state.argument_map_reading["mouvements"]
    assert result["argument_map_reading"] == state.argument_map_reading


def test_the_reading_route_needs_no_report(monkeypatch):
    """A run that renders no report can still ask for the card alone."""
    monkeypatch.delenv(reference_reading.ARGUMENT_MAP_ENV_VAR, raising=False)
    state, result = _run(
        {
            "argument_map": "on",
            "argument_map_reader": _reader,
            "argument_map_reading": True,
        },
        render=False,
    )
    assert "restitution_report" not in result
    assert result["argument_map_reading"]["mouvements"]
    assert state.argument_map_reading["mouvements"]


def test_a_run_that_asks_for_nothing_reads_nothing(monkeypatch):
    """The reading route is opt-in per run: no report, no card, no call."""
    monkeypatch.delenv(reference_reading.ARGUMENT_MAP_ENV_VAR, raising=False)
    calls: List[str] = []

    def reader(prompt: str) -> Dict[str, Any]:
        calls.append(prompt)
        return _reading(2)

    state, result = _run({"argument_map": "on"}, render=False)
    assert calls == []
    assert "argument_map_reading" not in result
    assert not hasattr(state, "argument_map_reading")


def test_a_reader_without_a_route_is_refused_before_the_run(monkeypatch):
    """An explicit reader needs a route: the report, or the reading."""
    monkeypatch.delenv(reference_reading.ARGUMENT_MAP_ENV_VAR, raising=False)
    with pytest.raises(ValueError, match="requires restitution"):
        _run({"argument_map": "on", "argument_map_reader": _reader}, render=False)


# --- 2. the judged text carries the card ------------------------------------


def _state_with_card() -> Dict[str, Any]:
    from argumentation_analysis.reporting.restitution.reference_reading import (
        read_reference,
    )

    reading = read_reference(DOCUMENT, _reader)
    return {
        "raw_text": DOCUMENT,
        "act1_framing": "First act.",
        "act2_narrative": "Second act.",
        "act3_conclusion": "Third act.",
        "identified_arguments": {},
        "identified_fallacies": {},
        "counter_arguments": {},
        "argument_quality_scores": {},
        "coverage_review": {},
        "argument_map_reading": reading,
    }


def test_the_judged_text_carries_the_card_before_act_one():
    from scripts.dataset.render_campaign_reading_folder import pipeline_full_text

    st = _state_with_card()
    text = pipeline_full_text(st, None, "doc_A", {"status": "ok"})
    assert CARD_HEADING in text
    assert text.index(CARD_HEADING) < text.index("### Acte I — cadrage")
    assert "Both plants need care." in text


def test_a_state_without_a_card_is_read_as_it_was():
    from scripts.dataset.render_campaign_reading_folder import pipeline_full_text

    st = _state_with_card()
    st.pop("argument_map_reading")
    text = pipeline_full_text(st, None, "doc_A", {"status": "ok"})
    assert CARD_HEADING not in text
    assert text.index("### Acte I — cadrage") < text.index("### Acte II — récit")


# --- 3. a failed reading ----------------------------------------------------


def test_a_failed_reading_names_its_cause_and_keeps_the_report():
    class Refused(Exception):
        status_code = 401

    def reader(prompt: str) -> Dict[str, Any]:
        raise Refused("echo of Alpha grows slowly.")

    _, result = _run({"argument_map": "on", "argument_map_reader": reader})
    assert result["argument_map_status"] == "failed"
    assert result["argument_map_cause"] == "Refused (HTTP 401)"
    # The whole report is kept, and the cause names no passage.
    assert result["restitution_report"].markdown
    assert "Alpha" not in result["argument_map_cause"]


# --- 4. the panel's batch and the replay ------------------------------------

BATCH = (
    Path(__file__).resolve().parents[5] / "scripts" / "dataset" / "run_corpus_batch.py"
)


def _load_runner():
    spec = importlib.util.spec_from_file_location(
        "run_corpus_batch_under_test_4203", BATCH
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(autouse=True)
def _disarm_teardown_watchdog():
    yield
    faulthandler.cancel_dump_traceback_later()


@pytest.mark.asyncio
async def test_the_batch_asks_for_the_reading_and_keeps_it_beside_the_state(
    tmp_path, monkeypatch
):
    monkeypatch.delenv(reference_reading.ARGUMENT_MAP_ENV_VAR, raising=False)
    runner = _load_runner()
    calls: List[Dict[str, Any]] = []
    reading = _reading(2)

    async def fake_pipeline(*args, **kwargs):
        calls.append(kwargs)
        return {
            "analysis_outcome": {"status": "ok"},
            "state_snapshot": {"raw_text": DOCUMENT},
            "argument_map_reading": reading,
        }

    readings_dir = tmp_path / "readings"
    await runner._run_single(
        text=DOCUMENT,
        source_name="Synthetic Source",
        opaque_id_str="synthetic_doc_a",
        workflow="spectacular",
        metadata={"discourse_type": "political", "era": "unknown"},
        state_dumps_dir=tmp_path / "dumps",
        signatures_dir=tmp_path / "sigs",
        skip_existing=False,
        pipeline_fn=fake_pipeline,
        sanitize_fn=lambda state: dict(state),
        readings_dir=readings_dir,
    )

    assert calls[0]["context"]["argument_map_reading"] is True
    kept = readings_dir / "synthetic_doc_a.json"
    assert kept.is_file()
    assert json.loads(kept.read_text(encoding="utf-8"))["mouvements"]


@pytest.mark.asyncio
async def test_the_batch_reads_nothing_when_the_arm_is_off(tmp_path, monkeypatch):
    monkeypatch.setenv(reference_reading.ARGUMENT_MAP_ENV_VAR, "off")
    runner = _load_runner()
    calls: List[Dict[str, Any]] = []

    async def fake_pipeline(*args, **kwargs):
        calls.append(kwargs)
        return {"analysis_outcome": {"status": "ok"}, "state_snapshot": {}}

    readings_dir = tmp_path / "readings"
    await runner._run_single(
        text=DOCUMENT,
        source_name="Synthetic Source",
        opaque_id_str="synthetic_doc_a",
        workflow="spectacular",
        metadata={"discourse_type": "political", "era": "unknown"},
        state_dumps_dir=tmp_path / "dumps",
        signatures_dir=tmp_path / "sigs",
        skip_existing=False,
        pipeline_fn=fake_pipeline,
        sanitize_fn=lambda state: dict(state),
        readings_dir=readings_dir,
    )

    assert "argument_map_reading" not in calls[0]["context"]
    assert not readings_dir.exists()


def test_the_replay_finds_the_reading_without_a_call(tmp_path):
    from scripts.panel.replay_acts import reading_entry

    readings = tmp_path / "readings"
    readings.mkdir()
    (readings / "doc_A.json").write_text(
        json.dumps(_reading(2), ensure_ascii=False), encoding="utf-8"
    )
    entry = reading_entry("doc_A", {}, tmp_path)
    assert entry["found"] is True
    assert entry["source"] == "file"
    assert entry["movements"] == 2
    assert entry["sha256"]


def test_the_replay_finds_the_reading_the_state_carries(tmp_path):
    from scripts.panel.replay_acts import reading_entry

    state = {"argument_map_reading": _reading(1)}
    entry = reading_entry("doc_B", state, tmp_path)
    assert entry["found"] is True
    assert entry["source"] == "state"
    assert entry["movements"] == 1


def test_a_document_without_a_card_says_so(tmp_path):
    from scripts.panel.replay_acts import reading_entry

    entry = reading_entry("doc_C", {}, tmp_path)
    assert entry["found"] is False
    assert entry["movements"] == 0
