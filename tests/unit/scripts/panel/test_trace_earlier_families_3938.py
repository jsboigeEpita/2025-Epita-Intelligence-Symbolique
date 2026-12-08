"""#3938 — trace_step reads the same families as condition2_step.

Measured on c25 (R1269): g5 was judged in its own ``--stage judges``
invocation after l6 and z2. ``trace_step`` passed only the ``judged`` family's
``--consensus-dir`` and rewrote ``trace.jsonl`` from it alone: the cycle's
earlier trace, built from l6 and z2, was replaced.

Witnessed here, synthetic and hermetic (one opaque label, no corpus, no key,
no network), with the REAL tracer dispatched in-process on the runner's own
argv:

- a family whose consensus an earlier invocation recorded green is read with
  the current one: the trace's argv carries all three ``--consensus-dir``;
- the c25 shape: l6 is listed again (its passes are stored, so it is skipped
  and reads green), g5 fails its first pass, z2 was recorded earlier — the
  rebuilt trace still names the two recorded families;
- every family of the invocation fails: the runner dispatches no trace and
  the recorded one is left as it was (a guard, not a born-red witness);
- an earlier family whose consensus is no longer complete is left out, and
  the cycle's status line names it;
- a trace that lacks a family the recorded one names never replaces it: it
  is written beside the record and the cycle stops, as a held condition-2
  reading does (#3892).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Dict, List, Sequence

REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT))

from scripts.dataset import judge_panel as jp  # noqa: E402
from scripts.panel import run_cycle  # noqa: E402
from scripts.panel import trace_items  # noqa: E402

PANEL = ["doc_A"]
HEAD = {"head": "a" * 40, "dirty": False}
CREDIT = {"usage": 0.0, "limit": 700, "limit_remaining": 100.0}
#: What each family's consensus carries: one kept item, for the tracer to row.
ITEM = {"code": "M1", "note": "une observation du juge", "document_quote": "un passage"}


def _config(tmp_path: Path, judges: Sequence[str]) -> run_cycle.Config:
    """A ``--stage judges`` invocation on a cycle an earlier one harvested."""
    panel_file = tmp_path / "panel.txt"
    panel_file.write_text("\n".join(PANEL) + "\n", encoding="utf-8")
    zeroshot = tmp_path / "zeroshot"
    zeroshot.mkdir()
    for doc in PANEL:
        (zeroshot / f"{doc}.json").write_text(
            json.dumps({"answer": "une reponse de reference"}), encoding="utf-8"
        )
    kb = tmp_path / "kb"
    (kb / "state_dumps").mkdir(parents=True)
    (kb / "signatures").mkdir(parents=True)
    return run_cycle.Config(
        tag="t1",
        panel_file=panel_file,
        zeroshot_dir=zeroshot,
        judges=[run_cycle.parse_judge(spec) for spec in judges],
        passes=6,
        compare_with_tag=None,
        stage="judges",
        results_root=tmp_path / "results",
        kb_root=kb,
    )


def _dir(cfg: run_cycle.Config, name: str) -> Path:
    """The directory the runner reads for family ``name``."""
    return cfg.consensus_dir(run_cycle.Judge(name=name, model=""), cfg.passes)


def _harvested(cfg: run_cycle.Config) -> None:
    cfg.states_dir.mkdir(parents=True, exist_ok=True)
    cfg.signatures_dir.mkdir(parents=True, exist_ok=True)
    for doc in PANEL:
        (cfg.states_dir / f"state_full_{doc}.json").write_text("{}", encoding="utf-8")
        (cfg.signatures_dir / f"signature_{doc}.json").write_text(
            "{}", encoding="utf-8"
        )


def _consensus(cfg: run_cycle.Config, name: str) -> Path:
    """The family's consensus over every pass, complete."""
    path = _dir(cfg, name)
    path.mkdir(parents=True, exist_ok=True)
    for doc in PANEL:
        (path / f"{doc}.json").write_text(
            json.dumps({"opaque_id": doc, "kept": [dict(ITEM)]}), encoding="utf-8"
        )
    (path / jp.META_FILENAME).write_text("{}", encoding="utf-8")
    return path


def _passes(cfg: run_cycle.Config, name: str, model: str) -> None:
    """The family's six passes, complete: the runner skips them, paid nothing."""
    judge = run_cycle.Judge(name=name, model=model)
    for number in range(1, cfg.passes + 1):
        out_dir = cfg.pass_dir(judge, number)
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / jp.META_FILENAME).write_text("{}", encoding="utf-8")
        for doc in PANEL:
            (out_dir / f"{doc}.json").write_text(
                json.dumps({"opaque_id": doc, "status_code": 200}), encoding="utf-8"
            )


def _record_earlier(cfg: run_cycle.Config, name: str) -> None:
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


def _recorded(cfg: run_cycle.Config, names: Sequence[str]) -> bytes:
    """The trace the earlier invocation left, built by the real tracer from
    the named families; returned as bytes, to be found untouched."""
    cfg.cycle_dir.mkdir(parents=True, exist_ok=True)
    trace_items.main(
        [
            "--states-dir",
            str(cfg.states_dir),
            "--consensus-dir",
            *[str(_dir(cfg, name)) for name in names],
            "--out",
            str(cfg.cycle_dir / "trace.jsonl"),
        ]
    )
    return (cfg.cycle_dir / "trace.jsonl").read_bytes()


