"""#3942 — a judge whose route holds an unstreamed answer reads it on a stream.

The claudish hub holds a non-streaming answer until it is complete, and the
seat sidecar's relay gives up waiting for its headers after 360 s (600 s at
most). A g5 judgement takes longer, so half of its first pass over cycle 25
was replayed locally and two calls returned 529 (08/12). Streamed, the
headers come back with the first event (about 2 s, measured on 08/12).

The measured stream is not pure OpenAI SSE: ``event:`` lines and
Anthropic-shaped objects (``ping``, ``message_delta``) are mixed into it, and
it carries no failover notice — only the chunks' ``model`` and the
``x-claudish-served-model`` header name the model that served.

One witness per ask of the issue:

- the request carries ``stream`` only under the option;
- the answer is the content deltas, reasoning deltas left out;
- a stream served by another model is refused under strict;
- an ``error`` object, a stream with no ``finish_reason`` and an overrun
  timeout each give a failed record, never a verdict;
- foreign lines are skipped and counted;
- the pass's META, table and command say it streamed; the option is refused
  for an Anthropic judge;
- the cycle runner passes ``--judge-stream`` for a ``stream`` judge only.

No network, no dataset, no key: the HTTP client is replaced, the document
loader reads a synthetic text. **Zero paid call.**
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from typing import Any, AsyncIterator, Dict, List, Optional, Sequence

import httpx
import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO_ROOT))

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
    _open_route,
)

SERIES_JUDGE = "gc@glm-5.4"
#: The world's zero-shot model — the family the judge must not share.
PIPELINE_MODEL = "gpt-5.6-luna"


# --- the measured wire, as lines ---------------------------------------------


def _chunk(
    model: str,
    content: Optional[str] = None,
    reasoning: Optional[str] = None,
    finish: Optional[str] = None,
    usage: Optional[Dict[str, Any]] = None,
) -> str:
    delta: Dict[str, Any] = {}
    if content is not None:
        delta["content"] = content
    if reasoning is not None:
        delta["reasoning_content"] = reasoning
    body: Dict[str, Any] = {
        "id": "msg_test",
        "object": "chat.completion.chunk",
        "created": 0,
        "model": model,
        "choices": [{"index": 0, "delta": delta, "finish_reason": finish}],
    }
    if usage is not None:
        body["usage"] = usage
    return "data: " + json.dumps(body)


def _measured_stream(model: str, answer: str) -> List[str]:
    """The 08/12 shape: a ping, reasoning deltas, content deltas, a usage
    chunk, then Anthropic events after it, and ``[DONE]``."""
    half = len(answer) // 2
    return [
        "event: ping",
        'data: {"type": "ping"}',
        "",
        _chunk(model, content=""),
        _chunk(model, reasoning="The sky "),
        _chunk(model, reasoning="is blue by day."),
        _chunk(model, content=answer[:half]),
        _chunk(model, content=answer[half:]),
        _chunk(model, finish="stop"),
        _chunk(
            model,
            usage={"prompt_tokens": 0, "completion_tokens": 75, "total_tokens": 75},
        ),
        "event: message_delta",
        'data: {"type": "message_delta", "delta": {"stop_reason": "end_turn",'
        ' "stop_sequence": null}, "usage": {"output_tokens": 0}}',
        "event: message_stop",
        "data: [DONE]",
    ]


# --- the wire, replaced -------------------------------------------------------


class _StreamResponse:
    def __init__(
        self,
        lines: Sequence[str],
        headers: Optional[Dict[str, str]] = None,
        status_code: int = 200,
        body: bytes = b"",
        delay: float = 0.0,
    ) -> None:
        self._lines = list(lines)
        self.headers = headers or {}
        self.status_code = status_code
        self._body = body
        self._delay = delay

    async def aread(self) -> bytes:
        return self._body

    async def aiter_lines(self) -> AsyncIterator[str]:
        for line in self._lines:
            if self._delay:
                await asyncio.sleep(self._delay)
            yield line


class _StreamContext:
    def __init__(self, response: _StreamResponse) -> None:
        self._response = response

    async def __aenter__(self) -> _StreamResponse:
        return self._response

    async def __aexit__(self, *exc: Any) -> bool:
        return False


class _Client:
    """Records every request; streams the canned response — never the network."""

    response: _StreamResponse = _StreamResponse([])
    posted: List[Dict[str, Any]] = []
    streamed: List[Dict[str, Any]] = []

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        pass

    async def __aenter__(self) -> "_Client":
        return self

    async def __aexit__(self, *exc: Any) -> bool:
        return False

    async def post(
        self,
        url: str,
        json: Optional[Dict[str, Any]] = None,
        headers: Optional[Dict[str, str]] = None,
    ) -> Any:
        _Client.posted.append(json or {})

        class _Plain:
            status_code = 200
            headers: Dict[str, str] = {}
            text = ""

            @staticmethod
            def json() -> Dict[str, Any]:
                return {
                    "model": "glm-5.4",
                    "choices": [
                        {"message": {"content": _answer()}, "finish_reason": "stop"}
                    ],
                    "usage": {"prompt_tokens": 1, "completion_tokens": 1},
                }

        return _Plain()

    def stream(
        self,
        method: str,
        url: str,
        json: Optional[Dict[str, Any]] = None,
        headers: Optional[Dict[str, str]] = None,
    ) -> Any:
        _Client.streamed.append(json or {})
        return _StreamContext(_Client.response)


def _endpoint(stream: bool) -> Dict[str, Any]:
    return {
        "family": "openai",
        "base_url": "https://example.invalid/v1",
        "model_id": SERIES_JUDGE,
        "api_key": "not-a-key",
        "max_tokens": 65536,
        "stream": stream,
    }


def _call(
    monkeypatch: pytest.MonkeyPatch,
    response: _StreamResponse,
    stream: bool = True,
    timeout: int = 1800,
) -> Dict[str, Any]:
    _Client.response = response
    _Client.posted = []
    _Client.streamed = []
    monkeypatch.setattr(httpx, "AsyncClient", _Client)
    return asyncio.run(jp.call_judge(_endpoint(stream), "prompt", timeout))


# ---------------------------------------------------------------------------
# The request
# ---------------------------------------------------------------------------


class TestTheRequest:
    def test_without_the_option_the_request_carries_no_stream(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        record = _call(monkeypatch, _StreamResponse([]), stream=False)
        assert record["status_code"] == 200
        assert _Client.streamed == []
        assert len(_Client.posted) == 1
        assert "stream" not in _Client.posted[0]
        assert "stream_options" not in _Client.posted[0]

    def test_with_the_option_the_request_asks_for_a_stream_with_usage(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _call(monkeypatch, _StreamResponse(_measured_stream("glm-5.4", _answer())))
        assert _Client.posted == []
        assert len(_Client.streamed) == 1
        payload = _Client.streamed[0]
        assert payload["stream"] is True
        assert payload["stream_options"] == {"include_usage": True}
        assert payload["model"] == SERIES_JUDGE

    def test_an_anthropic_endpoint_never_streams(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        endpoint = dict(_endpoint(True), family="anthropic")
        _Client.posted = []
        _Client.streamed = []
        monkeypatch.setattr(httpx, "AsyncClient", _Client)
        monkeypatch.setattr(
            jp, "anthropic_judge_payload", lambda endpoint, prompt: {"m": 1}
        )
        try:
            asyncio.run(jp.call_judge(endpoint, "prompt", 60))
        except Exception:
            pass  # the plain double's body is OpenAI-shaped; only the wire is read
        assert _Client.streamed == []
        assert "stream" not in _Client.posted[0]


# ---------------------------------------------------------------------------
# The fold
# ---------------------------------------------------------------------------


class TestTheFold:
    def test_the_answer_is_the_content_deltas_without_the_reasoning(self) -> None:
        folded = jp.read_openai_stream(_measured_stream("glm-5.4", "Blue sky."))
        assert folded["answer"] == "Blue sky."
        assert "The sky" not in folded["answer"]
        assert folded["finish_reason"] == "stop"
        assert folded["models"] == ["glm-5.4"]
        assert folded["done"] is True
        assert folded["error"] is None

    def test_usage_is_the_last_openai_usage_never_the_anthropic_event(self) -> None:
        folded = jp.read_openai_stream(_measured_stream("glm-5.4", "Blue."))
        assert folded["usage"] == {
            "prompt_tokens": 0,
            "completion_tokens": 75,
            "total_tokens": 75,
        }

    def test_foreign_lines_are_skipped_and_counted(self) -> None:
        folded = jp.read_openai_stream(_measured_stream("glm-5.4", "Blue."))
        # three ``event:`` lines, the ping object, the message_delta object
        assert folded["foreign_lines"] == 5

    def test_a_pure_stream_counts_no_foreign_line(self) -> None:
        lines = [
            _chunk("glm-5.4", content="Blue."),
            _chunk("glm-5.4", finish="stop"),
            "data: [DONE]",
        ]
        assert jp.read_openai_stream(lines)["foreign_lines"] == 0

    def test_two_models_in_the_chunks_are_both_named(self) -> None:
        lines = [
            _chunk("glm-5.4", content="Blue"),
            _chunk("k3.1-pro", content="."),
            _chunk("k3.1-pro", finish="stop"),
        ]
        assert jp.read_openai_stream(lines)["models"] == ["glm-5.4", "k3.1-pro"]


# ---------------------------------------------------------------------------
# The record
# ---------------------------------------------------------------------------


class TestTheRecord:
    def test_a_finished_stream_is_a_record_of_today_s_shape(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        answer = _answer()
        record = _call(
            monkeypatch,
            _StreamResponse(
                _measured_stream("glm-5.4", answer),
                headers={jp.SERVED_MODEL_HEADER: "glm-5.4"},
            ),
        )
        assert record["status_code"] == 200
        assert record["answer"] == answer
        assert record["answered_model"] == "glm-5.4"
        assert record["failover_models"] == []
        assert record["stream_served_models"] == []
        assert record["stop_reason"] == "stop"
        assert record["completion_tokens"] == 75
        assert record["stream_foreign_lines"] == 5

    def test_the_requested_model_served_is_counted_under_strict(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        record = _call(
            monkeypatch,
            _StreamResponse(
                _measured_stream("glm-5.4", _answer()),
                headers={jp.SERVED_MODEL_HEADER: "glm-5.4"},
            ),
        )
        verdict = judge_failover.assess(
            record, PIPELINE_MODEL, strict_model=SERIES_JUDGE
        )
        assert verdict["refused"] is None

    def test_the_08_12_stream_served_by_kimi_is_refused_under_strict(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        record = _call(
            monkeypatch,
            _StreamResponse(
                _measured_stream("k3.1-pro", _answer()),
                headers={jp.SERVED_MODEL_HEADER: "k3.1-pro"},
            ),
        )
        assert record["answered_model"] == "k3.1-pro"
        assert record["failover_notice"] is None  # the measured stream had none
        verdict = judge_failover.assess(
            record, PIPELINE_MODEL, strict_model=SERIES_JUDGE
        )
        assert verdict["refused"] is not None

    def test_a_model_named_by_the_header_only_is_refused_under_strict(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        record = _call(
            monkeypatch,
            _StreamResponse(
                _measured_stream("glm-5.4", _answer()),
                headers={jp.SERVED_MODEL_HEADER: "glm-5.3"},
            ),
        )
        assert record["answered_model"] == "glm-5.4"
        # The header named it, not a notice: it is kept apart (#3943 review).
        assert record["failover_models"] == []
        assert record["stream_served_models"] == ["glm-5.3"]
        verdict = judge_failover.assess(
            record, PIPELINE_MODEL, strict_model=SERIES_JUDGE
        )
        assert verdict["refused"] is not None
        assert verdict["refused_kind"] == judge_failover.REFUSED_FOR_STRICT
        assert verdict["stream_models"] == ["glm-5.3"]

    def test_a_swap_in_the_middle_of_the_stream_is_refused_under_strict(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # No header at all: only the chunks name the second model. The fold
        # names both (TestTheFold); this pins the seam through the record and
        # ``assess`` to the refusal.
        lines = [
            _chunk("glm-5.4", content="Blue"),
            _chunk("k3.1-pro", content="."),
            _chunk("k3.1-pro", finish="stop"),
        ]
        record = _call(monkeypatch, _StreamResponse(lines))
        assert record["status_code"] == 200
        assert record["answered_model"] == "glm-5.4"
        assert record["stream_served_models"] == ["k3.1-pro"]
        verdict = judge_failover.assess(
            record, PIPELINE_MODEL, strict_model=SERIES_JUDGE
        )
        # Kimi's family is not established here, so the model rule refuses it
        # before the strict one would: either way the record is not counted,
        # and the reason names the model the stream swapped in.
        assert verdict["refused"] is not None
        assert "k3.1-pro" in verdict["refused"]
        assert verdict["stream_models"] == ["k3.1-pro"]

    def test_an_error_object_is_a_failed_call(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        lines = [
            _chunk("glm-5.4", content="Bl"),
            'data: {"error": {"code": "1302", "message": "busy"}}',
        ]
        record = _call(monkeypatch, _StreamResponse(lines))
        assert record["status_code"] == 0
        assert "stream error" in record["error_body_head"]
        assert "1302" in record["error_body_head"]
        assert "answer" not in record

    def test_a_stream_without_a_finish_reason_is_a_failed_call(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        lines = [_chunk("glm-5.4", content="Half an ans"), "data: [DONE]"]
        record = _call(monkeypatch, _StreamResponse(lines))
        assert record["status_code"] == 0
        assert "without a finish_reason" in record["error_body_head"]
        assert "answer" not in record

    def test_a_stream_that_overruns_the_call_timeout_is_a_failed_call(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # Each chunk arrives well inside httpx's gap timeout; the WHOLE call
        # does not fit its bound.
        lines = [_chunk("glm-5.4", reasoning="r") for _ in range(40)]
        lines += [_chunk("glm-5.4", content="Blue."), _chunk("glm-5.4", finish="stop")]
        record = _call(monkeypatch, _StreamResponse(lines, delay=0.05), timeout=1)
        assert record["status_code"] == 0
        assert "overran its 1s timeout" in record["error_body_head"]

    def test_a_refused_request_keeps_its_status_and_body_head(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        record = _call(
            monkeypatch,
            _StreamResponse([], status_code=529, body=b'{"error":"overloaded"}'),
        )
        assert record == {
            "status_code": 529,
            "error_body_head": '{"error":"overloaded"}',
        }


# ---------------------------------------------------------------------------
# The pass
# ---------------------------------------------------------------------------


class _RecordingJudge:
    def __init__(self) -> None:
        self.endpoints: List[Dict[str, Any]] = []

    async def __call__(
        self, endpoint: Dict[str, Any], prompt: str, timeout: int = 600
    ) -> Dict[str, Any]:
        self.endpoints.append(dict(endpoint))
        return {
            "status_code": 200,
            "answer": _answer(),
            "prompt_tokens": 2000,
            "completion_tokens": 400,
            "usage": {},
            "answered_model": "glm-5.4",
            "failover_notice": None,
            "stop_reason": "stop",
            "stream_foreign_lines": 5,
        }


class TestThePass:
    def test_the_meta_the_table_and_the_command_say_the_pass_streamed(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _open_route(monkeypatch)
        world = _with_panel_file(make_world(tmp_path))
        judge = _RecordingJudge()
        argv = _argv(
            world, judge_model=SERIES_JUDGE, extra=("--strict-judge", "--judge-stream")
        )
        rc = asyncio.run(jp.run(argv, judge_call=judge))

        meta = jp.load_json(world["out"] / jp.META_FILENAME)
        table = (world["out"] / "TABLE.md").read_text(encoding="utf-8")
        rows = [jp.load_json(world["out"] / f"{doc}.json") for doc in PANEL]
        assert rc == 0
        assert judge.endpoints and all(e["stream"] is True for e in judge.endpoints)
        assert meta["judge_stream"] is True
        assert "--judge-stream" in meta["command"]
        assert "Appel en flux" in table
        assert all(row["stream_foreign_lines"] == 5 for row in rows)

    def test_a_substitution_the_stream_named_is_not_put_on_the_notice(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # #3943 review, point 2 — on a stream the notice header is absent by
        # construction. A model the chunks or the served-model header named
        # is attributed to the stream, never to ``x-claudish-failover-notice``.
        class _SwappedJudge(_RecordingJudge):
            async def __call__(
                self, endpoint: Dict[str, Any], prompt: str, timeout: int = 600
            ) -> Dict[str, Any]:
                record = await super().__call__(endpoint, prompt, timeout)
                record["failover_models"] = []
                record["stream_served_models"] = ["k3.1-pro"]
                return record

        _open_route(monkeypatch)
        world = _with_panel_file(make_world(tmp_path))
        judge = _SwappedJudge()
        argv = _argv(
            world, judge_model=SERIES_JUDGE, extra=("--strict-judge", "--judge-stream")
        )
        asyncio.run(jp.run(argv, judge_call=judge))

        table = (world["out"] / "TABLE.md").read_text(encoding="utf-8")
        rows = [jp.load_json(world["out"] / f"{doc}.json") for doc in PANEL]
        assert "Substitution lue sur le flux" in table
        assert "`k3.1-pro`" in table
        assert "a signalé une substitution" not in table
        assert all(row["stream_served_models"] == ["k3.1-pro"] for row in rows)
        assert all(row["failover_models"] == [] for row in rows)
        assert all(row["failover_refused"] for row in rows)

    def test_without_the_option_the_pass_says_nothing_of_a_stream(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _open_route(monkeypatch)
        world = _with_panel_file(make_world(tmp_path))
        judge = _RecordingJudge()
        rc = asyncio.run(
            jp.run(_argv(world, judge_model=SERIES_JUDGE), judge_call=judge)
        )

        meta = jp.load_json(world["out"] / jp.META_FILENAME)
        table = (world["out"] / "TABLE.md").read_text(encoding="utf-8")
        assert rc == 0
        assert all(e["stream"] is False for e in judge.endpoints)
        assert meta["judge_stream"] is False
        assert "--judge-stream" not in meta["command"]
        assert "Appel en flux" not in table

    def test_the_option_is_refused_for_an_anthropic_judge(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # The autouse ``_no_named_route`` route resolves every judge to the
        # Anthropic family: the option has no OpenAI-compatible wire to fold.
        world = _with_panel_file(make_world(tmp_path))
        judge = _RecordingJudge()
        with pytest.raises(SystemExit) as raised:
            asyncio.run(
                jp.run(
                    _argv(
                        world,
                        judge_model="claude-sonnet-5-5",
                        extra=("--judge-stream",),
                    ),
                    judge_call=judge,
                )
            )
        assert raised.value.code == 2
        assert judge.endpoints == []


# ---------------------------------------------------------------------------
# The cycle runner
# ---------------------------------------------------------------------------


def _cfg(tmp_path: Path, spec: str) -> "run_cycle.Config":
    return run_cycle.Config(
        tag="t1",
        panel_file=tmp_path / "panel.txt",
        zeroshot_dir=tmp_path / "zs",
        judges=[run_cycle.parse_judge(spec)],
        results_root=tmp_path,
    )


class TestTheCycleRunnerCarriesStream:
    def test_the_runbook_spec_parses_stream(self) -> None:
        judge = run_cycle.parse_judge(
            "g5=gc@glm-5.4,strict,serial,stream,max_tokens=65536,timeout=1800,"
            "env.OPENAI_CHAT_MODEL_ID=gc@glm-5.4"
        )
        assert judge.stream is True
        assert judge.strict is True
        assert judge.serial is True
        assert judge.timeout == 1800

    def test_a_spec_without_stream_does_not_stream(self) -> None:
        assert run_cycle.parse_judge("l6=gpt-6-luna,strict").stream is False

    def test_the_judge_argv_carries_the_flag(self, tmp_path: Path) -> None:
        cfg = _cfg(tmp_path, "g5=gc@glm-5.4,strict,serial,stream")
        assert "--judge-stream" in run_cycle._judge_argv(cfg, cfg.judges[0], 1)
        assert "--judge-stream" in run_cycle.dry_run_step(cfg, cfg.judges[0]).argv

    def test_the_judge_argv_has_no_flag_without_stream(self, tmp_path: Path) -> None:
        cfg = _cfg(tmp_path, "l6=gpt-6-luna,strict")
        assert "--judge-stream" not in run_cycle._judge_argv(cfg, cfg.judges[0], 1)
