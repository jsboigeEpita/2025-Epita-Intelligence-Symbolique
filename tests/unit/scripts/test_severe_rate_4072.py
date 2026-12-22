"""Recorded losses measure changes invisible to the document state."""

import json
from pathlib import Path

from scripts.panel import condition2, severe_rate


def row(
    root: Path, tag: str, number: int, doc: str, losses: int, *, valid: bool = True
) -> None:
    directory = root / f"judge_panel_3375_{tag}_j_p{number}"
    directory.mkdir(parents=True, exist_ok=True)
    payload = {
        "opaque_id": doc,
        "status_code": 200 if valid else 429,
        "state": "PIPELINE_SUPPLIES_WITH_GAP" if valid else "UNPARSED",
        "kept": [{"code": "M2"}] * losses + [{"code": "S1"}],
    }
    (directory / f"{doc}.json").write_text(json.dumps(payload), encoding="utf-8")


def test_equal_states_have_different_losses_and_unreadable_is_not_zero(tmp_path):
    for number in (1, 2):
        row(tmp_path, "old", number, "a", 3)
        row(tmp_path, "new", number, "a", 1)
        row(tmp_path, "old", number, "b", 2)
        row(tmp_path, "new", number, "b", 2)
    row(tmp_path, "old", 2, "b", 0, valid=False)
    report = severe_rate.compare(tmp_path, "old", "new", "j")
    assert report["before_valid"] == 3
    assert report["before_unreadable"] == 1
    assert report["severe"]["before"] == 2.5
    assert report["severe"]["after"] == 1.5
    assert report["severe"]["down"] == 1
    assert report["surplus"]["before"] == 1
    assert report["severe"]["p"] == 1
    previous = tmp_path / "judge_panel_3375_old_j_p1"
    current = tmp_path / "judge_panel_3375_new_j_p1"
    assert condition2.family_direction(current, previous)["direction"] == "no_progress"


def test_fewer_than_two_passes_is_refused(tmp_path):
    row(tmp_path, "old", 1, "a", 1)
    row(tmp_path, "new", 1, "a", 1)
    row(tmp_path, "new", 2, "a", 1)
    assert (
        "fewer than two" in severe_rate.compare(tmp_path, "old", "new", "j")["refused"]
    )