def _run(cfg: run_cycle.Config, fails: Sequence[str] = ()):
    """The cycle, the REAL tracer on the runner's own trace argv. A family in
    ``fails`` loses its first pass; every other judge step answers 0."""
    ran: Dict[str, List[str]] = {"steps": [], "argv_trace": [], "argv_condition2": []}

    def runner(step: run_cycle.Step) -> int:
        ran["steps"].append(step.name)
        if step.name == "trace":
            ran["argv_trace"] = list(step.argv)
            return trace_items.main(step.argv[2:])
        if step.name == "condition2":
            ran["argv_condition2"] = list(step.argv)
            return 0
        if step.name.split(".")[0] in fails and step.name.endswith(".p1"):
            return 2
        return 0

    summary = run_cycle.run_cycle(
        cfg, runner=runner, credit=lambda: dict(CREDIT), head=lambda: dict(HEAD)
    )
    return ran, summary


def _families(argv: List[str]) -> List[str]:
    """The families of a trace argv, in the order it passes them."""
    dirs = _paths(argv, "--consensus-dir")
    return [Path(name).name.split("_")[-2] for name in dirs]


def _paths(argv: List[str], flag: str) -> List[str]:
    """The values of ``flag`` in ``argv``, up to the next flag."""
    values, capture = [], False
    for arg in argv:
        if arg == flag:
            capture = True
            continue
        if capture and arg.startswith("--"):
            break
        if capture:
            values.append(arg)
    return values


def _judges(argv: List[str]) -> List[str]:
    return [argv[i + 1] for i, a in enumerate(argv) if a == "--judge"]


def _events(cfg: run_cycle.Config, name: str) -> List[dict]:
    lines = (cfg.cycle_dir / "status.jsonl").read_text(encoding="utf-8").splitlines()
    return [e for e in map(json.loads, filter(None, lines)) if e.get("event") == name]


def test_the_trace_reads_every_family_of_the_cycle(tmp_path):
    """l6 and z2 from earlier invocations, g5 from the current one."""
    cfg = _config(tmp_path, ["g5=model-g"])
    _harvested(cfg)
    for name in ("l6", "z2"):
        _consensus(cfg, name)
        _record_earlier(cfg, name)
    _passes(cfg, "g5", "model-g")
    _consensus(cfg, "g5")
    ran, summary = _run(cfg)
    assert _families(ran["argv_trace"]) == ["g5", "l6", "z2"]
    assert _judges(ran["argv_condition2"]) == ["g5", "l6", "z2"]
    assert summary["trace"] == {"rc": 0, "families": ["g5", "l6", "z2"]}
    assert summary["exit_code"] == run_cycle.EXIT_OK, summary["stopped"]
    trace = cfg.cycle_dir / "trace.jsonl"
    written = [json.loads(line) for line in trace.read_text("utf-8").splitlines()]
    assert sorted(row["family"] for row in written) == sorted(
        _dir(cfg, name).name for name in ("g5", "l6", "z2")
    )


def test_a_failed_family_does_not_narrow_the_recorded_trace(tmp_path):
    """The c25 shape: l6 listed again and skipped as stored, g5 failing its
    first pass, z2 recorded earlier. The trace keeps both recorded families."""
    cfg = _config(tmp_path, ["l6=model-l", "g5=model-g"])
    _harvested(cfg)
    _passes(cfg, "l6", "model-l")
    for name in ("l6", "z2"):
        _consensus(cfg, name)
        _record_earlier(cfg, name)
    before = _recorded(cfg, ["l6", "z2"])
    ran, summary = _run(cfg, fails=["g5"])
    assert _families(ran["argv_trace"]) == ["l6", "z2"]
    assert (cfg.cycle_dir / "trace.jsonl").read_bytes() == before
    assert summary["trace"] == {"rc": 0, "families": ["l6", "z2"]}
    assert _judges(ran["argv_condition2"]) == ["l6", "z2"]
    assert summary["exit_code"] == run_cycle.EXIT_JUDGES
    assert summary["stopped"] == "judge family not complete: ['g5']"


def test_no_family_judged_leaves_the_recorded_trace_as_it_was(tmp_path):
    """Every family of the invocation fails: no trace is dispatched, and the
    record is not touched."""
    cfg = _config(tmp_path, ["g5=model-g"])
    _harvested(cfg)
    for name in ("l6", "z2"):
        _consensus(cfg, name)
        _record_earlier(cfg, name)
    before = _recorded(cfg, ["l6", "z2"])
    ran, summary = _run(cfg, fails=["g5"])
    assert "trace" not in ran["steps"]
    assert (cfg.cycle_dir / "trace.jsonl").read_bytes() == before
    assert summary["exit_code"] == run_cycle.EXIT_JUDGES


