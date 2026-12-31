# -*- coding: utf-8 -*-
"""#4356 — a nested session decides for itself whether it has a JVM.

The caller's ``--disable-jvm-session`` is the caller's decision about the
caller's session, and it was travelling to the nested session: pytest reads
``PYTEST_ADDOPTS`` with ``shlex`` and merges the tokens into its own argv
before parsing (``_pytest/config/__init__.py``), so the token was the parsed
option in the child too.

Two failures came of it, both measured on the sweep of 2026-12-30 (the flag
is how a neighbour sweep passes it):

* a nested session with its own ``pytest.ini`` — where the option is not
  registered — exits 4: "unrecognized arguments: --disable-jvm-session"
  (``tests/unit/test_spinning_threads_2538.py``);
* a nested session under the repository root mocks jpype and skips what
  needs a real JVM, and the tests that follow it fail on the stand-in
  (``tests/unit/test_tweety_bridge_fixture_singleton_2664.py``,
  ``tests/integration/workers/test_worker_e2e_disagreement_2862.py``).

The repair: the option does not travel to the child, and neither does the
decision the caller's session exported — the child decides, from its own
argv. A value the caller passes in ``env`` still travels: a caller that
means it says so.

The witnesses: the token is removed from what the child reads; the child
sees no option and no exported decision; a nested pytest session parses no
option; a caller that means it still gets it.
"""

from __future__ import annotations

import json
import sys
from typing import Any

import pytest

from tests import nested_pytest

# ``tests/nested_pytest.py`` is untyped — the module predates the
# annotations. The aliases keep the calls to it out of mypy's reach, without
# weakening this file.
run_bounded: Any = nested_pytest.run_bounded
run_probe: Any = nested_pytest.run_probe
_without_jvm_session_option: Any = nested_pytest._without_jvm_session_option

# The child reports what it sees: its argv, the addopts it was given, and the
# decision its environment carries. Booleans and names only.
_CHILD = """
import json
import os
import sys

print(
    json.dumps(
        {
            "argv": sys.argv,
            "addopts": os.environ.get("PYTEST_ADDOPTS", ""),
            "decision": os.environ.get("PYTEST_JVM_SESSION_DISABLED"),
        }
    )
)
"""

# A nested pytest session asks the option itself, and the decision the
# environment carries.
_PROBE = """
import os


def test_the_nested_session_decides_for_itself(request):
    assert request.config.getoption("--disable-jvm-session") is False, (
        "the caller's option reached the nested session"
    )
    assert os.environ.get("PYTEST_JVM_SESSION_DISABLED") is None, (
        "the caller's decision reached the nested session"
    )
"""


def _child_report(env: dict[str, str] | None = None) -> dict[str, Any]:
    """What the child sees, as a dict."""
    done = run_bounded([sys.executable, "-c", _CHILD], env=env)
    lines = [line for line in done.stdout.splitlines() if line.startswith("{")]
    assert lines, f"the child said nothing: {done.stdout!r} {done.stderr!r}"
    report: dict[str, Any] = json.loads(lines[-1])
    return report


class TestTheOptionIsNotInherited:
    def test_the_token_is_removed_and_the_rest_is_kept(self) -> None:
        assert (
            _without_jvm_session_option("--disable-jvm-session -p no:cacheprovider")
            == "-p no:cacheprovider"
        )

    def test_an_addopts_without_the_option_is_left_alone(self) -> None:
        assert (
            _without_jvm_session_option("-p no:cacheprovider") == "-p no:cacheprovider"
        )

    def test_the_child_reads_neither_the_option_nor_the_decision(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv(
            "PYTEST_ADDOPTS", "--disable-jvm-session -p no:cacheprovider"
        )
        monkeypatch.setenv("PYTEST_JVM_SESSION_DISABLED", "1")

        report = _child_report()

        assert "--disable-jvm-session" not in report["addopts"], report
        assert "--disable-jvm-session" not in report["argv"], report
        assert report["decision"] is None, report

    def test_a_caller_that_means_it_still_passes_the_option(self) -> None:
        """The repair is not a prohibition: a caller that decides its child
        has no JVM says so, and the child is told."""
        report = _child_report(
            env={
                "PYTEST_ADDOPTS": "--disable-jvm-session",
                "PYTEST_JVM_SESSION_DISABLED": "1",
            }
        )

        assert "--disable-jvm-session" in report["addopts"], report
        assert report["decision"] == "1", report

    def test_a_nested_pytest_session_parses_no_option(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The end to end: a real nested session, launched the way the sweep
        launches one, decides that it has a JVM of its own."""
        monkeypatch.setenv(
            "PYTEST_ADDOPTS", "--disable-jvm-session -p no:cacheprovider"
        )
        monkeypatch.setenv("PYTEST_JVM_SESSION_DISABLED", "1")

        returncode, out, err = run_probe("4356", {"probe_4356.py": _PROBE})

        assert returncode == 0, f"{out}\n{err}"
        assert "1 passed" in out, f"{out}\n{err}"
