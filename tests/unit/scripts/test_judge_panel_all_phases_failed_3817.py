"""#3817 — an arm whose phases ALL failed must not read ``ok``.

The item 21c preflight (03/12, ``main`` ``fa1c7ea87``, stubbed LLM answering
prose): the first phase's reply could not be parsed, and the workflow
finished ``0 completed, 1 failed, 7 skipped``. The comparator wrote
``outcome: {"status": "ok"}`` from ``result.success`` — the workflow had
RETURNED — and ``arm_health`` read the arm as healthy: three empty acts, an
EMPTY ``restitution_acts_degraded`` (no act ran, so nothing wrote a report)
and one error the executor's failure sink recorded. On the 10 x 8 paid sweep
the judge would have been paid to grade a 379-character render of an empty
analysis, and the verdict table would have carried it as the engine's result.

One vocabulary, stated in both places, both witnessed here:

- the comparator's outcome says what happened: a run that completed ZERO
  phases of its planned DAG is ``failed``, never ``ok``;
- ``arm_health`` reads the state's own error record: empty acts AND a
  recorded phase error is degraded even when no act ran to write a report.

The two constants below are the preflight's exact state (its five keys of
interest; the other keys of the dump carry corpus-derived material and are
not needed by the rule) and its exact signature head.

No network, no dataset, no key, no JVM: the endpoint resolver and the
document loader are replaced, every call goes through an injected judge.
**Zero paid call, zero corpus read.**
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO_ROOT))

from scripts import compare_orchestration_modes as mod  # noqa: E402
from scripts.dataset import judge_panel as jp  # noqa: E402
from tests.unit.scripts.test_judge_panel_arm_health_3458 import (  # noqa: E402
    PANEL,
    DOCUMENT_TEXT,
    FakeJudge,
    _argv,
    _record,
    _write_json,
    make_world,
)

# The preflight's state, as the dump holds it.
PREFLIGHT_STATE = {
    "act1_framing": "",
    "act2_narrative": "",
    "act3_conclusion": "",
    "restitution_acts_degraded": {},
    "errors": [
        {
            "id": "error_1",
            "agent_name": "phase_obj-1_fact_extraction",
            "message": "failed:llm_no-json-object(attempt=3,len=63)",
            "timestamp": "None",
        }
    ],
}
# The preflight's signature: the run said it was fine.
PREFLIGHT_SIGNATURE = {
    "opaque_id": "doc_A",
    "outcome": {"status": "ok", "reason": None},
    "provenance": {
        "issue": 3378,
        "mode": "hierarchical_bridge",
        "panel_state_reason": "completed",
    },
}
ACTS_RENDERED = {
    "act1_framing": "Acte I rendu sur ce document.",
    "act2_narrative": "Acte II rendu sur ce document.",
    "act3_conclusion": "Acte III rendu sur ce document.",
}


def _result(**kwargs) -> mod.ModeResult:
    """The preflight's row: a bridge run that returned, 0 of its 8 phases done."""
    fields = {
        "mode": "hierarchical_bridge",
        "corpus_id": "doc_A",
        "success": True,
        "phases_completed": 0,
        "phases_total": 8,
        "panel_state": dict(PREFLIGHT_STATE),
    }
    fields.update(kwargs)
    return mod.ModeResult(**fields)


def _preflight_world(tmp_path: Path, docs):
    """A stand-in campaign whose ``docs`` are the preflight's exact shape."""
    world = make_world(tmp_path)
    for doc_id in docs:
        _write_json(
            world["states"] / f"state_full_{doc_id}.json",
            {"state": dict(PREFLIGHT_STATE)},
        )
        _write_json(
            world["signatures"] / f"signature_{doc_id}.json",
            {**PREFLIGHT_SIGNATURE, "opaque_id": doc_id, "llm_usage": {}},
        )
    return world


@pytest.fixture(autouse=True)
def _no_named_route(monkeypatch):
    monkeypatch.setattr(
        jp,
        "resolve_judge_endpoint",
        lambda model: {
            "api_key": "not-a-key",
            "base_url": "https://example.invalid/v1",
            "model_id": model,
            "family": "anthropic",
            "host": "example.invalid",
            "route": "test",
        },
    )


@pytest.fixture(autouse=True)
def _synthetic_documents(monkeypatch):
    monkeypatch.setattr(
        jp,
        "load_document_texts",
        lambda panel: {doc_id: DOCUMENT_TEXT for doc_id in panel},
    )


# ---------------------------------------------------------------------------
# The rule — pure, no run
# ---------------------------------------------------------------------------


