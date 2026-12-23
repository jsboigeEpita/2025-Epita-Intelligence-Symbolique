"""Offline witnesses for incremental preservation, with a real fake child."""

import json
import sys
import time
from pathlib import Path

import pytest

from scripts.panel import pipeline_monitor, run_cycle
from tests.unit.scripts.test_panel_cycle_3374 import World


def test_invalid_monitor_configuration_does_not_lock_tag(tmp_path, monkeypatch):
    world = World(tmp_path, stage="pipeline", judges=(), max_commit_gb=1)
    monkeypatch.setattr(pipeline_monitor, "psutil", None)
    with pytest.raises(RuntimeError, match="psutil is required"):
        run_cycle.run_cycle(world.cfg, credit=world.credit, head=world.head)
    assert not (world.cfg.cycle_dir / "status.jsonl").exists()
    assert not (world.cfg.cycle_dir / "pipeline.json").exists()
    run_cycle.refuse_existing_pipeline(world.cfg)


def test_unsupported_commit_platform_does_not_lock_tag(tmp_path, monkeypatch):
    world = World(tmp_path, stage="pipeline", judges=(), max_commit_gb=1)
    monkeypatch.setattr(pipeline_monitor, "psutil", object())
    monkeypatch.setattr(
        pipeline_monitor, "os", type("Platform", (), {"name": "posix"})()
    )
    with pytest.raises(RuntimeError, match="unavailable on this platform"):
        run_cycle.run_cycle(world.cfg, credit=world.credit, head=world.head)
    assert not (world.cfg.cycle_dir / "status.jsonl").exists()
    assert not (world.cfg.cycle_dir / "pipeline.json").exists()
    run_cycle.refuse_existing_pipeline(world.cfg)


def test_interruption_preserves_pairs_and_prevents_relaunch(tmp_path, monkeypatch):
    world = World(tmp_path, stage="pipeline", judges=())
    cfg = world.cfg
    script = r"""
import json, pathlib, sys, time
root = pathlib.Path(sys.argv[-1])
cycle = pathlib.Path(sys.argv[2])
assert json.loads((cycle / 'pipeline.json').read_text())['identity']['head'] == 'a' * 40
assert any(json.loads(line)['event'] == 'pipeline_start' for line in (cycle / 'status.jsonl').read_text().splitlines())
for folder in ("state_dumps", "signatures"):
    (root / folder).mkdir(parents=True, exist_ok=True)
for doc, outcome in (("doc_a", "ok"), ("doc_b", "failed")):
    (root / "state_dumps" / ("state_full_" + doc + ".json")).write_text('{"value": 1}')
    (root / "signatures" / ("signature_" + doc + ".json")).write_text(json.dumps({"outcome": {"status": outcome}}))
(root / 'ready').write_text('yes')
time.sleep(30)
"""
    step = run_cycle.Step(
        name="pipeline",
        argv=[sys.executable, "-c", script, str(cfg.kb_root), str(cfg.cycle_dir)],
        log=cfg.logs_dir / "pipeline.log",
        paid=True,
    )
    monkeypatch.setattr(run_cycle, "pipeline_step", lambda _: step)
    original = pipeline_monitor.run_monitored
    observed = []

    def monitored(argv, harvest, csv, **kwargs):
        def interrupt_after_copy():
            harvest()
            if (Path(argv[-1]) / "ready").exists() and (
                cfg.states_dir / "state_full_doc_a.json"
            ).exists():
                observed.append(
                    json.loads((cfg.cycle_dir / "pipeline.json").read_text())
                )
                raise RuntimeError("simulated interruption")

        return original(argv, interrupt_after_copy, csv, interval=0.05, **kwargs)

    monkeypatch.setattr(pipeline_monitor, "run_monitored", monitored)
    with pytest.raises(RuntimeError, match="simulated interruption"):
        run_cycle.run_cycle(cfg, credit=world.credit, head=world.head)
    assert observed[0]["rc"] is None and observed[0]["identity"]["head"] == "a" * 40
    events = [
        json.loads(line)
        for line in (cfg.cycle_dir / "status.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()
    ]
    assert (
        next(item for item in events if item["event"] == "pipeline_start")["identity"]
        == observed[0]["identity"]
    )
    assert (cfg.signatures_dir / "signature_doc_a.json").is_file()
    assert not (cfg.signatures_dir / "signature_doc_b.json").exists()
    with pytest.raises(ValueError, match="already started"):
        run_cycle.run_cycle(cfg, credit=world.credit, head=world.head)


def test_final_count_never_overwrites_preserved_pair(tmp_path):
    world = World(tmp_path, stage="pipeline", judges=())
    started = time.time() - 1
    world.write_kb("doc_a")
    assert run_cycle.harvest_finished(world.cfg, ["doc_a"], started) == ["doc_a"]
    source = world.cfg.kb_root / "state_dumps" / "state_full_doc_a.json"
    source.write_text('{"changed": true}', encoding="utf-8")
    report = run_cycle.harvest(world.cfg, ["doc_a", "doc_b"], started)
    assert report == {"copied": ["doc_a"], "missing": ["doc_b"], "stale": []}
    assert (
        json.loads((world.cfg.states_dir / "state_full_doc_a.json").read_text()) == {}
    )


def test_start_event_alone_blocks_relaunch(tmp_path):
    world = World(tmp_path, stage="pipeline", judges=())
    world.cfg.cycle_dir.mkdir(parents=True)
    (world.cfg.cycle_dir / "status.jsonl").write_text(
        '{"event":"pipeline_start"}\n', encoding="utf-8"
    )
    with pytest.raises(ValueError, match="already started"):
        world.run()
    assert not world.calls
