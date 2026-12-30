# -*- coding: utf-8 -*-
"""#4355 — the walk's budget is derived where the walk runs.

The listing under a child is bounded by ``listing_budget()``, and that budget
is derived from the number of workers sharing the seat (#3702: a fixed 60 s
was outrun under four workers on a degraded machine, the same node passing
alone in 79 s). But ``run_bounded`` strips every ``PYTEST_XDIST_*`` from the
child, so the nested session — the only place the walk runs in a gate run —
read one worker and kept the base 60 s, while the seat was running four:
the scaling never fired where it was needed.

Measured 30/12 on this seat: the listing answers in ~1 s at rest, and did not
answer within 60 s under the neighbour sweep's load, where the parent test of
a nested session turned red for a reason that had nothing to do with what it
tests. The listing's cost is not the contention between listings (four at
once: 1.47–1.78 s; eight at once: 1.80–2.14 s), so the budget is the lever.

The count now travels to the child under its own name, ``SEAT_WORKERS_ENV``:
the child stays a session of its own (#2619), the name survives the launchers
that drop the ``PYTEST_XDIST_*`` prefix, and the budget is derived from the
load it really runs under.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from typing import Any

import pytest

from tests import nested_pytest

_CHILD = (
    "import json, os; "
    "from tests.nested_pytest import SEAT_WORKERS_ENV, listing_budget; "
    "print(json.dumps({"
    "'seat': os.environ.get(SEAT_WORKERS_ENV), "
    "'worker': os.environ.get('PYTEST_XDIST_WORKER'), "
    "'worker_count': os.environ.get('PYTEST_XDIST_WORKER_COUNT'), "
    "'budget': listing_budget()}))"
)


def _child_env(**env: str) -> dict[str, Any]:
    """What a nested session reads: the seat it shares, and its budget."""
    done = nested_pytest.run_bounded(  # type: ignore[no-untyped-call]
        [sys.executable, "-c", _CHILD], env=env or None
    )
    assert done.returncode == 0, done.stderr
    seen: dict[str, Any] = json.loads(done.stdout.strip().splitlines()[-1])
    return seen


def test_the_seats_worker_count_reaches_the_nested_session(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The budget is derived in the session that runs the walk."""
    monkeypatch.delenv(nested_pytest.SEAT_WORKERS_ENV, raising=False)
    monkeypatch.setenv("PYTEST_XDIST_WORKER", "gw2")
    monkeypatch.setenv("PYTEST_XDIST_WORKER_COUNT", "2")
    seen = _child_env()
    assert seen["seat"] == "2"
    assert seen["budget"] == 2 * nested_pytest.LISTING_BASE


def test_the_child_is_still_not_a_worker_of_the_callers_run(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """#2619 holds: the seat's count is not a worker identity."""
    monkeypatch.delenv(nested_pytest.SEAT_WORKERS_ENV, raising=False)
    monkeypatch.setenv("PYTEST_XDIST_WORKER", "gw2")
    monkeypatch.setenv("PYTEST_XDIST_WORKER_COUNT", "2")
    seen = _child_env()
    assert seen["worker"] is None
    assert seen["worker_count"] is None


def test_the_launchers_word_wins_over_the_ambient_one(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A launcher that says how many workers share the seat is believed."""
    monkeypatch.setenv(nested_pytest.SEAT_WORKERS_ENV, "4")
    seen = _child_env(**{nested_pytest.SEAT_WORKERS_ENV: "1"})
    assert seen["seat"] == "1"
    assert seen["budget"] == nested_pytest.LISTING_BASE


def test_the_budget_reads_the_seats_count(monkeypatch: pytest.MonkeyPatch) -> None:
    """One budget per worker sharing the seat, capped (#3702's shape)."""
    monkeypatch.delenv("PYTEST_XDIST_WORKER_COUNT", raising=False)
    monkeypatch.delenv(nested_pytest.SEAT_WORKERS_ENV, raising=False)
    assert nested_pytest.listing_budget() == nested_pytest.LISTING_BASE

    monkeypatch.setenv(nested_pytest.SEAT_WORKERS_ENV, "3")
    assert nested_pytest.listing_budget() == 3 * nested_pytest.LISTING_BASE

    monkeypatch.setenv(
        nested_pytest.SEAT_WORKERS_ENV,
        str(nested_pytest.LISTING_MAX_FACTOR + 1),
    )
    assert (
        nested_pytest.listing_budget()
        == nested_pytest.LISTING_MAX_FACTOR * nested_pytest.LISTING_BASE
    )

    monkeypatch.setenv(nested_pytest.SEAT_WORKERS_ENV, "abc")
    assert nested_pytest.listing_budget() == nested_pytest.LISTING_BASE

    # The seat counts at least the caller: a count of zero or less is not a
    # seat, and the budget stays the base.
    monkeypatch.setenv(nested_pytest.SEAT_WORKERS_ENV, "0")
    assert nested_pytest.workers_sharing_the_seat() == 1
    assert nested_pytest.listing_budget() == nested_pytest.LISTING_BASE

    monkeypatch.setenv(nested_pytest.SEAT_WORKERS_ENV, "-3")
    assert nested_pytest.workers_sharing_the_seat() == 1


def test_the_launchers_word_wins_over_the_workers_own(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Two carriers, one seat: the launcher's word is the seat's."""
    monkeypatch.setenv("PYTEST_XDIST_WORKER_COUNT", "4")
    monkeypatch.setenv(nested_pytest.SEAT_WORKERS_ENV, "2")
    assert nested_pytest.listing_budget() == 2 * nested_pytest.LISTING_BASE


def test_the_count_crosses_a_launcher_that_drops_the_prefix(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The count travels under a name no launcher of a nested session drops.

    ``run_bounded`` is not the only launcher: the nested-egress witness
    starts its child with the caller's environment minus ``PYTEST_XDIST_*``
    and ``PYTEST_CURRENT_TEST``. A count under that prefix would be dropped
    there, and the walk's budget would fall back to its base — the defect
    again, on that path.
    """
    assert not nested_pytest.SEAT_WORKERS_ENV.startswith("PYTEST_XDIST_")
    monkeypatch.setenv("PYTEST_XDIST_WORKER", "gw2")
    monkeypatch.setenv(nested_pytest.SEAT_WORKERS_ENV, "2")
    env = {
        name: value
        for name, value in os.environ.items()
        if not name.startswith("PYTEST_XDIST_") and name != "PYTEST_CURRENT_TEST"
    }
    done = subprocess.run(
        [sys.executable, "-c", _CHILD],
        cwd=nested_pytest.ROOT,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
    )
    assert done.returncode == 0, done.stderr
    seen: dict[str, Any] = json.loads(done.stdout.strip().splitlines()[-1])
    assert seen["worker"] is None
    assert seen["seat"] == "2"
    assert seen["budget"] == 2 * nested_pytest.LISTING_BASE
