"""#4169 — the judged text of a cycle is frozen once, and every later pass reads it.

One witness per clause of the issue:

- the first judged pass of a tag writes the rendered texts and their
  fingerprints beside the states;
- a later pass, whose code of the day renders a different text, reads the
  frozen copy, SAYS SO in one line that names the documents, and is judged
  on the frozen text — and the consensus of the two passes is accepted;
- ``--rerender-text`` judges today's rendering, and the consensus of a
  frozen pass and of a re-rendered one is refused, as it is today;
- ``--rerender-text`` refuses to write in the directory of a pass that read
  the frozen copy — one directory, one reading;
- ``--dry-run`` keeps today's path: it writes no freeze;
- the zero-shot arm is read from stored files, so it needs no freeze;
- a frozen judged text is never written where git would track it.

No network, no dataset, no key: the judge is injected, the document loader
and the route are replaced. **Zero paid call.**
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO_ROOT))

from scripts.dataset import judge_panel as jp  # noqa: E402
from tests.unit.scripts.test_judge_panel_3375 import (  # noqa: E402
    PANEL,
    PIPELINE_TEXT,
    ZEROSHOT_TEXT,
    FakeJudge,
    _answer,
    _no_named_route,
    _synthetic_documents,
    _with_panel_file,
    make_world,
)

#: The code of the day renders this instead — the issue's « run » became
#: « analyse » between two passes of one cycle.
CHANGED_TEXT = PIPELINE_TEXT.replace("rejette", "analyse")


def _world(tmp_path: Path):
    """A cycle's world: the states sit in ``panel_cycles/<tag>/states``."""
    return _with_panel_file(make_world(tmp_path / "panel_cycles" / "c29"))


def _argv(world, out, extra=()):
    return [
        "--judge-model",
        "claude-sonnet-5-5",
        "--panel-file",
        str(world["panel_file"]),
        "--seed",
        "3375",
        "--states-dir",
        str(world["states"]),
        "--signatures-dir",
        str(world["signatures"]),
        "--zeroshot-dir",
        str(world["zeroshots"]),
        "--out-dir",
        str(out),
        *extra,
    ]


def _pass(world, out, extra=()) -> int:
    judge = FakeJudge()
    code = asyncio.run(
        jp.run(_argv(world, out, extra=extra), judge_call=judge, document_loader=None)
    )
    return code, judge


def _meta(out) -> dict:
    return json.loads((out / jp.META_FILENAME).read_text(encoding="utf-8"))


def _freeze_dir(world) -> Path:
    """The freeze of a cycle whose states live in ``panel_cycles/<tag>/states``."""
    return jp.judged_text_dir(world["states"])


# ---------------------------------------------------------------------------
# The freeze
# ---------------------------------------------------------------------------


def test_the_freeze_sits_beside_the_states_of_the_cycle(tmp_path):
    """The directory is ``panel_cycles/<tag>/judged_text/`` — beside the states."""
    world = _world(tmp_path)
    directory = _freeze_dir(world)
    assert directory == world["states"].parent / "judged_text"
    assert directory.name == "judged_text"
    assert directory.parent.name == "c29"
    assert directory.parent.parent.name == "panel_cycles"


def test_the_first_pass_freezes_the_texts_it_rendered(tmp_path):
    """The pass that renders the text freezes it, with its fingerprints."""
    world = _world(tmp_path)
    out = tmp_path / "p1"
    _pass(world, out)

    directory = _freeze_dir(world)
    manifest = json.loads(
        (directory / jp.JUDGED_TEXT_MANIFEST).read_text(encoding="utf-8")
    )
    assert set(manifest["documents"]) == set(PANEL)
    for doc_id in PANEL:
        frozen = (directory / f"{doc_id}.txt").read_text(encoding="utf-8")
        assert frozen
        assert (
            manifest["documents"][doc_id]["sha256"]
            == hashlib.sha256(frozen.encode("utf-8")).hexdigest()
        )
    # The META says WHICH text the pass read.
    assert _meta(out)["judged_text"]["source"] == jp.JUDGED_TEXT_FROZEN
    assert _meta(out)["judged_text"]["sha256"] == {
        doc_id: manifest["documents"][doc_id]["sha256"] for doc_id in PANEL
    }


def test_a_later_pass_reads_the_frozen_copy_and_says_so(tmp_path, capsys, monkeypatch):
    """The renderer changed; the pass reads the frozen text and names the documents.

    The judge is given the FROZEN text: the text of the day never reaches
    the prompt, and the pass says which documents differ.
    """
    world = _world(tmp_path)
    first = tmp_path / "p1"
    _pass(world, first)
    frozen = (_freeze_dir(world) / f"{PANEL[0]}.txt").read_text(encoding="utf-8")

    monkeypatch.setattr(jp, "pipeline_text_from_state", lambda state, sig: CHANGED_TEXT)
    second = tmp_path / "p2"
    code, judge = _pass(world, second)

    assert code == 0
    printed = capsys.readouterr().out
    line = [ln for ln in printed.splitlines() if ln.startswith("judged text:")]
    assert len(line) == 1, printed
    for doc_id in PANEL:
        assert doc_id in line[0]
    # The judge read the frozen text, not the text of the day.
    assert all(frozen in prompt for prompt in judge.calls)
    assert not any(CHANGED_TEXT in prompt for prompt in judge.calls)
    assert _meta(second)["judged_text"]["source"] == jp.JUDGED_TEXT_FROZEN


