"""#3981: resume a pass without rewriting its valid judgments."""

import asyncio
import json
from types import SimpleNamespace

import pytest

from scripts.dataset import judge_panel as jp
from tests.unit.scripts.test_judge_panel_3375 import (
    _answer,
    _argv,
    _no_named_route,  # noqa: F401
    _synthetic_documents,  # noqa: F401
    _with_panel_file,
    make_world,
)

IDS = [f"doc{i:04d}" for i in range(10)]


class Judge:
    def __init__(self, fail_from=10):
        self.calls = 0
        self.fail_from = fail_from

    async def __call__(self, endpoint, prompt, timeout=600):
        self.calls += 1
        if self.calls > self.fail_from:
            return {"status_code": 503, "error_body_head": "synthetic failure"}
        return {
            "status_code": 200,
            "answer": _answer(),
            "prompt_tokens": 1,
            "completion_tokens": 1,
        }


def _run(world, judge, extra=()):
    return asyncio.run(jp.run(_argv(world, extra=extra), judge_call=judge))


def test_resume_only_calls_failed_and_preserves_valid_bytes(tmp_path):
    world = _with_panel_file(make_world(tmp_path, ids=IDS), ids=IDS)
    assert _run(world, Judge(fail_from=7)) == 2
    before = {i: (world["out"] / f"{i}.json").read_bytes() for i in IDS[:7]}
    judge = Judge()
    assert _run(world, judge, ("--resume",)) == 0
    assert judge.calls == 3
    assert all(
        (world["out"] / f"{i}.json").read_bytes() == b for i, b in before.items()
    )
    meta = json.loads((world["out"] / jp.META_FILENAME).read_text(encoding="utf-8"))
    assert set(meta["record_runs"]) == set(IDS)
    assert all(
        meta["record_runs"][i]["started_at"]
        and "--zeroshot-dir" in meta["record_runs"][i]["command"]
        for i in IDS
    )
    table = (world["out"] / "TABLE.md").read_text(encoding="utf-8")
    assert all(i in table for i in IDS)


def test_resume_refuses_changed_seed_without_writing(tmp_path):
    world = _with_panel_file(make_world(tmp_path, ids=IDS), ids=IDS)
    assert _run(world, Judge(fail_from=7)) == 2
    before = {p.name: p.read_bytes() for p in world["out"].iterdir() if p.is_file()}
    judge = Judge()
    with pytest.raises(SystemExit, match="(?i)(resume|provenance|seed|input)"):
        _run(world, judge, ("--resume", "--seed", "42"))
    assert judge.calls == 0
    assert before == {
        p.name: p.read_bytes() for p in world["out"].iterdir() if p.is_file()
    }


def test_quota_stops_before_next_document_and_can_resume(tmp_path):
    world = _with_panel_file(make_world(tmp_path, ids=IDS), ids=IDS)

    class QuotaJudge(Judge):
        async def __call__(self, endpoint, prompt, timeout=600):
            self.calls += 1
            return {
                "status_code": 429,
                "error_body_head": "Usage limit reached for 5 hour",
            }

    quota = QuotaJudge()
    assert _run(world, quota) == 2
    assert quota.calls == 1
    table = (world["out"] / "TABLE.md").read_text(encoding="utf-8")
    assert all(doc_id in table for doc_id in IDS)
    assert "not called after quota exhaustion" in table
    judge = Judge()
    assert _run(world, judge, ("--resume",)) == 0
    assert judge.calls == 10


def test_changed_zeroshot_is_refused_before_any_write(tmp_path):
    world = _with_panel_file(make_world(tmp_path, ids=IDS), ids=IDS)
    assert _run(world, Judge(fail_from=7)) == 2
    path = world["zeroshots"] / f"{IDS[0]}.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["answer"] += " modified"
    path.write_text(json.dumps(data), encoding="utf-8")
    before = {p.name: p.read_bytes() for p in world["out"].iterdir() if p.is_file()}
    judge = Judge()
    with pytest.raises(SystemExit, match="resume refused"):
        _run(world, judge, ("--resume",))
    assert judge.calls == 0
    assert before == {
        p.name: p.read_bytes() for p in world["out"].iterdir() if p.is_file()
    }


def test_changed_zeroshot_metadata_is_refused(tmp_path):
    world = _with_panel_file(make_world(tmp_path, ids=IDS), ids=IDS)
    assert _run(world, Judge(fail_from=7)) == 2
    path = world["zeroshots"] / f"{IDS[0]}.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["finish_reason"] = "length"
    path.write_text(json.dumps(data), encoding="utf-8")
    judge = Judge()
    with pytest.raises(SystemExit, match="resume refused"):
        _run(world, judge, ("--resume",))
    assert judge.calls == 0


