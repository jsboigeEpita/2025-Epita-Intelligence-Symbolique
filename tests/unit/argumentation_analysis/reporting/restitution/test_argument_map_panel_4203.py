"""#4203 (item 329) — the card by default, and where the panel finds it.

Four claims, one per test:

1. the card is the default arm (``on``), and ``off`` keeps the report of the
   day;
2. the reading travels with the state, so the judged text — built from the
   state alone — carries the card before Act I, as long as the report route
   measures it (#4257);
3. a failed reading leaves the whole report and names its cause;
4. the panel's batch takes the card after the document's time limit, on the
   pipeline's route (#4257), keeps the reading beside the state, and the
   replay finds it again without a call.

Seat-free: the readers are replaced by an in-process function, no corpus, no
key, no network.
"""

from __future__ import annotations

import asyncio
import faulthandler
import importlib.util
import json
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List

import pytest

from argumentation_analysis.core.capability_registry import CapabilityRegistry
from argumentation_analysis.core.shared_state import UnifiedAnalysisState
from argumentation_analysis.orchestration import invoke_callables
from argumentation_analysis.orchestration.unified_pipeline import (
    read_argument_map,
    run_unified_analysis,
)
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


def _install_readers(monkeypatch, reader) -> None:
    """The pipeline's own readers, replaced where the route builds them."""
    monkeypatch.setattr(
        invoke_callables,
        "_make_argument_map_readers",
        lambda deadline=None: (reader, None),
    )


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


def test_a_caller_reads_the_card_alone_on_the_pipeline_route(monkeypatch):
    """A run that renders no report reads nothing (#4257): the caller that
    bounds the run takes the card itself, on the pipeline's route."""
    monkeypatch.delenv(reference_reading.ARGUMENT_MAP_ENV_VAR, raising=False)
    state, result = _run({"argument_map": "on"}, render=False)
    assert "restitution_report" not in result
    assert "argument_map_reading" not in result
    outcome = asyncio.run(read_argument_map(state, _reader))
    assert outcome["argument_map_status"] == "completed"
    assert outcome["argument_map_reading"]["mouvements"]
    assert state.argument_map_reading == outcome["argument_map_reading"]


def test_a_run_that_asks_for_nothing_reads_nothing(monkeypatch):
    """The reading route is opt-in per run: no report, no card, no call. The
    context key the batch used to hand the pipeline is no route any more."""
    monkeypatch.delenv(reference_reading.ARGUMENT_MAP_ENV_VAR, raising=False)
    sent: List[str] = []
    _install_readers(monkeypatch, lambda prompt: sent.append(prompt) or _reading(2))

    state, result = _run(
        {"argument_map": "on", "argument_map_reading": True}, render=False
    )
    assert sent == []
    assert "argument_map_reading" not in result
    assert not hasattr(state, "argument_map_reading")


def test_a_reader_without_a_route_is_refused_before_the_run(monkeypatch):
    """An explicit reader needs the report: nothing else reads it in a run."""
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


# --- 2b. the card's length (#4257) -------------------------------------------

ACT_THREE_HEAD = "Third act.\n\n### Comment se faire son avis\n"


