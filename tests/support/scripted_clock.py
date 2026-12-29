"""A clock the test writes.

The elapsed time between two readings is then exact, so a verdict about a
duration never depends on the speed of the machine that runs it (class F3 of
#4314, repaired by #4316).

Two shapes:

- ``ScriptedClock(start, elapsed)`` — the first reading is ``start`` and every
  later reading is ``start + elapsed``.  The elapsed time between the first
  reading and any later one is exactly ``elapsed``, however many readings the
  code takes in between.
- ``ScriptedClock(readings=[...])`` — the readings are given one by one, the
  last one being repeated when the script runs out.  Use it when the code
  takes two measures in a row (a suite of two runs, for instance).

Everything the code does besides reading the clock — ``sleep``, ``datetime`` —
is the real ``time`` module.
"""

from __future__ import annotations

import time as _real_time
from types import ModuleType
from typing import Any, List, Optional, Sequence

__all__ = ["ScriptedClock", "install_clock"]


class ScriptedClock:
    """The readings of a clock, written by the test."""

    def __init__(
        self,
        start: float = 1000.0,
        elapsed: float = 0.0,
        readings: Optional[Sequence[float]] = None,
    ) -> None:
        if readings is not None and not readings:
            raise ValueError("a scripted clock needs at least one reading")
        self._readings: Optional[List[float]] = (
            list(readings) if readings is not None else None
        )
        self._start = start
        self._elapsed = elapsed
        self.reads = 0

    def _next(self) -> float:
        if self._readings is not None:
            index = min(self.reads, len(self._readings) - 1)
            self.reads += 1
            return self._readings[index]
        value = self._start if self.reads == 0 else self._start + self._elapsed
        self.reads += 1
        return value

    def time(self) -> float:
        return self._next()

    def monotonic(self) -> float:
        return self._next()

    def perf_counter(self) -> float:
        return self._next()

    def __getattr__(self, name: str) -> Any:
        # Anything else the module asks of `time` is the real thing.
        return getattr(_real_time, name)


def install_clock(
    monkeypatch: Any, module: ModuleType, clock: ScriptedClock
) -> ScriptedClock:
    """Put the scripted clock in the module that reads the clock."""
    monkeypatch.setattr(module, "time", clock)
    return clock
