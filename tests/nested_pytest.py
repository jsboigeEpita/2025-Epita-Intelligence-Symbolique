# -*- coding: utf-8 -*-
"""Run a pytest session in a fresh interpreter, on probe files under ``tests/``.

The probe lives under ``tests/`` so that ``tests/conftest.py`` applies to it,
as to any test of the suite. Its directory starts with ``_``, which
``norecursedirs`` skips, so an ordinary run never collects it, and it is
deleted when the session ends.

The child writes its stdout and stderr to files, not to pipes, and the wait
is on the process, not on its output (#2538). With pipes, the child's output
depends on the caller reading it, and the caller's wait depends on every
holder of the pipes closing them. A CI run showed the first dependency: a
probe finished its session and then waited for more than 240 s in
``_console_main``'s ``sys.stdout.flush()`` (run 35968028926), so its write
to the pipe was not being consumed. The first CI run of the #2490 probes
showed the second: a grandchild held the pipes, and the caller lost 895 s.
A file takes every write, and the caller reads it once the process is over,
the way ``pytester.run`` does.

A process the child leaves running no longer holds the caller, but it still
holds the machine: the rest of the suite shares the runner with it. So a child
that exits and leaves processes behind fails the test, and they are killed. On
ai-01, 17 probe sessions with a real JVM left none.

The child decides for itself. The caller's ``--disable-jvm-session`` — the
option that says a session has no JVM — is the caller's decision about the
caller's session, and it does not travel to the nested one (#4356): a nested
session that has its own ``pytest.ini`` would exit 4 on an option it does
not register, and one that does register it would mock jpype and skip what
needs a real JVM. What the child does is timed apart: the walk over the
processes and the stop that follows it are two numbers, so that a witness
measuring its own part is not charged for the machine's (#4357).

The wait is bounded. After ``BOUND`` seconds the process tree is killed, and
the test fails with the processes still below it — or with the fact that they
could not be listed, when the walk itself failed (#3702) — how the caller kept
time during the wait, and what the child wrote. The timekeeping tells a child
that hangs from a machine that stalls: on the runners, runs 35972448838 and
35967808661 lost minutes outside any child (an in-process extraction bounded
at 30 s measured 669 s; one warnings summary printed with 19 min between two
of its lines), and a bound that expires then says nothing about the child.

The stop is bounded as well. Killing what the child left, and waiting for it
to be gone, asks two commands of the process table — ``taskkill`` and
``tasklist`` — and neither is waited for beyond the drain's own deadline: a
command that never answers ends the drain, which then says that whether the
processes were gone was not read (counter-reading of #4359).

A probe session also loads this module as a plugin (``-p tests.nested_pytest``).
When the session starts to finish it arms ``faulthandler``: if the process is
still alive ``EXIT_WATCHDOG`` seconds later, every thread's stack goes to
stderr. A session that hangs at exit therefore fails with the place where it
waits, not only with the fact that it waited. A process that exits cancels
the watchdog, so a normal run prints nothing. The watchdog is armed at
``pytest_sessionfinish``: armed at ``pytest_unconfigure``, it never saw a hang
in between.
"""

import faulthandler
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from pathlib import Path
from typing import Any

import pytest

from tests._jvm_session_flag import JVM_SESSION_DISABLED_ENV

ROOT = Path(__file__).resolve().parents[1]

