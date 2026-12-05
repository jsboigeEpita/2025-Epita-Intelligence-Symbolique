"""#3852 — a judge the route swapped must not count as the announced judge.

The claudish route has a cascade: when the requested model cannot answer,
the hub serves the request with another model and says so in the response
header ``x-claudish-failover-notice`` — never in the text. The panel's
family claim rested on ``body.model`` alone, so a swap to the pipeline's
family broke the blind-judging bar silently.

One witness per ask, born red on the tree before the wiring:

- the header reaches the record, decoded, next to ``answered_model``;
- a record served by a substitution is flagged, and refused when the model
  that answered cannot be shown to differ from the pipeline;
- the claudish ``<route>@`` id is read, and an unknown one is refused naming
  the bare form;
- two stub responses — one carrying the header, one carrying a ``body.model``
  of the pipeline's family — reach the record and the refusal.

No network, no dataset, no key: the HTTP client and ``judge_call`` are
replaced, the document loader reads a synthetic text. **Zero paid call.**
"""

from __future__ import annotations

import asyncio
import base64
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx
import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO_ROOT))

from argumentation_analysis.evaluation import model_family as mf  # noqa: E402
from argumentation_analysis.services.model_prices import bare_model_id  # noqa: E402
from scripts.dataset import judge_failover  # noqa: E402
from scripts.dataset import judge_panel as jp  # noqa: E402
from tests.unit.scripts.test_judge_panel_3375 import (  # noqa: E402,F401
    PANEL,
    _answer,
    _argv,
    _no_named_route,
    _synthetic_documents,
    _with_panel_file,
    make_world,
)

#: The world's zero-shot model — the family the judge must not share.
PIPELINE_MODEL = "gpt-5.6-luna"
#: An announced judge of another family than the pipeline's.
JUDGE = "claude-sonnet-5-5"
#: A substitution of a third family: flagged, never refused.
OTHER = "cx@deepseek-v4-flash"


def _notice(*models: str) -> str:
    """A notice in claudish's own shape (``failover.ts``, ``buildFailoverNotice``)."""
    lines = [
        "\n---\n",
        "**[claudish] Failover model active.** This condensation, and the "
        "requests that follow it, are not being served by the nominal model:",
        "",
    ]
    for model in models:
        lines.append(
            f"- `cx` is being served by **Substitute** (`{model}`) — the 1st fallback."
        )
        lines.append("")
    lines.append(
        "This is a cascade of budget substitutions, not an error — the nominal "
        "plan is exhausted or being conserved. Keep working; adjust your "
        "expectations to the model actually serving you."
    )
    return "\n".join(lines)


def _encoded(text: str) -> str:
    return base64.b64encode(text.encode("utf-8")).decode("ascii")


# --- the wire, replaced ------------------------------------------------------


class _Response:
    def __init__(self, body: Dict[str, Any], headers: Optional[Dict[str, str]] = None):
        self._body = body
        self.headers = headers or {}
        self.status_code = 200
        self.text = json.dumps(body)

    def json(self) -> Dict[str, Any]:
        return self._body


class _Client:
    """One canned response for every post — never the network."""

    response: _Response = _Response({})

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        pass

    async def __aenter__(self) -> "_Client":
        return self

    async def __aexit__(self, *exc: Any) -> bool:
        return False

    async def post(self, url: str, json=None, headers=None) -> _Response:
        return _Client.response


def _chat_body(model: str, answer: Optional[str] = None) -> Dict[str, Any]:
    """An OpenAI-compatible answer, as the claudish route returns one."""
    return {
        "model": model,
        "choices": [
            {"message": {"content": answer or _answer()}, "finish_reason": "stop"}
        ],
        "usage": {"prompt_tokens": 2000, "completion_tokens": 400},
    }