def _rich_state(
    act3: str, synthesis: str, act1: str = "First act.", act2: str = "Second act."
) -> Dict[str, Any]:
    """A state whose card has more to say than its skeleton."""
    chunks = [
        f"Mouvement {i} : cette proposition singulière décrit un choix public. "
        + "Une justification locale éclaire la discussion. " * 14
        for i in range(4)
    ]
    starts = [sum(map(len, chunks[:i])) for i in range(4)]
    rows = [
        {
            "start": starts[i],
            "debut": f"Mouvement {i} : cette proposition singulière décrit un choix public.",
            "citation": f"Mouvement {i} : cette proposition singulière décrit un choix public.",
            "quote_at": starts[i],
            "fait": f"Présente le mouvement {i}.",
            "these": "Une idée.",
            "raisons": ["Une raison."],
            "role": ["these_centrale", "pilier", "recit", "concession"][i],
        }
        for i in range(4)
    ]
    return {
        "raw_text": "".join(chunks),
        "argument_provenance": {
            f"u{i}": {"offset": starts[i], "source_quote": chunks[i][:70]}
            for i in range(4)
        },
        "analysis_coverage": {"fallacy_per_argument": {"unit_ids": ["u0", "u1"]}},
        "identified_fallacies": {
            "a": {
                "target_argument_id": "u0",
                "type": "exemple",
                "family": "famille",
                "confidence": 0.8,
                "justification": "Une justification.",
            },
            "b": {
                "target_argument_id": "u1",
                "type": "autre",
                "family": "famille",
                "confidence": 0.7,
            },
        },
        "counter_arguments": [
            {
                "target_arg_id": "u2",
                "counter_content": "Une objection.",
                "validation": {"is_valid_attack": True},
                "score": 0.8,
            }
        ],
        "argument_quality_scores": {"u1": {"overall": 0.7}},
        "coverage_review": {
            "items": [
                {
                    "offset": starts[3],
                    "quote": chunks[3][:50],
                    "class": "formal",
                    "lens": "Dung",
                    "routed": {
                        "status": "answered",
                        "finding": {"message": "Verdict inventé."},
                    },
                }
            ]
        },
        "act1_framing": act1,
        "act2_narrative": act2,
        "act3_conclusion": act3,
        "narrative_synthesis": synthesis,
        "argument_map_reading": {
            "these_d_ensemble": "Une thèse.",
            "ouverture": "Une ouverture.",
            "cloture": "Une clôture.",
            "mouvements": rows,
        },
    }


def _judged(st: Dict[str, Any]) -> str:
    from scripts.dataset.render_campaign_reading_folder import pipeline_full_text

    return pipeline_full_text(st, None, "doc_A", {"status": "ok"})


def _card_of(st: Dict[str, Any]) -> str:
    text = _judged(st)
    assert CARD_HEADING in text, "the state carries a reading: a card is printed"
    return text[text.index(CARD_HEADING) : text.index("### Acte I — cadrage")]


def test_a_long_synthesis_and_a_long_end_of_act_three_change_no_byte_of_the_card():
    """#4257 — the card is as long as Act I to the first ``### Comment …``
    heading of Act III, as the judged card was. What follows that heading, and
    the narrative synthesis, are no part of its length."""
    short = _rich_state(ACT_THREE_HEAD + "Court.", "Synthèse courte.")
    long = _rich_state(
        ACT_THREE_HEAD + "Longue fin de l'acte III. " * 400,
        "Longue synthèse. " * 4000,
    )
    card = _card_of(short)
    assert card.rstrip() and _card_of(long) == card


def test_without_a_comment_heading_the_card_stops_at_the_end_of_act_three():
    """No ``### Comment …`` in Act III: ``report_boundaries`` raises, and the
    length runs from Act I to the end of Act III, the synthesis left out."""
    from scripts.dataset.render_campaign_reading_folder import _acts_length

    act_three = "Troisième acte, sans titre de commentaire. " * 60
    short = _rich_state(act_three, "Synthèse courte.")
    long = _rich_state(act_three, "Longue synthèse. " * 4000)
    card = _card_of(short)
    assert card.rstrip() and _card_of(long) == card
    acts_text = _judged(short)
    acts_text = acts_text[acts_text.index("### Acte I — cadrage") :]
    assert _acts_length(acts_text) == (
        acts_text.index("### Synthèse narrative")
        - acts_text.index("### Acte I — cadrage")
    )