# A probe session takes about 20 s on ai-01 and 12 s in CI, JVM start included.
BOUND = 300
# After a kill, how long the process may take to be gone.
DRAIN = 30
# After the child exits, how long what runs below it may take to end on its own.
SETTLE = 2
# After the session, how long a probe may take to exit before it dumps its
# threads. Well below BOUND, so the dump is in stderr when the bound expires.
EXIT_WATCHDOG = 60
_WATCHDOG_ENV = "NESTED_PYTEST_EXIT_WATCHDOG"
# How long one process listing may take before the walk below a child gives
# up. The listing is machine work — a WMI query on Windows, ``ps`` on posix —
# and the slowest thing this module asks of a busy seat. Measured 2026-11-26:
# a fixed 60 s was outrun under four workers on a degraded machine, the same
# node passing alone in 79 s (#3702). Derived from the number of workers
# sharing the seat, and capped, so a mis-set variable cannot make the walk
# wait forever.
LISTING_BASE = 60
LISTING_MAX_FACTOR = 3
# How long one process command may take: ``tasklist`` about one process, and
# ``taskkill`` about one tree. Both read the process table, and the table is
# the slowest thing this module asks of a busy seat — the listing budget is
# what one listing of the whole table may take (#3702). The stop and the drain
# check their own deadline only between two commands, so a command that never
# answers is a drain that never ends (counter-reading of #4359, 31/12): every
# command carries a timeout, and the drain hands each one the time it has
# left.
COMMAND_BUDGET = LISTING_BASE
# How a launcher tells a child how many workers share the seat. Not a
# ``PYTEST_XDIST_*`` name on purpose. Those say that a session is a worker
# of a run (#2619), and the launchers of a nested session drop the whole
# prefix — so a count under it would not reach the session that walks.
# The two facts travel under two names.
SEAT_WORKERS_ENV = "NESTED_PYTEST_SEAT_WORKERS"
# The option that says a session has no JVM. It is the caller's decision
# about the caller's session, and a nested session is a session of its own:
# the option does not travel to the child (#4356).
JVM_SESSION_OPTION = "--disable-jvm-session"


def _without_jvm_session_option(addopts: str) -> str:
    """``addopts`` without the ``--disable-jvm-session`` token.

    pytest reads that variable with ``shlex`` and merges the tokens into its
    own argv before parsing (``_pytest/config/__init__.py``), so a token
    there is the parsed option — the same option a caller may put on argv.

    A nested session that has its own ``pytest.ini``, where the option is not
    registered, exits 4 on the token ("unrecognized arguments"); a nested
    session that does register it mocks jpype and skips what needs a real
    JVM. Both are the caller's decision leaking into a session that has to
    decide for itself (#4356).
    """
    if JVM_SESSION_OPTION not in addopts:
        return addopts
    try:
        tokens = shlex.split(addopts)
    except ValueError:
        tokens = addopts.split()
    kept = [token for token in tokens if token != JVM_SESSION_OPTION]
    if len(kept) == len(tokens):
        return addopts
    return shlex.join(kept)


def workers_sharing_the_seat() -> int:
    """How many workers share the seat, as the launcher said.

    ``SEAT_WORKERS_ENV`` first — the launcher knows the seat it launches
    into — then ``PYTEST_XDIST_WORKER_COUNT``, which is what a worker of an
    xdist run reads. An unusable value is not a value: it is skipped, and
    the seat counts as one worker.

    Measured 2026-12-30 (#4355): the walk runs in a *nested* session, and
    ``run_bounded`` strips every ``PYTEST_XDIST_*`` from the child (#2619),
    so the nested session read one worker and the budget stayed at its base
    — the very case #3702 scaled it for. The count now travels under its own
    name, and the budget is derived where the walk actually runs.
    """
    for name in (SEAT_WORKERS_ENV, "PYTEST_XDIST_WORKER_COUNT"):
        raw = os.environ.get(name)
        if raw is None:
            continue
        try:
            workers = int(raw)
        except ValueError:
            continue
        if workers >= 1:
            return workers
    return 1


def listing_budget() -> int:
    """How long one process listing may take: ``LISTING_BASE`` seconds per
    worker sharing the machine, up to ``LISTING_MAX_FACTOR`` of them."""
    workers = workers_sharing_the_seat()
    return LISTING_BASE * max(1, min(workers, LISTING_MAX_FACTOR))


class ProcessListingFailed(RuntimeError):
    """The process table could not be read — the walk's own failure (#3702).

    Raised instead of ``subprocess.TimeoutExpired`` so that a run states
    *which* instrument failed. The child the walk was asked about may have
    behaved perfectly; what cannot be said is what it left running.

    It lands on two paths, which do not treat it alike. On the exit path
    (``_left_behind``) it propagates: the child is over, and the failure is
    what the run has to report. At the bound (``_state_at_bound``) it is one
    line of the bound's report: the child's failure is that it outlived its
    bound, and it is killed either way.

    The drain's read of one process raises it too, when ``tasklist`` does not
    answer (counter-reading of #4359). There it is caught and counted: the
    walk's sighting stands, and the report says that whether the processes
    are gone was not read — it neither ends the report nor guesses.
    """