def test_the_record_names_the_documents_the_day_renders_differently(
    tmp_path, monkeypatch
):
    """The printed line scrolls away; the META keeps which documents drifted."""
    world = _world(tmp_path)
    first = tmp_path / "p1"
    _pass(world, first)
    # The pass that froze read one text: nothing drifted.
    assert _meta(first)["judged_text"]["differs"] == []

    monkeypatch.setattr(jp, "pipeline_text_from_state", lambda state, sig: CHANGED_TEXT)
    second = tmp_path / "p2"
    _pass(world, second)

    assert _meta(second)["judged_text"]["differs"] == sorted(PANEL)


def test_the_consensus_of_the_two_passes_is_accepted(tmp_path, monkeypatch):
    """Two passes on the same frozen text read ONE run: the consensus holds."""
    world = _world(tmp_path)
    first = tmp_path / "p1"
    second = tmp_path / "p2"
    _pass(world, first)

    monkeypatch.setattr(jp, "pipeline_text_from_state", lambda state, sig: CHANGED_TEXT)
    _pass(world, second)

    consensus = tmp_path / "consensus"
    rows, _table = jp.build_consensus([first, second], consensus, PANEL)
    assert len(rows) == len(PANEL)
    assert (consensus / jp.META_FILENAME).is_file()


# ---------------------------------------------------------------------------
# The way out
# ---------------------------------------------------------------------------


def test_rerender_text_judges_todays_rendering(tmp_path, monkeypatch):
    """``--rerender-text`` judges the text of the day, and freezes nothing."""
    world = _world(tmp_path)
    _pass(world, tmp_path / "p1")
    frozen_before = {
        path.name: path.read_text(encoding="utf-8")
        for path in _freeze_dir(world).glob("*.txt")
    }

    monkeypatch.setattr(jp, "pipeline_text_from_state", lambda state, sig: CHANGED_TEXT)
    out = tmp_path / "p3"
    code, judge = _pass(world, out, extra=("--rerender-text",))

    assert code == 0
    assert all(CHANGED_TEXT in prompt for prompt in judge.calls)
    assert _meta(out)["judged_text"]["source"] == jp.JUDGED_TEXT_RERENDERED
    # The freeze is untouched: it is the cycle's text, not the way out's.
    assert {
        path.name: path.read_text(encoding="utf-8")
        for path in _freeze_dir(world).glob("*.txt")
    } == frozen_before


def test_the_consensus_of_a_frozen_pass_and_a_rerendered_one_is_refused(
    tmp_path, monkeypatch
):
    """Two readings, one consensus: refused, as it is today.

    The re-rendered pass judged ANOTHER text — that is what makes it
    another reading. A re-rendered pass that renders the same text reads
    the same thing, and the consensus holds.
    """
    world = _world(tmp_path)
    first = tmp_path / "p1"
    _pass(world, first)
    monkeypatch.setattr(jp, "pipeline_text_from_state", lambda state, sig: CHANGED_TEXT)
    rerendered = tmp_path / "p2"
    _pass(world, rerendered, extra=("--rerender-text",))

    with pytest.raises(SystemExit):
        jp.build_consensus([first, rerendered], tmp_path / "consensus", PANEL)


def test_rerender_text_refuses_the_directory_of_a_frozen_pass(tmp_path, monkeypatch):
    """One directory, one reading: the re-rendered pass is refused."""
    world = _world(tmp_path)
    out = tmp_path / "p1"
    _pass(world, out)
    before = (out / jp.META_FILENAME).read_text(encoding="utf-8")

    monkeypatch.setattr(jp, "pipeline_text_from_state", lambda state, sig: CHANGED_TEXT)
    with pytest.raises(SystemExit) as refusal:
        _pass(world, out, extra=("--rerender-text",))
    # The refusal is the one of #4169, not an unknown flag.
    assert "judged text" in str(refusal.value)

    assert (out / jp.META_FILENAME).read_text(encoding="utf-8") == before


def test_the_dry_run_keeps_todays_path(tmp_path):
    """A dry-run writes no freeze and reads none: it pays nothing."""
    world = _world(tmp_path)
    code = asyncio.run(
        jp.run(
            _argv(world, tmp_path / "dry", extra=("--dry-run",)),
            judge_call=FakeJudge(),
        )
    )
    assert code == 0
    assert not _freeze_dir(world).exists()


# ---------------------------------------------------------------------------
# The other arm, and the privacy of the copy
# ---------------------------------------------------------------------------


def test_the_zero_shot_arm_is_read_from_stored_files(tmp_path):
    """The zero-shot text needs no freeze: it is read from the stored file."""
    world = _world(tmp_path)
    out = tmp_path / "p1"
    _pass(world, out)

    recorded = _meta(out)["zeroshot_input"]
    for doc_id in PANEL:
        stored = json.loads(
            (world["zeroshots"] / f"{doc_id}.json").read_text(encoding="utf-8")
        )
        assert (
            recorded["fingerprint"][doc_id]
            == hashlib.sha256(stored["answer"].encode("utf-8")).hexdigest()
        )


def test_a_frozen_judged_text_is_never_written_where_git_tracks_it(tmp_path):
    """The frozen text is a rendering of the corpus: it stays ignored."""
    tracked = REPO_ROOT / "docs" / "a-frozen-judged-text"
    with pytest.raises(SystemExit):
        jp.ensure_judged_text_gitignored(tracked)
    # A path outside the repository cannot be tracked by it.
    jp.ensure_judged_text_gitignored(tmp_path / "outside")


def test_a_frozen_copy_that_does_not_reproduce_its_fingerprint_is_refused(tmp_path):
    """A judged text nobody can prove is not a judged text."""
    world = _world(tmp_path)
    _pass(world, tmp_path / "p1")
    directory = _freeze_dir(world)
    (directory / f"{PANEL[0]}.txt").write_text("a different text", encoding="utf-8")

    with pytest.raises(SystemExit):
        _pass(world, tmp_path / "p2")