def test_legacy_meta_without_identity_is_refused(tmp_path):
    world = _with_panel_file(make_world(tmp_path, ids=IDS), ids=IDS)
    assert _run(world, Judge(fail_from=7)) == 2
    path = world["out"] / jp.META_FILENAME
    meta = json.loads(path.read_text(encoding="utf-8"))
    del meta["resume_identity"]
    path.write_text(json.dumps(meta), encoding="utf-8")
    judge = Judge()
    with pytest.raises(SystemExit, match="unproven"):
        _run(world, judge, ("--resume",))
    assert judge.calls == 0
    del meta["zeroshot_input"]
    path.write_text(json.dumps(meta), encoding="utf-8")
    with pytest.raises(
        SystemExit, match="predates zero-shot provenance; start a new pass"
    ):
        _run(world, judge, ("--resume",))
    assert judge.calls == 0


def test_interruption_before_final_meta_is_not_complete(tmp_path, monkeypatch):
    from scripts.panel.run_cycle import pass_complete

    world = _with_panel_file(make_world(tmp_path, ids=IDS), ids=IDS)
    original = jp._atomic_text

    def interrupted(path, text):
        if path.name == jp.META_FILENAME and '"finalized"' in text:
            raise OSError("synthetic interruption")
        original(path, text)

    monkeypatch.setattr(jp, "_atomic_text", interrupted)
    with pytest.raises(OSError, match="synthetic interruption"):
        _run(world, Judge())
    assert not pass_complete(world["out"], IDS)
    monkeypatch.setattr(jp, "_atomic_text", original)
    judge = Judge()
    assert _run(world, judge, ("--resume",)) == 0
    assert judge.calls == 0
    assert pass_complete(world["out"], IDS)


def test_pass_complete_rejects_stale_row_not_in_final_meta(tmp_path):
    from scripts.panel.run_cycle import pass_complete

    world = _with_panel_file(make_world(tmp_path, ids=IDS), ids=IDS)
    assert _run(world, Judge()) == 0
    assert pass_complete(world["out"], IDS)
    path = world["out"] / jp.META_FILENAME
    meta = json.loads(path.read_text(encoding="utf-8"))
    del meta["record_runs"][IDS[-1]]
    path.write_text(json.dumps(meta), encoding="utf-8")
    assert not pass_complete(world["out"], IDS)


def test_runner_resumes_only_existing_synchronous_serial_pass(tmp_path):
    from scripts.panel import run_cycle
    from tests.unit.scripts.test_panel_cycle_3374 import World

    world = World(tmp_path)
    serial = run_cycle.Judge(name="serial", model="model", serial=True)
    batch = run_cycle.Judge(name="batch", model="model", serial=True, batch=True)
    assert "--resume" not in run_cycle.pass_step(world.cfg, serial, 1).argv
    world.cfg.pass_dir(serial, 1).mkdir(parents=True)
    world.cfg.pass_dir(batch, 1).mkdir(parents=True)
    assert "--resume" not in run_cycle.pass_step(world.cfg, serial, 1).argv
    (
        world.cfg.pass_dir(serial, 1) / f".judge-atomic-{jp.META_FILENAME}-temp"
    ).write_text("partial")
    assert "--resume" not in run_cycle.pass_step(world.cfg, serial, 1).argv
    (world.cfg.pass_dir(serial, 1) / "partial.json").write_text("{}")
    assert "--resume" in run_cycle.pass_step(world.cfg, serial, 1).argv
    assert "--resume" not in run_cycle.pass_step(world.cfg, batch, 1).argv


@pytest.fixture
def _short_waits(monkeypatch):
    """The module's own ``time``, never ``time.sleep`` itself: ``jp.time`` is the
    process-wide module, and a daemon thread left by another test would fill the
    list without a pause."""
    waited = []
    monkeypatch.setattr(jp, "time", SimpleNamespace(sleep=waited.append))
    return waited


def _held(monkeypatch, refusals):
    """``os.replace`` refuses ``refusals`` times, as Windows does while another
    process holds the destination open."""
    real, calls = jp.os.replace, []

    def replace(source, target):
        calls.append(target)
        if len(calls) <= refusals:
            raise PermissionError(5, "Access is denied")
        real(source, target)

    monkeypatch.setattr(jp.os, "replace", replace)
    return calls


def test_a_file_held_for_a_moment_does_not_end_the_pass(
    tmp_path, monkeypatch, _short_waits
):
    target = tmp_path / "TABLE.md"
    target.write_text("before", encoding="utf-8")
    calls = _held(monkeypatch, refusals=2)

    jp._atomic_text(target, "after")

    assert len(calls) == 3 and len(_short_waits) == 2
    assert target.read_text(encoding="utf-8") == "after"
    assert [p.name for p in tmp_path.iterdir()] == ["TABLE.md"]


def test_a_file_held_for_good_is_an_error_and_leaves_nothing(
    tmp_path, monkeypatch, _short_waits
):
    target = tmp_path / "TABLE.md"
    target.write_text("before", encoding="utf-8")
    _held(monkeypatch, refusals=99)

    with pytest.raises(PermissionError):
        jp._atomic_text(target, "after")

    assert _short_waits == list(jp._REPLACE_WAITS_S)
    assert target.read_text(encoding="utf-8") == "before"
    assert [p.name for p in tmp_path.iterdir()] == ["TABLE.md"]
