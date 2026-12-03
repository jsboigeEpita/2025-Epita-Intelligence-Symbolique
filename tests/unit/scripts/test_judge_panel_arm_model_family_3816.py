"""#3816 — the signature records the model the arm ran on, the family guard
reads it, and the comparator never writes a judge its own guard refuses.

Born-red, measured on ``main`` (``889a934fe``) with
``.tmp/r1259/born_red_3816.py`` on the same inputs, before any edit:

- A. a PRICED live call left ``models`` absent from ``UsageStats.as_dict()``
  — only ``unpriced_calls`` ever named a model, so a priced run's signature
  named no arm at all;
- B. the judge ACCEPTED an arm whose signature names the judge's own family
  while the zero-shot pipeline was a third family (``rc=0, calls=2``);
- C. the comparator wrote a manifest whose judge command is
  ``DEFAULT_PANEL_JUDGE_MODEL`` — refused by the judge's own guard against
  this seat's zero-shot records — with ``state_absences: {}``.

No network, no dataset, no key: fixtures are synthetic, the endpoint
resolver and the document loader are replaced, every judge call goes through
the injected ``judge_call``. **Zero paid call, zero corpus read.**
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO_ROOT))

from argumentation_analysis.evaluation.model_family import (  # noqa: E402
    UnknownModelFamily,
    assert_judge_differs,
)
from argumentation_analysis.services.llm_cache import (  # noqa: E402
    _usage_stats,
    get_usage_stats,
    reset_usage_stats,
)
from scripts import compare_orchestration_modes as harness  # noqa: E402
from scripts.dataset import judge_panel as jp  # noqa: E402

ACT = "Acte I rendu sur ce document, avec un texte suffisamment long pour la fiche."
DOCUMENT_TEXT = "Discours synthetique de test employe uniquement par le temoin."
ZEROSHOT_TEXT = "Lecture zero-shot synthetique du document de test."
PANEL = ["aaaa1111", "bbbb2222"]

JUDGE = "claude-sonnet-5-5"  # anthropic
PIPELINE = "gpt-5.6-luna"  # openai — a third family
ARM_SAME_FAMILY = "claude-haiku-5-5"  # anthropic — the judge's own family
# The realistic passing shape: the arm IS the pipeline, on the zero-shot's own
# model (#3374 compares same-model arms), so its family is the pipeline's.
ARM_OTHER_FAMILY = PIPELINE


def _write_json(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")


def _signature(doc_id: str, models=None, calls: int = 3) -> dict:
    """A signature whose usage names (or fails to name) the arm's model.

    ``calls=0`` drops the phase bucket's ``calls`` key entirely — the shape of
    the fixtures written before any live call was accounted, read as silent.
    """
    usage: dict = {}
    if models is not None:
        usage["models"] = dict(models)
    if calls:
        usage["phase_1"] = {
            "prompt_tokens": 1200,
            "completion_tokens": 300,
            "calls": calls,
        }
    return {"opaque_id": doc_id, "llm_usage": usage}


def _zeroshot(doc_id: str, model: str = PIPELINE) -> dict:
    return {
        "opaque_id": doc_id,
        "provenance": {"model": model, "git_head": "deadbeef"},
        "usage": {"prompt_tokens": 900, "completion_tokens": 250},
        "answer": ZEROSHOT_TEXT,
    }


def make_world(tmp_path: Path, signature_models=None, calls: int = 3):
    """Both arms on disk: per-doc states, signatures, zero-shot records."""
    dirs = {
        "states": tmp_path / "states",
        "signatures": tmp_path / "signatures",
        "zeroshots": tmp_path / "zeroshots",
    }
    for doc_id in PANEL:
        _write_json(
            dirs["states"] / f"state_full_{doc_id}.json",
            {"state": {"act1_framing": ACT}},
        )
        _write_json(
            dirs["signatures"] / f"signature_{doc_id}.json",
            _signature(doc_id, models=signature_models, calls=calls),
        )
        _write_json(dirs["zeroshots"] / f"{doc_id}.json", _zeroshot(doc_id))
    panel_file = tmp_path / "panel.txt"
    panel_file.write_text("\n".join(PANEL) + "\n", encoding="utf-8")
    dirs["out"] = tmp_path / "out"
    dirs["panel_file"] = panel_file
    return dirs


class FakeJudge:
    """Counts its calls and answers a fixed table — never the network."""

    def __init__(self):
        self.calls = []

    async def __call__(self, endpoint, prompt, timeout=600):
        self.calls.append(prompt)
        answer = json.dumps(
            {
                "identification": "1",
                "state": "PIPELINE_SUPPLIES",
                "items": [],
                "style_notes": [],
                "conclusion": "Le surplus est formel.",
            },
            ensure_ascii=False,
        )
        return {
            "status_code": 200,
            "answer": answer,
            "prompt_tokens": 2000,
            "completion_tokens": 400,
            "usage": {},
        }


def _argv(world, extra=()):
    return [
        "--judge-model",
        JUDGE,
        "--panel-file",
        str(world["panel_file"]),
        "--states-dir",
        str(world["states"]),
        "--signatures-dir",
        str(world["signatures"]),
        "--zeroshot-dir",
        str(world["zeroshots"]),
        "--out-dir",
        str(world["out"]),
        *extra,
    ]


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


@pytest.fixture(autouse=True)
def _fresh_accounting():
    reset_usage_stats()
    yield
    reset_usage_stats()


# ---------------------------------------------------------------------------
# A. the accounting window names every call's model
# ---------------------------------------------------------------------------


class TestTheAccountingNamesTheModel:
    def test_a_priced_call_still_names_its_model(self):
        """Born-red A: on main a PRICED call left ``models`` absent — the
        price path dropped the id, so the signature named no arm."""
        _usage_stats.record(1200, 300, None, model=ARM_SAME_FAMILY)
        snapshot = get_usage_stats()

        assert snapshot["models"] == {ARM_SAME_FAMILY: 1}
        # The same call IS priced — that is what used to hide the id.
        assert snapshot["computed_cost_usd"] is not None
        assert snapshot["unpriced_calls"] == {}

    def test_two_models_are_counted_apart(self):
        _usage_stats.record(100, 10, None, model=ARM_SAME_FAMILY)
        _usage_stats.record(200, 20, None, model=ARM_OTHER_FAMILY)
        _usage_stats.record(300, 30, None, model=ARM_SAME_FAMILY)

        assert get_usage_stats()["models"] == {
            ARM_SAME_FAMILY: 2,
            ARM_OTHER_FAMILY: 1,
        }

    def test_a_call_that_names_no_model_is_named_not_dropped(self):
        _usage_stats.record(10, 2, None, model=None)
        _usage_stats.record(10, 2, None, usage_reported=False, model="")

        assert get_usage_stats()["models"] == {"(model inconnu)": 2}

    def test_reset_clears_the_tally(self):
        _usage_stats.record(10, 2, None, model=ARM_SAME_FAMILY)
        reset_usage_stats()

        assert get_usage_stats()["models"] == {}


# ---------------------------------------------------------------------------
# B. the family guard reads the arm's own model
# ---------------------------------------------------------------------------


class TestTheGuardReadsTheArm:
    def test_an_arm_of_the_judge_s_family_is_refused(self):
        """Born-red B: on main this call returned the two families and the
        judge graded a text its own family wrote (``rc=0, calls=2``)."""
        with pytest.raises(ValueError) as excinfo:
            assert_judge_differs(JUDGE, PIPELINE, arm_models=[ARM_SAME_FAMILY])

        message = str(excinfo.value)
        assert "arm's model" in message
        assert ARM_SAME_FAMILY in message
        assert "anthropic" in message

    def test_an_arm_of_another_family_passes(self):
        assert assert_judge_differs(JUDGE, PIPELINE, arm_models=[ARM_OTHER_FAMILY]) == (
            "anthropic",
            "openai",
        )

    def test_an_arm_with_an_unknown_family_is_refused_not_guessed(self):
        with pytest.raises(UnknownModelFamily):
            assert_judge_differs(JUDGE, PIPELINE, arm_models=["mystery-7b"])

    def test_no_arm_models_keeps_the_original_contract(self):
        assert assert_judge_differs(JUDGE, PIPELINE) == ("anthropic", "openai")
        with pytest.raises(ValueError, match="pipeline"):
            assert_judge_differs(JUDGE, ARM_SAME_FAMILY)

    def test_the_zero_shot_comparison_is_read_first(self):
        """A judge equal to BOTH sides is reported against the pipeline: the
        baseline exclusion keeps its own message, the arm widens the guard."""
        with pytest.raises(ValueError, match="pipeline"):
            assert_judge_differs(JUDGE, JUDGE, arm_models=[ARM_SAME_FAMILY])


# ---------------------------------------------------------------------------
# The reading of both sides
# ---------------------------------------------------------------------------


class TestTheReading:
    def test_signatures_split_into_named_unrecorded_and_silent(self, tmp_path):
        sigs = tmp_path / "signatures"
        _write_json(
            sigs / "signature_named1.json", _signature("named1", {ARM_SAME_FAMILY: 3})
        )
        _write_json(sigs / "signature_older1.json", _signature("older1", None, calls=3))
        _write_json(sigs / "signature_quiet1.json", _signature("quiet1", None, calls=0))

        reading = jp.arm_model_reading(sigs)

        assert reading["models"] == {ARM_SAME_FAMILY: ["named1"]}
        assert reading["unrecorded"] == ["older1"]
        assert reading["silent"] == ["quiet1"]

    def test_a_missing_panel_document_is_skipped_not_invented(self, tmp_path):
        sigs = tmp_path / "signatures"
        _write_json(
            sigs / "signature_named1.json", _signature("named1", {ARM_SAME_FAMILY: 1})
        )

        reading = jp.arm_model_reading(sigs, ["named1", "absent1"])

        assert reading["models"] == {ARM_SAME_FAMILY: ["named1"]}
        assert reading["unrecorded"] == []
        assert reading["silent"] == []
        assert "absent1" not in json.dumps(reading)

    def test_the_zero_shot_reading_names_each_document_s_model(self, tmp_path):
        zeros = tmp_path / "zeroshots"
        _write_json(zeros / "aaaa1111.json", _zeroshot("aaaa1111"))

        assert jp.zeroshot_provenance_models(zeros, ["aaaa1111"]) == {
            "aaaa1111": PIPELINE
        }

    def test_a_zero_shot_record_without_a_model_is_refused(self, tmp_path):
        zeros = tmp_path / "zeroshots"
        _write_json(
            zeros / "aaaa1111.json",
            {"opaque_id": "aaaa1111", "provenance": {"git_head": "deadbeef"}},
        )

        with pytest.raises(ValueError, match="no provenance"):
            jp.zeroshot_provenance_models(zeros, ["aaaa1111"])


# ---------------------------------------------------------------------------
# End to end: the judge refuses before the first call
# ---------------------------------------------------------------------------


class TestTheJudgeRefuses:
    def test_an_arm_of_the_judge_s_family_is_never_graded(self, tmp_path):
        world = make_world(tmp_path, {ARM_SAME_FAMILY: 3})
        judge = FakeJudge()

        with pytest.raises(ValueError, match="arm's model"):
            asyncio.run(jp.run(_argv(world), judge_call=judge))

        assert judge.calls == [], "the guard must fire before the first call"

    def test_a_signature_that_records_calls_but_no_model_is_refused(self, tmp_path):
        """The pre-#3816 signature shape: live calls, no ``models``. The arm's
        own model cannot be shown to differ, so the run stops and says so."""
        world = make_world(tmp_path, None)
        judge = FakeJudge()

        with pytest.raises(ValueError, match="name no model"):
            asyncio.run(jp.run(_argv(world), judge_call=judge))

        assert judge.calls == []

    def test_a_silent_arm_passes_and_the_run_prints_the_reading(self, tmp_path, capsys):
        """No recorded live call means no arm model to compare — the guard
        says so instead of inventing one, and the run proceeds."""
        world = make_world(tmp_path, None, calls=0)
        judge = FakeJudge()

        rc = asyncio.run(jp.run(_argv(world), judge_call=judge))

        assert rc == 0
        assert len(judge.calls) == len(PANEL)
        assert "no arm model to compare" in capsys.readouterr().out


# ---------------------------------------------------------------------------
# The comparator: manifest and pre-run check
# ---------------------------------------------------------------------------


class TestTheComparatorManifest:
    MODE = "pipeline_spectacular"

    def _manifest(self, tmp_path, judge_model, arm_model):
        out = tmp_path / "panel"
        world = make_world(out / self.MODE, {arm_model: 3})
        manifest = harness.build_panel_manifest(
            out_dir=out,
            panel=PANEL,
            requested_modes=[self.MODE],
            judge_model=judge_model,
            wall_seconds=180.0,
            zero_shot_dir=world["zeroshots"],
            engines_executed=True,
        )
        return json.loads(manifest.read_text(encoding="utf-8"))

    def test_no_command_is_written_for_an_arm_the_guard_refuses(self, tmp_path):
        """Born-red C: on main this manifest carried a judge command and
        ``state_absences: {}`` — the paid pass would die at the guard."""
        payload = self._manifest(tmp_path, JUDGE, ARM_SAME_FAMILY)

        assert payload["judge_commands"] == {}
        assert payload["state_absences"][self.MODE].startswith("judge_guard_refusal")

    def test_a_passing_arm_still_gets_its_replay_command(self, tmp_path):
        payload = self._manifest(tmp_path, JUDGE, ARM_OTHER_FAMILY)

        assert self.MODE in payload["judge_commands"]
        assert "--dry-run" in payload["judge_commands"][self.MODE]
        assert self.MODE not in payload["state_absences"]

    def test_the_engine_usage_row_carries_the_arm_s_models(self):
        result = harness.ModeResult(
            mode=self.MODE,
            corpus_id="aaaa1111",
            success=True,
            extra_metrics={
                "llm_usage": {
                    "phase_1": {
                        "prompt_tokens": 10,
                        "completion_tokens": 2,
                        "calls": 2,
                    },
                    "models": {ARM_SAME_FAMILY: 2},
                }
            },
        )

        rows = harness._panel_usage_rows([result])

        assert rows[self.MODE]["models"] == {ARM_SAME_FAMILY: 2}
        assert rows[self.MODE]["live_calls"] == 2


class TestThePreRunCheck:
    def _run(self, tmp_path, zeroshot_model, judge_model):
        """A dry run with one zero-shot record on disk — the only side
        readable before an engine runs (no signature exists yet)."""
        zeros = tmp_path / "zeroshots"
        _write_json(zeros / "aaaa1111.json", _zeroshot("aaaa1111", zeroshot_model))
        return asyncio.run(
            harness.run_all(
                modes=["pipeline_spectacular"],
                corpora=["aaaa1111"],
                dry_run=True,
                document_texts={"aaaa1111": DOCUMENT_TEXT},
                panel_out_dir=tmp_path / "panel",
                panel_judge_model=judge_model,
            )
        )

    def test_the_default_judge_is_refused_before_any_engine_runs(
        self, tmp_path, monkeypatch
    ):
        """Born-red C: the zero-shot records name an Anthropic model, as this
        seat's do, and the default judge is Anthropic too."""
        monkeypatch.setattr(jp, "DEFAULT_ZEROSHOT_DIR", tmp_path / "zeroshots")

        with pytest.raises(ValueError, match="panel judge"):
            self._run(tmp_path, ARM_SAME_FAMILY, harness.DEFAULT_PANEL_JUDGE_MODEL)

        assert not (tmp_path / "panel" / "manifest.json").exists()

    def test_a_judge_of_another_family_reaches_the_dry_run_manifest(
        self, tmp_path, monkeypatch
    ):
        monkeypatch.setattr(jp, "DEFAULT_ZEROSHOT_DIR", tmp_path / "zeroshots")

        results = self._run(tmp_path, ARM_SAME_FAMILY, PIPELINE)

        assert results == []
        manifest = json.loads(
            (tmp_path / "panel" / "manifest.json").read_text(encoding="utf-8")
        )
        assert manifest["judge_calls_made"] is False
        assert manifest["judge_model"] == PIPELINE
        # No engine ran, so the arm's surface is absent — named, not silent.
        assert "pipeline_spectacular" in manifest["state_absences"]
