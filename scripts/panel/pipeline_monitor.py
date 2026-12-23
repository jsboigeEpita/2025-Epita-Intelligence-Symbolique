"""Run and monitor a local command without coupling it to the panel runner.

Memory figures are bytes. On Windows, commit is the sum of psutil's per-process
``pagefile`` (private committed bytes); on other systems there is no equivalent
portable psutil metric, so commit is unavailable and its threshold is refused.
Process enumeration is a snapshot, not containment: descendants can escape or
exit between observations. Killing is best effort, never a termination guarantee.
An inaccessible process makes its tree measurement unavailable rather than zero.
"""

from __future__ import annotations

import csv
import logging
import os
import signal
import subprocess
import time
from contextlib import ExitStack
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Mapping, Optional, Sequence

try:
    import psutil
except ImportError:
    psutil = None


@dataclass(frozen=True)
class Memory:
    commit: Optional[int]
    resident: Optional[int]
    available: Optional[int]


@dataclass(frozen=True)
class Result:
    returncode: Optional[int]
    stop_reason: Optional[str] = None

    @property
    def monitored_stop(self) -> bool:
        return self.stop_reason is not None


class RootGone(Exception):
    """The monitored root disappeared during a memory observation."""


def read_memory(pid: int) -> Memory:
    if psutil is None:
        return Memory(None, None, None)
    available = psutil.virtual_memory().available
    try:
        root = psutil.Process(pid)
        children = root.children(recursive=True)
        infos = [root.memory_info()]
        for child in children:
            try:
                infos.append(child.memory_info())
            except psutil.NoSuchProcess:
                continue
        resident = sum(info.rss for info in infos)
        commit = sum(info.pagefile for info in infos) if os.name == "nt" else None
    except psutil.NoSuchProcess as exc:
        raise RootGone() from exc
    except (psutil.Error, AttributeError):
        resident = commit = None
    return Memory(commit, resident, available)


def stop_tree(process: subprocess.Popen, grace: float = 5.0) -> None:
    """Request termination of the observed tree, then kill survivors best-effort."""
    children = []
    if psutil is not None:
        try:
            children = psutil.Process(process.pid).children(recursive=True)
        except psutil.Error:
            pass
    if os.name != "nt":
        try:
            os.killpg(process.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
    else:
        for child in reversed(children):
            try:
                child.terminate()
            except psutil.Error:
                pass
        try:
            process.terminate()
        except OSError:
            pass
    try:
        process.wait(timeout=grace)
    except subprocess.TimeoutExpired:
        pass
    if os.name != "nt":
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    for child in reversed(children):
        try:
            child.kill()
        except psutil.Error:
            pass
    if process.poll() is None:
        try:
            process.kill()
        except OSError:
            pass


def validate_monitor_options(
    min_available_gb: Optional[float] = None,
    max_commit_gb: Optional[float] = None,
    interval: float = 5.0,
    reader: Callable[[int], Memory] = read_memory,
) -> None:
    if interval <= 0 or any(
        value is not None and value <= 0 for value in (min_available_gb, max_commit_gb)
    ):
        raise ValueError("interval and thresholds must be positive")
    if (
        reader is read_memory
        and psutil is None
        and (min_available_gb is not None or max_commit_gb is not None)
    ):
        raise RuntimeError("psutil is required for memory limits")
    if reader is read_memory and max_commit_gb is not None and os.name != "nt":
        raise RuntimeError("tree commit measurement is unavailable on this platform")


def run_monitored(
    command: Sequence[str],
    harvest: Callable[[], None],
    memory_csv: Path,
    *,
    cwd: Optional[Path] = None,
    env: Optional[Mapping[str, str]] = None,
    command_log: Optional[Path] = None,
    min_available_gb: Optional[float] = None,
    max_commit_gb: Optional[float] = None,
    interval: float = 5.0,
    reader: Callable[[int], Memory] = read_memory,
    monotonic: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> Result:
    """Run command, harvest periodically and finally, returning stop separately.

    ``env`` is the complete subprocess environment, as in subprocess.run; callers
    assemble inherited variables and Step overrides. If supplied, command_log is
    overwritten and receives both stdout and stderr. CSV is appended with UTC
    time and byte measurements; blank means unknown.
    Missing required measurements raise an error, never silently disable a limit.
    Callback, logging and reader errors trigger best-effort cleanup and propagate.
    No timeout is implied; a stop request may leave an uncontained descendant.
    """
    validate_monitor_options(min_available_gb, max_commit_gb, interval, reader)
    memory_csv = Path(memory_csv)
    memory_csv.parent.mkdir(parents=True, exist_ok=True)
    with ExitStack() as stack:
        log = stack.enter_context(memory_csv.open("a", newline="", encoding="utf-8"))
        output = None
        if command_log is not None:
            command_log = Path(command_log)
            command_log.parent.mkdir(parents=True, exist_ok=True)
            output = stack.enter_context(command_log.open("w", encoding="utf-8"))
        writer = csv.writer(log)
        if log.tell() == 0:
            writer.writerow(["time", "commit", "resident", "available"])
            log.flush()
        process = subprocess.Popen(
            command,
            cwd=cwd,
            env=env,
            stdout=output,
            stderr=subprocess.STDOUT if output is not None else None,
            start_new_session=(os.name != "nt"),
        )
        low_since = None
        reason = None
        reader_failed = False
        try:
            while process.poll() is None:
                harvest()
                try:
                    sample = reader(process.pid)
                except RootGone:
                    sleep(interval)
                    continue
                except BaseException:
                    reader_failed = True
                    raise
                now = monotonic()
                writer.writerow(
                    [
                        datetime.now(timezone.utc).isoformat(),
                        sample.commit,
                        sample.resident,
                        sample.available,
                    ]
                )
                log.flush()
                if min_available_gb is not None:
                    if sample.available is None:
                        reader_failed = True
                        raise RuntimeError("available memory measurement unavailable")
                    if sample.available < min_available_gb * 1_000_000_000:
                        if low_since is None:
                            low_since = now
                        elif now - low_since >= 60:
                            reason = "min_available_gb"
                    else:
                        low_since = None
                if max_commit_gb is not None:
                    if sample.commit is None:
                        reader_failed = True
                        raise RuntimeError("tree commit measurement unavailable")
                    if sample.commit > max_commit_gb * 1_000_000_000:
                        reason = "max_commit_gb"
                if reason:
                    stop_tree(process)
                    break
                sleep(interval)
            harvest()
            return Result(process.poll(), reason)
        except BaseException:
            try:
                stop_tree(process)
            finally:
                if reader_failed:
                    try:
                        harvest()
                    except Exception:
                        logging.exception(
                            "Final harvest after memory reader failure failed"
                        )
            raise
