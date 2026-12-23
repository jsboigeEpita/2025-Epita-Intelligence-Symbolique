import csv
import json
import os
import subprocess
import sys
import time
from types import SimpleNamespace

import pytest

from scripts.panel import pipeline_monitor as monitor


class FakeProcess:
    pid = 123456

    def __init__(self, polls=None):
        self.polls = iter(polls or [None] * 100)
        self.code = None

    def poll(self):
        if self.code is None:
            self.code = next(self.polls)
        return self.code

    def wait(self, timeout=None):
        if self.code is None:
            raise subprocess.TimeoutExpired("fake", timeout)
        return self.code

    def kill(self):
        self.code = -9

    def terminate(self):
        self.code = -15


def test_without_psutil_only_unlimited_monitoring_is_allowed(monkeypatch, tmp_path):
    monkeypatch.setattr(monitor, "psutil", None)
    process = FakeProcess([None, 0])
    monkeypatch.setattr(monitor.subprocess, "Popen", lambda *a, **k: process)
    result = monitor.run_monitored(
        ["fake"], lambda: None, tmp_path / "memory.csv", sleep=lambda _: None
    )
    assert result.returncode == 0
    with (tmp_path / "memory.csv").open(newline="") as stream:
        rows = list(csv.reader(stream))
    assert rows[1][1:] == ["", "", ""]
    with pytest.raises(RuntimeError, match="psutil is required"):
        monitor.run_monitored(
            ["fake"], lambda: None, tmp_path / "memory.csv", max_commit_gb=1
        )


def test_disappearing_child_is_not_an_unavailable_tree(monkeypatch, tmp_path):
    psutil = pytest.importorskip("psutil")
    root = SimpleNamespace(
        children=lambda **kwargs: [
            SimpleNamespace(
                memory_info=lambda: (_ for _ in ()).throw(psutil.NoSuchProcess(2))
            )
        ],
        memory_info=lambda: SimpleNamespace(rss=123, pagefile=456),
    )
    monkeypatch.setattr(psutil, "Process", lambda pid: root)
    process = FakeProcess([None, 7])
    monkeypatch.setattr(monitor.subprocess, "Popen", lambda *a, **k: process)
    sample = monitor.read_memory(process.pid)
    assert sample.resident == 123
    if os.name == "nt":
        assert sample.commit == 456
        result = monitor.run_monitored(
            ["fake"],
            lambda: None,
            tmp_path / "memory.csv",
            max_commit_gb=1,
            sleep=lambda _: None,
        )
        assert result.returncode == 7 and not result.monitored_stop


def test_root_gone_returns_real_process_exit_code(tmp_path):
    calls = []

    def reader(pid):
        calls.append(pid)
        raise monitor.RootGone()

    result = monitor.run_monitored(
        [sys.executable, "-c", "import time; time.sleep(.15); raise SystemExit(7)"],
        lambda: None,
        tmp_path / "memory.csv",
        max_commit_gb=1,
        reader=reader,
        interval=0.02,
    )
    assert calls and result.returncode == 7 and not result.monitored_stop


def test_root_disappearance_and_access_denied_are_distinct(monkeypatch):
    psutil = pytest.importorskip("psutil")

    def fail(error):
        def process(pid):
            raise error(pid)

        return process

    monkeypatch.setattr(psutil, "Process", fail(psutil.NoSuchProcess))
    with pytest.raises(monitor.RootGone):
        monitor.read_memory(123)
    monkeypatch.setattr(psutil, "Process", fail(psutil.AccessDenied))
    assert monitor.read_memory(123).commit is None


class Clock:
    def __init__(self):
        self.now = 0

    def sleep(self, seconds):
        self.now += seconds

    def monotonic(self):
        return self.now


def test_floor_requires_two_low_readings_one_minute_apart(monkeypatch, tmp_path):
    process = FakeProcess()
    monkeypatch.setattr(monitor.subprocess, "Popen", lambda *a, **k: process)
    stops = []
    monkeypatch.setattr(monitor, "stop_tree", lambda p: stops.append(p))
    clock = Clock()
    samples = iter([1, 1, 3, 1, 1, 1])
    calls = []
    result = monitor.run_monitored(
        ["fake"],
        lambda: calls.append(clock.now),
        tmp_path / "memory.csv",
        min_available_gb=2,
        interval=30,
        reader=lambda pid: monitor.Memory(0, 0, next(samples) * 1_000_000_000),
        monotonic=clock.monotonic,
        sleep=clock.sleep,
    )
    assert result.monitored_stop and result.stop_reason == "min_available_gb"
    assert clock.now == 150 and stops == [process]
    assert len(calls) == 7
    with (tmp_path / "memory.csv").open(newline="") as f:
        rows = list(csv.reader(f))
    assert rows[0] == ["time", "commit", "resident", "available"]
    assert len(rows) == 7


def test_commit_stop_and_missing_measurement(monkeypatch, tmp_path):
    process = FakeProcess()
    monkeypatch.setattr(monitor.subprocess, "Popen", lambda *a, **k: process)
    stops = []
    monkeypatch.setattr(monitor, "stop_tree", lambda p: stops.append(p))
    result = monitor.run_monitored(
        ["fake"],
        lambda: None,
        tmp_path / "log.csv",
        max_commit_gb=1,
        reader=lambda pid: monitor.Memory(1_000_000_001, 1, 1),
    )
    assert result.stop_reason == "max_commit_gb" and stops == [process]
    with pytest.raises(RuntimeError, match="commit measurement unavailable"):
        monitor.run_monitored(
            ["fake"],
            lambda: None,
            tmp_path / "log.csv",
            max_commit_gb=1,
            reader=lambda pid: monitor.Memory(None, 1, 1),
        )
    assert len(stops) == 2


