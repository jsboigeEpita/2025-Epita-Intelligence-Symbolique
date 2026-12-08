"""#3887 / #3929 — a series judge refuses a record another model served.

Decided on #3887 (State of 2026-12-07): a judge declared ``strict`` refuses
every record whose served model is not the requested one — bare ids compared,
so ``gc@glm-5.4`` requested and ``glm-5.4`` served match; with or without a
notice; across families and within one. A refused record counts nowhere, the
table names it and the pass exits non-zero. Without ``strict``, #3852's
behaviour is unchanged (a third family is counted and flagged).

Why it matters: on 2026-12-06 the claudish hub served a ``glm-5.3`` request as
``deepseek-flash`` with no notice, and its five-hour window wall can hand a
request to another model of its cascade. A pass with such records does not
measure the family its label names.

Also here, from the same issue: the c24 ask (an empty answer stopped as
``length`` is retried once, and the cut line names what the record holds),
the ``gc@`` route prefix (#3929 ask 2) and the ``strict`` option of the cycle
runner's judge spec.

No network, no dataset, no key: ``judge_call`` and the judge's route are
replaced, the document loader reads a synthetic text. **Zero paid call.**
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO_ROOT))

from argumentation_analysis.evaluation import model_family as mf  # noqa: E402
from scripts.dataset import judge_failover  # noqa: E402
from scripts.dataset import judge_panel as jp  # noqa: E402
from scripts.panel import run_cycle  # noqa: E402
from tests.unit.scripts.test_judge_panel_3375 import (  # noqa: E402,F401
    PANEL,
    _answer,
    _argv,
    _no_named_route,
    _synthetic_documents,
    _with_panel_file,
    make_world,
)
from tests.unit.scripts.test_judge_panel_failover_3852 import (  # noqa: E402
    _notice,
    _open_route,
)

#: The series judge as the runbook declares it (#3929).
SERIES_JUDGE = "gc@glm-5.4"
#: The 06/12 shape: another family served the request, with no notice.
OTHER_FAMILY = "deepseek-flash"
#: A same-family other version.
OTHER_VERSION = "glm-5.3"


class _Judge:
    """Answers from a fixed script of records — never the network.

    Each call takes the next record of ``script`` (the last one repeats), so
    a test can say "the first call came back empty, the second answered".
    """

    def __init__(self, script: Sequence[Dict[str, Any]]) -> None:
        self.calls: List[str] = []
        self._script = list(script)

    async def __call__(self, endpoint, prompt, timeout=600):
        index = min(len(self.calls), len(self._script) - 1)
        self.calls.append(prompt)
        return dict(self._script[index])


def _served(
    model: Optional[str],
    notice: Optional[str] = None,
    answer: Optional[str] = None,
    stop_reason: str = "stop",
    completion_tokens: int = 400,
) -> Dict[str, Any]:
    record: Dict[str, Any] = {
        "status_code": 200,
        "answer": _answer() if answer is None else answer,
        "prompt_tokens": 2000,
        "completion_tokens": completion_tokens,
        "usage": {},
        "answered_model": model,
        "failover_notice": notice,
        "stop_reason": stop_reason,
    }
    return record


def _empty_length() -> Dict[str, Any]:
    """The c24 record: no answer, stopped as ``length``, usage 0/0."""
    record = _served(SERIES_JUDGE, answer="", stop_reason="length")
    record["answer"] = None
    record["prompt_tokens"] = 0
    record["completion_tokens"] = 0
    return record


def _run(world, judge, strict: bool) -> int:
    extra = ("--strict-judge",) if strict else ()
    return asyncio.run(
        jp.run(_argv(world, judge_model=SERIES_JUDGE, extra=extra), judge_call=judge)
    )


def _table(world) -> str:
    return (world["out"] / "TABLE.md").read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# The route prefix (#3929 ask 2)
# ---------------------------------------------------------------------------


class TestTheGcRoutePrefix:
    def test_the_gc_route_reads_as_zhipu(self) -> None:
        assert mf.model_family(SERIES_JUDGE) == "zhipu"

    def test_the_gc_route_differs_from_the_pipeline(self) -> None:
        assert mf.assert_judge_differs(SERIES_JUDGE, "claude-haiku-5-5") == (
            "zhipu",
            "anthropic",
        )

    def test_the_named_model_drops_the_route_only(self) -> None:
        assert mf.named_model(SERIES_JUDGE) == "glm-5.4"
        assert mf.named_model("glm-5.4") == "glm-5.4"
        assert mf.named_model("GLM-5.4") == "glm-5.4"
        # A version suffix resolves whole: its ``@`` is not a route.
        assert (
            mf.named_model("claude-3-5-sonnet@20240620") == "claude-3-5-sonnet@20240620"
        )


# ---------------------------------------------------------------------------
# The strict judge (#3887 decision)
# ---------------------------------------------------------------------------


class TestAStrictJudgeRefusesAnotherServedModel:
    def test_the_06_12_shape_is_refused_under_strict(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _open_route(monkeypatch)
        world = _with_panel_file(make_world(tmp_path))

        code = _run(world, _Judge([_served(OTHER_FAMILY)]), strict=True)

        assert code == 2
        rows = jp.load_rows(world["out"])
        assert [row["state"] for row in rows] == ["UNPARSED"] * len(PANEL)
        assert all(row["kept"] == [] for row in rows)
        assert all(
            row["failover_refused_kind"] == judge_failover.REFUSED_FOR_STRICT
            for row in rows
        )
        assert all(OTHER_FAMILY in row["failover_refused"] for row in rows)
        failed, truncated = jp.unjudged_documents(rows)
        assert failed == list(PANEL)
        assert truncated == []

    def test_the_06_12_shape_is_counted_without_strict(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """#3852's rule for a one-off third family, unchanged."""
        _open_route(monkeypatch)
        world = _with_panel_file(make_world(tmp_path))

        code = _run(world, _Judge([_served(OTHER_FAMILY)]), strict=False)

        assert code == 0
        rows = jp.load_rows(world["out"])
        assert all(row["state"] in jp.STATES for row in rows)
        assert all(row["failover_refused"] is None for row in rows)

    def test_a_same_family_other_version_is_refused_under_strict(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _open_route(monkeypatch)
        world = _with_panel_file(make_world(tmp_path))

        code = _run(world, _Judge([_served(OTHER_VERSION)]), strict=True)

        assert code == 2
        rows = jp.load_rows(world["out"])
        assert all(OTHER_VERSION in row["failover_refused"] for row in rows)

    @pytest.mark.parametrize("served", ["glm-5.4", SERIES_JUDGE, "GLM-5.4"])
    def test_the_requested_model_served_is_counted_under_strict(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, served: str
    ) -> None:
        _open_route(monkeypatch)
        world = _with_panel_file(make_world(tmp_path))

        code = _run(world, _Judge([_served(served)]), strict=True)

        assert code == 0
        rows = jp.load_rows(world["out"])
        assert all(row["state"] in jp.STATES for row in rows)
        assert all(row["failover_refused"] is None for row in rows)

    def test_a_notice_naming_another_model_is_refused_under_strict(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The provider's field can echo the requested id while the notice
        says another model served: the notice decides."""
        _open_route(monkeypatch)
        world = _with_panel_file(make_world(tmp_path))
        notice = _notice("cx@deepseek-flash")

        code = _run(world, _Judge([_served("glm-5.4", notice=notice)]), strict=True)

        assert code == 2
        rows = jp.load_rows(world["out"])
        assert all("cx@deepseek-flash" in row["failover_refused"] for row in rows)

    def test_a_record_naming_no_served_model_is_refused_under_strict(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _open_route(monkeypatch)
        world = _with_panel_file(make_world(tmp_path))

        code = _run(world, _Judge([_served(None)]), strict=True)

        assert code == 2
        rows = jp.load_rows(world["out"])
        assert all(
            row["failover_refused_kind"] == judge_failover.REFUSED_FOR_STRICT
            for row in rows
        )

    def test_the_table_and_the_meta_say_the_judge_was_strict(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _open_route(monkeypatch)
        world = _with_panel_file(make_world(tmp_path))
        _run(world, _Judge([_served(OTHER_FAMILY)]), strict=True)

        table = _table(world)
        meta = jp.load_json(world["out"] / jp.META_FILENAME)

        assert meta["judge_strict"] is True
        assert "--strict-judge" in meta["command"]
        assert "Juge strict" in table
        assert f"{len(PANEL)} document(s) REFUSÉ(S)" in table
        assert "autre modèle que le juge demandé" in table

    def test_the_log_names_the_strict_cause_not_the_pipeline_family(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        _open_route(monkeypatch)
        world = _with_panel_file(make_world(tmp_path))
        _run(world, _Judge([_served(OTHER_FAMILY)]), strict=True)

        out = capsys.readouterr().out

        assert "strict" in out
        assert "cannot be shown to differ from the pipeline" not in out

    def test_a_consensus_names_the_strict_refusals_per_cause(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _open_route(monkeypatch)
        world = _with_panel_file(make_world(tmp_path))
        _run(world, _Judge([_served(OTHER_FAMILY)]), strict=True)
        rows = jp.load_rows(world["out"])

        consensus = jp.consensus_row([rows[0], rows[0]], ["p1", "p2"])

        # One entry per refused pass, as for the two other causes (#3859).
        by_kind = consensus["failover_refused_by_kind"]
        assert by_kind[judge_failover.REFUSED_FOR_STRICT] == [rows[0]["opaque_id"]] * 2
        assert by_kind[judge_failover.REFUSED_FOR_MODEL] == []
        header = jp._header_lines(
            [consensus], jp.load_json(world["out"] / jp.META_FILENAME)
        )
        assert any("servi(s) par un autre modèle" in line for line in header)


class TestTheAssessRule:
    """The rule itself, on records — the same function the pass calls."""

    def test_strict_compares_bare_ids(self) -> None:
        verdict = judge_failover.assess(
            _served("glm-5.4"), "claude-haiku-5-5", strict_model=SERIES_JUDGE
        )
        assert verdict["refused"] is None

    def test_strict_refuses_another_version(self) -> None:
        verdict = judge_failover.assess(
            _served(OTHER_VERSION), "claude-haiku-5-5", strict_model=SERIES_JUDGE
        )
        assert verdict["refused_kind"] == judge_failover.REFUSED_FOR_STRICT
        assert OTHER_VERSION in verdict["refused"]
        assert "glm-5.4" in verdict["refused"]

    def test_the_pipeline_family_rule_comes_first(self) -> None:
        """A model of the pipeline's family is refused under #3852's own
        reason, strict or not: the stronger fact is named."""
        verdict = judge_failover.assess(
            _served("claude-haiku-5-5"), "claude-haiku-5-5", strict_model=SERIES_JUDGE
        )
        assert verdict["refused_kind"] == judge_failover.REFUSED_FOR_MODEL

    def test_a_failed_call_is_not_given_a_strict_reason(self) -> None:
        """A call that did not answer 200 is already a failed document; it is
        not re-labelled as a substitution."""
        record = {"status_code": 0, "error_body_head": "timeout"}
        verdict = judge_failover.assess(
            record, "claude-haiku-5-5", strict_model=SERIES_JUDGE
        )
        assert verdict["refused"] is None


# ---------------------------------------------------------------------------
# The c24 ask — an empty answer stopped as `length`
# ---------------------------------------------------------------------------


class TestAnEmptyLengthStopIsRetriedOnce:
    def test_one_retry_then_the_answer_counts(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        _open_route(monkeypatch)
        world = _with_panel_file(make_world(tmp_path, ids=PANEL[:1]), ids=PANEL[:1])
        judge = _Judge([_empty_length(), _served(SERIES_JUDGE)])

        code = _run(world, judge, strict=True)

        assert code == 0
        assert len(judge.calls) == 2
        (row,) = jp.load_rows(world["out"])
        assert row["state"] in jp.STATES
        assert row["empty_length_retry"]["stop_reason"] == "length"
        assert row["empty_length_retry"]["empty"] is True
        out = capsys.readouterr().out
        assert "retried once" in out

    def test_a_second_empty_stop_is_named_for_what_it_holds(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        _open_route(monkeypatch)
        world = _with_panel_file(make_world(tmp_path, ids=PANEL[:1]), ids=PANEL[:1])
        judge = _Judge([_empty_length(), _empty_length()])

        code = _run(world, judge, strict=True)

        assert code == 2
        assert len(judge.calls) == 2
        out = capsys.readouterr().out
        assert "empty answer" in out
        assert "stop `length`" in out
        # No token count says the cap was reached: the line does not say so.
        assert "cut at" not in out

    def test_an_answer_that_reached_the_cap_is_still_cut_at_n(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        """A non-empty answer stopped at the cap is not retried, and when the
        usage says the cap was spent the line may say so."""
        _open_route(monkeypatch)
        world = _with_panel_file(make_world(tmp_path, ids=PANEL[:1]), ids=PANEL[:1])
        cut = _served(
            SERIES_JUDGE,
            answer="{ not json",
            stop_reason="length",
            completion_tokens=jp.JUDGE_MAX_TOKENS,
        )
        judge = _Judge([cut])

        code = _run(world, judge, strict=True)

        assert code == 2
        assert len(judge.calls) == 1
        out = capsys.readouterr().out
        assert f"cut at {jp.JUDGE_MAX_TOKENS} output tokens" in out


# ---------------------------------------------------------------------------
# The cycle runner's judge spec
# ---------------------------------------------------------------------------


class TestTheCycleRunnerCarriesStrict:
    def test_the_spec_parses_strict(self) -> None:
        judge = run_cycle.parse_judge(
            "g5=gc@glm-5.4,strict,max_tokens=65536,timeout=1800,"
            "env.OPENAI_CHAT_MODEL_ID=gc@glm-5.4"
        )
        assert judge.strict is True
        assert judge.model == SERIES_JUDGE
        assert judge.max_tokens == 65536
        assert judge.timeout == 1800

    def test_a_spec_without_strict_is_not_strict(self) -> None:
        assert run_cycle.parse_judge("l6=gpt-6-luna").strict is False

    def test_the_judge_argv_carries_the_flag(self, tmp_path: Path) -> None:
        cfg = run_cycle.Config(
            tag="t1",
            panel_file=tmp_path / "panel.txt",
            zeroshot_dir=tmp_path / "zs",
            judges=[run_cycle.parse_judge("g5=gc@glm-5.4,strict")],
            results_root=tmp_path,
        )
        argv = run_cycle._judge_argv(cfg, cfg.judges[0], 1)
        assert "--strict-judge" in argv

    def test_the_judge_argv_has_no_flag_without_strict(self, tmp_path: Path) -> None:
        cfg = run_cycle.Config(
            tag="t1",
            panel_file=tmp_path / "panel.txt",
            zeroshot_dir=tmp_path / "zs",
            judges=[run_cycle.parse_judge("l6=gpt-6-luna")],
            results_root=tmp_path,
        )
        argv = run_cycle._judge_argv(cfg, cfg.judges[0], 1)
        assert "--strict-judge" not in argv


# ---------------------------------------------------------------------------
# A serial family (#3929): one pass at a time
# ---------------------------------------------------------------------------


class _ConcurrencyRunner:
    """Runs every step as a no-op and records how many ran at once."""

    def __init__(self, fail_pass: Optional[int] = None) -> None:
        import threading

        self._lock = threading.Lock()
        self._live = 0
        self.peak = 0
        self.passes: List[str] = []
        self._fail_pass = fail_pass

    def __call__(self, step: "run_cycle.Step") -> int:
        import time as _time

        with self._lock:
            self._live += 1
            self.peak = max(self.peak, self._live)
            if ".p" in step.name:
                self.passes.append(step.name)
        _time.sleep(0.05)
        with self._lock:
            self._live -= 1
        if self._fail_pass is not None and step.name.endswith(f"p{self._fail_pass}"):
            return 2
        return 0


def _family(tmp_path: Path, spec: str, runner: _ConcurrencyRunner) -> Dict[str, Any]:
    cfg = run_cycle.Config(
        tag="t1",
        panel_file=tmp_path / "panel.txt",
        zeroshot_dir=tmp_path / "zs",
        judges=[run_cycle.parse_judge(spec)],
        results_root=tmp_path,
        stage="judges",
    )
    status = run_cycle.Status(tmp_path / "status.jsonl")
    return run_cycle.run_family(cfg, cfg.judges[0], PANEL, runner, status)


class TestASerialFamilyRunsOnePassAtATime:
    def test_the_spec_parses_serial(self) -> None:
        judge = run_cycle.parse_judge("g5=gc@glm-5.4,strict,serial")
        assert judge.serial is True
        assert run_cycle.parse_judge("l6=gpt-6-luna,strict").serial is False

    def test_a_serial_family_never_runs_two_passes_at_once(
        self, tmp_path: Path
    ) -> None:
        runner = _ConcurrencyRunner()

        result = _family(tmp_path, "g5=gc@glm-5.4,strict,serial", runner)

        assert runner.peak == 1
        assert sorted(result["passes"]) == [f"p{n}" for n in range(1, 7)]
        assert result["serial"] is True

    def test_a_synchronous_family_still_runs_passes_two_to_six_together(
        self, tmp_path: Path
    ) -> None:
        """The control: without ``serial`` the runner keeps its grouping."""
        runner = _ConcurrencyRunner()

        _family(tmp_path, "l6=gpt-6-luna,strict", runner)

        assert runner.peak > 1

    def test_a_failed_serial_pass_stops_the_passes_after_it(
        self, tmp_path: Path
    ) -> None:
        """A burst of 1302 refusals fails a pass: the next ones are not paid."""
        runner = _ConcurrencyRunner(fail_pass=3)

        result = _family(tmp_path, "g5=gc@glm-5.4,strict,serial", runner)

        assert sorted(result["passes"]) == ["p1", "p2", "p3"]
