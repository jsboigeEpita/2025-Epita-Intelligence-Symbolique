"""#3887 — a second judge family that reasons, and the family it was served by.

Measured 06/12 on the claudish sidecar: ``glm-5.3`` spent the fixed
16,384-token budget on reasoning and cut 20/20 answers; ``deepseek-v4-pro``
was cut at 16,384 and answered at 65,536. And ``glm-5.3`` at 65,536 was
answered by ``deepseek-flash`` with no failover notice, while the table
header still said the judge's family was ``zhipu``.

One witness per ask:

- ``--judge-max-tokens`` reaches both wires' bodies, META.json, the replay
  command, the table header and the truncation lines; the default is
  unchanged and a pass at the default writes the command it always wrote;
- ``run_cycle``'s judge spec carries ``max_tokens=N`` to every pass;
- a model of another family than the requested judge's is named in the
  header, and still counted (#3852's decision for a third family).

No network, no dataset, no key. **Zero paid call.**
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Any, Dict, List

import httpx
import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO_ROOT))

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
    _chat_body,
    _Client,
    _Response,
)

JUDGE = "claude-sonnet-5-5"
REASONING_BUDGET = 65536


class _BudgetJudge:
    """Records the endpoint each call was given; answers like a judge."""

    def __init__(self, answered_model: str = JUDGE, cut: bool = False) -> None:
        self.endpoints: List[Dict[str, Any]] = []
        self._answered = answered_model
        self._cut = cut

    async def __call__(self, endpoint, prompt, timeout=600):
        self.endpoints.append(dict(endpoint))
        record = {
            "status_code": 200,
            "answer": _answer(),
            "prompt_tokens": 2000,
            "completion_tokens": 400,
            "usage": {},
            "answered_model": self._answered,
        }
        if self._cut:
            record.update(
                answer='{"identification": "1", "state": "PIPELINE_SUP',
                completion_tokens=jp.judge_budget(endpoint),
                stop_reason="length",
            )
        return record


def _pass(world, judge, extra=()):
    return asyncio.run(
        jp.run(_argv(world, judge_model=JUDGE, extra=extra), judge_call=judge)
    )


def _meta(world) -> Dict[str, Any]:
    return json.loads((world["out"] / "META.json").read_text(encoding="utf-8"))


def _table(world) -> str:
    return (world["out"] / "TABLE.md").read_text(encoding="utf-8")


class TestTheBudgetFlag:
    def test_the_default_is_unchanged_and_rides_on_every_call(
        self, tmp_path: Path
    ) -> None:
        world = _with_panel_file(make_world(tmp_path))
        judge = _BudgetJudge()

        assert _pass(world, judge) == 0

        assert jp.JUDGE_MAX_TOKENS == 16384
        assert [jp.judge_budget(e) for e in judge.endpoints] == [16384] * len(PANEL)
        meta = _meta(world)
        assert meta["judge_max_tokens"] == 16384
        assert "--judge-max-tokens" not in meta["command"]

    def test_a_raised_budget_reaches_every_call_the_meta_and_the_command(
        self, tmp_path: Path
    ) -> None:
        world = _with_panel_file(make_world(tmp_path))
        judge = _BudgetJudge()

        assert _pass(world, judge, ("--judge-max-tokens", str(REASONING_BUDGET))) == 0

        assert [jp.judge_budget(e) for e in judge.endpoints] == [
            REASONING_BUDGET
        ] * len(PANEL)
        meta = _meta(world)
        assert meta["judge_max_tokens"] == REASONING_BUDGET
        assert f"--judge-max-tokens {REASONING_BUDGET}" in meta["command"]
        assert f"Budget de sortie du juge : {REASONING_BUDGET} tokens" in _table(world)

    def test_a_cut_answer_is_read_against_the_budget_the_pass_asked_for(
        self, tmp_path: Path, capsys: pytest.CaptureFixture
    ) -> None:
        world = _with_panel_file(make_world(tmp_path))

        code = _pass(
            world, _BudgetJudge(cut=True), ("--judge-max-tokens", str(REASONING_BUDGET))
        )

        assert code == 2
        assert f"limite de sortie ({REASONING_BUDGET} tokens)" in _table(world)
        assert f"cut at {REASONING_BUDGET} output tokens" in capsys.readouterr().out

    def test_a_pass_recorded_before_the_flag_claims_no_budget_in_its_header(
        self,
    ) -> None:
        meta = {
            "judge_model": JUDGE,
            "judge_family": "anthropic",
            "pipeline_model": "gpt-5.6-luna",
            "pipeline_family": "openai",
            "seed": 3375,
            "command": "PYTHONPATH=. python scripts/dataset/judge_panel.py",
        }
        lines = jp._header_lines([], meta)
        assert not any("Budget de sortie" in line for line in lines)

    @pytest.mark.parametrize("text", ["0", "-5", "many", "1.5"])
    def test_a_budget_that_is_not_a_positive_integer_is_refused(
        self, text: str
    ) -> None:
        with pytest.raises(argparse.ArgumentTypeError):
            jp.parse_max_tokens(text)


class TestTheWires:
    def test_the_anthropic_body_asks_for_the_endpoint_budget(self) -> None:
        endpoint = {"model_id": JUDGE, "max_tokens": REASONING_BUDGET}
        assert (
            jp.anthropic_judge_payload(endpoint, "p")["max_tokens"] == REASONING_BUDGET
        )
        assert (
            jp.anthropic_judge_payload({"model_id": JUDGE}, "p")["max_tokens"] == 16384
        )

    def test_the_openai_compatible_body_asks_for_the_endpoint_budget(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        sent: List[Dict[str, Any]] = []

        class _Recording(_Client):
            async def post(self, url, json=None, headers=None):
                sent.append(json)
                return _Response(_chat_body("deepseek-v4-pro"))

        monkeypatch.setattr(httpx, "AsyncClient", _Recording)
        asyncio.run(
            jp.call_judge(
                {
                    "family": "deepseek",
                    "base_url": "https://example.invalid/v1",
                    "model_id": "deepseek-v4-pro",
                    "api_key": "not-a-key",
                    "max_tokens": REASONING_BUDGET,
                },
                "a prompt",
            )
        )
        assert sent[0]["max_completion_tokens"] == REASONING_BUDGET

    def test_the_cost_estimate_prices_the_budget_it_was_given(self) -> None:
        low = jp.estimate_judge_cost(JUDGE, [40000], 16384)
        high = jp.estimate_judge_cost(JUDGE, [40000], REASONING_BUDGET)
        assert low is not None and high is not None and high > low


class TestTheServedFamily:
    def test_another_family_that_answered_is_named_in_the_header_and_counted(
        self, tmp_path: Path
    ) -> None:
        world = _with_panel_file(make_world(tmp_path))

        assert _pass(world, _BudgetJudge(answered_model="deepseek-flash")) == 0

        table = _table(world)
        assert "Servi par une autre famille que celle du juge" in table
        assert "`deepseek-flash` (famille `deepseek`)" in table
        rows = jp.load_rows(world["out"])
        assert all(row["state"] in jp.STATES for row in rows)
        assert all(row["failover_refused"] is None for row in rows)

    def test_the_judge_s_own_family_is_not_flagged(self, tmp_path: Path) -> None:
        world = _with_panel_file(make_world(tmp_path))

        assert (
            _pass(world, _BudgetJudge(answered_model="claude-sonnet-5-5-20261201")) == 0
        )

        assert "Servi par une autre famille" not in _table(world)


class TestTheCycleSpec:
    def test_max_tokens_is_read_from_the_judge_spec(self) -> None:
        judge = run_cycle.parse_judge("z2=deepseek-v4-pro,max_tokens=65536")
        assert judge.max_tokens == REASONING_BUDGET
        assert run_cycle.parse_judge("l6=gpt-6-luna").max_tokens is None

    @pytest.mark.parametrize("value", ["0", "-1", "lots"])
    def test_a_bad_max_tokens_is_refused(self, value: str) -> None:
        with pytest.raises(ValueError, match="max_tokens"):
            run_cycle.parse_judge(f"z2=deepseek-v4-pro,max_tokens={value}")

    def test_every_pass_and_the_dry_run_carry_the_budget(self, tmp_path: Path) -> None:
        panel_file = tmp_path / "panel.txt"
        panel_file.write_text("\n".join(PANEL) + "\n", encoding="utf-8")
        zeroshot = tmp_path / "zeroshot"
        zeroshot.mkdir()
        judge = run_cycle.parse_judge("z2=deepseek-v4-pro,max_tokens=65536")
        cfg = run_cycle.Config(
            tag="t1",
            panel_file=panel_file,
            zeroshot_dir=zeroshot,
            judges=[judge],
            results_root=tmp_path / "results",
            kb_root=tmp_path / "kb",
        )
        for step in (
            run_cycle.pass_step(cfg, judge, 1),
            run_cycle.dry_run_step(cfg, judge),
        ):
            index = step.argv.index("--judge-max-tokens")
            assert step.argv[index + 1] == str(REASONING_BUDGET)
        plain = run_cycle.parse_judge("l6=gpt-6-luna")
        assert "--judge-max-tokens" not in run_cycle.pass_step(cfg, plain, 1).argv


class TestTheCycleSpecTimeout:
    """R1269 — a judge that reasons spends time as well as tokens.

    At c24 (07/12), ``deepseek-v4-pro`` answered in 187-280 s and 3 of 10
    calls were cut at exactly judge_panel's 600 s default; the cycle's judge
    spec had no way to pass ``--timeout``. Zero paid call.
    """

    def test_timeout_is_read_from_the_judge_spec(self) -> None:
        judge = run_cycle.parse_judge(
            "z2=deepseek-v4-pro,max_tokens=65536,timeout=1800"
        )
        assert judge.timeout == 1800
        assert judge.max_tokens == REASONING_BUDGET
        assert run_cycle.parse_judge("l6=gpt-6-luna").timeout is None

    @pytest.mark.parametrize("value", ["0", "-5", "long", ""])
    def test_a_bad_timeout_is_refused(self, value: str) -> None:
        with pytest.raises(ValueError, match="timeout"):
            run_cycle.parse_judge(f"z2=deepseek-v4-pro,timeout={value}")

    def test_every_pass_and_the_dry_run_carry_the_timeout(self, tmp_path: Path) -> None:
        panel_file = tmp_path / "panel.txt"
        panel_file.write_text("\n".join(PANEL) + "\n", encoding="utf-8")
        zeroshot = tmp_path / "zeroshot"
        zeroshot.mkdir()
        judge = run_cycle.parse_judge("z2=deepseek-v4-pro,timeout=1800")
        cfg = run_cycle.Config(
            tag="t1",
            panel_file=panel_file,
            zeroshot_dir=zeroshot,
            judges=[judge],
            results_root=tmp_path / "results",
            kb_root=tmp_path / "kb",
        )
        for step in (
            run_cycle.pass_step(cfg, judge, 1),
            run_cycle.dry_run_step(cfg, judge),
        ):
            index = step.argv.index("--timeout")
            assert step.argv[index + 1] == "1800"
        plain = run_cycle.parse_judge("l6=gpt-6-luna")
        assert "--timeout" not in run_cycle.pass_step(cfg, plain, 1).argv