def test_normal_failure_is_not_monitored_stop(monkeypatch, tmp_path):
    process = FakeProcess([None, 7])
    monkeypatch.setattr(monitor.subprocess, "Popen", lambda *a, **k: process)
    result = monitor.run_monitored(
        ["fake"],
        lambda: None,
        tmp_path / "log.csv",
        reader=lambda pid: monitor.Memory(1, 1, 1),
        sleep=lambda _: None,
    )
    assert result.returncode == 7 and not result.monitored_stop


def test_reader_failure_harvests_after_child_finishes(monkeypatch, tmp_path):
    process = FakeProcess()
    monkeypatch.setattr(monitor.subprocess, "Popen", lambda *a, **k: process)
    stops = []
    monkeypatch.setattr(monitor, "stop_tree", lambda p: stops.append(p))
    produced = tmp_path / "finished"
    harvested = []

    def reader(pid):
        produced.write_text("complete", encoding="utf-8")
        process.code = 0
        raise OSError("memory reader failed")

    def harvest():
        if produced.exists():
            harvested.append(produced.read_text(encoding="utf-8"))

    with pytest.raises(OSError, match="memory reader failed"):
        monitor.run_monitored(["fake"], harvest, tmp_path / "log.csv", reader=reader)
    assert harvested == ["complete"] and stops == [process]


def test_callback_failure_cleans_up(monkeypatch, tmp_path):
    process = FakeProcess()
    monkeypatch.setattr(monitor.subprocess, "Popen", lambda *a, **k: process)
    stops = []
    monkeypatch.setattr(monitor, "stop_tree", lambda p: stops.append(p))

    def broken():
        raise ValueError("harvest failed")

    with pytest.raises(ValueError, match="harvest failed"):
        monitor.run_monitored(["fake"], broken, tmp_path / "log.csv")
    assert stops == [process]


@pytest.mark.parametrize("platform", ["nt", "posix"])
def test_stop_tree_requests_child_and_root_termination(monkeypatch, platform):
    process = FakeProcess()
    child = FakeProcess()
    signals = []
    monkeypatch.setattr(monitor, "signal", SimpleNamespace(SIGTERM=15, SIGKILL=9))
    monkeypatch.setattr(
        monitor,
        "os",
        SimpleNamespace(name=platform, killpg=lambda *a: signals.append(a)),
    )
    monkeypatch.setattr(
        monitor,
        "psutil",
        SimpleNamespace(
            Error=OSError,
            Process=lambda pid: SimpleNamespace(children=lambda **k: [child]),
        ),
    )
    monitor.stop_tree(process, grace=0)
    assert child.code == -9
    if platform == "nt":
        assert process.code == -15
    else:
        assert [sig for _, sig in signals] == [
            monitor.signal.SIGTERM,
            monitor.signal.SIGKILL,
        ]
        assert process.code == -9


@pytest.mark.skipif(os.name != "nt", reason="Windows process tree witness")
def test_real_windows_tree_stop_and_step_io(tmp_path):
    psutil = pytest.importorskip("psutil")
    ready = tmp_path / "ready.json"
    command_log = tmp_path / "logs" / "pipeline.log"
    env = dict(os.environ, MONITOR_TEST_VALUE="step-environment")
    script = """
import json, os, pathlib, subprocess, sys, time
child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)'])
print('stdout-marker', flush=True)
print('stderr-marker', file=sys.stderr, flush=True)
path = pathlib.Path(sys.argv[1])
tmp = path.with_suffix('.tmp')
tmp.write_text(json.dumps({'pid': child.pid, 'cwd': os.getcwd(),
                           'env': os.environ['MONITOR_TEST_VALUE']}))
tmp.replace(path)
time.sleep(120)
"""
    found = {}
    deadline = time.monotonic() + 20

    def harvest():
        if ready.exists() and not found.get("child"):
            data = json.loads(ready.read_text())
            found.update(data)
            found["child"] = psutil.Process(data["pid"])
        if time.monotonic() > deadline:
            raise TimeoutError("child did not become ready")

    def reader(pid):
        found.setdefault("root", psutil.Process(pid))
        return monitor.Memory(2_000_000_000 if found.get("child") else 0, 0, 1)

    try:
        result = monitor.run_monitored(
            [sys.executable, "-c", script, str(ready)],
            harvest,
            tmp_path / "memory.csv",
            cwd=tmp_path,
            env=env,
            command_log=command_log,
            interval=0.05,
            reader=reader,
            max_commit_gb=1,
        )
        assert result.stop_reason == "max_commit_gb"
        assert os.path.samefile(found["cwd"], tmp_path)
        assert found["env"] == "step-environment"
        assert "stdout-marker" in command_log.read_text()
        assert "stderr-marker" in command_log.read_text()
        gone, alive = psutil.wait_procs([found["root"], found["child"]], timeout=10)
        assert len(gone) == 2 and not alive
    finally:
        for key in ("child", "root"):
            proc = found.get(key)
            if proc is not None:
                try:
                    proc.kill()
                except psutil.Error:
                    pass
