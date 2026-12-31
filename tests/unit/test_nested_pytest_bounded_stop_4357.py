# -*- coding: utf-8 -*-
"""#4357 — the stop and the drain are bounded, whatever the process table answers.

Counter-reading of #4359 (31/12, po-2023): ``_stop_and_drain`` checks its
deadline only between two calls, but ``_alive`` runs ``tasklist`` and ``_kill``
runs ``taskkill`` without a timeout. If either command stalls, the advertised
``DRAIN`` limit cannot interrupt it, and ``run_bounded`` can hang after the
child has exited.

Second counter-reading of #4359 (31/12, 15:00Z, myia-ai-01): ``_alive`` read
only the output of ``tasklist``, with ``check=False``, so a command that failed
or printed nothing gave an empty listing — hence "gone". Measured 31/12: an
absent pid still gets a sentence and a zero code from ``tasklist``; an empty
output, or a non-zero code, is another case, and it is not read as "gone"
either.

These witnesses replace the command by a process that never answers: a real
process, and the real ``subprocess.run`` with its timeout. What is measured is
the bound, not a mock of it — a mocked ``subprocess.run`` would pass whether
the command carried a timeout or not.

The command that did not answer is killed with it: the timeout kills the
process the command started, so nothing is left running.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pytest

from tests import nested_pytest

# ``tests/nested_pytest.py`` is untyped in part — the module predates the
# annotations. The aliases keep the calls to it out of mypy's reach, without
# weakening this file.
_stop_and_drain: Any = nested_pytest._stop_and_drain
_alive: Any = nested_pytest._alive
_kill: Any = nested_pytest._kill
_run_bounded: Any = nested_pytest.run_bounded

# A command that never answers: it writes its own id, then sleeps.
_NEVER_ANSWERS = (
    "import os, sys, time; "
    "open(sys.argv[1], 'w').write(str(os.getpid())); "
    "time.sleep(20)"
)

# How long a command that never answers is given.
BUDGET = 2.0
# What a bounded stop or drain may cost. The command sleeps 20 s: a call that
# is not bounded costs that, and the witness is red instead of hanging.
CEILING = 10.0


def _stuck_argv(pid_file: Path) -> list[str]:
    """The command that never answers, and the file it writes its id to."""
    return [sys.executable, "-c", _NEVER_ANSWERS, str(pid_file)]


def _running(pid: int) -> bool:
    """Whether ``pid`` runs, read by this file's own command."""
    listing = subprocess.run(
        ["tasklist", "/FI", f"PID eq {pid}", "/NH"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    return re.search(rf"\b{pid}\b", listing) is not None


def _sleeper() -> subprocess.Popen[bytes]:
    """A process that runs, for the stop to have something to kill."""
    return subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(120)"],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def _taskkill(pid: int) -> None:
    """The kill, by this file's own command — the module's is the one under test."""
    subprocess.run(
        ["taskkill", "/F", "/T", "/PID", str(pid)], capture_output=True, check=False
    )


@pytest.mark.skipif(
    os.name != "nt",
    reason="the commands are tasklist and taskkill; on posix the module asks "
    "the kernel, which cannot be made to stall",
)
def test_a_table_that_never_answers_ends_the_drain(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The drain ends on its own deadline, and says the read did not answer."""
    monkeypatch.setattr(
        nested_pytest, "_tasklist_argv", lambda pid: _stuck_argv(tmp_path / "stuck.txt")
    )
    sleeper = _sleeper()
    try:
        started = time.monotonic()
        seconds, gone, unread = _stop_and_drain([sleeper.pid], budget=BUDGET)
        elapsed = time.monotonic() - started

        assert (
            elapsed < CEILING
        ), f"the drain took {elapsed:.1f}s for a table that never answers"
        assert seconds < CEILING, f"the drain reports {seconds:.1f}s"
        assert (
            unread >= 1
        ), f"the read was not counted as unread: {(seconds, gone, unread)}"
        assert (
            gone is False
        ), f"the drain claims the processes are gone: {(seconds, gone, unread)}"
    finally:
        _taskkill(sleeper.pid)


@pytest.mark.skipif(
    os.name != "nt",
    reason="the commands are tasklist and taskkill; on posix the module asks "
    "the kernel, which cannot be made to stall",
)
def test_a_kill_that_never_answers_ends_the_stop(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The stop ends on its own deadline too."""
    monkeypatch.setattr(
        nested_pytest, "_taskkill_argv", lambda pid: _stuck_argv(tmp_path / "stuck.txt")
    )
    sleeper = _sleeper()
    try:
        started = time.monotonic()
        _kill([sleeper.pid], timeout=BUDGET)
        elapsed = time.monotonic() - started

        assert (
            elapsed < CEILING
        ), f"the stop took {elapsed:.1f}s for a command that never answers"
    finally:
        _taskkill(sleeper.pid)


@pytest.mark.skipif(
    os.name != "nt",
    reason="the commands are tasklist and taskkill; on posix the module asks "
    "the kernel, which cannot be made to stall",
)
def test_a_read_that_never_answers_is_not_guessed(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A table that does not answer is not read, and not guessed either."""
    pid_file = tmp_path / "stuck.txt"
    monkeypatch.setattr(
        nested_pytest, "_tasklist_argv", lambda pid: _stuck_argv(pid_file)
    )

    with pytest.raises(nested_pytest.ProcessListingFailed):
        _alive(os.getpid(), timeout=BUDGET)

    stuck = int(pid_file.read_text())
    assert not _running(stuck), f"the command that did not answer still runs: {stuck}"


@pytest.mark.skipif(
    os.name != "nt",
    reason="the commands are tasklist and taskkill; on posix the module asks "
    "the kernel, which cannot be made to stall",
)
@pytest.mark.parametrize(
    "argv",
    [
        [sys.executable, "-c", "pass"],
        [sys.executable, "-c", "import sys; sys.exit(1)"],
    ],
    ids=["empty output", "non-zero exit"],
)
def test_a_table_that_answers_nothing_is_not_read(
    monkeypatch: pytest.MonkeyPatch, argv: list[str]
) -> None:
    """An empty output or a failed command is not the answer of an absent
    process: that one still prints a sentence and returns zero."""
    monkeypatch.setattr(nested_pytest, "_tasklist_argv", lambda pid: list(argv))

    with pytest.raises(nested_pytest.ProcessListingFailed):
        _alive(os.getpid(), timeout=BUDGET)


@pytest.mark.skipif(
    os.name != "nt",
    reason="the commands are tasklist and taskkill; on posix the module asks "
    "the kernel, which cannot be made to stall",
)
def test_a_drain_whose_table_answers_nothing_is_not_gone(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Same answer as a table that never answers: not known to be gone."""
    monkeypatch.setattr(
        nested_pytest,
        "_tasklist_argv",
        lambda pid: [sys.executable, "-c", "pass"],
    )
    sleeper = _sleeper()
    try:
        started = time.monotonic()
        seconds, gone, unread = _stop_and_drain([sleeper.pid], budget=BUDGET)
        elapsed = time.monotonic() - started

        assert (
            elapsed < CEILING
        ), f"the drain took {elapsed:.1f}s for a table that answers nothing"
        assert (
            unread >= 1
        ), f"the empty answer was not counted as unread: {(seconds, gone, unread)}"
        assert (
            gone is False
        ), f"the drain claims the processes are gone: {(seconds, gone, unread)}"
    finally:
        _taskkill(sleeper.pid)


@pytest.mark.skipif(
    os.name != "nt",
    reason="the commands are tasklist and taskkill; on posix the module asks "
    "the kernel, which cannot be made to stall",
)
def test_the_table_is_still_read_when_it_answers() -> None:
    """The bound did not cost the reading."""
    assert _alive(os.getpid()) is True


def test_the_report_says_what_it_did_not_read() -> None:
    """A drain that could not read says so; "gone" is not passed for a reading."""
    report = nested_pytest._timings(
        {"walk": 1.0, "stop": 2.0, "gone": False, "unread": 2}
    )

    assert "gone: no" in report, report
    assert "the process table did not answer 2 time(s)" in report, report


# Starts a sleeper, writes its id to the file it is given, and exits. The
# sleeper keeps this process's id as its parent id, and on Windows the walk
# finds it below the dead parent — the shape #2662 describes.
_LEAVES_A_SLEEPER = (
    "import subprocess, sys; "
    "sleeper = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)'], "
    "stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL); "
    "open(sys.argv[1], 'w').write(str(sleeper.pid))"
)


@pytest.mark.skipif(
    os.name != "nt",
    reason="on posix an orphan is re-parented and escapes the walk",
)
def test_the_exit_does_not_say_killed_when_the_stop_was_not_read(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Through ``run_bounded``: the child exits and leaves a sleeper, and the
    table never answers the drain. The failure carries the sighting — the walk
    read the sleeper — and says that whether it is gone was not read."""
    pid_file = tmp_path / "sleeper.txt"
    monkeypatch.setattr(
        nested_pytest, "_tasklist_argv", lambda pid: _stuck_argv(tmp_path / "stuck.txt")
    )
    # The drain's own deadline, shortened. The witness measures that the drain
    # ends on ITS deadline: at the module's 30 s it would hold as well, and
    # cost 30 s per mutation.
    monkeypatch.setattr(nested_pytest, "DRAIN", BUDGET)
    try:
        with pytest.raises(pytest.fail.Exception) as failed:
            _run_bounded(
                [sys.executable, "-c", _LEAVES_A_SLEEPER, str(pid_file)], bound=60
            )
        message = str(failed.value)
        sleeper = int(pid_file.read_text())

        # The sighting is carried, and the stop is timed by its own part —
        # the walk's is the seat's, and is not measured here (#4357).
        assert f"{sleeper} python" in message, message
        timed = re.search(r"stop and drain ([0-9.]+)s", message)
        assert timed is not None, message
        stop = float(timed.group(1))
        assert stop <= BUDGET + 1.0, f"the stop and the drain took {stop:.1f}s"
        assert "was not read (the process table did not answer)" in message, message
        assert (
            "(gone: no; the process table did not answer 1 time(s))" in message
        ), message
        assert "now killed" not in message, message
        # The kill ran all the same: it is the read that did not answer.
        assert not _running(sleeper), f"{sleeper} still runs"
    finally:
        if pid_file.exists():
            _taskkill(int(pid_file.read_text()))