class TestTheStateErrorRule:
    def test_the_preflight_state_under_an_ok_outcome_is_degraded(self):
        """Born red on ``main``: the same call answered ``pipeline_degraded
        False`` there, with three empty acts and one recorded error."""
        health = jp.arm_health({"state": PREFLIGHT_STATE}, PREFLIGHT_SIGNATURE)

        assert health["pipeline_degraded"] is True
        assert health["empty_acts"] == [
            "act1_framing",
            "act2_narrative",
            "act3_conclusion",
        ]
        # No act ran, so nothing wrote the report: the old rule's other half
        # is absent, and the error is the trace that is left.
        assert health["acts_degraded_reported"] is False
        assert health["recorded_errors"] == 1
        assert health["upstream_failed"] is False

    def test_the_same_empty_acts_without_an_error_stay_by_design(self):
        """The rule stays conjunctive: empty acts alone are a document the
        campaign never meant to render, never a degraded arm."""
        state = {**PREFLIGHT_STATE, "errors": []}

        assert (
            jp.arm_health({"state": state}, PREFLIGHT_SIGNATURE)["pipeline_degraded"]
            is False
        )

    def test_an_error_under_rendered_acts_does_not_degrade_the_arm(self):
        """An error the run recovered from is not a broken render: the acts
        are there, the judge grades them."""
        state = {**PREFLIGHT_STATE, **ACTS_RENDERED}

        health = jp.arm_health({"state": state}, PREFLIGHT_SIGNATURE)

        assert health["pipeline_degraded"] is False
        assert health["recorded_errors"] == 1, "the count is a reading, not a flag"

    @pytest.mark.parametrize("errors", [None, "one error", {"id": "error_1"}, 1])
    def test_a_non_list_errors_key_is_no_record(self, errors):
        state = {**PREFLIGHT_STATE, "errors": errors}

        health = jp.arm_health({"state": state}, PREFLIGHT_SIGNATURE)

        assert health["recorded_errors"] == 0
        assert health["pipeline_degraded"] is False

    def test_the_wrapped_and_the_bare_state_agree(self):
        assert jp.arm_health({"state": PREFLIGHT_STATE}, PREFLIGHT_SIGNATURE) == (
            jp.arm_health(dict(PREFLIGHT_STATE), PREFLIGHT_SIGNATURE)
        )


# ---------------------------------------------------------------------------
# The comparator states what happened
# ---------------------------------------------------------------------------


class TestTheComparatorStatesWhatHappened:
    def _signature(self, tmp_path, **kwargs):
        artifacts = mod.write_panel_mode_artifacts(_result(**kwargs), tmp_path / "mode")
        assert artifacts is not None
        return artifacts

    def test_zero_completed_phases_of_a_planned_dag_is_failed(self, tmp_path):
        """Born red on ``main``: the same row was written ``ok`` there."""
        artifacts = self._signature(tmp_path)

        assert artifacts.signature["outcome"] == {"status": "failed", "reason": None}

    def test_a_completed_dag_stays_ok(self, tmp_path):
        artifacts = self._signature(tmp_path, phases_completed=8)

        assert artifacts.signature["outcome"]["status"] == "ok"

    def test_a_partially_completed_dag_keeps_its_status(self, tmp_path):
        """The measured shape is the zero-completed one; a DAG that did
        part of its work is not re-labelled here."""
        artifacts = self._signature(tmp_path, phases_completed=3)

        assert artifacts.signature["outcome"]["status"] == "ok"

    def test_a_run_that_did_not_return_stays_partial(self, tmp_path):
        artifacts = self._signature(
            tmp_path, success=False, error="Wall-clock budget (>=180s)"
        )

        assert artifacts.signature["outcome"] == {
            "status": "partial",
            "reason": "Wall-clock budget (>=180s)",
        }

    def test_a_mode_without_a_dag_is_not_read_as_dead(self, tmp_path):
        """``0/0`` is no plan, not a plan that failed: a runner that exposes
        no phase count keeps ``ok``."""
        artifacts = self._signature(tmp_path, phases_total=0)

        assert artifacts.signature["outcome"]["status"] == "ok"

    def test_the_judge_reads_that_status_as_an_upstream_death(self, tmp_path):
        artifacts = self._signature(tmp_path)

        health = jp.arm_health(artifacts.state, artifacts.signature)

        assert health["upstream_failed"] is True
        assert health["pipeline_degraded"] is True


# ---------------------------------------------------------------------------
# Before the first paid call
# ---------------------------------------------------------------------------


class TestTheRefusal:
    def test_two_such_arms_refuse_before_the_first_paid_call(self, tmp_path, capsys):
        world = _preflight_world(tmp_path, PANEL[:2])
        judge = FakeJudge()

        rc = asyncio.run(jp.run(_argv(world), judge_call=judge))

        out = capsys.readouterr().out
        assert rc == 3, "the refusal is a distinct non-zero exit, not a WARN"
        assert judge.calls == [], "the refusal happens BEFORE any judge call"
        assert "REFUSED: 2/" in out
        assert "a phase error recorded in the state" in out
        # The old wording describes a report this document does not have.
        assert "non-empty restitution_acts_degraded" not in out
        assert not (world["out"] / "TABLE.md").exists()

    def test_one_such_arm_is_judged_and_its_record_names_the_error(self, tmp_path):
        """Below the threshold the pass runs — the flag is a reading, and
        the record says which half of the rule fired."""
        world = _preflight_world(tmp_path, PANEL[:1])
        judge = FakeJudge()

        rc = asyncio.run(jp.run(_argv(world), judge_call=judge))

        assert rc == 0
        record = _record(world, PANEL[0])
        assert record["pipeline_degraded"] is True
        assert record["pipeline_recorded_errors"] == 1
        assert record["pipeline_upstream_failed"] is False
        assert record["pipeline_empty_acts"] == [
            "act1_framing",
            "act2_narrative",
            "act3_conclusion",
        ]
