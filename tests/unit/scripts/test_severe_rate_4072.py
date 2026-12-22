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
    assert report["before_paired_coverage"] == {
        "min": 1,
        "max": 2,
        "documents_with_one_record": 1,
    }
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


def test_journal_metadata_is_not_an_unreadable_document(tmp_path):
    from scripts.dataset import judge_panel

    assert severe_rate.NON_ROW_FILES == judge_panel._NON_ROW_FILES
    for tag in ("old", "new"):
        for number in (1, 2):
            row(tmp_path, tag, number, "a", 1)
            directory = tmp_path / f"judge_panel_3375_{tag}_j_p{number}"
            (directory / "attempts-state.json").write_text("{}", encoding="utf-8")
    report = severe_rate.compare(tmp_path, "old", "new", "j")
    assert report["before_valid"] == report["after_valid"] == 2
    assert report["before_unreadable"] == report["after_unreadable"] == 0


def test_exact_sign_flip_nontrivial_and_limitations(tmp_path):
    assert severe_rate.sign_flip([1.0] * 6) == 2 / 64
    for tag in ("old", "new"):
        for number in (1, 2):
            row(tmp_path, tag, number, "a", 1)
    path = tmp_path / "judge_panel_3375_old_j_p1" / "a.json"
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["pipeline_degraded"] = True
    payload["zeroshot_truncated"] = True
    path.write_text(json.dumps(payload), encoding="utf-8")
    report = severe_rate.compare(tmp_path, "old", "new", "j")
    assert report["before_limitations"] == {
        "pipeline_degraded": 1,
        "zeroshot_truncated": 1,
    }
    assert report["before_valid"] == 2


def test_no_overlap_and_excessive_pairing_are_refused(tmp_path):
    for number in (1, 2):
        row(tmp_path, "old", number, "a", 1)
        row(tmp_path, "new", number, "b", 1)
    assert (
        severe_rate.compare(tmp_path, "old", "new", "j")["refused"]
        == "no paired readable documents"
    )
    for number in (1, 2):
        for index in range(21):
            for tag in ("old", "new"):
                row(tmp_path, tag, number, f"doc{index}", 1)
    assert (
        "exceeds its bound"
        in severe_rate.compare(tmp_path, "old", "new", "j")["refused"]
    )
