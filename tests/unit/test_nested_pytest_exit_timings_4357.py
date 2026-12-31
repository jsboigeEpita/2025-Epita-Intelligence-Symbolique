# -*- coding: utf-8 -*-
"""#4357 — the exit path is timed in two parts: the walk and the stop.

The walk over the processes reads the whole process table, twice: that is
machine work, and what it costs depends on how busy the seat is. Measured
2026-12-30: 48 s under the load of a sweep, 1.5 s for one listing at rest.
The stop that follows — the kill and the wait for the processes to be gone —
is the caller's own part.

The witness of the exit (``tests/integration/workers/
test_worker_exit_watchdog_2538.py``) bounded the whole call, and went red
under a load it did not cause: it measured the seat, not the tree. The
repair is not a shorter bound but two numbers where there was one: the walk
apart from the stop and the drain, both reported.

These witnesses pin the carrier and the report. The stop is measured here,
on a process the walk really found, and the drain is checked: the process is
gone when the report says so.
"""

from __future__ import annotations

import os
import re
import signal
import subprocess
import sys
from typing import Any

import pytest

from tests import nested_pytest

# ``tests/nested_pytest.py`` is untyped — the module predates the
# annotations. The aliases keep the calls to it out of mypy's reach, without
# weakening this file.
_left_behind: Any = nested_pytest._left_behind
_timings: Any = nested_pytest._timings

# Starts a sleeper, prints its id and exits. The sleeper keeps this process's
# id as its parent id, and on Windows the walk finds it below the dead
# parent — the shape #2662 describes.
_STARTS_A_SLEEPER = (
    "import subprocess, sys; "
    "sleeper = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)'], "
    "stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL); "
    "print(sleeper.pid, flush=True)"
)


def _orphan() -> tuple[subprocess.Popen[str], int]:
    """A process that started a sleeper and exited, and the sleeper's id."""
    parent = subprocess.Popen(
        [sys.executable, "-c", _STARTS_A_SLEEPER], stdout=subprocess.PIPE, text=True
    )
    assert parent.stdout is not None
    sleeper = int(parent.stdout.readline())
    parent.wait()
    parent.stdout.close()
    return parent, sleeper


def _alive(pid: int) -> bool:
    if os.name == "nt":
        listing = subprocess.run(
            ["tasklist", "/FI", f"PID eq {pid}", "/NH"],
            capture_output=True,
            text=True,
            check=True,
        ).stdout
        return re.search(rf"\b{pid}\b", listing) is not None
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def _kill(pid: int) -> None:
    if os.name == "nt":
        subprocess.run(["taskkill", "/F", "/PID", str(pid)], capture_output=True)
    else:
        try:
            os.kill(pid, getattr(signal, "SIGKILL", signal.SIGTERM))
        except ProcessLookupError:
            pass


@pytest.mark.skipif(
    os.name != "nt",
    reason="on posix an orphan is re-parented and escapes the walk",
)
def test_the_walk_and_the_stop_are_timed_apart() -> None:
    """The carrier holds both parts, and the stop really stopped the
    process the walk found."""
    parent, sleeper = _orphan()
    timings: dict[str, Any] = {}
    try:
        left = _left_behind(parent, timings)

        assert sleeper in [pid for pid, _ in left], left
        assert not _alive(sleeper), f"{sleeper} still runs"
        assert set(timings) == {"walk", "stop", "gone", "unread"}, timings
        assert timings["walk"] > 0, timings
        assert timings["stop"] >= 0, timings
        assert timings["gone"] is True, timings
        assert timings["unread"] == 0, timings
    finally:
        _kill(sleeper)


def test_the_report_names_the_two_parts_apart() -> None:
    report = _timings({"walk": 48.9, "stop": 0.4, "gone": True})

    assert "walk 48.9s" in report, report
    assert "stop and drain 0.4s" in report, report
    assert "gone: yes" in report, report


def test_a_report_without_the_parts_invents_nothing() -> None:
    assert _timings({}) == ""
    assert _timings({"walk": 1.0}) == ""
