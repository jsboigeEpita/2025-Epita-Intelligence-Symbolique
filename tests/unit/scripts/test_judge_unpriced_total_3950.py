"""#3950 — an unpriced judge's total is not a measured zero.

The second-family judge route has no row in the price table, so every row of
a pass it judges carries ``judge_cost: None`` — the #1019 tri-state for *not
measured*, which the record keeps faithfully. The table's cost block then
summed those ``None`` as zeros and printed the result under a fixed label:

    - juge (mesuré, tokens rapportés) : **0.0000 $**

The arms already follow the rule (``_money``: an unpriced arm prints
``unpriced``, never 0.0000 $); the judge's total was the one line that did
not. A zero there is not a cheap pass — it is a model the price table does
not know.

The rule: a row whose ``judge_cost`` is ``None`` is never counted as ``0``,
whatever the reason. The sum covers the rows that carry a figure, the line
says how many it covers and why the others stand outside it, and a table
where nothing was measured prints **no figure at all**.

The witnesses go through the real fold and the real run — the HTTP client is
replaced and the document loader reads a synthetic text: no network, no key,
no corpus. **Zero paid call.**
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

import httpx
import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO_ROOT))

from argumentation_analysis.services.model_prices import price_tokens  # noqa: E402
from scripts.dataset import judge_panel as jp  # noqa: E402
from tests.unit.scripts.test_judge_panel_3375 import (  # noqa: E402,F401
    PANEL,
    _answer,
    _argv,
    _no_named_route,
    _row,
    _synthetic_documents,
    _with_panel_file,
    make_world,
)
from tests.unit.scripts.test_judge_panel_failover_3852 import (  # noqa: E402
    _open_route,
)
from tests.unit.scripts.test_judge_stream_3942 import (  # noqa: E402
    _chunk,
    _Client,
    _StreamContext,
    _StreamResponse,
)

#: The second-family judge (#3929): no row in ``PRICE_TABLE``.
UNPRICED = "gc@glm-5.4"
#: A priced judge of a family neither arm shares.
PRICED = "gemini-4-argon"

#: What a route that reports its input sends.
COMPLETE_USAGE = {"prompt_tokens": 1900, "completion_tokens": 75, "total_tokens": 1975}
#: The usage object of the 08/12 stream (#3946): its prompt half reads 0.
PROMPT_ZERO_USAGE = {"prompt_tokens": 0, "completion_tokens": 75, "total_tokens": 75}

UNPRICED_MARK = "n'a pas de ligne dans la table de prix"


# --- the wire, replaced -------------------------------------------------------


def _stream(model: str, answer: str, usage: Dict[str, Any]) -> List[str]:
    lines = [
        "event: ping",
        'data: {"type": "ping"}',
        "",
        _chunk(model, reasoning="The sky is blue by day."),
        _chunk(model, content=answer),
        _chunk(model, finish="stop"),
        _chunk(model, usage=usage),
        "data: [DONE]",
    ]
    return lines


def _served(model: str, response: _StreamResponse) -> _StreamResponse:
    """The stream names its model in the served-model header too."""
    response.headers = {jp.SERVED_MODEL_HEADER: model}
    return response


class _Queue(_Client):
    """One canned stream per call, in the panel's order — never the network."""

    queue: List[_StreamResponse] = []

    def stream(
        self,
        method: str,
        url: str,
        json: Optional[Dict[str, Any]] = None,
        headers: Optional[Dict[str, str]] = None,
    ) -> Any:
        _Client.streamed.append(json or {})
        return _StreamContext(_Queue.queue.pop(0))