def test_the_printed_card_is_the_one_the_report_route_prints():
    """Same producer, same measured length: the card printed before the acts
    is the one ``render_forms`` inserts between Act I and the first
    ``### Comment …`` heading of the very same text."""
    from argumentation_analysis.reporting.restitution.reference_map import (
        map_budget,
        render_forms,
        report_boundaries,
    )

    st = _rich_state(
        ACT_THREE_HEAD + "Court.",
        "Synthèse courte.",
        act1="Premier acte assez long pour laisser la carte dire ce qu'elle a vu. "
        * 30,
        act2="Second acte assez long pour laisser la carte dire ce qu'elle a vu. " * 30,
    )
    text = _judged(st)
    acts_text = text[text.index("### Acte I — cadrage") :]
    a, b = report_boundaries(acts_text)
    inserted = render_forms(acts_text, st, st["argument_map_reading"])["long"]
    card = inserted[a : len(inserted) - (len(acts_text) - a)]
    assert card.index(CARD_HEADING) == 0 and "Sophisme relevé" in card
    printed = _card_of(st).rstrip()
    pointer = "Les sophismes enregistrés figurent dans l'annexe repliée."
    assert printed.endswith(pointer)
    assert printed[: -len(pointer)].rstrip() == card.rstrip()
    assert len(card) <= map_budget(b - a)  # #4275: 1.5 times the acts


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


def _state_with_acts() -> UnifiedAnalysisState:
    state = UnifiedAnalysisState(DOCUMENT)
    state.act1_framing = "First act."
    state.act2_narrative = "Second act."
    state.act3_conclusion = "Third act."
    return state


def _batch_arguments(tmp_path, pipeline) -> Dict[str, Any]:
    return {
        "text": DOCUMENT,
        "source_name": "Synthetic Source",
        "opaque_id_str": "synthetic_doc_a",
        "workflow": "spectacular",
        "metadata": {"discourse_type": "political", "era": "unknown"},
        "state_dumps_dir": tmp_path / "dumps",
        "signatures_dir": tmp_path / "sigs",
        "skip_existing": False,
        "pipeline_fn": pipeline,
        "sanitize_fn": lambda state: dict(state),
        "readings_dir": tmp_path / "readings",
    }


def _dump_of(tmp_path) -> Dict[str, Any]:
    return json.loads(
        (tmp_path / "dumps" / "state_full_synthetic_doc_a.json").read_text(
            encoding="utf-8"
        )
    )


def _blocked_reader(release: threading.Event):
    def reader(prompt: str) -> Dict[str, Any]:
        release.wait(timeout=30)
        return _reading(2)

    return reader


def _release_and_settle(release: threading.Event) -> None:
    """Let the reading thread a cut test abandoned end, so the spinning-thread
    watcher of #3171 has nothing left to measure."""
    release.set()
    for thread in threading.enumerate():
        if thread.name == "argument-map-reading":
            thread.join(timeout=10)


@pytest.mark.asyncio
async def test_the_batch_reads_the_card_after_the_run_and_keeps_it_beside_the_state(
    tmp_path, monkeypatch
):
    """#4257 — the reading is the batch's, taken once the run is over: the
    pipeline is no longer asked for it."""
    monkeypatch.delenv(reference_reading.ARGUMENT_MAP_ENV_VAR, raising=False)
    order: List[str] = []
    _install_readers(monkeypatch, lambda prompt: order.append("reader") or _reading(2))
    runner = _load_runner()
    calls: List[Dict[str, Any]] = []
    state = _state_with_acts()

    async def pipeline(*args, **kwargs):
        calls.append(kwargs)
        order.append("run")
        return {"analysis_outcome": {"status": "ok"}, "unified_state": state}

    signature = await runner._run_single(**_batch_arguments(tmp_path, pipeline))

    assert order[0] == "run"
    assert order[1:] and set(order[1:]) == {"reader"}
    # #3548 R1205 — the context carries the analysed id, and no reading order.
    assert calls[0]["context"] == {"analysed_document_id": "synthetic_doc_a"}
    kept = tmp_path / "readings" / "synthetic_doc_a.json"
    assert json.loads(kept.read_text(encoding="utf-8"))["mouvements"]
    assert _dump_of(tmp_path)["argument_map_reading"]["mouvements"]
    card = signature["argument_map"]
    assert card["status"] == "completed" and card["windows_failed"] == 0


