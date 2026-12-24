"""One pipeline writer per knowledge base (#4111).

The writer locks ``<kb_root>/.pipeline.lock`` before its first write and never
unlocks it: the operating system releases it when the process dies, however it
dies. A lock that can be taken therefore means no writer is left, with no
process id or process tree to compare. Python opens files non-inheritable, so
a child that outlives the writer does not keep the lock.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Dict, Optional

LOCK_NAME = ".pipeline.lock"

if sys.platform == "win32":
    import msvcrt

    def _lock(fd: int) -> None:
        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)

    def _unlock(fd: int) -> None:
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)

else:
    import fcntl

    def _lock(fd: int) -> None:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def _unlock(fd: int) -> None:
        fcntl.flock(fd, fcntl.LOCK_UN)


#: Locks this process holds as a writer, kept open until it exits.
_HELD: Dict[Path, int] = {}


def lock_path(kb_root: Path) -> Path:
    return Path(kb_root) / LOCK_NAME


def _try_lock(kb_root: Path) -> Optional[int]:
    """Take the lock: the descriptor that holds it, or ``None`` if held."""
    path = lock_path(kb_root)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o644)
    try:
        _lock(fd)
    except OSError:
        os.close(fd)
        return None
    return fd


def hold_for_life(kb_root: Path) -> bool:
    """The writer's lock: taken once per process, never released by hand."""
    key = lock_path(kb_root).resolve()
    if key not in _HELD:
        fd = _try_lock(kb_root)
        if fd is None:
            return False
        _HELD[key] = fd
    return True


def is_free(kb_root: Path) -> bool:
    """Whether no writer holds the lock (taken, then given back at once)."""
    fd = _try_lock(kb_root)
    if fd is None:
        return False
    _unlock(fd)
    os.close(fd)
    return True
