"""#3892 — condition 2 reads every family the cycle judged, not only the
current invocation's.

Measured on c23a and c23b (R1268): z2 was judged in its own ``--stage
judges`` invocation after l6. ``condition2_step`` passed ``--judge z2`` alone,
the real command held the one-family reading and the cycle stopped, and the
z2-only reading overwrote the cycle's l6 record.

Witnessed here, synthetic and hermetic (one opaque label, no corpus, no key,
no network), with the REAL condition2 dispatched in-process:

- a family whose consensus an earlier invocation recorded green is read with
  the current one, and the cycle finishes on a two-family reading;
- the control: the same directories on disk, no recorded event, and the
  counter reads one family and stops the cycle. A directory alone does not
  make a family: a graft tag ``<tag>_g`` judged by ``l6`` writes the names a
  family ``g_l6`` of ``<tag>`` would;
- an earlier family whose consensus is no longer complete is left out, and
  the cycle's status line names it;
- a reading never replaces a recorded one that names a family it lacks.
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
from scripts.panel import condition2  # noqa: E402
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
    """A cycle whose current invocation judges z2 alone, in a new series."""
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
        judges=[run_cycle.parse_judge("z2=model-z")],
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
    """z2's passes complete and both families' consensuses on disk; the
    states harvested. The consensus stage reads them and pays nothing."""
    judge = cfg.judges[0]
    for number in range(1, cfg.passes + 1):
        out_dir = cfg.pass_dir(judge, number)
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "META.json").write_text("{}", encoding="utf-8")
        for doc in PANEL:
            (out_dir / f"{doc}.json").write_text(
                json.dumps({"opaque_id": doc, "status_code": 200}), encoding="utf-8"
            )
    for name, family in (("z2", "deepseek"), ("l6", "openai-judge")):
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
    ran: Dict[str, List[str]] = {"steps": [], "argv": []}

    def runner(step: run_cycle.Step) -> int:
        ran["steps"].append(step.name)
        if step.name != "condition2":
            return 0
        ran["argv"] = list(step.argv)
        return condition2.main(step.argv[2:])

    summary = run_cycle.run_cycle(
        cfg, runner=runner, credit=lambda: dict(CREDIT), head=lambda: dict(HEAD)
    )
    return ran, summary


def _judges(argv: List[str]) -> List[str]:
    return [argv[i + 1] for i, a in enumerate(argv) if a == "--judge"]


def _events(cfg: run_cycle.Config, name: str) -> List[dict]:
    lines = (cfg.cycle_dir / "status.jsonl").read_text(encoding="utf-8").splitlines()
    return [e for e in map(json.loads, filter(None, lines)) if e.get("event") == name]


def test_an_earlier_family_is_read_with_the_current_one(tmp_path):
    cfg = _config(tmp_path)
    _world(cfg)
    _record_earlier(cfg)
    ran, summary = _run(cfg)
    assert _judges(ran["argv"]) == ["z2", "l6"]
    assert summary["exit_code"] == run_cycle.EXIT_OK, summary["stopped"]
    assert summary["condition2"] == {"rc": 0, "families": ["z2", "l6"]}
    reading = json.loads((cfg.cycle_dir / "condition2.json").read_text("utf-8"))
    assert set(reading["families"]) == {"z2", "l6"}
    assert reading["provenance"]["holds"] == []


def test_the_plan_carries_the_earlier_family(tmp_path):
    cfg = _config(tmp_path)
    _world(cfg)
    _record_earlier(cfg)
    step = next(s for s in run_cycle.plan(cfg) if s.name == "condition2")
    assert _judges(step.argv) == ["z2", "l6"]


def test_without_the_recorded_event_the_directory_alone_counts_nothing(tmp_path):
    """The control, and the graft case: l6's consensus sits on disk, no
    invocation of this cycle recorded it, and the counter reads one family —
    the z2-only reading c23a recorded."""
    cfg = _config(tmp_path)
    _world(cfg)
    ran, summary = _run(cfg)
    assert _judges(ran["argv"]) == ["z2"]
    assert summary["condition2"]["families"] == ["z2"]
    reading = json.loads((cfg.cycle_dir / "condition2.json").read_text("utf-8"))
    assert set(reading["families"]) == {"z2"}


def test_an_incomplete_earlier_consensus_is_left_out_and_named(tmp_path):
    cfg = _config(tmp_path)
    _world(cfg)
    _record_earlier(cfg)
    l6 = cfg.results_root / f"judge_panel_3375_{cfg.tag}_l6_cons{cfg.passes}"
    (l6 / f"{PANEL[0]}.json").unlink()
    ran, summary = _run(cfg)
    assert _judges(ran["argv"]) == ["z2"]
    named = _events(cfg, "condition2_earlier_families")
    assert named and named[-1]["counted"] == []
    assert "l6" in named[-1]["left_out"]
    assert "incomplete" in named[-1]["left_out"]["l6"]


def test_a_family_the_current_invocation_names_never_comes_from_an_earlier_one(
    tmp_path,
):
    cfg = _config(tmp_path)
    _world(cfg)
    _record_earlier(cfg, name="z2")
    counted, left_out = run_cycle.earlier_families(cfg, ["z2"], PANEL)
    assert counted == [] and left_out == {}


def test_a_narrower_reading_never_replaces_a_wider_record(tmp_path):
    """The z2-only reading of c23a/c23b overwrote the cycle's l6 record. The
    record stays, the narrower reading goes beside it, and a hold stops the
    runner."""
    cfg = _config(tmp_path)
    _world(cfg)
    cfg.cycle_dir.mkdir(parents=True, exist_ok=True)
    recorded = {"families": {"l6": {}, "z2": {}}, "verdict": "new_series"}
    out = cfg.cycle_dir / "condition2.json"
    out.write_text(json.dumps(recorded), encoding="utf-8")
    argv = [
        "--tag",
        cfg.tag,
        "--passes",
        str(cfg.passes),
        "--results-root",
        str(cfg.results_root),
        "--cycle-dir",
        str(cfg.cycle_dir),
        "--panel-file",
        str(cfg.panel_file),
        "--judge",
        "z2",
        "--new-series",
        "--refuse-holds",
    ]
    assert condition2.main(argv) == condition2.EXIT_HELD
    assert json.loads(out.read_text(encoding="utf-8")) == recorded
    side = json.loads((cfg.cycle_dir / "condition2.z2.json").read_text("utf-8"))
    assert set(side["families"]) == {"z2"}
    assert side["provenance"]["official"] is False
    assert any("['l6']" in hold for hold in side["provenance"]["holds"])


def test_a_wider_reading_replaces_a_narrower_record(tmp_path):
    out = tmp_path / "condition2.json"
    out.write_text(json.dumps({"families": {"z2": {}}}), encoding="utf-8")
    result = {"families": {"z2": {}, "l6": {}}, "provenance": {"holds": []}}
    assert condition2.keep_wider_reading(out, result) == out
    assert result["provenance"]["holds"] == []