@pytest.mark.asyncio
async def test_a_reading_slower_than_its_limit_costs_a_finished_analysis_nothing(
    tmp_path, monkeypatch
):
    """#4257 — the reading used to run inside the document's limit: a limit
    falling during it recorded the whole document as cut, its acts complete.
    The pipeline is the real one on an empty workflow; its reader never
    answers in time."""
    monkeypatch.delenv(reference_reading.ARGUMENT_MAP_ENV_VAR, raising=False)
    release = threading.Event()
    _install_readers(monkeypatch, _blocked_reader(release))
    runner = _load_runner()
    state = _state_with_acts()
    workflow = (
        WorkflowBuilder("test")
        .add_phase("missing", capability="not_registered", optional=True)
        .build()
    )

    async def pipeline(text: str, **kwargs: Any) -> Dict[str, Any]:
        return await run_unified_analysis(
            text,
            registry=CapabilityRegistry(),
            custom_workflow=workflow,
            state=state,
            **kwargs,
        )

    try:
        signature = await runner._run_single(
            **_batch_arguments(tmp_path, pipeline), timeout=2
        )
    finally:
        _release_and_settle(release)

    assert signature["outcome"] == {"status": "ok"}
    assert "partial" not in signature
    assert signature["state"]["act1_framing"] == "First act."
    assert signature["state"]["act3_conclusion"] == "Third act."
    # No card: neither the file beside the state nor the state itself.
    assert not (tmp_path / "readings").exists()
    assert "argument_map_reading" not in _dump_of(tmp_path)
    # The cause is named.
    assert signature["argument_map"]["status"] == "failed"
    assert signature["argument_map"]["cause"] == "TimeoutError"


def test_a_cut_reading_does_not_hold_the_document_past_its_limit(tmp_path, monkeypatch):
    """Through ``asyncio.run``, as the batch's ``main()`` runs every document:
    the teardown does not wait for the abandoned reading. On the loop's
    default executor it did — a reader blocked 30 s held a run cut at 0.5 s
    for 30.01 s (measured on this seat, Python 3.10)."""
    monkeypatch.delenv(reference_reading.ARGUMENT_MAP_ENV_VAR, raising=False)
    release = threading.Event()
    _install_readers(monkeypatch, _blocked_reader(release))
    runner = _load_runner()
    state = _state_with_acts()

    async def pipeline(*args: Any, **kwargs: Any) -> Dict[str, Any]:
        return {"analysis_outcome": {"status": "ok"}, "unified_state": state}

    started = time.perf_counter()
    try:
        signature = asyncio.run(
            runner._run_single(**_batch_arguments(tmp_path, pipeline), timeout=1)
        )
        elapsed = time.perf_counter() - started
    finally:
        _release_and_settle(release)
    assert signature["argument_map"]["cause"] == "TimeoutError"
    assert elapsed < 5.0, elapsed


@pytest.mark.asyncio
async def test_a_cut_analysis_asks_for_no_card(tmp_path, monkeypatch):
    monkeypatch.delenv(reference_reading.ARGUMENT_MAP_ENV_VAR, raising=False)
    sent: List[str] = []
    _install_readers(monkeypatch, lambda prompt: sent.append(prompt) or _reading(2))
    runner = _load_runner()

    async def pipeline(*args, **kwargs):
        raise asyncio.TimeoutError()

    signature = await runner._run_single(
        **_batch_arguments(tmp_path, pipeline), timeout=1
    )

    assert signature["outcome"]["status"] == "partial_timeout"
    assert sent == []
    assert signature["argument_map"] == {
        "status": "not_read",
        "cause": "analysis partial_timeout",
    }


@pytest.mark.asyncio
async def test_the_batch_reads_nothing_when_the_arm_is_off(tmp_path, monkeypatch):
    monkeypatch.setenv(reference_reading.ARGUMENT_MAP_ENV_VAR, "off")
    sent: List[str] = []
    _install_readers(monkeypatch, lambda prompt: sent.append(prompt) or _reading(2))
    runner = _load_runner()
    state = _state_with_acts()

    async def pipeline(*args, **kwargs):
        return {"analysis_outcome": {"status": "ok"}, "unified_state": state}

    signature = await runner._run_single(**_batch_arguments(tmp_path, pipeline))

    assert sent == []
    # ``off`` is the control: the signature keeps its shape too.
    assert "argument_map" not in signature
    assert not (tmp_path / "readings").exists()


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
