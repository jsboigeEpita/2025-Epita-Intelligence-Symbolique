# -*- coding: utf-8 -*-
"""#4249 — under ``--disable-jvm-session`` no process reports a started JVM.

Measured on main (base sweep of 504 paths at ``-n 4``, the flag passed the
way a neighbour sweep passes it, through ``PYTEST_ADDOPTS``):

* the controller kept the REAL ``jpype`` module. The early mock is installed
  from ``sys.argv`` (``tests/_jvm_session_flag.py::propagate_argv_to_env``),
  which never sees an addopts flag, while ``export_flag_from_config`` reads
  the parsed option and exports ``PYTEST_JVM_SESSION_DISABLED=1`` to the
  workers: controller real, workers mocked. A serial run under the same
  addopts was not mocked at all — its JVM tests ran on a REAL JVM, started
  by the test modules' own fixtures against the flag;
* the mock was a bare ``MagicMock``: ``isJVMStarted()`` answered a truthy
  mock object, so ``jvm_setup.is_jvm_started()`` said "started" and
  ``initialize_jvm()`` returned True on its "already started" branch — and
  11 JVM/clingo tests turned red on that lie in the workers.

The witnesses pin the two halves: the addopts flag decides the mock for the
controller too, and the stand-in never claims a started JVM nor lets
``initialize_jvm()`` succeed.
"""

import os
import sys
from unittest.mock import MagicMock

import pytest

from tests import _jvm_session_flag as flag
from tests.nested_pytest import both, run_probe

_XDIST_WORKER_MARKER = "PYTEST_XDIST_WORKER"
_ADDOPTS_FLAG = "--disable-jvm-session -p no:cacheprovider"


def _controller(monkeypatch: pytest.MonkeyPatch, argv: list[str]) -> None:
    """Model a controller bootstrap: not a worker, argv without the flag, the
    decision variable absent and put back by monkeypatch at teardown."""
    monkeypatch.delenv(_XDIST_WORKER_MARKER, raising=False)
    monkeypatch.setenv(flag.JVM_SESSION_DISABLED_ENV, "")
    monkeypatch.delenv(flag.JVM_SESSION_DISABLED_ENV)
    monkeypatch.setattr(sys, "argv", argv)


class TestTheAddoptsFlagReachesTheBootstrap:
    """A flag in ``PYTEST_ADDOPTS`` is the same option as a flag on argv."""

    def test_the_addopts_flag_exports_the_decision(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """BORN RED on main: the bootstrap read ``sys.argv`` only, so an
        addopts flag left the controller's jpype real while the workers saw
        the exported variable."""
        _controller(monkeypatch, ["pytest", "-q", "tests/unit"])
        monkeypatch.setenv("PYTEST_ADDOPTS", _ADDOPTS_FLAG)
        flag.propagate_argv_to_env()
        assert os.environ.get(flag.JVM_SESSION_DISABLED_ENV) == "1"

    def test_a_worker_stays_inert_with_the_addopts_flag(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The worker inherits the decision; the bootstrap touches nothing."""
        monkeypatch.setenv(_XDIST_WORKER_MARKER, "gw0")
        monkeypatch.delenv(flag.JVM_SESSION_DISABLED_ENV, raising=False)
        monkeypatch.setenv("PYTEST_ADDOPTS", _ADDOPTS_FLAG)
        monkeypatch.setattr(sys, "argv", ["-c", "--workerinput", "pytest"])
        flag.propagate_argv_to_env()
        assert flag.JVM_SESSION_DISABLED_ENV not in os.environ

    def test_an_addopts_without_the_flag_clears_an_inherited_one(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _controller(monkeypatch, ["pytest", "-q", "tests/unit"])
        monkeypatch.setenv(flag.JVM_SESSION_DISABLED_ENV, "1")
        monkeypatch.setenv("PYTEST_ADDOPTS", "-p no:cacheprovider")
        flag.propagate_argv_to_env()
        assert flag.JVM_SESSION_DISABLED_ENV not in os.environ


_AGREEMENT_PROBE = """
import sys
from unittest.mock import MagicMock


def test_jpype_mocked_if_and_only_if_the_option_is_set(request):
    option_on = bool(request.config.getoption("--disable-jvm-session"))
    mocked = isinstance(sys.modules.get("jpype"), MagicMock)
    assert mocked == option_on, (
        "#4249: --disable-jvm-session=%r but jpype mocked=%r — one reader "
        "saw the addopts flag and the other did not" % (option_on, mocked)
    )
"""

_STAND_IN_PROBE = """
import sys
from unittest.mock import MagicMock


def test_the_stand_in_never_reports_a_started_jvm():
    import jpype

    assert isinstance(jpype, MagicMock), "the flag did not install the stand-in"
    assert jpype.isJVMStarted() is False, jpype.isJVMStarted()
    from argumentation_analysis.core import jvm_setup

    assert jvm_setup.is_jvm_started() is False, jvm_setup.is_jvm_started()
    assert (
        jvm_setup.initialize_jvm() is False
    ), "initialize_jvm() reported a JVM a stand-in cannot start"
"""


class TestTheAddoptsFlagMocksTheWholeSession:
    """The guard the unit tests above cannot be: the option in the
    environment reaches ``getoption`` in every process, while the early mock
    read only argv."""

    def test_serially_with_the_flag_only_in_the_environment(self) -> None:
        """BORN RED on main: the serial controller kept the real jpype."""
        returncode, out, err = run_probe(
            "4249",
            {"probe_4249_agreement.py": _AGREEMENT_PROBE},
            env={"PYTEST_ADDOPTS": _ADDOPTS_FLAG},
        )
        assert returncode == 0 and "1 passed" in out, both(out, err)

    def test_under_xdist_with_the_flag_only_in_the_environment(self) -> None:
        pytest.importorskip("xdist", reason="pytest-xdist is not installed here")
        returncode, out, err = run_probe(
            "4249",
            {"probe_4249_agreement.py": _AGREEMENT_PROBE},
            "-n",
            "1",
            env={"PYTEST_ADDOPTS": _ADDOPTS_FLAG},
        )
        assert returncode == 0 and "1 passed" in out, both(out, err)


class TestTheStandInIsNotAJvm:
    def test_the_mock_never_reports_the_jvm_started(self) -> None:
        """BORN RED on main: the mock answered truthy to isJVMStarted()."""
        returncode, out, err = run_probe(
            "4249",
            {"probe_4249_stand_in.py": _STAND_IN_PROBE},
            "--disable-jvm-session",
        )
        assert returncode == 0 and "1 passed" in out, both(out, err)
