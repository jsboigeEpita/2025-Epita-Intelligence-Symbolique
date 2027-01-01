"""#4367 — an analysis that ends with an empty act is not a finished document.

On a panel run one document came back from the pipeline with Act II and
Act III empty. The writer had recorded why (``restitution_acts_degraded``);
nothing had raised and nothing had timed out — so the batch wrote ``ok``
and the runner kept the document as finished. The judge read the same
state and refused the arm: one state was "finished" for one reader and
"cannot be judged" for the other, and a resume would have skipped it for
ever.

One rule, three readers (``scripts/dataset/act_health``): the judge refuses
the arm, the batch writes the document's outcome with the act and the
recorded reason, the runner keeps the document out of what it holds
finished, and the run's summary says how many are in that case.

Four invented documents, one per case the issue names:

- ``doc_empty_ii``  — Act II empty, the writer's motif recorded;
- ``doc_empty_iii`` — Act III empty, the writer's motif recorded;
- ``doc_by_design`` — classified non-argumentative: three empty acts, no
  report, no error — finished, as #1909 decided;
- ``doc_no_card``   — every act whole, the card not read — finished, as
  #4257 decided, and the summary says so.

Seat-free: no corpus, no key, no network. Every state is invented here,
and the batch that signs them is the real one.
"""

from __future__ import annotations

import asyncio
import dataclasses
import faulthandler
import importlib.util
import json
import logging
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List, Optional

import pytest

import tests.unit.scripts.test_panel_cycle_3374 as world_module
from argumentation_analysis.orchestration import unified_pipeline
from argumentation_analysis.reporting.restitution import reference_reading
from scripts.dataset import act_health
from scripts.dataset import judge_panel as jp
from scripts.panel import run_cycle

# The three acts by their names, not unpacked from the rule: a rule that lost
# one is refused by an assertion here, not by this module's own import.
ACT1, ACT2, ACT3 = "act1_framing", "act2_narrative", "act3_conclusion"
BATCH_SCRIPT = (
    Path(__file__).resolve().parents[3] / "scripts" / "dataset" / "run_corpus_batch.py"
)
DOCUMENT = "Alpha grows slowly. Beta needs sunlight."

MOTIF = {"writer_gave_up": "3 attempts, no text"}
OTHER_MOTIF = {"writer_gave_up": "2 attempts, no text"}
ERROR = "phase_obj-1_fact_extraction: the phase returned nothing"
READING = {
    "these_d_ensemble": "Both plants need care.",
    "mouvements": [
        {
            "debut": "Alpha grows slowly.",
            "citation": "Alpha grows slowly.",
            "fait": "Présente une plante.",
            "these": None,
            "raisons": [],
        }
    ],
}


def invented(empty=(), reported=(), errors=(), motifs=MOTIF) -> Dict[str, Any]:
    """A state as the pipeline dumps it: the acts it rendered, the motifs
    the act writers recorded, the errors the executor recorded."""
    state: Dict[str, Any] = {
        ACT1: "First act.",
        ACT2: "Second act.",
        ACT3: "Third act.",
    }
    for act in empty:
        state[act] = ""
    state[act_health.DEGRADED_MAP] = {act: dict(motifs) for act in reported}
    state[act_health.ERRORS] = list(errors)
    return state


WHOLE = invented()
EMPTY_II = invented(empty=(ACT2,), reported=(ACT2,))
EMPTY_III = invented(empty=(ACT3,), reported=(ACT3,))
# A document with no acts by design: three empty acts, no report, no error.
BY_DESIGN = invented(empty=(ACT1, ACT2, ACT3))
BY_DESIGN_OUTCOME = {"status": "non_argumentative", "phase": "extract"}
CARD_FAILED = {"status": "failed", "cause": "TimeoutError"}
MAP_MISSING = [{"document": "doc_no_card", "status": "failed", "cause": "TimeoutError"}]