def test_an_incomplete_earlier_consensus_is_left_out_and_named(tmp_path):
    cfg = _config(tmp_path, ["g5=model-g"])
    _harvested(cfg)
    for name in ("l6", "z2"):
        _consensus(cfg, name)
        _record_earlier(cfg, name)
    _passes(cfg, "g5", "model-g")
    _consensus(cfg, "g5")
    (_dir(cfg, "l6") / f"{PANEL[0]}.json").unlink()
    ran, summary = _run(cfg)
    assert _families(ran["argv_trace"]) == ["g5", "z2"]
    named = _events(cfg, "condition2_earlier_families")
    assert named[-1]["counted"] == ["z2"]
    assert "incomplete" in named[-1]["left_out"]["l6"]
    assert summary["exit_code"] == run_cycle.EXIT_OK, summary["stopped"]


def test_a_narrower_trace_never_replaces_a_wider_record(tmp_path):
    """The record names l6 and z2. z2's consensus is no longer complete, so
    the invocation's trace (g5 and l6) lacks z2: the record stays, the
    narrower trace goes beside it, and the cycle stops there."""
    cfg = _config(tmp_path, ["g5=model-g"])
    _harvested(cfg)
    for name in ("l6", "z2", "g5"):
        _consensus(cfg, name)
    _passes(cfg, "g5", "model-g")
    _record_earlier(cfg, "l6")
    _record_earlier(cfg, "z2")
    before = _recorded(cfg, ["l6", "z2"])
    (_dir(cfg, "z2") / f"{PANEL[0]}.json").unlink()
    ran, summary = _run(cfg)
    assert (cfg.cycle_dir / "trace.jsonl").read_bytes() == before
    side = cfg.cycle_dir / "trace.g5+l6.jsonl"
    rows = [json.loads(line) for line in side.read_text("utf-8").splitlines()]
    assert sorted(row["family"] for row in rows) == sorted(
        _dir(cfg, name).name for name in ("g5", "l6")
    )
    assert summary["trace"] == {"rc": trace_items.EXIT_HELD, "families": ["g5", "l6"]}
    assert summary["exit_code"] == run_cycle.EXIT_STOPPED
    assert summary["stopped"].startswith("trace held the cycle")
    assert "condition2" not in ran["steps"]


def test_a_standalone_replay_keeps_rc_0_and_still_writes_beside(tmp_path):
    """Without ``--refuse-holds`` the same narrower trace is written beside
    the record, and the diagnostic replay still exits 0."""
    cfg = _config(tmp_path, ["g5=model-g"])
    _harvested(cfg)
    for name in ("l6", "z2", "g5"):
        _consensus(cfg, name)
    before = _recorded(cfg, ["l6", "z2"])
    rc = trace_items.main(
        [
            "--states-dir",
            str(cfg.states_dir),
            "--consensus-dir",
            str(_dir(cfg, "g5")),
            "--out",
            str(cfg.cycle_dir / "trace.jsonl"),
        ]
    )
    assert rc == 0
    assert (cfg.cycle_dir / "trace.jsonl").read_bytes() == before
    assert (cfg.cycle_dir / "trace.g5.jsonl").is_file()


def test_a_wider_trace_replaces_a_narrower_record(tmp_path):
    out = tmp_path / "trace.jsonl"
    out.write_text(json.dumps({"family": "d_z2"}) + "\n", encoding="utf-8")
    assert trace_items.keep_wider_trace(out, ["d_l6", "d_z2"]) == (out, [])
    absent = tmp_path / "absent.jsonl"
    assert trace_items.keep_wider_trace(absent, ["d_l6"]) == (absent, [])


def test_the_beside_file_is_named_by_the_families():
    """Consensus directories of one cycle share a long head. Two sizes of one
    family keep the full directory names: they would read alike."""
    cycle = "judge_panel_3375_c25_"
    record = [cycle + "l6_cons6", cycle + "z2_cons6"]
    assert trace_items._side_name(record, [cycle + "g5_cons6"]) == "g5"
    assert (
        trace_items._side_name(record, [cycle + "l6_cons6", cycle + "g5_cons6"])
        == "g5+l6"
    )
    same_family = [cycle + "l6_cons3", cycle + "l6_cons6"]
    assert trace_items._side_name(record, same_family) == "+".join(same_family)
    # A record of another cycle: its tag is not a shared head, it stays.
    other = ["judge_panel_3375_c24_l6_cons6"]
    assert trace_items._side_name(other, [cycle + "g5_cons6"]) == "c25_g5"


def test_the_trace_step_asks_the_tracer_to_refuse_holds(tmp_path):
    cfg = _config(tmp_path, ["g5=model-g"])
    step = run_cycle.trace_step(cfg, cfg.judges)
    assert step.argv[-1] == "--refuse-holds"


def test_the_plan_carries_the_earlier_families_in_the_trace(tmp_path):
    cfg = _config(tmp_path, ["g5=model-g"])
    _harvested(cfg)
    for name in ("l6", "z2"):
        _consensus(cfg, name)
        _record_earlier(cfg, name)
    step = next(s for s in run_cycle.plan(cfg) if s.name == "trace")
    assert _families(step.argv) == ["g5", "l6", "z2"]
    assert step.argv[-1] == "--refuse-holds"
