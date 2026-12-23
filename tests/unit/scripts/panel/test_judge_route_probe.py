"""The judge route probe reads an empty answer by its finish reason (R1295).

From 16/12 to 20/12 the g5 route was reported down on a probe that asked for
16 output tokens: ``glm-5.4`` spent them reasoning and the text came back
empty. These tests hold the two repairs: the probe sends the pass's own
request (budget, stream, route), and an empty answer cut at the output cap is
the budget's verdict, never the route's.
"""

from __future__ import annotations

import json

import pytest

from scripts.panel import judge_route_probe as probe

G5 = (
    "g5=gc@glm-5.4,strict,serial,stream,max_tokens=65536,timeout=1800,"
    "env.OPENAI_CHAT_MODEL_ID=gc@glm-5.4"
)


def _record(**overrides):
    record = {
        "status_code": 200,
        "answer": "ok",
        "answered_model": "glm-5.4",
        "failover_models": [],
        "stream_served_models": [],
        "stop_reason": "stop",
        "prompt_tokens": 18,
        "completion_tokens": 74,
    }
    record.update(overrides)
    return record


def test_an_answer_from_the_requested_model_is_served():
    verdict, _ = probe.classify(_record(), "gc@glm-5.4")
    assert verdict == probe.SERVED


def test_an_empty_answer_cut_at_the_cap_is_the_budget_not_the_route():
    # The 16/12 record: the cap reached while reasoning, no text.
    verdict, reason = probe.classify(
        _record(answer="", stop_reason="length"), "gc@glm-5.4"
    )
    assert verdict == probe.BUDGET
    assert "--max-tokens" in reason


def test_an_empty_answer_with_a_normal_finish_is_no_verdict():
    verdict, _ = probe.classify(_record(answer="  "), "gc@glm-5.4")
    assert verdict == probe.UNFINISHED


def test_a_swap_is_refused_even_when_its_text_is_ok():
    record = _record(stream_served_models=["deepseek-flash"])
    verdict, reason = probe.classify(record, "gc@glm-5.4")
    assert verdict == probe.REFUSED
    assert "deepseek-flash" in reason


def test_a_record_naming_no_served_model_is_refused():
    verdict, _ = probe.classify(_record(answered_model=None), "gc@glm-5.4")
    assert verdict == probe.REFUSED


def test_a_failed_call_is_refused_with_its_head():
    record = {"status_code": 429, "error_body_head": '{"code":1302}'}
    verdict, reason = probe.classify(record, "gc@glm-5.4")
    assert verdict == probe.REFUSED
    assert "1302" in reason


def test_a_stream_without_a_finish_reason_is_unfinished():
    record = {
        "status_code": 0,
        "error_body_head": "stream ended without a finish_reason (#3942): x",
    }
    verdict, _ = probe.classify(record, "gc@glm-5.4")
    assert verdict == probe.UNFINISHED


def _fake_route(monkeypatch, record):
    seen = {}

    def resolve(model):
        seen["resolved_with_route_model"] = probe.os.environ.get("OPENAI_CHAT_MODEL_ID")
        return {
            "api_key": "SECRET-KEY-VALUE",
            "base_url": "http://127.0.0.1:3002/v1",
            "model_id": model,
            "family": "zhipu",
            "host": "127.0.0.1",
            "route": "canonical",
        }

    async def call_judge(endpoint, prompt, timeout=600):
        seen.update(endpoint=dict(endpoint), prompt=prompt, timeout=timeout)
        return record

    from scripts.dataset import judge_panel

    monkeypatch.setenv("OPENAI_CHAT_MODEL_ID", "gpt-6-luna")
    monkeypatch.setattr(judge_panel, "resolve_judge_endpoint", resolve)
    monkeypatch.setattr(judge_panel, "call_judge", call_judge)
    return seen


def test_the_probe_sends_the_pass_s_own_request(monkeypatch, tmp_path, capsys):
    seen = _fake_route(monkeypatch, _record())
    out = tmp_path / "probe.json"
    code = probe.main(["--judge", G5, "--json", str(out)])
    assert code == 0
    # The spec's env reaches the resolver, as run_cycle gives it to the step.
    assert seen["resolved_with_route_model"] == "gc@glm-5.4"
    assert seen["endpoint"]["max_tokens"] == 65536
    assert seen["endpoint"]["stream"] is True
    assert seen["timeout"] == 1800
    assert seen["prompt"] == probe.PROBE_PROMPT
    assert "## Document" not in seen["prompt"]
    written = out.read_text(encoding="utf-8")
    assert "SECRET-KEY-VALUE" not in written
    assert "SECRET-KEY-VALUE" not in capsys.readouterr().out
    assert json.loads(written)["verdict"] == probe.SERVED


def test_an_override_budget_reaches_the_call_and_reads_as_budget(monkeypatch):
    seen = _fake_route(monkeypatch, _record(answer="", stop_reason="length"))
    code = probe.main(["--judge", G5, "--max-tokens", "16"])
    assert seen["endpoint"]["max_tokens"] == 16
    assert code == probe.EXIT_CODES[probe.BUDGET] == 3


def test_a_non_positive_budget_is_refused(monkeypatch):
    _fake_route(monkeypatch, _record())
    with pytest.raises(SystemExit):
        probe.main(["--judge", G5, "--max-tokens", "0"])
