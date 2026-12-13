"""#3993: a retry must not erase the attempt it replaces."""

import json

from tests.unit.scripts.test_judge_panel_resume_3981 import (
    IDS,
    Judge,
    _no_named_route,  # noqa: F401
    _run,
    _synthetic_documents,  # noqa: F401
)
from tests.unit.scripts.test_judge_panel_3375 import _with_panel_file, make_world
from scripts.panel.run_cycle import _attempt_matches_document


def test_final_attempt_must_belong_to_same_document():
    attempts = [
        {"attempt_id": "first", "document_id": "doc_A"},
        {"attempt_id": "second", "document_id": "doc_B"},
    ]
    assert _attempt_matches_document(attempts, "first", "doc_A")
    assert not _attempt_matches_document(attempts, "second", "doc_A")
    assert not _attempt_matches_document(attempts, "missing", "doc_A")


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


def test_fresh_rerun_cannot_erase_pending_history(tmp_path):
    world = _with_panel_file(make_world(tmp_path, ids=IDS), ids=IDS)
    assert _run(world, Judge()) == 0
    path = world["out"] / "attempts-state.json"
    path.write_text(json.dumps({"complete": True, "pending": True}), encoding="utf-8")
    assert _run(world, Judge()) == 0
    assert json.loads(path.read_text(encoding="utf-8"))["complete"] is False
