"""#3993: a retry must not erase the attempt it replaces."""

import asyncio
import json

import pytest

from tests.unit.scripts.test_judge_panel_resume_3981 import (
    IDS,
    Judge,
    _no_named_route,  # noqa: F401
    _run,
    _synthetic_documents,  # noqa: F401
)
from tests.unit.scripts.test_judge_panel_3375 import (
    _argv,
    _with_panel_file,
    make_world,
)
from scripts.panel.run_cycle import (
    Config,
    Judge as CycleJudge,
    _attempt_matches_document,
)
from scripts.panel.run_cycle import judge_attempts
from scripts.dataset import judge_panel as jp
from scripts.dataset.judge_panel import (
    _append_judge_attempt,
    _attempt_journal_fingerprint,
)


def test_journal_preserves_distinct_refusal_rules(tmp_path):
    journal = tmp_path / "attempts.jsonl"
    for kind in ("strict", "model", "notice"):
        _append_judge_attempt(
            journal,
            "doc_A",
            "run",
            {},
            "judge",
            {"status_code": 200},
            0.1,
            {"refused": "refused", "refused_kind": kind},
        )
    entries = [
        json.loads(line) for line in journal.read_text(encoding="utf-8").splitlines()
    ]
    assert [entry["refusal_kind"] for entry in entries] == ["strict", "model", "notice"]


def test_final_attempt_must_belong_to_same_document():
    attempts = [
        {"attempt_id": "first", "document_id": "doc_A"},
        {"attempt_id": "second", "document_id": "doc_B"},
    ]
    assert _attempt_matches_document(attempts, "first", "doc_A")
    assert not _attempt_matches_document(attempts, "second", "doc_A")
    assert not _attempt_matches_document(attempts, "missing", "doc_A")
    attempts.append({"attempt_id": "latest", "document_id": "doc_A"})
    assert not _attempt_matches_document(attempts, "first", "doc_A")
    assert _attempt_matches_document(attempts, "latest", "doc_A")


