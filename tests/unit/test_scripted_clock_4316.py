"""The scripted clock is the instrument that replaces a platform clock (#4316).

Class F3 of #4314 gathered the tests that put a floor on a duration measured
on the machine's own clock: a floor is a promise about the speed of the seat,
and a fast seat can undercut it.  This module is the instrument that makes
those verdicts exact, so it is itself verified: a helper that silently
returned the real clock would put the floors back without anyone noticing.
"""

import time as real_time
import types

import pytest

from tests.support.scripted_clock import ScriptedClock, install_clock


class TestScriptedClock:
    """The two shapes of the scripted clock."""

    def test_elapsed_is_exact_between_the_first_and_any_later_reading(self) -> None:
        """``(start, elapsed)``: the difference is ``elapsed``, exactly."""
        clock = ScriptedClock(start=1000.0, elapsed=0.25)

        assert clock.time() == 1000.0
        assert clock.time() == 1000.25
        # A third reading does not drift: the elapsed stays the elapsed.
        assert clock.time() == 1000.25

    def test_the_elapsed_does_not_depend_on_the_number_of_readings(self) -> None:
        """Two readings or four, the measured duration is the same."""
        two = ScriptedClock(start=500.0, elapsed=0.5)
        assert two.time() == 500.0
        assert two.time() - 500.0 == 0.5

        four = ScriptedClock(start=500.0, elapsed=0.5)
        assert four.time() == 500.0
        four.time()
        four.time()
        assert four.time() - 500.0 == 0.5

    def test_readings_are_given_one_by_one_and_the_last_is_repeated(self) -> None:
        """``readings=[...]``: successive values, the last one repeated."""
        clock = ScriptedClock(readings=[1000.0, 1000.01, 1000.02, 1000.05])

        assert clock.time() == 1000.0
        assert clock.time() == 1000.01
        assert clock.time() == 1000.02
        assert clock.time() == 1000.05
        assert clock.time() == 1000.05

    def test_every_clock_name_reads_the_same_script(self) -> None:
        """``time``, ``monotonic`` and ``perf_counter`` share the readings."""
        clock = ScriptedClock(readings=[10.0, 20.0])

        assert clock.time() == 10.0
        assert clock.monotonic() == 20.0
        assert clock.perf_counter() == 20.0

    def test_an_empty_script_is_refused(self) -> None:
        """A clock that reads nothing would make every duration zero."""
        with pytest.raises(ValueError):
            ScriptedClock(readings=[])

    def test_everything_else_is_the_real_time_module(self) -> None:
        """``sleep`` is real: the clock scripts readings, not the waiting."""
        clock = ScriptedClock(start=1.0, elapsed=2.0)

        assert clock.sleep is real_time.sleep
        assert clock.monotonic() == 1.0


class TestInstallClock:
    """The clock is installed in the module that reads it."""

    def test_the_module_reads_the_scripted_clock(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The module under test sees the script, not the platform clock."""
        module = types.ModuleType("a_module_that_reads_a_clock")
        setattr(module, "time", real_time)

        install_clock(monkeypatch, module, ScriptedClock(start=7.0, elapsed=1.0))

        clock = getattr(module, "time")
        assert clock.time() == 7.0
        assert clock.time() == 8.0

    def test_the_install_is_undone_by_the_monkeypatch(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """After the test, the module reads the real clock again."""
        module = types.ModuleType("a_module_that_reads_a_clock")
        setattr(module, "time", real_time)

        install_clock(monkeypatch, module, ScriptedClock(start=7.0, elapsed=1.0))
        monkeypatch.undo()

        assert getattr(module, "time") is real_time