def _call(
    monkeypatch: pytest.MonkeyPatch,
    body: Dict[str, Any],
    headers: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    _Client.response = _Response(body, headers)
    monkeypatch.setattr(httpx, "AsyncClient", _Client)
    return asyncio.run(
        jp.call_judge(
            {
                "family": "openai",
                "base_url": "https://example.invalid/v1",
                "model_id": "gpt-6-luna",
                "api_key": "not-a-key",
            },
            "a prompt",
        )
    )


class _NoticeJudge:
    """Answers from a fixed table and carries a notice — never the network."""

    def __init__(self, notice: Optional[str]) -> None:
        self.calls: List[str] = []
        self._notice = notice

    async def __call__(self, endpoint, prompt, timeout=600):
        self.calls.append(prompt)
        return {
            "status_code": 200,
            "answer": _answer(),
            "prompt_tokens": 2000,
            "completion_tokens": 400,
            "usage": {},
            "answered_model": JUDGE,
            "failover_notice": self._notice,
        }


def _open_route(monkeypatch: pytest.MonkeyPatch) -> None:
    """The judge's route as the panel uses it today: the OpenAI-compatible
    wire of the claudish sidecar, so ``call_judge`` takes the branch the
    header was measured on."""

    def resolve(model: str) -> Dict[str, Any]:
        return {
            "api_key": "not-a-key",
            "base_url": "https://example.invalid/v1",
            "model_id": model,
            "family": "openai",
            "host": "example.invalid",
            "route": "test",
        }

    monkeypatch.setattr(jp, "resolve_judge_endpoint", resolve)


# ---------------------------------------------------------------------------
# Ask 1 — the header reaches the record, decoded
# ---------------------------------------------------------------------------


class TestTheRecordCarriesTheNotice:
    def test_the_notice_reaches_the_record_decoded_beside_the_answered_model(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        record = _call(
            monkeypatch,
            _chat_body("gpt-6-luna"),
            {judge_failover.NOTICE_HEADER: _encoded(_notice(OTHER))},
        )

        assert record["answered_model"] == "gpt-6-luna"
        assert record["failover_notice"] == _notice(OTHER)
        assert record["failover_models"] == [OTHER]

    def test_a_call_without_a_notice_records_none(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        record = _call(monkeypatch, _chat_body("gpt-6-luna"))

        assert record["failover_notice"] is None
        assert record["failover_models"] == []

    def test_an_unreadable_notice_is_recorded_as_unreadable_never_as_absent(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        record = _call(
            monkeypatch,
            _chat_body("gpt-6-luna"),
            {judge_failover.NOTICE_HEADER: "not base64 !!"},
        )

        assert record["failover_notice"] is None
        assert judge_failover.NOTICE_HEADER in record["failover_notice_problem"]


class TestTheNoticeReader:
    def test_the_model_is_read_from_the_line_that_names_it(self) -> None:
        assert judge_failover.named_models(_notice(OTHER)) == (OTHER,)

    def test_every_served_line_is_read_once_in_its_order(self) -> None:
        text = _notice(OTHER, f"cx@{PIPELINE_MODEL}", OTHER)

        assert judge_failover.named_models(text) == (OTHER, f"cx@{PIPELINE_MODEL}")

    def test_the_role_in_front_of_the_line_is_not_a_model(self) -> None:
        assert "cx" not in judge_failover.named_models(_notice(OTHER))

    def test_a_recovery_line_names_no_substitution_and_none_is_invented(
        self,
    ) -> None:
        text = (
            "**[claudish] Nominal model restored.** One or more roles are back "
            "on their nominal model after a budget failover:\n\n"
            "- `cx` is **back on the nominal Cx model** after serving as "
            "Substitute (the 1st fallback). Resume your normal working scope."
        )

        assert judge_failover.named_models(text) == ()

    def test_no_header_is_no_notice(self) -> None:
        assert judge_failover.decode_notice(None) == (None, None)


# ---------------------------------------------------------------------------
# Ask 2 — a swapped record is flagged, and refused when it cannot differ
# ---------------------------------------------------------------------------


class TestTheSwappedRecordIsRefusedInsteadOfCounted:
    def test_a_notice_naming_the_pipeline_family_refuses_the_record(
        self, tmp_path: Path
    ) -> None:
        world = _with_panel_file(make_world(tmp_path))
        judge = _NoticeJudge(_notice(f"cx@{PIPELINE_MODEL}"))

        code = asyncio.run(jp.run(_argv(world, judge_model=JUDGE), judge_call=judge))

        assert code == 2
        rows = jp.load_rows(world["out"])
        assert [row["state"] for row in rows] == ["UNPARSED"] * len(PANEL)
        assert all(row["kept"] == [] for row in rows)
        assert all(PIPELINE_MODEL in row["failover_refused"] for row in rows)

    def test_the_refused_document_is_unjudged_to_the_cycle_runner(
        self, tmp_path: Path
    ) -> None:
        world = _with_panel_file(make_world(tmp_path))
        judge = _NoticeJudge(_notice(f"cx@{PIPELINE_MODEL}"))
        asyncio.run(jp.run(_argv(world, judge_model=JUDGE), judge_call=judge))

        failed, truncated = jp.unjudged_documents(jp.load_rows(world["out"]))

        assert failed == list(PANEL)
        assert truncated == []

    def test_a_notice_naming_an_unknown_family_refuses_the_record(
        self, tmp_path: Path
    ) -> None:
        world = _with_panel_file(make_world(tmp_path))
        judge = _NoticeJudge(_notice("cx@model-nobody-priced"))

        code = asyncio.run(jp.run(_argv(world, judge_model=JUDGE), judge_call=judge))

        assert code == 2
        rows = jp.load_rows(world["out"])
        assert all(row["state"] == "UNPARSED" for row in rows)
        assert all("model-nobody-priced" in row["failover_refused"] for row in rows)

    def test_a_notice_naming_another_family_is_flagged_and_counted(
        self, tmp_path: Path
    ) -> None:
        world = _with_panel_file(make_world(tmp_path))
        judge = _NoticeJudge(_notice(OTHER))

        code = asyncio.run(jp.run(_argv(world, judge_model=JUDGE), judge_call=judge))

        assert code == 0
        rows = jp.load_rows(world["out"])
        assert all(row["state"] in jp.STATES for row in rows)
        assert all(row["failover_models"] == [OTHER] for row in rows)
        assert all(row["failover_refused"] is None for row in rows)

    def test_the_table_names_the_substitution(self, tmp_path: Path) -> None:
        world = _with_panel_file(make_world(tmp_path))
        judge = _NoticeJudge(_notice(OTHER))
        asyncio.run(jp.run(_argv(world, judge_model=JUDGE), judge_call=judge))

        table = (world["out"] / "TABLE.md").read_text(encoding="utf-8")

        assert OTHER in table
        assert "Failover" in table

    def test_the_table_names_the_refusal(self, tmp_path: Path) -> None:
        world = _with_panel_file(make_world(tmp_path))
        judge = _NoticeJudge(_notice(f"cx@{PIPELINE_MODEL}"))
        asyncio.run(jp.run(_argv(world, judge_model=JUDGE), judge_call=judge))

        table = (world["out"] / "TABLE.md").read_text(encoding="utf-8")

        assert f"cx@{PIPELINE_MODEL}" in table
        assert "REFUS" in table

    def test_the_row_itself_says_why_its_verdict_counts_nowhere(
        self, tmp_path: Path
    ) -> None:
        """The header names the document; the row names the reason — where the
        reader stands."""
        world = _with_panel_file(make_world(tmp_path))
        judge = _NoticeJudge(_notice(f"cx@{PIPELINE_MODEL}"))
        asyncio.run(jp.run(_argv(world, judge_model=JUDGE), judge_call=judge))

        table = (world["out"] / "TABLE.md").read_text(encoding="utf-8")

        assert "refusé" in table
        assert "n'est pas montré différent du pipeline" in table

    def test_the_console_tells_a_refusal_from_a_failed_call(
        self, tmp_path: Path, capsys: pytest.CaptureFixture
    ) -> None:
        """The calls answered 200: the records were refused. A runner's log
        must not read a refusal as an HTTP failure."""
        world = _with_panel_file(make_world(tmp_path))
        judge = _NoticeJudge(_notice(f"cx@{PIPELINE_MODEL}"))
        asyncio.run(jp.run(_argv(world, judge_model=JUDGE), judge_call=judge))

        out = capsys.readouterr().out

        assert "record(s) refused" in out
        assert "judging call(s) failed" not in out


class TestTheConsensusFlagsTheNotice:
    def test_the_consensus_carries_the_substitution_its_passes_read(
        self, tmp_path: Path
    ) -> None:
        first = _with_panel_file(make_world(tmp_path))
        second = {**first, "out": tmp_path / "pass2"}
        consensus = tmp_path / "cons2"
        asyncio.run(
            jp.run(
                _argv(first, judge_model=JUDGE), judge_call=_NoticeJudge(_notice(OTHER))
            )
        )
        asyncio.run(
            jp.run(_argv(second, judge_model=JUDGE), judge_call=_NoticeJudge(None))
        )

        jp.build_consensus([first["out"], second["out"]], consensus, PANEL)

        rows = jp.load_rows(consensus, PANEL)
        assert all(row["failover_models"] == [OTHER] for row in rows)
        assert all(row["failover_refused"] == [] for row in rows)
        table = (consensus / "TABLE.md").read_text(encoding="utf-8")
        assert OTHER in table


# ---------------------------------------------------------------------------
# Ask 3 — the claudish id form is read
# ---------------------------------------------------------------------------


class TestTheRoutedIdIsRead:
    def test_the_openrouter_form_and_the_bare_form_are_unchanged(self) -> None:
        assert bare_model_id("openai/gpt-5.6-luna") == "gpt-5.6-luna"
        assert bare_model_id("gpt-6-luna") == "gpt-6-luna"
        assert bare_model_id("") == ""

    def test_a_routed_id_resolves_to_the_family_of_the_model_it_names(self) -> None:
        assert mf.model_family("cx@gpt-6-luna") == "openai"
        assert mf.model_family("cx@deepseek-v4-flash") == "deepseek"

    def test_a_version_suffix_is_not_read_as_a_route(self) -> None:
        """The Vertex form resolves whole: its ``@`` carries a version, not a
        route — reading past it would name a family from a date."""
        assert mf.model_family("claude-3-5-sonnet@20240620") == "anthropic"

    def test_an_unknown_routed_id_is_refused_naming_the_bare_form(self) -> None:
        with pytest.raises(mf.UnknownModelFamily) as caught:
            mf.model_family("cx@model-nobody-priced")

        message = str(caught.value)
        assert "cx@model-nobody-priced" in message
        assert "model-nobody-priced" in message.replace("cx@model-nobody-priced", "")


# ---------------------------------------------------------------------------
# Ask 4 — the two stub responses reach the record and the refusal
# ---------------------------------------------------------------------------


class TestTheStubResponsesReachTheRefusal:
    def test_a_response_carrying_the_header_reaches_the_record_and_the_refusal(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The wire is the real ``call_judge``: the header is read off the
        response, and a notice naming the pipeline's family refuses the
        document."""
        world = _with_panel_file(make_world(tmp_path))
        _open_route(monkeypatch)
        _Client.response = _Response(
            _chat_body(JUDGE),
            {judge_failover.NOTICE_HEADER: _encoded(_notice(f"cx@{PIPELINE_MODEL}"))},
        )
        monkeypatch.setattr(httpx, "AsyncClient", _Client)

        code = asyncio.run(jp.run(_argv(world, judge_model=JUDGE)))

        assert code == 2
        rows = jp.load_rows(world["out"])
        assert all(row["failover_models"] == [f"cx@{PIPELINE_MODEL}"] for row in rows)
        assert all(row["state"] == "UNPARSED" for row in rows)
        assert all(PIPELINE_MODEL in row["failover_refused"] for row in rows)

    def test_a_body_model_of_the_pipeline_family_reaches_the_record_and_the_refusal(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """No header at all: the provider's own field says a model of the
        pipeline's family answered. The record carries it — and the family
        rule refuses it, as it would the announced judge's own id."""
        world = _with_panel_file(make_world(tmp_path))
        _open_route(monkeypatch)
        _Client.response = _Response(_chat_body(PIPELINE_MODEL))
        monkeypatch.setattr(httpx, "AsyncClient", _Client)

        code = asyncio.run(jp.run(_argv(world, judge_model=JUDGE)))

        assert code == 2
        rows = jp.load_rows(world["out"])
        assert all(row["answered_model"] == PIPELINE_MODEL for row in rows)
        assert all(row["failover_models"] == [] for row in rows)
        assert all(row["state"] == "UNPARSED" for row in rows)
        assert all(PIPELINE_MODEL in row["failover_refused"] for row in rows)
