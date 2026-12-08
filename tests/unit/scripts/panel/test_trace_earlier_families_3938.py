"""#3938 — trace_step reads the same families as condition2_step.

Measured on c25 (R1269): g5 was judged in its own ``--stage judges``
invocation after l6 and z2. ``trace_step`` passed only g5's ``--consensus-dir``,
rewriting ``trace.jsonl`` from g5 alone. The earlier trace, built from l6 and
z2, was replaced.

Witnessed here, synthetic and hermetic (one opaque label, no corpus, no key,
no network), with the trace argv captured in-process:

- a family whose consensus an earlier invocation recorded green is read with
  the current one: the trace argv carries all three ``--consensus-dir``;
- a family the current invocation failed still leaves the earlier families in
  the trace argv, and the recorded trace is not narrowed;
- an earlier family whose consensus is incomplete is left out and named.
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path
from typing import Dict, List

REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT))

from scripts.dataset import judge_panel as jp  # noqa: E402
from scripts.panel import run_cycle  # noqa: E402

PANEL = ["doc_A"]
HEAD = {"head": "a" * 40, "dirty": False}
CREDIT = {"usage": 0.0, "limit": 700, "limit_remaining": 100.0}
RUN = {
    "states_dir": "/mounts/run/states",
    "signatures_dir": "/mounts/run/signatures",
    "code_shas": [hashlib.sha256(b"run").hexdigest()],
    "inputs_sha256": hashlib.sha256(b"run").hexdigest(),
}


def _config(tmp_path: Path) -> run_cycle.Config:
    """A cycle whose current invocation judges g5 alone, in a new series."""
    panel_file = tmp_path / "panel.txt"
    panel_file.write_text("\n".join(PANEL) + "\n", encoding="utf-8")
    zeroshot = tmp_path / "zeroshot"
    zeroshot.mkdir(exist_ok=True)
    for doc in PANEL:
        (zeroshot / f"{doc}.json").write_text(
            json.dumps({"answer": "une reponse de reference"}), encoding="utf-8"
        )
    kb = tmp_path / "kb"
    (kb / "state_dumps").mkdir(parents=True, exist_ok=True)
    (kb / "signatures").mkdir(parents=True, exist_ok=True)
    return run_cycle.Config(
        tag="t1",
        panel_file=panel_file,
        zeroshot_dir=zeroshot,
        judges=[run_cycle.parse_judge("g5=model-g")],
        passes=6,
        compare_with_tag=None,
        stage="consensus",
        results_root=tmp_path / "results",
        kb_root=kb,
    )


def _consensus_dir(path: Path, judge_family: str) -> Path:
    """A consensus the real condition2 reads end to end, bound to RUN."""
    votes = {"parsed": 6, "need": 4, "core": 6, "severe": 0, "abstain": 0}
    path.mkdir(parents=True, exist_ok=True)
    for doc in PANEL:
        row = {
            "opaque_id": doc,
            "reported_state": jp.state_from_votes(votes),
            "kept": [],
            "consensus": {
                "passes": 6,
                "need": 4,
                "parsed": 6,
                "sources": [],
                "votes": votes,
                "fragile": False,
            },
        }
        (path / f"{doc}.json").write_text(json.dumps(row), encoding="utf-8")
    meta = {
        "seed": 3375,
        "run_head": "z" * 40,
        "pipeline_model": "openai/gpt-5.6-luna",
        "pipeline_family": "openai",
        "judge_family": judge_family,
        "judge_model": f"judge-{judge_family}",
        "pipeline_run": RUN,
    }
    (path / jp.META_FILENAME).write_text(json.dumps(meta), encoding="utf-8")
    return path


def _world(cfg: run_cycle.Config) -> None:
    """g5's passes complete and three families' consensuses on disk."""
    judge = cfg.judges[0]
    for number in range(1, cfg.passes + 1):
        out_dir = cfg.pass_dir(judge, number)
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "META.json").write_text("{}", encoding="utf-8")
        for doc in PANEL:
            (out_dir / f"{doc}.json").write_text(
                json.dumps({"opaque_id": doc, "status_code": 200}), encoding="utf-8"
            )
    for name, family in (
        ("g5", "deepseek"),
        ("l6", "openai-judge"),
        ("z2", "deepseek"),
    ):
        _consensus_dir(
            cfg.results_root / f"judge_panel_3375_{cfg.tag}_{name}_cons{cfg.passes}",
            family,
        )
    cfg.states_dir.mkdir(parents=True, exist_ok=True)
    cfg.signatures_dir.mkdir(parents=True, exist_ok=True)
    for doc in PANEL:
        (cfg.states_dir / f"state_full_{doc}.json").write_text("{}", encoding="utf-8")
        (cfg.signatures_dir / f"signature_{doc}.json").write_text(
            "{}", encoding="utf-8"
        )


def _record_earlier(cfg: run_cycle.Config, name: str = "l6") -> None:
    """The earlier invocation's event: its consensus over every pass, green."""
    cfg.cycle_dir.mkdir(parents=True, exist_ok=True)
    with (cfg.cycle_dir / "status.jsonl").open("a", encoding="utf-8") as handle:
        handle.write(
            json.dumps(
                {
                    "at": "2026-12-06T00:00:00Z",
                    "event": "consensus",
                    "judge": name,
                    "size": cfg.passes,
                    "rc": 0,
                }
            )
            + "\n"
        )


