"""#4111 slice 2: one pipeline writer per knowledge base, and a resumed draw.

Two sets of witnesses, both offline:

- the writer lock, with real processes: the batch runner holds the lock of its
  knowledge base while it lives, a second writer is refused before its first
  write, and a writer that dies (with or without a surviving child) leaves the
  lock free;
- ``--stage pipeline --resume``, with a fake pipeline command run by the real
  monitor: only the documents the cycle does not hold are run, in the same
  draw, and any change to the draw's identity refuses.
"""

from __future__ import annotations

import dataclasses
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

import tests.unit.scripts.test_panel_cycle_3374 as world_module
from scripts.dataset import writer_lock
from scripts.panel import pipeline_arms, pipeline_monitor, run_cycle

REPO_ROOT = Path(__file__).resolve().parents[3]
DOCS = ("doc_a", "doc_b", "doc_c", "doc_d")
DEADLINE = 90.0

# The real batch runner, its corpus and its analysis replaced by synthetic ones.
# ``pause`` names where it stops until ``<label>.go`` appears: inside the
# analysis, or between the state's write and the signature's write.
WRITER = r"""
import json, os, pathlib, subprocess, sys, time, types
import dotenv
from scripts.dataset import run_corpus_batch as batch

kb, barrier = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
label, pause = sys.argv[3], sys.argv[4]
batch.DEFAULT_KB = kb
# #4214 — no Java start: the pipeline here is a double.
batch._java_starts = lambda: True
dotenv.load_dotenv = lambda *a, **k: None
os.environ['TEXT_CONFIG_PASSPHRASE'] = 'synthetic-only'
crypto = types.ModuleType('argumentation_analysis.core.utils.crypto_utils')
crypto.derive_encryption_key = lambda _: b'synthetic'
sys.modules[crypto.__name__] = crypto
io = types.ModuleType('argumentation_analysis.core.io_manager')
io.load_extract_definitions = lambda **kwargs: [{}]
sys.modules[io.__name__] = io
document = {'full_text': 'synthetic', 'source_name': 'synthetic',
            'opaque_id': 'doc_a', 'source_opaque_id': 'src', 'metadata': {}}
batch.expand_corpus = lambda *args: ([document], [], 0)
batch.provenance_block = lambda **kwargs: {}
batch.environment_manifest = lambda: {}
batch.render_environment_stamp = lambda _: 'fake environment'
batch.projection_from_state = lambda _: {}

CHILD = '''
import pathlib, sys, time
beat, stop = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
end = time.monotonic() + 60
while not stop.exists() and time.monotonic() < end:
    beat.write_text(str(time.monotonic_ns()))
    time.sleep(0.1)
'''

def wait(stage):
    if pause != stage:
        return
    (barrier / (label + '.paused')).write_text('paused')
    deadline = time.monotonic() + 90
    while not (barrier / (label + '.go')).exists():
        if time.monotonic() > deadline:
            raise TimeoutError(label)
        time.sleep(0.05)

original = batch._run_single

async def fake_pipeline(text, **kwargs):
    if pause == 'child':
        # close_fds=False hands the child every inheritable handle: the lock's
        # must not be one of them.
        subprocess.Popen(
            [sys.executable, '-c', CHILD, str(barrier / 'beat'), str(barrier / 'stop')],
            close_fds=False, stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        (barrier / (label + '.paused')).write_text('paused')
        time.sleep(90)
    wait('analysis')
    return {'state_snapshot': {'producer': label}}

def sanitize(state):
    wait('signature')
    return state

async def fake_run(**kwargs):
    return await original(**kwargs, pipeline_fn=fake_pipeline, sanitize_fn=sanitize)

batch._run_single = fake_run
sys.exit(batch.main([]))
"""

