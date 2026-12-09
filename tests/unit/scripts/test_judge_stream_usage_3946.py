"""#3946 — a streamed judge call never reports a cost on half its usage.

The streamed path of #3942 folds the stream's last OpenAI ``usage`` object
into the record, and the row's cost is priced on the tokens that record
carries. On the wire measured on 08/12 the object arrived with
``prompt_tokens: 0`` and 75 completion tokens: a priced model then read the
OUTPUT half of a paid call — a near-zero figure, on a record that carries a
``finish_reason``, with nothing on the row or in the table saying the input
half was never reported. The panel runs under a cost ceiling and a quota
floor: a figure that is low because the route under-reported is the shape
that cap exists to prevent.

The rule: on a streamed pass, a record whose prompt was not counted costs
``None`` (#1019: not measured, never 0) and its row carries
``usage_incomplete``, naming which of the two ways it is. The header names
the documents of each case, the judge's total says what it leaves out, and
a consensus carries the flag across its passes. The unstreamed path keeps
its rows.

One witness per ask of the issue. The streamed ones go through the real
fold — the HTTP client is replaced and the document loader reads a synthetic
text: no network, no key, no corpus. **Zero paid call.**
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

#: A PRICED judge of a family neither arm shares. ``PRICE_TABLE`` carries no
#: glm row: on the unpriced second-family judge every cost is ``None`` before
#: and after the rule, and a witness would prove nothing. The route is
#: ``_open_route``'s (an OpenAI-compatible wire), so the option is accepted.
JUDGE = "gemini-4-argon"

#: The usage object of the 08/12 stream: its prompt half reads 0.
PROMPT_ZERO_USAGE = {"prompt_tokens": 0, "completion_tokens": 75, "total_tokens": 75}
#: What a route that reports its input sends.
COMPLETE_USAGE = {"prompt_tokens": 1900, "completion_tokens": 75, "total_tokens": 1975}

ZERO_LINE = "objet d'usage arrivé avec `prompt_tokens` à 0"
ABSENT_LINE = "aucun objet d'usage sur le flux"
OUT_OF_SUM = "hors de cette somme"


# --- the wire, replaced -------------------------------------------------------


def _stream(model: str, answer: str, usage: Optional[Dict[str, Any]]) -> List[str]:
    """The 08/12 stream with the usage chunk a route sent — or with none."""
    lines = [
        "event: ping",
        'data: {"type": "ping"}',
        "",
        _chunk(model, reasoning="The sky is blue by day."),
        _chunk(model, content=answer),
        _chunk(model, finish="stop"),
    ]
    if usage is not None:
        lines.append(_chunk(model, usage=usage))
    lines.append("data: [DONE]")
    return lines


def _served(response: _StreamResponse) -> _StreamResponse:
    """The stream names its model in the served-model header too."""
    response.headers = {jp.SERVED_MODEL_HEADER: JUDGE}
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
    usages: Sequence[Optional[Dict[str, Any]]],
    world: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """A streamed pass of the panel; its calls answer, in order, one stream
    per entry of ``usages`` (``None``: a stream with no usage object).

    ``world`` judges an already-built campaign again, into its own ``out``.
    """
    _open_route(monkeypatch)
    _Client.streamed = []
    responses = [
        _served(_StreamResponse(_stream(JUDGE, _answer(), usage))) for usage in usages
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
            _argv(world, judge_model=JUDGE, extra=("--strict-judge", "--judge-stream"))
        )
    )
    assert rc == 0
    return world


def _rows(world: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    return {doc: jp.load_json(world["out"] / f"{doc}.json") for doc in PANEL}


def _table(world: Dict[str, Any]) -> str:
    return (world["out"] / "TABLE.md").read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# DoD 2 — the measured stream, born red
# ---------------------------------------------------------------------------


class TestAMeasuredStreamIsNotPricedOnHalfItsUsage:
    def test_the_stream_whose_prompt_half_reads_zero_gives_no_measured_cost(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        world = _streamed_pass(monkeypatch, tmp_path, [PROMPT_ZERO_USAGE])

        rows = _rows(world)
        # A counted record: answered, finished, served by the requested model.
        assert all(row["status_code"] == 200 for row in rows.values())
        assert all(row["stop_reason"] == "stop" for row in rows.values())
        assert all(row["state"] != "UNPARSED" for row in rows.values())
        assert all(row["prompt_tokens"] == 0 for row in rows.values())
        assert all(row["completion_tokens"] == 75 for row in rows.values())
        # ... whose cost is not the output half of the call.
        assert all(row["judge_cost"] is None for row in rows.values())
        assert all(
            row["usage_incomplete"] == jp.USAGE_PROMPT_ZERO for row in rows.values()
        )

    def test_a_finished_stream_that_carried_no_usage_object_gives_no_measured_cost(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        world = _streamed_pass(monkeypatch, tmp_path, [None])

        rows = _rows(world)
        assert all(row["status_code"] == 200 for row in rows.values())
        assert all(row["judge_cost"] is None for row in rows.values())
        assert all(row["usage_incomplete"] == jp.USAGE_ABSENT for row in rows.values())

    def test_a_stream_that_ended_unfinished_gives_no_measured_cost(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # #3942: no finish_reason is a failed call. Its stream carried no
        # usage object either — so nothing says what that call cost.
        _open_route(monkeypatch)
        _Client.streamed = []
        _Client.response = _served(_StreamResponse([_chunk(JUDGE, content="Blue"), ""]))
        monkeypatch.setattr(httpx, "AsyncClient", _Client)
        world = _with_panel_file(make_world(tmp_path))
        asyncio.run(
            jp.run(
                _argv(
                    world, judge_model=JUDGE, extra=("--strict-judge", "--judge-stream")
                )
            )
        )

        rows = _rows(world)
        assert all(row["status_code"] == 0 for row in rows.values())
        assert all(row["judge_cost"] is None for row in rows.values())
        assert all(row["usage_incomplete"] == jp.USAGE_ABSENT for row in rows.values())

    def test_a_stream_with_its_whole_usage_is_priced_and_its_row_says_measured(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        world = _streamed_pass(monkeypatch, tmp_path, [COMPLETE_USAGE])

        rows = _rows(world)
        expected = price_tokens(JUDGE, 1900, 75)
        assert all(
            row["judge_cost"] == pytest.approx(expected) for row in rows.values()
        )
        # The key rides on every streamed row: ``None`` is "measured".
        assert all("usage_incomplete" in row for row in rows.values())
        assert all(row["usage_incomplete"] is None for row in rows.values())
        table = _table(world)
        assert f"**{3 * expected:.4f} $**" in table
        assert "Coût du juge non mesuré" not in table
        assert OUT_OF_SUM not in table


# ---------------------------------------------------------------------------
# DoD 1 — the two cases told apart, on the row, in the header, in the total
# ---------------------------------------------------------------------------


class TestTheTableNamesWhatItsJudgeTotalLeavesOut:
    def test_the_two_cases_are_told_apart_and_the_total_says_what_it_leaves_out(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        world = _streamed_pass(
            monkeypatch, tmp_path, [PROMPT_ZERO_USAGE, None, COMPLETE_USAGE]
        )

        rows = _rows(world)
        first, second, third = (rows[doc] for doc in PANEL)
        assert first["usage_incomplete"] == jp.USAGE_PROMPT_ZERO
        assert second["usage_incomplete"] == jp.USAGE_ABSENT
        assert first["judge_cost"] is None and second["judge_cost"] is None
        assert third["judge_cost"] == pytest.approx(price_tokens(JUDGE, 1900, 75))

        table = _table(world)
        named = [
            line for line in table.splitlines() if "Coût du juge non mesuré" in line
        ]
        assert len(named) == 2
        zero = next(line for line in named if ZERO_LINE in line)
        absent = next(line for line in named if ABSENT_LINE in line)
        assert zero.endswith(f"1 document(s) : `{PANEL[0]}`")
        assert absent.endswith(f"1 document(s) : `{PANEL[1]}`")
        # The sum keeps the measured document only, and says what it left out.
        total = next(line for line in table.splitlines() if "tokens rapportés" in line)
        assert f"**{price_tokens(JUDGE, 1900, 75):.4f} $**" in total
        assert "2 document(s) hors de cette somme" in total

    def test_a_rerender_keeps_the_header_line_and_the_total_s_disclosure(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        world = _streamed_pass(
            monkeypatch,
            tmp_path,
            [PROMPT_ZERO_USAGE, COMPLETE_USAGE, COMPLETE_USAGE],
        )

        jp.rerender(world["out"], PANEL)

        table = _table(world)
        zero = next(line for line in table.splitlines() if ZERO_LINE in line)
        assert zero.endswith(f"1 document(s) : `{PANEL[0]}`")
        total = next(line for line in table.splitlines() if "tokens rapportés" in line)
        assert "2 document(s) mesuré(s)" in total
        assert "1 document(s) hors de cette somme" in total

    def test_the_total_of_a_fully_measured_pass_is_the_line_it_always_was(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        world = _streamed_pass(monkeypatch, tmp_path, [COMPLETE_USAGE])

        total = next(
            line for line in _table(world).splitlines() if "tokens rapportés" in line
        )
        expected = 3 * price_tokens(JUDGE, 1900, 75)
        assert total == f"- juge (mesuré, tokens rapportés) : **{expected:.4f} $**"


# ---------------------------------------------------------------------------
# The consensus
# ---------------------------------------------------------------------------


class TestTheConsensusCarriesTheFlag:
    def test_the_consensus_row_names_the_cases_of_its_passes(
        self,
    ) -> None:
        def _pass(
            doc: str, cost: Optional[float], kind: Optional[str]
        ) -> Dict[str, Any]:
            row = _row([], "PARITY")
            row["opaque_id"] = doc
            row["judge_cost"] = cost
            row["usage_incomplete"] = kind
            return row

        measured = _pass("d1", 0.01, None)
        zero = _pass("d1", None, jp.USAGE_PROMPT_ZERO)
        absent = _pass("d1", None, jp.USAGE_ABSENT)

        row = jp.consensus_row([measured, zero, absent], ["p1", "p2", "p3"])
        assert row["judge_cost"] is None
        assert row["usage_incomplete"] == sorted(
            [jp.USAGE_PROMPT_ZERO, jp.USAGE_ABSENT]
        )
        assert row["consensus"]["usage_incomplete_per_pass"] == [
            None,
            jp.USAGE_PROMPT_ZERO,
            jp.USAGE_ABSENT,
        ]

        # Every pass measured: nothing to carry, and the sum is the passes'.
        row = jp.consensus_row([measured, measured], ["p1", "p2"])
        assert row["judge_cost"] == pytest.approx(0.02)
        assert row["usage_incomplete"] == []

        # A pass that never recorded the flag (unstreamed) reads as measured.
        plain = _row([], "PARITY")
        plain["opaque_id"] = "d1"
        plain["judge_cost"] = 0.01
        row = jp.consensus_row([plain, plain], ["p1", "p2"])
        assert row["judge_cost"] == pytest.approx(0.02)
        assert row["usage_incomplete"] == []

    def test_the_consensus_table_names_the_documents_and_leaves_them_out(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        first = _streamed_pass(monkeypatch, tmp_path, [PROMPT_ZERO_USAGE])
        second = _streamed_pass(
            monkeypatch,
            tmp_path,
            [COMPLETE_USAGE],
            world={**first, "out": tmp_path / "pass2"},
        )
        consensus = tmp_path / "consensus"

        jp.build_consensus([first["out"], second["out"]], consensus, PANEL)

        rows = jp.load_rows(consensus, PANEL)
        assert all(row["judge_cost"] is None for row in rows)
        assert all(row["usage_incomplete"] == [jp.USAGE_PROMPT_ZERO] for row in rows)
        table = (consensus / "TABLE.md").read_text(encoding="utf-8")
        zero = next(line for line in table.splitlines() if ZERO_LINE in line)
        assert zero.endswith(
            f"3 document(s) : `{PANEL[0]}`, `{PANEL[1]}`, `{PANEL[2]}`"
        )
        # #3950 — no row carries a figure, so the line prints none at all: the
        # « mesuré » label would be a claim the table cannot back.
        total = next(line for line in table.splitlines() if line.startswith("- juge"))
        assert "**non mesuré**" in total
        assert "$" not in total
        assert "3 document(s) hors de toute somme" in total


# ---------------------------------------------------------------------------
# DoD 3 — the unstreamed path's rows are unchanged
# ---------------------------------------------------------------------------


class TestTheUnstreamedRowsAreUnchanged:
    def test_an_answered_call_is_priced_on_what_its_record_reports_and_carries_no_flag(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # The real unstreamed wire through ``call_judge``: the body carries
        # its whole usage (``_Client.post`` answers 1 prompt, 1 completion).
        _open_route(monkeypatch)
        _Client.posted = []
        monkeypatch.setattr(httpx, "AsyncClient", _Client)
        world = _with_panel_file(make_world(tmp_path))
        rc = asyncio.run(jp.run(_argv(world, judge_model=JUDGE)))

        rows = _rows(world)
        assert rc == 0
        assert all(row["prompt_tokens"] == 1 for row in rows.values())
        assert all(
            row["judge_cost"] == pytest.approx(price_tokens(JUDGE, 1, 1))
            for row in rows.values()
        )
        assert all("usage_incomplete" not in row for row in rows.values())
        table = _table(world)
        assert "Coût du juge non mesuré" not in table
        assert OUT_OF_SUM not in table

    def test_a_failed_call_keeps_the_figure_it_had_and_carries_no_flag(
        self, tmp_path: Path
    ) -> None:
        # The record ``run`` itself writes for a call that raised: no token.
        # The unstreamed path prices what the record reports — flag or none;
        # #3946 changes the streamed path only, and this pins the boundary.
        async def _raising(endpoint: Any, prompt: str, timeout: int = 600) -> Any:
            raise RuntimeError("network down")

        world = _with_panel_file(make_world(tmp_path))
        asyncio.run(jp.run(_argv(world, judge_model=JUDGE), judge_call=_raising))

        rows = _rows(world)
        assert all(row["status_code"] == 0 for row in rows.values())
        assert all(
            row["judge_cost"] == pytest.approx(price_tokens(JUDGE, 0, 0))
            for row in rows.values()
        )
        assert all("usage_incomplete" not in row for row in rows.values())
        table = _table(world)
        assert "Coût du juge non mesuré" not in table
        assert OUT_OF_SUM not in table


# ---------------------------------------------------------------------------
# The rule, read on a record
# ---------------------------------------------------------------------------


class TestTheRuleReadsTheRecord:
    def test_a_counted_prompt_is_a_measurement_whatever_the_object(self) -> None:
        # The token fields decide; the usage object only tells the two
        # under-reported cases apart. A double that reports its tokens and
        # no object (``test_judge_stream_3942``'s) is measured.
        assert (
            jp.incomplete_stream_usage(
                {"prompt_tokens": 2000, "completion_tokens": 400, "usage": {}}
            )
            is None
        )

    def test_a_zero_prompt_beside_an_usage_object_is_the_prompt_zero_case(self) -> None:
        record = {
            "prompt_tokens": 0,
            "completion_tokens": 75,
            "usage": PROMPT_ZERO_USAGE,
        }
        assert jp.incomplete_stream_usage(record) == jp.USAGE_PROMPT_ZERO

    def test_nothing_reported_at_all_is_the_absent_case(self) -> None:
        assert (
            jp.incomplete_stream_usage(
                {"prompt_tokens": 0, "completion_tokens": 0, "usage": {}}
            )
            == jp.USAGE_ABSENT
        )
        assert (
            jp.incomplete_stream_usage({"status_code": 0, "error_body_head": "overran"})
            == jp.USAGE_ABSENT
        )