# OpenProcess access right, enough for GetProcessTimes.
_QUERY_LIMITED_INFORMATION = 0x1000


def _created(pid):
    """When process ``pid`` was created, in the unit of the Windows process
    table's creation column: a FILETIME (100 ns since 1601), cut to the
    column's microsecond precision. ``None`` on posix.

    The caller's ``Popen`` holds a handle to ``pid``, so the id names the same
    process even after it has exited.
    """
    if os.name != "nt":
        return None
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.GetProcessTimes.argtypes = [wintypes.HANDLE] + [
        ctypes.POINTER(wintypes.FILETIME)
    ] * 4
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel32.OpenProcess(_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        times = [wintypes.FILETIME() for _ in range(4)]
        if not kernel32.GetProcessTimes(handle, *map(ctypes.byref, times)):
            raise ctypes.WinError(ctypes.get_last_error())
    finally:
        kernel32.CloseHandle(handle)
    return (times[0].dwHighDateTime << 32 | times[0].dwLowDateTime) // 10 * 10


def descendants(pid, created):
    """The processes below ``pid``, as ``[(pid, name)]``, read from the
    process table. ``created``: when ``pid`` was created (``_created``).

    On Windows a process keeps its parent's id after the parent exits, so the
    walk still finds what a dead child left behind. The id stays after it has
    gone to another process too, so a process counts as below another only if
    it was created at or after it (the rule of ``psutil``'s
    ``Process.children``). Without that rule, a CI run gave a probe the id of
    an exited ``smss.exe``, listed the session's csrss.exe, winlogon.exe,
    dwm.exe and fontdrvhost.exe as left behind by the probe, and killed them
    (#2662). On posix an orphan is re-parented, so a parent id always names a
    live process, and the table has no creation column.

    A listing that does not answer within ``listing_budget()`` seconds raises
    ``ProcessListingFailed`` (#3702), so the run states which instrument failed.
    """
    if os.name == "nt":
        argv = [
            "powershell",
            "-NoProfile",
            "-Command",
            "Get-CimInstance Win32_Process | ForEach-Object "
            "{ '{0} {1} {2} {3}' -f $_.ProcessId, $_.ParentProcessId, "
            "$(if ($_.CreationDate) { $_.CreationDate.ToFileTimeUtc() } else { 0 }), "
            "$_.Name }",
        ]
        width = 4
    else:
        argv = ["ps", "-eo", "pid=,ppid=,comm="]
        width = 3
    budget = listing_budget()
    try:
        listing = subprocess.run(
            argv, capture_output=True, text=True, timeout=budget, check=True
        ).stdout
    except subprocess.TimeoutExpired as expired:
        raise ProcessListingFailed(
            f"the process listing did not answer within {budget} s "
            f"(listing budget {budget} s = {LISTING_BASE} s per worker, "
            f"{workers_sharing_the_seat()} workers sharing the seat): the walk "
            "found nothing because it could not read the process table. This "
            "is the walk's failure, not the child's — say nothing about what "
            "the child left running."
        ) from expired
    children = {}
    for line in listing.splitlines():
        fields = line.split(None, width - 1)
        if len(fields) == width and all(field.isdigit() for field in fields[:-1]):
            when = int(fields[2]) if width == 4 else None
            children.setdefault(int(fields[1]), []).append(
                (int(fields[0]), when, fields[-1])
            )
    found, seen, todo = [], {pid}, [(pid, created)]
    while todo:
        parent, parent_created = todo.pop()
        for child, child_created, name in children.get(parent, []):
            if child in seen:
                continue
            if None not in (parent_created, child_created) and (
                child_created < parent_created
            ):
                continue
            seen.add(child)
            found.append((child, name))
            todo.append((child, child_created))
    return found


def _state_at_bound(process):
    """What was below ``process`` when the bound expired. ``(text, pids)``.

    Never raises: the walk completes the report, it does not decide anything.
    Whatever stops it — ``ProcessListingFailed``, or a kind nobody listed — the
    caller still reads "not listed" under ``--- at the bound``, and still
    kills the process. Measured 2026-11-26 (#3702): with the walk raising
    outside ``(OSError, subprocess.SubprocessError)``, ``kill_tree`` was
    skipped and the child that had outlived its bound stayed running — on
    ``main`` with a ``ValueError``, and here with the named failure itself,
    which is a ``RuntimeError``. The bound's verdict is the child's; a failure
    of the walk that describes it is a line of that verdict.
    """
    try:
        below = descendants(process.pid, _created(process.pid))
    except Exception as exc:
        return f"--- at the bound\ndescendants: not listed ({exc!r})\n", []
    listed = ", ".join(f"{pid} {name}" for pid, name in below) or "none"
    return f"--- at the bound\ndescendants: {listed}\n", [pid for pid, _ in below]


class _Ticks(threading.Thread):
    """How this process kept time while it waited: the wall clock, the
    monotonic clock, and the longest gap between two of its ticks.

    A late tick means this process could not run, whatever the child did. A
    wall clock ahead of the monotonic one means the machine's clock jumped.
    """

    TICK = 0.5

    def __init__(self):
        super().__init__(daemon=True)
        self._done = threading.Event()
        self.longest = 0.0

    def run(self):
        last = time.monotonic()
        while not self._done.wait(self.TICK):
            now = time.monotonic()
            self.longest = max(self.longest, now - last)
            last = now

    def __enter__(self):
        self._wall, self._mono = time.time(), time.monotonic()
        self.start()
        return self

    def __exit__(self, *exc):
        self._done.set()
        self.join()
        self.wall = time.time() - self._wall
        self.mono = time.monotonic() - self._mono

    def __str__(self):
        return (
            f"--- the wait\nwall clock {self.wall:.0f}s, monotonic clock "
            f"{self.mono:.0f}s, longest gap between two ticks of this process "
            f"{self.longest:.1f}s (one tick every {self.TICK}s)\n"
        )


def _tasklist_argv(pid: int) -> list[str]:
    """The command that reads one process out of the process table."""
    return ["tasklist", "/FI", f"PID eq {pid}", "/NH", "/FO", "CSV"]


def _taskkill_argv(pid: int) -> list[str]:
    """The command that kills one process, and on Windows what runs below it."""
    return ["taskkill", "/F", "/T", "/PID", str(pid)]


def _kill(pids: list[int], timeout: float | None = None) -> None:
    """Kill each of ``pids``, and on Windows what runs below it.

    ``timeout``: the time the whole loop may take; each command gets what is
    left of it. A command that does not answer in that time is killed with the
    rest of the process: whether the process it was to kill is gone is the
    drain's to read, not this call's to claim (counter-reading of #4359).
    """
    budget = COMMAND_BUDGET if timeout is None else timeout
    deadline = time.monotonic() + budget
    for pid in pids:
        if os.name == "nt":
            left = max(0.05, deadline - time.monotonic())
            try:
                subprocess.run(
                    _taskkill_argv(pid),
                    capture_output=True,
                    check=False,
                    timeout=left,
                )
            except subprocess.TimeoutExpired:
                continue
        else:
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass


def _alive(pid: int, timeout: float | None = None) -> bool:
    """Whether the process ``pid`` is still running.

    One process, asked to the process table: ``tasklist`` with a filter on
    Windows, a signal 0 on posix. Not the walk's listing: that one reads the
    whole table, and its cost is the machine's — the walk is what a busy seat
    makes slow, and the witness must not be charged for it (#4357).

    A table that does not answer is not read, and the read is not guessed:
    the call raises ``ProcessListingFailed``, and the caller says so
    (counter-reading of #4359).

    A table that answers nothing is not an answer either. Measured 31/12: an
    absent pid still gets a sentence and a zero code from ``tasklist``
    ("aucune tâche …"). An empty output, or a failed command, is something
    else — the table did not answer — and it must not read as "gone".
    """
    if os.name == "nt":
        budget = COMMAND_BUDGET if timeout is None else timeout
        try:
            done = subprocess.run(
                _tasklist_argv(pid),
                capture_output=True,
                text=True,
                check=False,
                timeout=budget,
            )
        except subprocess.TimeoutExpired as expired:
            raise ProcessListingFailed(
                f"tasklist did not answer within {budget:.1f} s about pid {pid}: "
                "whether it still runs was not read."
            ) from expired
        listing = done.stdout or ""
        if done.returncode != 0 or not listing.strip():
            raise ProcessListingFailed(
                f"tasklist answered nothing about pid {pid} (exit "
                f"{done.returncode}): whether it still runs was not read."
            )
        for line in listing.splitlines():
            fields = [field.strip('" ') for field in line.split('","')]
            if len(fields) >= 2 and fields[1] == str(pid):
                return True
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _stop_and_drain(
    pids: list[int], budget: float | None = None
) -> tuple[float, bool, int]:
    """Kill ``pids`` and wait for them to be gone, at most ``DRAIN`` s.

    ``(seconds, gone, unread)``: the time the stop and the drain took, whether
    the processes were gone when it ended, and how many times the process
    table could not be read. The kill is the stop; the wait is the drain — the
    part of the exit path that belongs to the caller, as opposed to the walk
    over the processes (#4357).

    Every command carries the time the drain has left: the drain checks its
    deadline only between two commands, so a command that never answers would
    be a drain that never ends (counter-reading of #4359). A table that does
    not answer is not read — the drain says so, and says the processes were
    not known to be gone.
    """
    started = time.monotonic()
    limit = float(DRAIN if budget is None else budget)
    deadline = started + limit
    _kill(pids, timeout=max(0.05, deadline - time.monotonic()))
    gone, unread = False, 0
    while deadline - time.monotonic() > 0:
        try:
            # Each read gets the time left when it starts: no read outlives
            # the deadline, whatever the reads before it cost.
            gone = not any(
                _alive(pid, timeout=max(0.05, deadline - time.monotonic()))
                for pid in pids
            )
        except ProcessListingFailed:
            gone, unread = False, unread + 1
            continue
        if gone:
            break
        if deadline - time.monotonic() <= 0:
            break
        time.sleep(0.05)
    return time.monotonic() - started, gone, unread


def kill_tree(process, pids=()):
    """Kill ``process``, its children and ``pids``, then wait at most ``DRAIN``
    s for ``process`` to be gone.

    ``pids``, what was below the process at the bound, are killed one by one
    as well, for one that left the process group.

    ``eprover_runner._kill_tree`` kills the same way. Every kill command is
    bounded here by ``DRAIN``, as the wait is: a command that never answers
    is not a kill that waits for ever (counter-reading of #4359).
    """
    if os.name == "nt":
        _kill([process.pid], timeout=DRAIN)
    else:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    _kill(pids, timeout=DRAIN)
    process.kill()
    try:
        process.wait(timeout=DRAIN)
    except subprocess.TimeoutExpired:
        pass


def _left_behind(process, timings=None):
    """What ``process``, which has exited, left running: the processes below
    it that are still there ``SETTLE`` s later. They are killed.

    The walk goes by parent id, so on Windows it finds what the dead process
    started; on posix an orphan is re-parented and escapes it. A process
    created before ``process`` is not counted, whatever parent id it names
    (#2662).

    When the first listing fails, the walk has seen nothing, and its message
    says so. When the second fails, it must not erase the first: measured
    2026-11-26 (#3702), the message said "the walk found nothing" while the
    first listing had seen a process, and the sighting was lost. Nothing is
    killed on the first listing alone — a pid is killed only where a listing
    reads it below the child again — so the failure carries the sighting
    instead.

    ``timings``: an optional dict the caller may pass. It is filled with the
    time the walk took and the time the stop and the drain took, kept apart
    (#4357). The walk is machine work — two listings of the whole process
    table — and the stop is the caller's own part. A witness that measures
    its own part must not be charged for the machine's: measured 2026-12-30,
    the walk took 48 s under the load of a sweep while the listing itself
    takes 1.5 s at rest, and a witness that bounded the whole call was
    measuring the seat, not the tree.
    """
    started = time.monotonic()
    created = _created(process.pid)
    below = descendants(process.pid, created)
    if not below:
        _record(timings, walk=time.monotonic() - started, stop=0.0, gone=True, unread=0)
        return []
    time.sleep(SETTLE)
    first = {pid for pid, _ in below}
    try:
        again = descendants(process.pid, created)
    except (OSError, subprocess.SubprocessError, ProcessListingFailed) as failed:
        seen = ", ".join(f"{pid} {name}" for pid, name in below)
        raise ProcessListingFailed(
            f"below the child that had exited, the first listing saw {seen}. "
            f"The second, {SETTLE} s later, could not read the process table: "
            "whether they were still there was not read, and nothing was "
            "killed — a process is killed only where a listing reads it below "
            "the child. The listing is the instrument that failed; the "
            "sighting stands."
        ) from failed
    left = [(pid, name) for pid, name in again if pid in first]
    walk = time.monotonic() - started
    stop, gone, unread = _stop_and_drain([pid for pid, _ in left])
    _record(timings, walk=walk, stop=stop, gone=gone, unread=unread)
    return left


def _record(timings: dict[str, Any] | None, **values: Any) -> None:
    """Fill the ``timings`` carrier, when the caller asked for one."""
    if timings is not None:
        timings.update(values)


def _timings(timings: dict[str, Any]) -> str:
    """The two parts of the exit path, apart (#4357).

    The walk over the processes is machine work — two listings of the whole
    process table — and the stop and the drain are the caller's own part. A
    witness that has to measure its own part reads it here, and is not
    charged for the machine's.

    A drain that could not read the process table says so: "gone" is then
    not a reading, and the report does not let it pass for one
    (counter-reading of #4359).
    """
    walk = timings.get("walk")
    stop = timings.get("stop")
    if walk is None or stop is None:
        return ""
    gone = "yes" if timings.get("gone") else "no"
    unread = timings.get("unread") or 0
    not_read = f"; the process table did not answer {unread} time(s)" if unread else ""
    return (
        "--- the timings\n"
        f"walk {walk:.1f}s, stop and drain {stop:.1f}s (gone: {gone}{not_read})\n"
    )


def both(out, err):
    """The tail of the child's stdout and stderr, for an assertion message.

    More of stderr, where an exit watchdog writes its thread dump.
    """
    return f"--- stdout\n{out[-3000:]}\n--- stderr\n{err[-8000:]}"


@pytest.hookimpl(hookwrapper=True, tryfirst=True)
def pytest_sessionfinish(session):
    """In a probe session: from here on, dump every thread if the process
    outlives the watchdog."""
    faulthandler.dump_traceback_later(
        float(os.environ.get(_WATCHDOG_ENV, EXIT_WATCHDOG)), file=sys.__stderr__
    )
    yield


def run_bounded(argv, bound=BOUND, failure="the process did not end", env=None):
    """Run ``argv`` from the repository root, with the root on ``PYTHONPATH``.

    A ``subprocess.CompletedProcess``. After ``bound`` seconds the process
    tree is killed and the test fails with ``failure``, what was below the
    process at the bound, how the caller kept time, and the child's output.
    A process that exits but leaves others running fails the test too.
    ``env`` adds to the caller's environment.

    The child is a session of its own, never a worker of the caller's
    xdist run: the caller's ``PYTEST_XDIST_*`` variables are not passed
    on, or ``tests/_jvm_session_flag.py`` would read the child as a worker
    and keep a decision its own argv should make (#2619). A value given
    in ``env`` still reaches the child.

    The caller's decision about ITS session does not travel either: the
    ``--disable-jvm-session`` option, in ``PYTEST_ADDOPTS`` or in the
    decision variable it exported, is the caller's, and the child decides
    for itself (#4356). A value given in ``env`` still reaches the child —
    a caller that means it passes it deliberately.

    The number of workers sharing the seat reaches the child under
    ``SEAT_WORKERS_ENV``: the walk's budget is derived from it (#3702), and
    it is derived where the walk runs, in the nested session (#4355).
    """
    inherited = {
        name: value
        for name, value in os.environ.items()
        if not name.startswith("PYTEST_XDIST_")
    }
    inherited["PYTEST_ADDOPTS"] = _without_jvm_session_option(
        inherited.get("PYTEST_ADDOPTS", "")
    )
    inherited.pop(JVM_SESSION_DISABLED_ENV, None)
    env = {**inherited, **(env or {})}
    # The child is a session of its own, but it shares the seat: it is told
    # how many workers do, so that the walk's budget is derived from the load
    # it really runs under (#3702, #4355). The count travels under its own
    # name. It is set after the strip above; a launcher that strips the
    # prefix again — the nested-egress witness's does — must not drop it
    # (#2619).
    env.setdefault(SEAT_WORKERS_ENV, str(workers_sharing_the_seat()))
    env["PYTHONPATH"] = os.pathsep.join([str(ROOT), env.get("PYTHONPATH", "")])
    # A process that outlives the child may still hold the files: their
    # directory is then left for the OS to clean.
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        out_path, err_path = Path(tmp) / "stdout", Path(tmp) / "stderr"
        with open(out_path, "wb") as out_file, open(err_path, "wb") as err_file:
            process = subprocess.Popen(
                argv,
                cwd=ROOT,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=out_file,
                stderr=err_file,
                start_new_session=os.name != "nt",
            )
        state, left = None, []
        timings: dict[str, Any] = {}
        with _Ticks() as ticks:
            try:
                process.wait(timeout=bound)
                expired = False
            except subprocess.TimeoutExpired:
                expired = True
        if expired:
            state, below = _state_at_bound(process)
            kill_tree(process, below)
        else:
            left = _left_behind(process, timings)
        out = out_path.read_text(encoding="utf-8", errors="replace")
        err = err_path.read_text(encoding="utf-8", errors="replace")
    if state is not None:
        pytest.fail(f"{failure} within {bound}s\n{state}{ticks}" + both(out, err))
    if left:
        listed = ", ".join(f"{pid} {name}" for pid, name in left)
        tail = both(out, err)
        if timings.get("unread"):
            # The sighting stands — the walk read them — but whether the stop
            # made them gone was not read. The message does not say "killed".
            pytest.fail(
                "the process exited, but left running, and whether they are "
                f"gone was not read (the process table did not answer): "
                f"{listed}\n{_timings(timings)}" + tail
            )
        pytest.fail(
            f"the process exited, but left running (now killed): {listed}\n"
            f"{_timings(timings)}" + tail
        )
    return subprocess.CompletedProcess(argv, process.returncode, out, err)


def run_probe(label, files, *argv, bound=BOUND, watchdog=EXIT_WATCHDOG, env=None):
    """Run pytest on ``files`` (``{name: source}``). ``(returncode, stdout, stderr)``.

    The first ``.py`` file whose name starts with ``probe`` is the one pytest
    is given; the others (a ``conftest.py``) sit beside it. ``watchdog``: the
    seconds after the session before the probe dumps its threads. ``env``:
    entries added to (or overriding) the caller's environment for the probe.
    """
    probe_dir = ROOT / "tests" / f"_probe_{label}_{uuid.uuid4().hex}"
    probe_dir.mkdir()
    try:
        for name, source in files.items():
            (probe_dir / name).write_text(source, encoding="utf-8")
        target = next(name for name in files if name.startswith("probe"))
        done = run_bounded(
            [
                sys.executable,
                "-m",
                "pytest",
                str(probe_dir / target),
                "-p",
                "no:cacheprovider",
                "-p",
                "tests.nested_pytest",
                "-q",
                *argv,
            ],
            bound,
            failure="the probe session did not end",
            env={_WATCHDOG_ENV: str(watchdog), **(env or {})},
        )
    finally:
        shutil.rmtree(probe_dir, ignore_errors=True)
    return done.returncode, done.stdout, done.stderr