# A pipeline command: the states and signatures of the panel it is given, in
# order. The control directory says where it stops.
FAKE_PIPELINE = r"""
import json, pathlib, sys, time
argv = sys.argv
panel = pathlib.Path(argv[argv.index('--panel-file') + 1]).read_text(encoding='utf-8').split()
root = pathlib.Path(argv[argv.index('--run-output-root') + 1])
control = pathlib.Path(argv[argv.index('--control') + 1])
with (control / 'calls.txt').open('a', encoding='utf-8') as calls:
    calls.write(' '.join(panel) + '\n')

def setting(name):
    path = control / name
    return path.read_text(encoding='utf-8').split() if path.exists() else []

hold, die, failed = setting('hold_after'), setting('die_after'), setting('failed')
for folder in ('state_dumps', 'signatures'):
    (root / folder).mkdir(parents=True, exist_ok=True)
for number, doc in enumerate(panel, 1):
    status = 'failed' if doc in failed else 'ok'
    (root / 'state_dumps' / ('state_full_' + doc + '.json')).write_text('{}', encoding='utf-8')
    (root / 'signatures' / ('signature_' + doc + '.json')).write_text(
        json.dumps({'outcome': {'status': status}}), encoding='utf-8')
    if hold and number == int(hold[0]):
        (control / 'ready').write_text('ready', encoding='utf-8')
        time.sleep(90)
    if die and number == int(die[0]):
        sys.exit(3)
code = 1 if any(doc in failed for doc in panel) else 0
print('Verdict: ' + ('FAIL (1 document(s) failed)' if code else 'PASS (0 documents failed)'))
sys.exit(code)
"""


class Interrupted(Exception):
    """The invocation dies while its pipeline runs."""


def until(condition, what: str, process: subprocess.Popen | None = None) -> None:
    deadline = time.monotonic() + DEADLINE
    while not condition():
        if process is not None and process.poll() is not None:
            raise AssertionError(f"{what}: the process ended ({process.returncode})")
        if time.monotonic() > deadline:
            raise AssertionError(f"{what}: not reached in {DEADLINE:.0f} s")
        time.sleep(0.05)


class Writers:
    """Real batch-runner processes on one knowledge base."""

    def __init__(self, tmp_path: Path, kb: Path):
        self.kb = kb
        self.barrier = tmp_path / "barrier"
        self.barrier.mkdir()
        self.script = tmp_path / "writer.py"
        self.script.write_text(WRITER, encoding="utf-8")
        self.processes: list = []
        self.logs: dict = {}

    def start(self, label: str, pause: str) -> subprocess.Popen:
        env = dict(os.environ)
        env["PYTHONPATH"] = str(REPO_ROOT) + os.pathsep + env.get("PYTHONPATH", "")
        self.logs[label] = self.barrier / f"{label}.log"
        with self.logs[label].open("w", encoding="utf-8") as log:
            process = subprocess.Popen(
                [
                    sys.executable,
                    str(self.script),
                    str(self.kb),
                    str(self.barrier),
                    label,
                    pause,
                ],
                cwd=REPO_ROOT,
                env=env,
                stdout=log,
                stderr=subprocess.STDOUT,
            )
        self.processes.append(process)
        return process

    def paused(self, label: str) -> bool:
        return (self.barrier / f"{label}.paused").exists()

    def release(self, label: str) -> None:
        (self.barrier / f"{label}.go").write_text("go", encoding="utf-8")

    def close(self) -> None:
        (self.barrier / "stop").write_text("stop", encoding="utf-8")
        for process in self.processes:
            if process.poll() is None:
                process.kill()
                process.wait(timeout=30)