def load_batch() -> Any:
    spec = importlib.util.spec_from_file_location(
        "run_corpus_batch_under_test_4367", BATCH_SCRIPT
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    # #4111 — ``main()`` locks its knowledge base; #4214 — it starts Java
    # first. Neither is this file's subject.
    module.DEFAULT_KB = BATCH_SCRIPT.parent / "no-kb-here-4367"
    module._java_starts = lambda: True
    return module


batch = load_batch()


@pytest.fixture(autouse=True)
def _disarm_teardown_watchdog():
    yield
    faulthandler.cancel_dump_traceback_later()


def install_reader(monkeypatch, failed_for=()) -> None:
    """The card's reading, replaced where the batch takes it (#4257): it
    fails for the named documents and reads a card for the others."""
    monkeypatch.setenv(reference_reading.ARGUMENT_MAP_ENV_VAR, "on")

    async def reading(state: Any, *args: Any, **kwargs: Any) -> Dict[str, Any]:
        if state.doc in failed_for:
            return {
                "argument_map_status": "failed",
                "argument_map_cause": "TimeoutError",
            }
        return {"argument_map_status": "completed", "argument_map_reading": READING}

    monkeypatch.setattr(unified_pipeline, "read_argument_map", reading)


def sign(
    tmp_path: Path,
    state: Optional[Dict[str, Any]] = None,
    outcome: Optional[Dict[str, Any]] = None,
    doc: str = "doc_a",
    checkpoint: Optional[Any] = None,
    pipeline: Optional[Any] = None,
    dumps_dir: Optional[Path] = None,
    signatures_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """What the real batch writer signs for an invented state."""

    async def run(text: str, **kwargs: Any) -> Dict[str, Any]:
        return {
            "analysis_outcome": dict(outcome or {"status": "ok"}),
            "state_snapshot": dict(state or {}),
            "unified_state": SimpleNamespace(doc=doc),
        }

    try:
        signature = asyncio.run(
            batch._run_single(
                text=DOCUMENT,
                source_name="Synthetic Source",
                opaque_id_str=doc,
                workflow="spectacular",
                metadata={"discourse_type": "political", "era": "unknown"},
                state_dumps_dir=dumps_dir or tmp_path / "dumps",
                signatures_dir=signatures_dir or tmp_path / "sigs",
                skip_existing=False,
                pipeline_fn=pipeline or run,
                sanitize_fn=lambda held: dict(held),
                checkpoint_mgr=checkpoint,
            )
        )
    finally:
        faulthandler.cancel_dump_traceback_later()
    assert signature is not None
    return signature


def write_pair(root: Path, doc: str, state: Any, outcome: Any, **extra: Any) -> None:
    """A state dump and its signature, where a run or a cycle holds them."""
    for folder in ("state_dumps", "signatures"):
        (root / folder).mkdir(parents=True, exist_ok=True)
    (root / "state_dumps" / f"state_full_{doc}.json").write_text(
        json.dumps(state), encoding="utf-8"
    )
    (root / "signatures" / f"signature_{doc}.json").write_text(
        json.dumps({"opaque_id": doc, "outcome": outcome, **extra}), encoding="utf-8"
    )


def read_pair(root: Path, doc: str) -> tuple:
    return (
        json.loads(
            (root / "state_dumps" / f"state_full_{doc}.json").read_text("utf-8")
        ),
        json.loads((root / "signatures" / f"signature_{doc}.json").read_text("utf-8")),
    )


class Checkpoints:
    """A checkpoint store that holds nothing and remembers what it dropped."""

    def __init__(self) -> None:
        self.removed: List[str] = []

    def load(self, doc: str) -> None:
        return None

    def remove(self, doc: str) -> None:
        self.removed.append(doc)


# ---------------------------------------------------------------------------
# The rule
# ---------------------------------------------------------------------------


class TestTheRule:
    def test_the_rule_reads_the_three_acts(self):
        assert act_health.ACT_KEYS == (ACT1, ACT2, ACT3)
        assert jp.ACT_KEYS is act_health.ACT_KEYS

    def test_an_empty_act_with_its_recorded_motif_is_the_finding(self):
        assert act_health.empty_act_finding(EMPTY_II) == {
            "act": ACT2,
            "empty_acts": [ACT2],
            "trace": "restitution_acts_degraded",
            "reason": {ACT2: MOTIF},
        }

    def test_the_last_act_is_read_the_same_way(self):
        assert act_health.empty_act_finding(EMPTY_III) == {
            "act": ACT3,
            "empty_acts": [ACT3],
            "trace": "restitution_acts_degraded",
            "reason": {ACT3: MOTIF},
        }

    def test_two_empty_acts_are_both_carried_and_the_first_is_named(self):
        state = invented(empty=(ACT2, ACT3), reported=(ACT2, ACT3))
        finding = act_health.empty_act_finding(state)
        assert finding["act"] == ACT2
        assert finding["empty_acts"] == [ACT2, ACT3]
        assert finding["reason"] == {ACT2: MOTIF, ACT3: MOTIF}

    def test_an_empty_act_alone_names_nothing(self):
        """A document with no acts by design: three empty acts, no trace."""
        assert act_health.empty_act_keys(BY_DESIGN) == [ACT1, ACT2, ACT3]
        assert act_health.empty_act_finding(BY_DESIGN) is None

    def test_a_report_alone_names_nothing(self):
        """The writers recorded retries on acts that rendered whole."""
        assert act_health.empty_act_finding(invented(reported=(ACT2,))) is None

    def test_a_report_on_another_act_is_still_the_trace(self):
        state = invented(empty=(ACT1,), reported=(ACT3,), motifs=OTHER_MOTIF)
        finding = act_health.empty_act_finding(state)
        assert finding["act"] == ACT1
        assert finding["reason"] == {ACT3: OTHER_MOTIF}

    def test_a_recorded_error_is_a_trace_too(self):
        """#3817 — no act ran, so no report: the executor's failure sink."""
        finding = act_health.empty_act_finding(
            invented(empty=(ACT1, ACT2, ACT3), errors=[ERROR, ERROR])
        )
        assert finding["act"] == ACT1
        assert finding["trace"] == "errors"
        assert finding["reason"] == {"errors": 2}
        assert ERROR not in json.dumps(finding), "the messages stay in the state"

    def test_every_act_whole_names_nothing(self):
        assert act_health.empty_act_finding(WHOLE) is None
        assert act_health.empty_act_keys(WHOLE) == []

    def test_the_state_is_read_in_a_dump_and_under_a_signature(self):
        assert act_health.empty_act_finding({"state": EMPTY_II}) == (
            act_health.empty_act_finding(EMPTY_II)
        )
        assert act_health.empty_act_finding("not a state") is None


# ---------------------------------------------------------------------------
# The judge reads the same rule
# ---------------------------------------------------------------------------

ALL_FAILED = invented(empty=(ACT1, ACT2, ACT3), errors=[ERROR])
CUT_II = invented(reported=(ACT2,), motifs={"obj-2_narrative_cut_length": "cut at 900"})


@pytest.mark.parametrize(
    "state",
    [WHOLE, EMPTY_II, EMPTY_III, BY_DESIGN, ALL_FAILED, CUT_II],
    ids=["whole", "empty_ii", "empty_iii", "by_design", "all_failed", "cut_ii"],
)
def test_the_judge_refuses_exactly_what_the_rule_names(state):
    """``arm_health`` no longer holds its own copy of the empty-act clause:
    what it refuses for an empty act is the rule's finding. The cut (#3658)
    is still its own, and nothing else moved."""
    health = jp.arm_health(state)
    finding = act_health.empty_act_finding(state)
    assert health["pipeline_degraded"] is (
        finding is not None or bool(health["cut_acts"])
    )
    assert health["empty_acts"] == act_health.empty_act_keys(state)
    assert jp.ACT_KEYS is act_health.ACT_KEYS


# ---------------------------------------------------------------------------
# The batch writes it
# ---------------------------------------------------------------------------


class TestTheBatchWritesIt:
    def test_an_empty_second_act_is_not_ok(self, tmp_path, monkeypatch):
        install_reader(monkeypatch)
        signature = sign(tmp_path, EMPTY_II)
        outcome = signature["outcome"]
        assert outcome["status"] == act_health.EMPTY_ACT_STATUS
        assert outcome["act"] == ACT2
        assert outcome["empty_acts"] == [ACT2]
        assert outcome["reason"] == {ACT2: MOTIF}
        # The run came back on its own: it is neither cut nor dead.
        assert "partial" not in signature
        assert "document_classification" not in signature
        # What the run did produce is kept, for the redraw to be compared.
        assert signature["state"][ACT1] == "First act."
        assert signature["state"][ACT3] == "Third act."
        dump = json.loads(
            (tmp_path / "dumps" / "state_full_doc_a.json").read_text("utf-8")
        )
        assert (dump[ACT1], dump[ACT2], dump[ACT3]) == (
            "First act.",
            "",
            "Third act.",
        )

    def test_an_empty_third_act_is_not_ok(self, tmp_path, monkeypatch):
        install_reader(monkeypatch)
        outcome = sign(tmp_path, EMPTY_III)["outcome"]
        assert outcome["status"] == act_health.EMPTY_ACT_STATUS
        assert (outcome["act"], outcome["reason"]) == (ACT3, {ACT3: MOTIF})

    def test_a_document_with_no_acts_by_design_keeps_its_own_outcome(
        self, tmp_path, monkeypatch
    ):
        install_reader(monkeypatch)
        signature = sign(tmp_path, BY_DESIGN, BY_DESIGN_OUTCOME)
        assert signature["outcome"] == BY_DESIGN_OUTCOME
        assert signature["document_classification"] == "non_argumentative"

    def test_a_document_whose_card_alone_is_missing_stays_ok(
        self, tmp_path, monkeypatch
    ):
        """#4257 — the card is read after the analysis, outside its limit;
        its failure changes nothing to the outcome."""
        install_reader(monkeypatch, failed_for=("doc_a",))
        signature = sign(tmp_path, WHOLE)
        assert signature["outcome"] == {"status": "ok"}
        assert signature["argument_map"]["status"] == "failed"
        assert run_cycle.finished_state(signature, WHOLE) is True

    def test_a_whole_document_is_not_read_by_the_rule(self, tmp_path, monkeypatch):
        install_reader(monkeypatch)
        signature = sign(tmp_path, WHOLE)
        assert signature["outcome"] == {"status": "ok"}
        assert signature["argument_map"]["status"] == "completed"

    def test_a_cut_run_keeps_its_cut(self, tmp_path, monkeypatch):
        """Only a run that says ``ok`` is read: a cut is legible as itself
        (#3468), and the empty acts it leaves are not a finding."""
        install_reader(monkeypatch)

        async def cut(text: str, **kwargs: Any) -> Dict[str, Any]:
            raise asyncio.TimeoutError()

        signature = sign(tmp_path, WHOLE, pipeline=cut)
        assert signature["outcome"]["status"] == "partial_timeout"
        assert "act" not in signature["outcome"]

    def test_a_run_that_says_it_was_cut_keeps_its_cut(self, tmp_path, monkeypatch):
        """A pipeline can come back without raising and say it was cut: the
        outcome stands as it came, and the empty acts the cut left are not
        a finding."""
        install_reader(monkeypatch)
        cut = {"status": "partial_timeout", "reason": "cut at 900 s"}
        assert sign(tmp_path, EMPTY_II, cut)["outcome"] == cut

    def test_a_document_with_no_acts_by_design_is_not_read_over_a_trace(
        self, tmp_path, monkeypatch
    ):
        """The classification decides before the rule does (#1909): a trace
        left in the state changes nothing for a document that has no acts."""
        install_reader(monkeypatch)
        signature = sign(tmp_path, ALL_FAILED, BY_DESIGN_OUTCOME)
        assert signature["outcome"] == BY_DESIGN_OUTCOME
        assert signature["document_classification"] == "non_argumentative"

    def test_the_checkpoint_is_dropped_so_that_the_resume_redraws_everything(
        self, tmp_path, monkeypatch
    ):
        """A kept checkpoint would let the resume skip the very phases that
        wrote nothing, and draw the empty act again."""
        install_reader(monkeypatch)
        checkpoints = Checkpoints()
        sign(tmp_path, EMPTY_II, checkpoint=checkpoints)
        assert checkpoints.removed == ["doc_a"]


class TestTheBatchSaysHowMany:
    def test_the_empty_act_counts_under_its_own_name(self):
        summary = batch.summarize_batch(
            {"ok": 1, act_health.EMPTY_ACT_STATUS: 2, "non_argumentative": 1}, 0, 0
        )
        assert (summary["argumentative"], summary["non_argumentative"]) == (1, 1)
        assert summary["failed"] == 2
        assert summary["failed_detail"][act_health.EMPTY_ACT_STATUS] == 2

    def test_the_verdict_names_it_and_what_follows(self):
        summary = batch.summarize_batch({act_health.EMPTY_ACT_STATUS: 2}, 0, 0)
        verdict = batch.render_batch_verdict(summary)
        assert "FAIL" in verdict
        assert "2 with an empty act: a resume draws them again" in verdict

    def test_an_ordinary_failure_keeps_its_line(self):
        summary = batch.summarize_batch({"partial_timeout": 1}, 0, 0)
        verdict = batch.render_batch_verdict(summary)
        assert verdict == "Verdict: FAIL (1 document(s) failed)"

    def test_a_batch_of_whole_documents_still_passes(self):
        summary = batch.summarize_batch({"ok": 3, "non_argumentative": 1}, 0, 0)
        assert (
            batch.render_batch_verdict(summary) == "Verdict: PASS (0 documents failed)"
        )

    def test_the_per_document_line_names_the_act_and_the_reason(self):
        line = batch.render_empty_act_restitution(
            "doc_a",
            {
                "empty_acts": [ACT2],
                "trace": "restitution_acts_degraded",
                "reason": {ACT2: MOTIF},
            },
        )
        assert line.startswith(
            "doc_a: the analysis ended with an empty act (act2_narrative)"
        )
        assert "a resume draws it again" in line
        assert "recorded (restitution_acts_degraded): " in line
        assert MOTIF["writer_gave_up"] in line

    def test_the_per_document_line_says_which_trace_was_read(self):
        """The reader can follow the line back to the state: the executor's
        failure sink (#3817) is not named as the act writers' report."""
        line = batch.render_empty_act_restitution(
            "doc_a", {"empty_acts": [ACT1], "trace": "errors", "reason": {"errors": 2}}
        )
        assert "recorded (errors): {'errors': 2}" in line


def test_the_batch_exit_code_refuses_to_pass_on_an_empty_act(
    monkeypatch, tmp_path, capsys, caplog
):
    """Through ``main()``, as a campaign runs it: the batch does not pass,
    and its two surfaces — one line per document, the verdict — say why."""
    runner = load_batch()
    runner.DEFAULT_KB = tmp_path / "kb"
    definitions = [
        {
            "source_name": "Synthetic Whole Source",
            "extracts": [{"extract_text": DOCUMENT}],
        },
        {
            "source_name": "Synthetic Empty Source",
            "extracts": [{"extract_text": DOCUMENT}],
        },
    ]
    # No card in this run: the states are doubles, the real reader is not.
    monkeypatch.setenv(reference_reading.ARGUMENT_MAP_ENV_VAR, "off")
    # #2080 — the teardown watchdog writes its dump to stderr, which pytest's
    # captured stderr cannot hold. It is not this file's subject.
    monkeypatch.setattr(runner, "_arm_teardown_watchdog", lambda *args, **kwargs: None)
    original = runner._run_single
    states = [WHOLE, EMPTY_II]
    calls: List[str] = []

    async def over_invented_states(**kwargs: Any):
        state = states[len(calls)]
        calls.append(kwargs["opaque_id_str"])

        async def run(text: str, **options: Any) -> Dict[str, Any]:
            return {"analysis_outcome": {"status": "ok"}, "state_snapshot": dict(state)}

        return await original(
            **kwargs, pipeline_fn=run, sanitize_fn=lambda held: dict(held)
        )

    monkeypatch.setenv("OPAQUE_ID_SALT", "synthetic-test-salt-4367")
    monkeypatch.setattr(runner, "_run_single", over_invented_states)
    monkeypatch.setattr(
        "argumentation_analysis.core.utils.crypto_utils.derive_encryption_key",
        lambda passphrase: b"synthetic-key",
    )
    monkeypatch.setattr(
        "argumentation_analysis.core.io_manager.load_extract_definitions",
        lambda **kwargs: definitions,
    )
    monkeypatch.setenv("TEXT_CONFIG_PASSPHRASE", "synthetic")
    caplog.set_level(logging.INFO, logger="corpus_batch")

    rc = runner.main(["--output-dir", str(tmp_path / "outcomes")])

    out = capsys.readouterr().out
    assert len(calls) == 2, "an empty act does not abort the batch"
    assert rc == 1
    assert "ended with an empty act (act2_narrative)" in out
    assert "Verdict: FAIL (1 document(s) failed, 1 with an empty act" in out


# ---------------------------------------------------------------------------
# The runner does not count it as finished
# ---------------------------------------------------------------------------

DOCS = ("doc_empty_ii", "doc_empty_iii", "doc_by_design", "doc_no_card")
FOUR = ["doc_a", "doc_b", "doc_c", "doc_d"]


def cycle_config(tmp_path: Path) -> run_cycle.Config:
    return world_module.World(tmp_path, stage="pipeline", judges=()).cfg


def test_the_runner_keeps_the_two_out_and_the_two_in(tmp_path):
    """``doc_a`` is what a batch BEFORE #4367 signed (``ok`` over an empty
    act); ``doc_d`` is what it signs now."""
    cfg = cycle_config(tmp_path)
    root = cfg.kb_root
    write_pair(root, "doc_a", EMPTY_II, {"status": "ok"})
    write_pair(
        root,
        "doc_b",
        BY_DESIGN,
        BY_DESIGN_OUTCOME,
        document_classification="non_argumentative",
    )
    write_pair(root, "doc_c", WHOLE, {"status": "ok"}, argument_map=CARD_FAILED)
    write_pair(
        root,
        "doc_d",
        EMPTY_III,
        {
            "status": act_health.EMPTY_ACT_STATUS,
            **act_health.empty_act_finding(EMPTY_III),
        },
    )
    started = time.time() - 1

    assert run_cycle.harvest_finished(cfg, FOUR, started) == ["doc_b", "doc_c"]
    assert run_cycle.harvest(cfg, FOUR, started) == {
        "copied": ["doc_b", "doc_c"],
        "missing": ["doc_a", "doc_d"],
        "stale": [],
    }
    assert run_cycle.kept_documents(cfg, FOUR) == ["doc_b", "doc_c"]
    named = run_cycle.empty_act_documents(cfg, FOUR)
    assert [item["document"] for item in named] == ["doc_a", "doc_d"]
    assert (named[0]["act"], named[0]["reason"]) == (ACT2, {ACT2: MOTIF})
    assert (named[1]["act"], named[1]["reason"]) == (ACT3, {ACT3: MOTIF})
    assert run_cycle.map_missing_documents(cfg, ["doc_b", "doc_c"]) == [
        {"document": "doc_c", "status": "failed", "cause": "TimeoutError"}
    ]


def test_a_pair_an_earlier_runner_already_kept_is_not_finished(tmp_path):
    """The cycle's own copy — harvested by a runner that read the outcome
    alone — is re-read here, on the state. A resume draws it again."""
    cfg = cycle_config(tmp_path)
    cfg.states_dir.mkdir(parents=True)
    cfg.signatures_dir.mkdir(parents=True)
    (cfg.states_dir / "state_full_doc_a.json").write_text(
        json.dumps(EMPTY_II), encoding="utf-8"
    )
    (cfg.signatures_dir / "signature_doc_a.json").write_text(
        json.dumps({"outcome": {"status": "ok"}}), encoding="utf-8"
    )
    # The outcome alone still reads as a success…
    assert run_cycle.finished_signature(cfg.signatures_dir / "signature_doc_a.json")
    # …and the pair does not.
    assert run_cycle.kept_documents(cfg, ["doc_a"]) == []
    assert run_cycle.empty_act_documents(cfg, ["doc_a"])[0]["act"] == ACT2


def test_a_dead_run_and_a_document_with_no_acts_are_neither_an_empty_act(tmp_path):
    """Neither is named as an empty act. The dead run is not finished, for a
    reason of its own: its empty acts are the crash's, not a writer's. The
    document with no acts by design is finished, whatever trace its state
    carries (#1909)."""
    cfg = cycle_config(tmp_path)
    root = cfg.kb_root
    write_pair(root, "doc_dead", ALL_FAILED, {"status": "failed", "reason": "executor"})
    write_pair(
        root,
        "doc_by_design",
        ALL_FAILED,
        BY_DESIGN_OUTCOME,
        document_classification="non_argumentative",
    )
    docs = ["doc_dead", "doc_by_design"]
    started = time.time() - 1
    assert run_cycle.harvest_finished(cfg, docs, started) == ["doc_by_design"]
    assert run_cycle.kept_documents(cfg, docs) == ["doc_by_design"]
    assert run_cycle.empty_act_documents(cfg, docs) == []


@pytest.mark.parametrize(
    "payload, expected",
    [
        ({"outcome": {"status": "degraded_empty_act", "act": ACT2}}, False),
        ({"outcome": {"status": "ok"}}, True),
        ({"outcome": {"status": "non_argumentative"}}, True),
    ],
)
def test_the_new_status_is_not_a_finished_outcome(tmp_path, payload, expected):
    path = tmp_path / "signature.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    assert run_cycle.finished_signature(path) is expected


NOTE = (
    " — 2 document(s) ended with an empty act: doc_a (act2_narrative), "
    "doc_d (act3_conclusion); a resume draws them again"
)
EMPTY_RECORD = {
    "rc": 1,
    "harvest": {"copied": 2, "missing": 2, "stale": 0},
    "empty_act": [
        {"document": "doc_a", "act": ACT2},
        {"document": "doc_d", "act": ACT3},
    ],
}


def test_the_problem_names_the_documents_and_the_remedy():
    problem = run_cycle.pipeline_problem(EMPTY_RECORD)
    assert problem == (
        "pipeline exit 1: no paid judge on a failed batch (R1149)" + NOTE
    )
    # A run that exited 0 over such documents says it at the harvest.
    assert run_cycle.pipeline_problem({**EMPTY_RECORD, "rc": 0}) == (
        "harvest incomplete: 2 missing, 0 older than the run" + NOTE
    )


def test_without_empty_acts_the_two_messages_are_the_ones_they_were():
    bare = {key: value for key, value in EMPTY_RECORD.items() if key != "empty_act"}
    assert run_cycle.pipeline_problem(bare) == (
        "pipeline exit 1: no paid judge on a failed batch (R1149)"
    )
    assert run_cycle.pipeline_problem({**bare, "rc": 0}) == (
        "harvest incomplete: 2 missing, 0 older than the run"
    )
    assert run_cycle.pipeline_problem({**EMPTY_RECORD, "empty_act": []}) == (
        "pipeline exit 1: no paid judge on a failed batch (R1149)"
    )


class Draw:
    """A cycle whose pipeline is the real batch writer over invented states."""

    def __init__(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
        monkeypatch.setattr(world_module, "PANEL", DOCS)
        install_reader(monkeypatch, failed_for=("doc_no_card",))
        self.world = world_module.World(tmp_path, stage="pipeline", judges=())
        self.cfg = self.world.cfg
        # What the model gives each time a document is drawn.
        self.deliveries: Dict[str, List[Dict[str, Any]]] = {
            "doc_empty_ii": [
                {"state": EMPTY_II, "outcome": {"status": "ok"}},
                {"state": WHOLE, "outcome": {"status": "ok"}},
            ],
            "doc_empty_iii": [
                {"state": EMPTY_III, "outcome": {"status": "ok"}},
                {"state": WHOLE, "outcome": {"status": "ok"}},
            ],
            "doc_by_design": [{"state": BY_DESIGN, "outcome": BY_DESIGN_OUTCOME}],
            "doc_no_card": [{"state": WHOLE, "outcome": {"status": "ok"}}],
        }
        self.drawn: List[List[str]] = []

    def runner(self, step: run_cycle.Step) -> int:
        panel = (
            Path(step.argv[step.argv.index("--panel-file") + 1])
            .read_text("utf-8")
            .split()
        )
        self.drawn.append(list(panel))
        step.log.parent.mkdir(parents=True, exist_ok=True)
        failed = 0
        for doc in panel:
            delivery = self.deliveries[doc].pop(0)
            # Signed where a run writes, for the cycle's harvest to find it.
            signature = sign(
                self.world.tmp,
                delivery["state"],
                delivery["outcome"],
                doc=doc,
                dumps_dir=self.cfg.kb_root / "state_dumps",
                signatures_dir=self.cfg.kb_root / "signatures",
            )
            failed += signature["outcome"]["status"] not in (
                "ok",
                "non_argumentative",
            )
        rc = 1 if failed else 0
        verdict = (
            f"FAIL ({failed} document(s) failed, {failed} with an empty act: "
            "a resume draws them again)"
            if rc
            else "PASS (0 documents failed)"
        )
        step.log.write_text(f"noise\nVerdict: {verdict}\n", encoding="utf-8")
        return rc

    def run(self, resume: bool = False) -> Dict[str, Any]:
        cfg = dataclasses.replace(self.cfg, resume=resume)
        return run_cycle.run_cycle(
            cfg, runner=self.runner, credit=self.world.credit, head=self.world.head
        )

    def held(self) -> List[str]:
        return run_cycle.kept_documents(self.cfg, DOCS)

    def pipeline_events(self) -> List[Dict[str, Any]]:
        status = self.cfg.cycle_dir / "status.jsonl"
        return [
            json.loads(line)
            for line in status.read_text("utf-8").splitlines()
            if json.loads(line)["event"] == "pipeline"
        ]


def test_a_resume_draws_the_two_empty_acts_again_and_skips_the_other_two(
    tmp_path, monkeypatch
):
    draw = Draw(tmp_path, monkeypatch)

    first = draw.run()

    # The run stops before any judge, and says what to do next.
    assert first["exit_code"] == run_cycle.EXIT_STOPPED
    assert first[
        "stopped"
    ] == "pipeline exit 1: no paid judge on a failed batch (R1149)" + (
        " — 2 document(s) ended with an empty act: doc_empty_ii (act2_narrative), "
        "doc_empty_iii (act3_conclusion); a resume draws them again"
    )
    record = first["pipeline"]
    assert record["harvest"] == {"copied": 2, "missing": 2, "stale": 0}
    assert [item["document"] for item in record["empty_act"]] == [
        "doc_empty_ii",
        "doc_empty_iii",
    ]
    assert record["empty_act"][0]["reason"] == {ACT2: MOTIF}
    assert record["map_missing"] == MAP_MISSING
    assert draw.held() == ["doc_by_design", "doc_no_card"]
    assert not (draw.cfg.states_dir / "state_full_doc_empty_ii.json").exists()
    # The batch wrote the finding, not "ok".
    state, signature = read_pair(draw.cfg.kb_root, "doc_empty_ii")
    assert signature["outcome"]["status"] == act_health.EMPTY_ACT_STATUS
    assert signature["outcome"]["act"] == ACT2
    assert (state[ACT2], state[ACT3]) == ("", "Third act.")
    event = draw.pipeline_events()[-1]
    assert len(event["empty_act_documents"]) == 2
    assert event["map_missing_documents"] == MAP_MISSING

    second = draw.run(resume=True)

    assert (second["stopped"], second["exit_code"]) == (None, run_cycle.EXIT_OK)
    assert draw.drawn == [list(DOCS), ["doc_empty_ii", "doc_empty_iii"]]
    assert draw.held() == list(DOCS)
    record = second["pipeline"]
    assert record["harvest"] == {"copied": 4, "missing": 0, "stale": 0}
    assert record["empty_act"] == []
    # The missing card is still said: the document stays finished (#4257).
    assert record["map_missing"] == MAP_MISSING
    assert run_cycle.pipeline_problem(record) is None
