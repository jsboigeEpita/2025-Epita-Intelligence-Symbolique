"""Serial request-rate retries preserve every attempt, without sleeping in tests."""

import asyncio
import json

import pytest

from scripts.dataset import judge_panel as jp
from scripts.panel.run_cycle import Config, Judge as CycleJudge, _judge_argv
from tests.unit.scripts.test_judge_panel_3375 import (
    _argv,
    _no_named_route,  # noqa: F401
    _synthetic_documents,  # noqa: F401
    _with_panel_file,
    make_world,
)
from tests.unit.scripts.test_judge_panel_resume_3981 import IDS, Judge


def test_serial_retries_same_prompt_and_records_waits(tmp_path):
    world = _with_panel_file(make_world(tmp_path, ids=IDS), ids=IDS)
    waits = []
    prompts = []
    judge = Judge()

    async def call(endpoint, prompt, timeout):
        prompts.append(prompt)
        if len(prompts) <= 2:
            return {
                "status_code": 429,
                "error_body_head": "Rate limit reached for requests",
                "retry_after": "2" if len(prompts) == 1 else None,
            }
        return await judge(endpoint, prompt, timeout)

    async def sleep(seconds):
        waits.append(seconds)

    assert (
        asyncio.run(
            jp.run(
                _argv(world, extra=("--judge-serial",)), judge_call=call, sleep=sleep
            )
        )
        == 0
    )
    assert prompts[0] == prompts[1] == prompts[2]
    assert waits == [2, 10]
    entries = [
        json.loads(line)
        for line in (world["out"] / "attempts.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()
    ]
    assert [entry["error_kind"] for entry in entries[:3]] == [
        "request_rate_limit_429",
        "request_rate_limit_429",
        None,
    ]
    assert [entry["wait_seconds"] for entry in entries[:3]] == [2, 10, None]
    assert (
        entries[0]["document_id"]
        == entries[1]["document_id"]
        == entries[2]["document_id"]
    )
    row = json.loads((world["out"] / f"{IDS[0]}.json").read_text(encoding="utf-8"))
    assert row["attempt_id"] == entries[2]["attempt_id"]


def test_usage_limit_is_never_retried(tmp_path):
    world = _with_panel_file(make_world(tmp_path, ids=IDS), ids=IDS)
    calls = []

    async def call(endpoint, prompt, timeout):
        calls.append(prompt)
        return {
            "status_code": 429,
            "error_body_head": "Usage limit reached; rate limit reached for requests",
        }

    async def sleep(seconds):
        pytest.fail("usage limit must not sleep")

    assert (
        asyncio.run(
            jp.run(
                _argv(world, extra=("--judge-serial",)), judge_call=call, sleep=sleep
            )
        )
        == 2
    )
    assert len(calls) == 1


def test_nonserial_does_not_retry_and_four_refusals_stop(tmp_path):
    for serial in (False, True):
        world = _with_panel_file(make_world(tmp_path / str(serial), ids=IDS), ids=IDS)
        calls, waits = [], []

        async def call(endpoint, prompt, timeout):
            calls.append(prompt)
            if len(calls) > (4 if serial else 1):
                return await Judge()(endpoint, prompt, timeout)
            return {
                "status_code": 429,
                "error_body_head": "Rate limit reached for requests",
            }

        async def sleep(seconds):
            waits.append(seconds)

        extra = ("--judge-serial",) if serial else ()
        assert (
            asyncio.run(jp.run(_argv(world, extra=extra), judge_call=call, sleep=sleep))
            == 2
        )
        entries = [
            json.loads(line)
            for line in (world["out"] / "attempts.jsonl")
            .read_text(encoding="utf-8")
            .splitlines()
        ]
        assert sum(e["document_id"] == IDS[0] for e in entries) == (4 if serial else 1)
        assert len(calls) == (4 if serial else 10)
        assert waits == ([5, 10, 20] if serial else [])


def test_delay_validation_and_serial_flag(tmp_path):
    assert jp._retry_delay("nan", 5) == 5
    assert jp._retry_delay("-1", 5) == 5
    assert jp._retry_delay("bad", 10) == 10
    cfg = Config(
        tag="x",
        panel_file=tmp_path / "panel",
        zeroshot_dir=tmp_path,
        judges=[],
        passes=1,
        results_root=tmp_path,
    )
    assert "--judge-serial" in _judge_argv(
        cfg, CycleJudge(name="x", model="m", serial=True), 1
    )
    assert "--judge-serial" not in _judge_argv(cfg, CycleJudge(name="x", model="m"), 1)


@pytest.mark.parametrize("header", ["121", "http-date"])
def test_long_retry_after_stops_and_records_requested_wait(tmp_path, header, capsys):
    from email.utils import formatdate
    import time

    world = _with_panel_file(make_world(tmp_path, ids=IDS), ids=IDS)
    calls, waits = [], []
    if header == "http-date":
        header = formatdate(time.time() + 3600, usegmt=True)

    async def call(endpoint, prompt, timeout):
        calls.append(prompt)
        return {
            "status_code": 429,
            "error_body_head": "Rate limit reached for requests",
            "retry_after": header,
        }

    async def sleep(seconds):
        waits.append(seconds)

    assert (
        asyncio.run(
            jp.run(
                _argv(world, extra=("--judge-serial",)), judge_call=call, sleep=sleep
            )
        )
        == 2
    )
    entries = [
        json.loads(line)
        for line in (world["out"] / "attempts.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()
    ]
    assert len(calls) == len(entries) == 1
    assert entries[0]["wait_seconds"] > 120
    assert not waits
    assert "exceeds 120s; stopping" in capsys.readouterr().out


def test_120_seconds_is_allowed_and_announced(tmp_path, capsys):
    world = _with_panel_file(make_world(tmp_path, ids=IDS), ids=IDS)
    calls, waits = [], []
    judge = Judge()

    async def call(endpoint, prompt, timeout):
        calls.append(prompt)
        if len(calls) == 1:
            return {
                "status_code": 429,
                "error_body_head": "Rate limit reached for requests",
                "retry_after": "120",
            }
        return await judge(endpoint, prompt, timeout)

    async def sleep(seconds):
        waits.append(seconds)

    assert (
        asyncio.run(
            jp.run(
                _argv(world, extra=("--judge-serial",)), judge_call=call, sleep=sleep
            )
        )
        == 0
    )
    assert waits == [120]
    assert "refusal 1: waiting 120.0s" in capsys.readouterr().out


def test_retry_after_reaches_both_http_transports(monkeypatch):
    import httpx
    from tests.unit.scripts.test_judge_stream_3942 import (
        _Client,
        _StreamResponse,
        _endpoint,
    )

    class Response:
        status_code = 429
        text = "Rate limit reached for requests"
        headers = httpx.Headers({"Retry-After": "7"})

    async def post(self, url, json=None, headers=None):
        return Response()

    monkeypatch.setattr(httpx, "AsyncClient", _Client)
    monkeypatch.setattr(_Client, "post", post)
    monkeypatch.setattr(
        _Client,
        "response",
        _StreamResponse(
            [],
            headers=httpx.Headers({"Retry-After": "7"}),
            status_code=429,
            body=Response.text.encode(),
        ),
    )
    for stream in (False, True):
        record = asyncio.run(jp.call_judge(_endpoint(stream), "prompt"))
        assert record["retry_after"] == "7"
        assert record["status_code"] == 429