class Draw:
    """A cycle whose pipeline is a fake command run by the real monitor."""

    def __init__(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
        monkeypatch.setattr(world_module, "PANEL", DOCS)
        self.world = world_module.World(tmp_path, stage="pipeline", judges=())
        self.cfg = self.world.cfg
        self.control = tmp_path / "control"
        self.control.mkdir()
        script = tmp_path / "fake_pipeline.py"
        script.write_text(FAKE_PIPELINE, encoding="utf-8")
        control = str(self.control)
        monkeypatch.setattr(
            run_cycle,
            "pipeline_step",
            lambda cfg: run_cycle.Step(
                name="pipeline",
                argv=[
                    sys.executable,
                    "-I",
                    str(script),
                    "--panel-file",
                    str(cfg.panel_file),
                    "--control",
                    control,
                ],
                log=cfg.logs_dir / "pipeline.log",
                paid=True,
            ),
        )
        self.monkeypatch = monkeypatch
        self.monitor = pipeline_monitor.run_monitored

    def set(self, name: str, value: str) -> None:
        (self.control / name).write_text(value, encoding="utf-8")

    def clear(self) -> None:
        for name in ("hold_after", "die_after", "failed", "ready"):
            (self.control / name).unlink(missing_ok=True)

    def calls(self) -> list:
        return (self.control / "calls.txt").read_text(encoding="utf-8").splitlines()

    def run(self, resume: bool = False) -> dict:
        cfg = dataclasses.replace(self.cfg, resume=resume, arms=self._declared_arms())
        return run_cycle.run_cycle(cfg, credit=self.world.credit, head=self.world.head)

    def _declared_arms(self) -> tuple:
        """#4379 — the seat holds the cut in blocks: a switch that differs
        from its default is declared, with its reason, or the runner stops
        the cycle before its first call. The declaration follows the value
        the seat holds now: this test changes it to prove that a changed
        draw is not resumed."""
        value = os.environ.get("ARGUMENTATION_UNIT_CUT")
        if value is None:
            return ()
        return (
            pipeline_arms.Arm(
                "ARGUMENTATION_UNIT_CUT",
                value,
                "the fake pipeline of this test draws its documents by blocks",
            ),
        )

    def cut_after(self, documents: int) -> None:
        """Run until the fake holds after ``documents``, then die with it."""
        self.set("hold_after", str(documents))
        original = self.monitor

        def interrupted(argv, harvest, csv, **kwargs):
            def watch():
                ready = (self.control / "ready").exists()
                harvest()
                if ready:
                    raise Interrupted()

            return original(argv, watch, csv, interval=0.05, **kwargs)

        self.monkeypatch.setattr(pipeline_monitor, "run_monitored", interrupted)
        with pytest.raises(Interrupted):
            self.run()
        self.monkeypatch.setattr(pipeline_monitor, "run_monitored", original)
        self.clear()

    def record(self) -> dict:
        path = self.cfg.cycle_dir / "pipeline.json"
        return json.loads(path.read_text(encoding="utf-8"))

    def held(self) -> list:
        return run_cycle.kept_documents(self.cfg, DOCS)

    def signatures(self) -> list:
        return sorted(path.name for path in self.cfg.signatures_dir.iterdir())


# -- the writer lock, with real processes ------------------------------------


def _failed_draw(tmp_path: Path):
    """A cycle whose first launch produced nothing: resumable."""
    world = world_module.World(tmp_path, stage="pipeline", judges=())
    world.rc["pipeline"] = 1
    world.pipeline_writes = ()
    assert world.run()["stopped"]
    world.rc.clear()
    world.pipeline_writes = world_module.PANEL
    return world, dataclasses.replace(world.cfg, resume=True)


def _resume(world, cfg) -> dict:
    return run_cycle.run_cycle(
        cfg, runner=world.runner, credit=world.credit, head=world.head
    )


def test_a_living_writer_refuses_the_resume_and_names_its_lock(tmp_path):
    world, cfg = _failed_draw(tmp_path)
    writers = Writers(tmp_path, cfg.kb_root)
    try:
        writer = writers.start("first", "analysis")
        until(lambda: writers.paused("first"), "writer in its analysis", writer)
        summary = _resume(world, cfg)
        assert str(writer_lock.lock_path(cfg.kb_root)) in summary["stopped"]
        assert world.calls == ["pipeline"], "the refused resume launched nothing"
        assert writer.poll() is None, "the resume neither waits nor kills"
    finally:
        writers.close()


def test_a_killed_writer_lets_the_resume_through(tmp_path):
    world, cfg = _failed_draw(tmp_path)
    writers = Writers(tmp_path, cfg.kb_root)
    try:
        writer = writers.start("first", "analysis")
        until(lambda: writers.paused("first"), "writer in its analysis", writer)
        assert not writer_lock.is_free(cfg.kb_root)
        writer.kill()
        writer.wait(timeout=30)
        until(lambda: writer_lock.is_free(cfg.kb_root), "lock released")
        assert _resume(world, cfg)["stopped"] is None
        assert world.calls == ["pipeline", "pipeline"]
    finally:
        writers.close()


def test_a_surviving_child_does_not_keep_the_lock(tmp_path):
    world, cfg = _failed_draw(tmp_path)
    writers = Writers(tmp_path, cfg.kb_root)
    beat = writers.barrier / "beat"
    try:
        writer = writers.start("first", "child")
        until(
            lambda: writers.paused("first") and beat.exists() and beat.read_text(),
            "writer and its child running",
            writer,
        )
        writer.kill()
        writer.wait(timeout=30)
        until(lambda: writer_lock.is_free(cfg.kb_root), "lock released")
        assert _resume(world, cfg)["stopped"] is None
        before = beat.read_text()
        until(
            lambda: beat.read_text() not in ("", before),
            "the child is still alive after the resume",
        )
    finally:
        writers.close()


def test_the_lock_handle_is_not_inheritable(tmp_path):
    """Windows drops a dead owner's byte lock even if a child holds the handle;
    ``flock`` does not. The handle itself must not be inheritable."""
    descriptor = writer_lock._try_lock(tmp_path)
    assert descriptor is not None
    try:
        assert os.get_inheritable(descriptor) is False
    finally:
        writer_lock._unlock(descriptor)
        os.close(descriptor)


def test_a_second_writer_is_refused_before_its_first_write(tmp_path):
    """Without the lock, the harvest accepts one writer's state beside the
    other's signature."""
    kb = tmp_path / "kb"
    writers = Writers(tmp_path, kb)
    started = time.time() - 1
    try:
        # The first writer's state is on disk, its signature not yet.
        first = writers.start("first", "signature")
        until(lambda: writers.paused("first"), "first writer's state", first)
        second = writers.start("second", "signature")
        until(
            lambda: second.poll() is not None or writers.paused("second"),
            "second writer refused or writing",
        )
        writers.release("first")
        assert first.wait(timeout=DEADLINE) == 0

        cfg = world_module.World(tmp_path, stage="pipeline", judges=()).cfg
        assert run_cycle.harvest_finished(cfg, ["doc_a"], started, kb) == ["doc_a"]
        state = json.loads(
            (cfg.states_dir / "state_full_doc_a.json").read_text(encoding="utf-8")
        )
        signature = json.loads(
            (cfg.signatures_dir / "signature_doc_a.json").read_text(encoding="utf-8")
        )
        assert state["producer"] == signature["state"]["producer"] == "first"
        assert second.poll() == 1
        refusal = writers.logs["second"].read_text(encoding="utf-8", errors="replace")
        assert "another pipeline holds" in refusal
    finally:
        writers.close()


# -- the resumed draw ---------------------------------------------------------


def test_a_cut_draw_runs_only_what_it_does_not_hold(tmp_path, monkeypatch):
    draw = Draw(tmp_path, monkeypatch)
    draw.cut_after(2)
    assert draw.held() == ["doc_a", "doc_b"], "kept while the pipeline ran"
    assert draw.record()["rc"] is None

    summary = draw.run(resume=True)

    assert (summary["stopped"], summary["exit_code"]) == (None, run_cycle.EXIT_OK)
    assert draw.calls() == ["doc_a doc_b doc_c doc_d", "doc_c doc_d"]
    assert draw.held() == list(DOCS)
    record = draw.record()
    first, second = record["runs"]
    assert (first["documents"], first["stopped"]) == (
        ["doc_a", "doc_b"],
        "writer gone",
    )
    assert (second["documents"], second["rc"]) == (["doc_c", "doc_d"], 0)
    assert record["started"] == first["started"]
    assert record["harvest"] == {"copied": 4, "missing": 0, "stale": 0}
    assert "not in this sum" in record["computed_spend"]["not_in_sum"]
    assert run_cycle.pipeline_problem(record) is None
    assert "pipeline_resume" in draw.world.events()

    judged = run_cycle.run_cycle(
        dataclasses.replace(draw.cfg, stage="judges", judges=[world_module.SYNC]),
        runner=draw.world.runner,
        credit=draw.world.credit,
        head=draw.world.head,
    )
    assert judged["stopped"] is None, judged["stopped"]


def test_documents_the_dead_writer_finished_but_nobody_copied_are_kept(
    tmp_path, monkeypatch
):
    draw = Draw(tmp_path, monkeypatch)
    draw.set("hold_after", "2")

    def dies_before_copying(argv, harvest, csv, **kwargs):
        process = subprocess.Popen(argv, cwd=kwargs.get("cwd"), env=kwargs.get("env"))
        try:
            until((draw.control / "ready").exists, "two documents written", process)
        finally:
            process.kill()
            process.wait(timeout=30)
        raise Interrupted()

    monkeypatch.setattr(pipeline_monitor, "run_monitored", dies_before_copying)
    with pytest.raises(Interrupted):
        draw.run()
    monkeypatch.setattr(pipeline_monitor, "run_monitored", draw.monitor)
    draw.clear()
    assert draw.held() == []

    assert draw.run(resume=True)["stopped"] is None
    assert draw.calls()[-1] == "doc_c doc_d"
    assert draw.record()["runs"][0]["documents"] == ["doc_a", "doc_b"]


def test_a_run_that_failed_part_way_is_completed_by_the_next(tmp_path, monkeypatch):
    draw = Draw(tmp_path, monkeypatch)
    draw.set("die_after", "2")
    assert "pipeline exit 3" in draw.run()["stopped"]
    draw.clear()

    assert draw.run(resume=True)["stopped"] is None
    assert draw.calls()[-1] == "doc_c doc_d"
    record = draw.record()
    assert [run["rc"] for run in record["runs"]] == [3, 0]
    assert "not in this sum" in record["computed_spend"]["not_in_sum"]


def test_a_failed_document_is_run_again(tmp_path, monkeypatch):
    draw = Draw(tmp_path, monkeypatch)
    draw.set("failed", "doc_b")
    assert draw.run()["stopped"]
    assert draw.held() == ["doc_a", "doc_c", "doc_d"]
    draw.clear()

    assert draw.run(resume=True)["stopped"] is None
    assert draw.calls()[-1] == "doc_b"
    assert draw.held() == list(DOCS)


def test_a_draw_cut_after_its_last_document_is_closed_without_a_launch(
    tmp_path, monkeypatch
):
    draw = Draw(tmp_path, monkeypatch)
    draw.cut_after(4)

    summary = draw.run(resume=True)

    assert summary["stopped"] is None, summary["stopped"]
    assert len(draw.calls()) == 1
    record = draw.record()
    assert record["runs"][0]["documents"] == list(DOCS)
    assert run_cycle.pipeline_problem(record) is None
    again = draw.run(resume=True)
    assert "holds every panel document" in again["stopped"]
    assert len(draw.calls()) == 1


@pytest.mark.parametrize("changed", ["commit", "switch", "dirty tree"])
def test_a_changed_draw_is_not_resumed(tmp_path, monkeypatch, changed):
    monkeypatch.setenv("ARGUMENTATION_UNIT_CUT", "blocks")
    draw = Draw(tmp_path, monkeypatch)
    draw.cut_after(2)
    held = draw.signatures()
    if changed == "commit":
        draw.world.heads = [{**world_module.HEAD, "head": "c" * 40}]
        named = "head"
    elif changed == "switch":
        monkeypatch.setenv("ARGUMENTATION_UNIT_CUT", "sentences")
        named = "ARGUMENTATION_UNIT_CUT"
    else:
        draw.world.heads = [{**world_module.HEAD, "dirty": True}]
        named = "tracked files differ"

    summary = draw.run(resume=True)

    assert summary["stopped"].startswith("cannot resume: ")
    assert named in summary["stopped"]
    assert len(draw.calls()) == 1, "nothing was run"
    assert draw.signatures() == held
    assert draw.record()["rc"] is None


def test_resume_needs_a_recorded_draw_and_the_pipeline_stage(tmp_path, monkeypatch):
    draw = Draw(tmp_path, monkeypatch)
    with pytest.raises(ValueError, match="no readable pipeline record"):
        draw.run(resume=True)
    with pytest.raises(ValueError, match="--stage pipeline"):
        dataclasses.replace(draw.cfg, stage="judges", resume=True)
    step = run_cycle.plan(dataclasses.replace(draw.cfg, resume=True))[0]
    assert "<documents not yet finished>" in step.argv
    assert not (draw.control / "calls.txt").exists()