def _streamed_pass(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    model: str,
    usages: Sequence[Dict[str, Any]],
    world: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """A streamed pass of the panel by ``model``; its calls answer, in order,
    one whole stream per entry of ``usages``."""
    _open_route(monkeypatch)
    _Client.streamed = []
    responses = [
        _served(model, _StreamResponse(_stream(model, _answer(), usage)))
        for usage in usages
    ]
    if len(responses) == 1:
        _Client.response = responses[0]
        client: Any = _Client
    else:
        _Queue.queue = responses
        client = _Queue
    monkeypatch.setattr(httpx, "AsyncClient", client)
    if world is None:
        world = _with_panel_file(make_world(tmp_path))
    rc = asyncio.run(
        jp.run(
            _argv(world, judge_model=model, extra=("--strict-judge", "--judge-stream"))
        )
    )
    assert rc == 0
    return world


def _unstreamed_pass(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, model: str
) -> Dict[str, Any]:
    """The same pass, unstreamed: ``_Client.post`` answers 1 prompt, 1
    completion to every call."""
    _open_route(monkeypatch)
    _Client.posted = []
    monkeypatch.setattr(httpx, "AsyncClient", _Client)
    world = _with_panel_file(make_world(tmp_path))
    rc = asyncio.run(jp.run(_argv(world, judge_model=model)))
    assert rc == 0
    return world


def _table_row(
    doc_id: str, cost: Optional[float], kind: Optional[str] = None
) -> Dict[str, Any]:
    """One row as ``run`` leaves it for the table: a judged row, plus the
    arms' costs every table row carries, plus the judge's own."""
    row = _row([], "PARITY")
    row["opaque_id"] = doc_id
    row["judge_cost"] = cost
    row["costs"] = {}
    if kind is not None:
        row["usage_incomplete"] = kind
    return row


def _real_meta(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, model: str = PRICED
) -> Dict[str, Any]:
    """A META as the producer writes one — the header reads its fields."""
    world = _streamed_pass(
        monkeypatch,
        tmp_path / f"meta-{model.replace('/', '-')}",
        model,
        [COMPLETE_USAGE],
    )
    return jp.load_json(world["out"] / jp.META_FILENAME)


def _rows(world: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    return {doc: jp.load_json(world["out"] / f"{doc}.json") for doc in PANEL}


def _judge_line(table: str) -> str:
    """The judge's total line — found by what it is, never by a figure or a
    label a fix may change."""
    found = [line for line in table.splitlines() if line.startswith("- juge")]
    assert len(found) == 1, found
    return found[0]


def _table(world: Dict[str, Any]) -> str:
    return (world["out"] / "TABLE.md").read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# DoD 1 — an unpriced judge prints no figure and names the model
# ---------------------------------------------------------------------------


class TestAnUnpricedJudgePrintsNoFigure:
    def test_the_premise_the_second_family_judge_has_no_price_row(self) -> None:
        # The witness would prove nothing on a model the table knows.
        assert price_tokens(UNPRICED, 2000, 400) is None
        assert price_tokens(PRICED, 2000, 400) is not None

    def test_a_streamed_pass_with_its_whole_usage_prints_no_figure(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        world = _streamed_pass(monkeypatch, tmp_path, UNPRICED, [COMPLETE_USAGE])

        rows = _rows(world)
        # Counted calls, whole usage — and no figure the table could sum.
        assert all(row["status_code"] == 200 for row in rows.values())
        assert all(row["prompt_tokens"] == 1900 for row in rows.values())
        assert all(row["judge_cost"] is None for row in rows.values())
        assert all(row["usage_incomplete"] is None for row in rows.values())

        line = _judge_line(_table(world))
        assert "**non mesuré**" in line
        assert "`gc@glm-5.4`" in line
        assert UNPRICED_MARK in line
        # No figure at all: not a zero under « mesuré », not any other number.
        assert "$" not in line
        assert "tokens rapportés" not in line
        assert "3 document(s) hors de toute somme" in line

    def test_the_same_pass_unstreamed_prints_no_figure(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        world = _unstreamed_pass(monkeypatch, tmp_path, UNPRICED)

        rows = _rows(world)
        assert all(row["status_code"] == 200 for row in rows.values())
        assert all(row["judge_cost"] is None for row in rows.values())
        assert all("usage_incomplete" not in row for row in rows.values())

        line = _judge_line(_table(world))
        assert "**non mesuré**" in line
        assert "`gc@glm-5.4`" in line
        assert "$" not in line
        # #3946's case did not fire: nothing says a stream was incomplete.
        assert "#3946" not in line
        assert (
            "Coût du juge non mesuré" not in _table(world).split("## Par document")[0]
        )

    def test_a_rerender_keeps_the_line(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        world = _streamed_pass(monkeypatch, tmp_path, UNPRICED, [COMPLETE_USAGE])

        jp.rerender(world["out"], PANEL)

        line = _judge_line(_table(world))
        assert "**non mesuré**" in line and "$" not in line

    def test_the_table_of_a_consensus_names_the_model_too(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        first = _streamed_pass(monkeypatch, tmp_path, UNPRICED, [COMPLETE_USAGE])
        second = _streamed_pass(
            monkeypatch,
            tmp_path,
            UNPRICED,
            [COMPLETE_USAGE],
            world={**first, "out": tmp_path / "pass2"},
        )
        consensus = tmp_path / "consensus"

        jp.build_consensus([first["out"], second["out"]], consensus, PANEL)

        assert all(row["judge_cost"] is None for row in jp.load_rows(consensus, PANEL))
        line = _judge_line((consensus / "TABLE.md").read_text(encoding="utf-8"))
        assert "**non mesuré**" in line
        assert "`gc@glm-5.4`" in line
        assert "$" not in line


# ---------------------------------------------------------------------------
# DoD 2 — a row without a figure is never a zero, whatever the reason
# ---------------------------------------------------------------------------


class TestNoRowWithoutAFigureIsEverAZero:
    def test_a_pass_where_no_usage_was_whole_prints_no_figure_either(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # #3946's case on every document: the sum of three ``None`` is not
        # « 0.0000 $ mesuré » either — the reason differs, the rule is one.
        world = _streamed_pass(monkeypatch, tmp_path, PRICED, [PROMPT_ZERO_USAGE])

        assert all(row["judge_cost"] is None for row in _rows(world).values())
        line = _judge_line(_table(world))
        assert "**non mesuré**" in line
        assert "$" not in line
        assert "#3946" in line
        assert "3 document(s) hors de toute somme" in line

    def test_a_mixed_table_sums_its_measured_rows_only_and_says_the_rest(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        measured = _table_row("d1", 0.012)
        unpriced = _table_row("d2", None)
        cut = _table_row("d3", None, jp.USAGE_ABSENT)
        meta = {**_real_meta(monkeypatch, tmp_path), "judge_model": UNPRICED}

        line = _judge_line(jp.render_table([measured, unpriced, cut], meta))

        # The one figure is the one measured row's — never 0.012 + 0 + 0 read
        # as a whole pass.
        assert line.startswith("- juge (mesuré, tokens rapportés) : **0.0120 $**")
        assert "1 document(s) mesuré(s)" in line
        assert "2 document(s) hors de cette somme" in line
        assert "#3950" in line and "`gc@glm-5.4`" in line
        assert "#3946" in line

    def test_a_row_whose_cost_is_simply_missing_is_not_a_zero(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # Not the model's price and not a stream: the record carries no
        # figure. Still not a zero.
        blank = _table_row("d1", None)
        meta = _real_meta(monkeypatch, tmp_path)

        line = _judge_line(jp.render_table([blank], meta))

        assert "**non mesuré**" in line
        assert "$" not in line
        assert "#3950" not in line
        assert "coût absent" in line

    def test_a_table_with_no_row_prints_no_figure(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        line = _judge_line(jp.render_table([], _real_meta(monkeypatch, tmp_path)))

        assert "**non mesuré**" in line
        assert "$" not in line


# ---------------------------------------------------------------------------
# What must not move — a measured figure, a measured zero
# ---------------------------------------------------------------------------


class TestAMeasuredFigureDoesNotMove:
    def test_a_priced_judge_whose_calls_cost_nothing_still_prints_its_zero(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # A priced model on zero tokens costs 0.0000 $: that zero IS the
        # measurement. The rule removes the unmeasured zero, not this one.
        free = _table_row("d1", price_tokens(PRICED, 0, 0))
        other = _table_row("d2", price_tokens(PRICED, 0, 0))

        line = _judge_line(
            jp.render_table([free, other], _real_meta(monkeypatch, tmp_path))
        )

        assert line == "- juge (mesuré, tokens rapportés) : **0.0000 $**"

    def test_a_fully_measured_pass_keeps_its_line_byte_for_byte(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        world = _streamed_pass(monkeypatch, tmp_path, PRICED, [COMPLETE_USAGE])

        expected = 3 * price_tokens(PRICED, 1900, 75)
        assert _judge_line(_table(world)) == (
            f"- juge (mesuré, tokens rapportés) : **{expected:.4f} $**"
        )
