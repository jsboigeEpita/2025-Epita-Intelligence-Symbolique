"""#4169 — the cycle runner freezes the judged text of its cycle, once.

What is witnessed:

- the freeze lives beside the cycle's states, in
  ``panel_cycles/<tag>/judged_text/``;
- every judge pass of the cycle is given that directory, so the passes of
  one cycle read ONE text whatever the code of the day renders;
- the cycle's own record says which text the cycle judged — the
  fingerprints are the ones the passes recorded;
- the freeze stays under the ignored results root: it is a rendering of
  the corpus, and git must never track it.

No corpus, no key, no network: the runner is replaced by one that plays
every command. **Zero paid call.**
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT))

from scripts.dataset import judge_panel as jp  # noqa: E402
from scripts.panel import run_cycle  # noqa: E402
from tests.unit.scripts.test_panel_cycle_3374 import (  # noqa: E402
    PANEL,
    SYNC,
    World,
)


def _documents():
    return [
        {"opaque_id": doc, "pipeline_text": f"the judged text of {doc}"}
        for doc in PANEL
    ]


def test_the_freeze_sits_beside_the_cycle_states(tmp_path):
    """``panel_cycles/<tag>/judged_text/`` — beside the states, not in them."""
    world = World(tmp_path)
    directory = world.cfg.judged_text_dir
    assert directory == world.cfg.cycle_dir / "judged_text"
    assert directory.parent == world.cfg.states_dir.parent
    assert directory.name == "judged_text"


def test_every_judge_pass_is_given_the_freeze(tmp_path):
    """A pass that is not told where the freeze is cannot read it."""
    world = World(tmp_path)
    argv = run_cycle._judge_argv(world.cfg, SYNC, 1)
    assert "--judged-text-dir" in argv
    assert argv[argv.index("--judged-text-dir") + 1] == str(world.cfg.judged_text_dir)


def test_the_cycle_record_says_which_text_the_cycle_judged(tmp_path):
    """The record carries the freeze: the fingerprints of the judged texts."""
    world = World(tmp_path)
    world.run()
    assert world.cfg.judged_text_dir.exists() is False
    # No pass froze anything in this harness (the judge is not run): the
    # record says so, rather than naming a text nobody judged.
    record = json.loads(
        (world.cfg.cycle_dir / run_cycle.CYCLE_RECORD).read_text(encoding="utf-8")
    )
    assert "judged_text" in record
    assert record["judged_text"] is None

    jp.write_judged_text_freeze(world.cfg.judged_text_dir, _documents())
    frozen = run_cycle.judged_text_record(world.cfg)
    assert frozen is not None
    assert frozen["dir"] == str(world.cfg.judged_text_dir)
    assert set(frozen["documents"]) == set(PANEL)
    assert frozen["frozen_at"]


def test_the_freeze_is_written_where_git_would_not_track_it(tmp_path):
    """The freeze is a rendering of the corpus: it stays ignored."""
    world = World(tmp_path)
    results_root = REPO_ROOT / "argumentation_analysis" / "evaluation" / "results"
    rel = (results_root / "panel_cycles" / "c29" / "judged_text").relative_to(REPO_ROOT)
    probe = subprocess.run(
        ["git", "check-ignore", "-q", rel.as_posix()],
        cwd=REPO_ROOT,
        capture_output=True,
    )
    assert probe.returncode == 0, f"{rel.as_posix()} would be tracked by git"