def test_quota_then_resume_keeps_both_attempts(tmp_path):
    world = _with_panel_file(make_world(tmp_path, ids=IDS), ids=IDS)

    class Quota(Judge):
        async def __call__(self, endpoint, prompt, timeout=600):
            self.calls += 1
            return {"status_code": 429, "error_body_head": "Usage limit reached"}

    assert _run(world, Quota()) == 2
    assert _run(world, Judge(), ("--resume",)) == 0
    lines = [
        json.loads(line)
        for line in (world["out"] / "attempts.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()
    ]
    attempts = [line for line in lines if line.get("document_id") == IDS[0]]
    assert len(attempts) == 2
    assert attempts[0]["error_kind"] == "usage_limit_429"
    assert attempts[1]["status_code"] == 200
    assert attempts[0]["invocation_id"] != attempts[1]["invocation_id"]
    assert (
        json.loads((world["out"] / f"{IDS[0]}.json").read_text())["status_code"] == 200
    )


def test_deleted_attempt_makes_resumed_history_incomplete(tmp_path):
    world = _with_panel_file(make_world(tmp_path, ids=IDS), ids=IDS)
    assert _run(world, Judge()) == 0
    journal = world["out"] / "attempts.jsonl"
    lines = journal.read_text(encoding="utf-8").splitlines(keepends=True)
    assert len(lines) >= 2
    journal.write_text("".join(lines[1:]), encoding="utf-8")
    assert _run(world, Judge(), ("--resume",)) == 0
    state = json.loads((world["out"] / "attempts-state.json").read_text())
    assert state["complete"] is False


def test_torn_journal_refuses_resume_without_changing_evidence(tmp_path):
    world = _with_panel_file(make_world(tmp_path, ids=IDS), ids=IDS)
    assert _run(world, Judge()) == 0
    journal = world["out"] / "attempts.jsonl"
    journal.write_bytes(journal.read_bytes()[:-10])
    before = {p.name: p.read_bytes() for p in world["out"].iterdir() if p.is_file()}
    judge = Judge()
    with pytest.raises(SystemExit, match="incomplete attempt journal"):
        _run(world, judge, ("--resume",))
    assert judge.calls == 0
    assert before == {
        p.name: p.read_bytes() for p in world["out"].iterdir() if p.is_file()
    }


def test_fresh_rerun_cannot_erase_pending_history(tmp_path):
    world = _with_panel_file(make_world(tmp_path, ids=IDS), ids=IDS)
    assert _run(world, Judge()) == 0
    path = world["out"] / "attempts-state.json"
    path.write_text(json.dumps({"complete": True, "pending": True}), encoding="utf-8")
    assert _run(world, Judge()) == 0
    assert json.loads(path.read_text(encoding="utf-8"))["complete"] is False


def test_unverified_journal_and_missing_pass_remain_unmeasured(tmp_path):
    judge = CycleJudge(name="test", model="model")
    cfg = Config(
        tag="cycle",
        panel_file=tmp_path / "panel",
        zeroshot_dir=tmp_path,
        judges=[judge],
        passes=1,
        results_root=tmp_path,
    )
    directory = cfg.pass_dir(judge, 1)
    directory.mkdir()
    identity = {"test": "identity"}
    journal = directory / "attempts.jsonl"
    entry = {
        "attempt_id": "one",
        "document_id": "a",
        "invocation_id": "run",
        "resume_identity": identity,
        "status_code": 200,
        "error_kind": None,
    }
    journal.write_text(json.dumps(entry) + "\n", encoding="utf-8")
    (directory / "META.json").write_text(
        json.dumps({"resume_identity": identity}), encoding="utf-8"
    )
    (directory / "attempts-state.json").write_text(
        json.dumps(
            {
                "complete": True,
                "pending": False,
                "journal": _attempt_journal_fingerprint(journal),
            }
        ),
        encoding="utf-8",
    )
    result = judge_attempts(cfg, ["a"])["test"]
    assert result["status"] == "unmeasured"
    assert result["calls"] is None
    (directory / "META.json").write_text(
        json.dumps({"resume_identity": identity, "record_runs": {}, "finalized": True}),
        encoding="utf-8",
    )
    assert judge_attempts(cfg, ["a"])["test"]["status"] == "unmeasured"
    record_run = {"identity": identity}
    (directory / "a.json").write_text(
        json.dumps(
            {
                "opaque_id": "a",
                "attempt_id": "one",
                "status_code": 429,
                "record_run": record_run,
            }
        ),
        encoding="utf-8",
    )
    (directory / "META.json").write_text(
        json.dumps(
            {
                "resume_identity": identity,
                "record_runs": {"a": record_run},
                "finalized": True,
            }
        ),
        encoding="utf-8",
    )
    result = judge_attempts(cfg, ["a"])["test"]
    assert result["status"] == "measured"
    assert result["calls"] == 1
    assert result["kept"] == 0
    cfg.passes = 2
    assert judge_attempts(cfg, ["a"])["test"]["status"] == "unmeasured"


def test_runner_quota_and_resume_are_counted(tmp_path, monkeypatch):
    world = _with_panel_file(make_world(tmp_path, ids=IDS), ids=IDS)

    class Quota(Judge):
        async def __call__(self, endpoint, prompt, timeout=600):
            return {"status_code": 429, "error_body_head": "Usage limit reached"}

    assert _run(world, Quota()) == 2
    assert _run(world, Judge(), ("--resume",)) == 0
    judge = CycleJudge(name="test", model="model")
    cfg = Config(
        tag="cycle",
        panel_file=tmp_path / "panel",
        zeroshot_dir=tmp_path,
        judges=[judge],
        passes=1,
        results_root=tmp_path,
    )
    monkeypatch.setattr(Config, "pass_dir", lambda self, judge, number: world["out"])
    result = judge_attempts(cfg, IDS)["test"]
    assert result["status"] == "measured"
    assert result["calls"] == 11
    assert result["kept"] == 10
    assert result["refused_by_kind"] == {"usage_limit_429": 1}
    assert sorted(result["served_before_limit"].values()) == [0, 10]
    meta_path = world["out"] / "META.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    del meta["record_runs"][IDS[0]]
    meta_path.write_text(json.dumps(meta), encoding="utf-8")
    assert judge_attempts(cfg, IDS)["test"]["status"] == "unmeasured"


RATE_LIMIT = (
    '{"error":{"message":"Rate limit reached for requests",'
    '"type":"rate_limit_error","code":null}}'
)


def _cycle_attempts(world, tmp_path, monkeypatch):
    cfg = Config(
        tag="cycle",
        panel_file=tmp_path / "panel",
        zeroshot_dir=tmp_path,
        judges=[CycleJudge(name="test", model="model")],
        passes=1,
        results_root=tmp_path,
    )
    monkeypatch.setattr(Config, "pass_dir", lambda self, judge, number: world["out"])
    return judge_attempts(cfg, IDS)["test"]


def _limited_then_whole(tmp_path):
    """Call 1 is refused, calls 2 to 4 are served, the rest is refused; then a
    second invocation is served whole."""
    world = _with_panel_file(make_world(tmp_path, ids=IDS), ids=IDS)

    class Window(Judge):
        n = 0

        async def __call__(self, endpoint, prompt, timeout=600):
            self.n += 1
            if self.n in (2, 3, 4):
                return await super().__call__(endpoint, prompt, timeout)
            return {"status_code": 429, "error_body_head": RATE_LIMIT}

    assert _run(world, Window()) == 2
    assert _run(world, Judge(), ("--resume",)) == 0
    return world


def test_rate_limit_closes_the_window_it_follows(tmp_path, monkeypatch):
    world = _limited_then_whole(tmp_path)
    result = _cycle_attempts(world, tmp_path, monkeypatch)
    assert result["status"] == "measured"
    assert set(result["refused_by_kind"]) == {"request_rate_limit_429"}
    first, second = list(result["served_before_limit"])
    # The refusal that came first did not close a window nobody had opened.
    assert result["served_before_limit"] == {first: 3, second: 7}
    assert result["limit_reached"] == {first: True, second: False}


def test_calls_served_after_the_limit_are_not_its_capacity(tmp_path, monkeypatch):
    world = _with_panel_file(make_world(tmp_path, ids=IDS), ids=IDS)

    class Gap(Judge):
        n = 0

        async def __call__(self, endpoint, prompt, timeout=600):
            self.n += 1
            if self.n == 3:
                return {"status_code": 429, "error_body_head": RATE_LIMIT}
            return await super().__call__(endpoint, prompt, timeout)

    assert _run(world, Gap()) == 2
    result = _cycle_attempts(world, tmp_path, monkeypatch)
    assert result["calls"] == 10
    assert list(result["served_before_limit"].values()) == [2]
    assert list(result["limit_reached"].values()) == [True]


@pytest.mark.parametrize("retry_after, served", [("7", 9), ("121", 2)])
def test_a_refusal_waited_out_does_not_close_the_window(
    tmp_path, monkeypatch, retry_after, served
):
    """#4055 retries a short refusal: only the one that stops the pass closes."""
    world = _with_panel_file(make_world(tmp_path, ids=IDS), ids=IDS)
    waits = []

    class Window(Judge):
        n = 0

        async def __call__(self, endpoint, prompt, timeout=600):
            self.n += 1
            if self.n == 3 or self.n > 10:
                return {
                    "status_code": 429,
                    "error_body_head": RATE_LIMIT,
                    "retry_after": retry_after,
                }
            return await super().__call__(endpoint, prompt, timeout)

    async def sleep(seconds):
        waits.append(seconds)

    argv = _argv(world, extra=("--judge-serial",))
    assert asyncio.run(jp.run(argv, judge_call=Window(), sleep=sleep)) == 2
    result = _cycle_attempts(world, tmp_path, monkeypatch)
    assert list(result["served_before_limit"].values()) == [served]
    assert list(result["limit_reached"].values()) == [True]
    assert waits == ([7, 7, 7, 7] if served == 9 else [])


def test_another_http_failure_is_not_a_limit(tmp_path):
    journal = tmp_path / "attempts.jsonl"
    for status, body in ((429, RATE_LIMIT), (529, "overloaded"), (429, "code 1302")):
        _append_judge_attempt(
            journal,
            "doc_A",
            "run",
            {},
            "judge",
            {"status_code": status, "error_body_head": body},
            0.1,
            {},
        )
    kinds = [
        json.loads(line)["error_kind"]
        for line in journal.read_text(encoding="utf-8").splitlines()
    ]
    assert kinds == ["request_rate_limit_429", "http_error", "1302"]


def test_strict_refusal_survives_resume(tmp_path, monkeypatch):
    world = _with_panel_file(make_world(tmp_path, ids=IDS), ids=IDS)

    class Served(Judge):
        def __init__(self, model):
            super().__init__()
            self.model = model

        async def __call__(self, endpoint, prompt, timeout=600):
            record = await super().__call__(endpoint, prompt, timeout)
            record["answered_model"] = self.model
            return record

    assert _run(world, Served("glm-5.4"), ("--strict-judge",)) == 2
    assert _run(world, Served("claude-sonnet-5-5"), ("--resume", "--strict-judge")) == 0
    judge = CycleJudge(name="test", model="model")
    cfg = Config(
        tag="cycle",
        panel_file=tmp_path / "panel",
        zeroshot_dir=tmp_path,
        judges=[judge],
        passes=1,
        results_root=tmp_path,
    )
    monkeypatch.setattr(Config, "pass_dir", lambda self, judge, number: world["out"])
    result = judge_attempts(cfg, IDS)["test"]
    assert result["calls"] == 20
    assert result["kept"] == 10
    assert result["refused_by_kind"] == {"strict_refusal": 10}
    assert sorted(result["served_before_limit"].values()) == [10, 10]


def test_interrupted_call_cannot_become_measured_on_resume(tmp_path, monkeypatch):
    world = _with_panel_file(make_world(tmp_path, ids=IDS), ids=IDS)

    class Interrupted(Judge):
        async def __call__(self, endpoint, prompt, timeout=600):
            raise asyncio.CancelledError()

    with pytest.raises(asyncio.CancelledError):
        _run(world, Interrupted())
    state = json.loads((world["out"] / "attempts-state.json").read_text())
    assert state["pending"] is True
    assert _run(world, Judge(), ("--resume",)) == 0
    state = json.loads((world["out"] / "attempts-state.json").read_text())
    assert state["complete"] is False
    judge = CycleJudge(name="test", model="model")
    cfg = Config(
        tag="cycle",
        panel_file=tmp_path / "panel",
        zeroshot_dir=tmp_path,
        judges=[judge],
        passes=1,
        results_root=tmp_path,
    )
    monkeypatch.setattr(Config, "pass_dir", lambda self, judge, number: world["out"])
    assert judge_attempts(cfg, IDS)["test"]["status"] == "unmeasured"