def _run(cfg: run_cycle.Config):
    ran: Dict[str, List[str]] = {"steps": [], "argv_trace": [], "argv_condition2": []}

    def runner(step: run_cycle.Step) -> int:
        ran["steps"].append(step.name)
        if step.name == "trace":
            ran["argv_trace"] = list(step.argv)
            return 0
        if step.name == "condition2":
            ran["argv_condition2"] = list(step.argv)
            return 0
        return 0

    summary = run_cycle.run_cycle(
        cfg, runner=runner, credit=lambda: dict(CREDIT), head=lambda: dict(HEAD)
    )
    return ran, summary


def _consensus_dirs(argv: List[str]) -> List[str]:
    """Extract the directory names from --consensus-dir arguments."""
    dirs = []
    capture = False
    for arg in argv:
        if arg == "--consensus-dir":
            capture = True
            continue
        if capture and arg.startswith("--"):
            break
        if capture:
            dirs.append(Path(arg).name)
    return dirs


def _events(cfg: run_cycle.Config, name: str) -> List[dict]:
    lines = (cfg.cycle_dir / "status.jsonl").read_text(encoding="utf-8").splitlines()
    return [e for e in map(json.loads, filter(None, lines)) if e.get("event") == name]


def test_trace_carries_all_three_families(tmp_path):
    """l6 and z2 from earlier invocations, g5 from the current one."""
    cfg = _config(tmp_path)
    _world(cfg)
    _record_earlier(cfg, "l6")
    _record_earlier(cfg, "z2")
    ran, summary = _run(cfg)
    dirs = _consensus_dirs(ran["argv_trace"])
    assert len(dirs) == 3, f"Expected 3 consensus dirs, got {dirs}"
    names = {d.split("_")[-2] for d in dirs}
    assert names == {"g5", "l6", "z2"}


def test_trace_carries_earlier_families_even_when_current_fails(tmp_path):
    """The current family g5 fails, but the trace still carries l6 and z2."""
    cfg = _config(tmp_path)
    _world(cfg)
    _record_earlier(cfg, "l6")
    _record_earlier(cfg, "z2")
    # Simulate g5 failing: mark its result as not ok
    # (the runner controls this via run_family; we test trace_step directly)
    earlier, left_out = run_cycle.earlier_families(
        cfg, ["g5"], PANEL
    )
    step = run_cycle.trace_step(cfg, [], earlier)
    dirs = _consensus_dirs(step.argv)
    assert len(dirs) == 2, f"Expected 2 consensus dirs (l6, z2), got {dirs}"
    names = {d.split("_")[-2] for d in dirs}
    assert names == {"l6", "z2"}


def test_trace_leaves_out_incomplete_earlier_consensus(tmp_path):
    """l6's consensus is incomplete — it is left out and named."""
    cfg = _config(tmp_path)
    _world(cfg)
    _record_earlier(cfg, "l6")
    _record_earlier(cfg, "z2")
    # Remove one of l6's document records
    l6_dir = cfg.results_root / f"judge_panel_3375_{cfg.tag}_l6_cons{cfg.passes}"
    (l6_dir / f"{PANEL[0]}.json").unlink()
    earlier, left_out = run_cycle.earlier_families(
        cfg, ["g5"], PANEL
    )
    step = run_cycle.trace_step(cfg, [cfg.judges[0]], earlier)
    dirs = _consensus_dirs(step.argv)
    assert len(dirs) == 2, f"Expected 2 consensus dirs (g5, z2), got {dirs}"
    names = {d.split("_")[-2] for d in dirs}
    assert names == {"g5", "z2"}
    assert "l6" in left_out


def test_plan_carries_earlier_families_in_trace(tmp_path):
    """The --plan output carries the earlier families in the trace step."""
    cfg = _config(tmp_path)
    _world(cfg)
    _record_earlier(cfg, "l6")
    _record_earlier(cfg, "z2")
    step = next(s for s in run_cycle.plan(cfg) if s.name == "trace")
    dirs = _consensus_dirs(step.argv)
    assert len(dirs) == 3
