#!/usr/bin/env python3
"""#4317 — the red control: neutralise the concurrency, the witness must go red.

Each witness added by #4317 proves a TOGETHERNESS: the parties flew
together. A witness that cannot go red proves nothing — it would stay green
on a sequential run, which is exactly the defect #4317 removes. This script
runs each of the seven witnesses with the concurrency neutralised (the
executor gathers one phase at a time, the runner fans one pass at a time) and
checks that the test FAILS.

The timeout of the meeting is shortened (0.4 s instead of the 5 s the tests
use): the control waits for a party that will never come, and how long it
waits is not the point. The verdict — red or green — does not depend on it.

Usage::

    python scripts/ci/red_control_concurrency_claims_4317.py
"""

from __future__ import annotations

import asyncio
import sys
import tempfile
from pathlib import Path
from typing import Any, Callable, List, Tuple, cast
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from argumentation_analysis.orchestration import workflow_dsl  # noqa: E402
from scripts.panel import run_cycle as run_cycle_module  # noqa: E402
from tests.unit.argumentation_analysis.core import (  # noqa: E402
    test_cluedo_oracle_state as oracle_state_file,
)
from tests.unit.argumentation_analysis.evaluation import (  # noqa: E402
    test_fallacy_benchmark as benchmark_file,
)
from tests.unit.argumentation_analysis.orchestration import (  # noqa: E402
    test_dag_parallelism as dag_file,
)
from tests.unit.argumentation_analysis.orchestration import (  # noqa: E402
    test_parallel_execution as parallel_file,
)
from tests.unit.argumentation_analysis.orchestration import (  # noqa: E402
    test_parent_harness_578 as harness_file,
)
from tests.unit.argumentation_analysis.orchestration.rendezvous import (  # noqa: E402
    Rendezvous,
    ThreadRendezvous,
)
from tests.unit.scripts import test_panel_cycle_3374 as panel_file  # noqa: E402

#: The timeout the control gives a party that will never come.
CONTROL_TIMEOUT_S = 0.4


def _short_meeting(parties: int, timeout: float = 5.0) -> Rendezvous:
    """The same meeting, with the control's short timeout."""
    return Rendezvous(parties=parties, timeout=CONTROL_TIMEOUT_S)


def _short_thread_meeting(parties: int, timeout: float = 5.0) -> ThreadRendezvous:
    """The same meeting across threads, with the control's short timeout."""
    return ThreadRendezvous(parties=parties, timeout=CONTROL_TIMEOUT_S)


async def _one_at_a_time(*coros, return_exceptions: bool = False):  # type: ignore[no-untyped-def]
    """A gather that runs its coroutines one at a time."""
    results = []
    for coro in coros:
        try:
            results.append(await coro)
        except Exception as error:  # noqa: BLE001 — the gather's own contract
            if not return_exceptions:
                raise
            results.append(error)
    return results


class _SequentialAsyncio:
    """The real asyncio, with a gather that runs its coroutines one at a time.

    The executor schedules its phases with ``ensure_future`` BEFORE it
    gathers them: a gather that awaits one at a time would therefore find
    the phases already running together, and the witness would stay green.
    The shim keeps the coroutines unscheduled until the gather awaits them.
    """

    def __init__(self, real: object) -> None:
        self._real = real

    def __getattr__(self, name: str):  # type: ignore[no-untyped-def]
        return getattr(self._real, name)

    def ensure_future(self, coro, loop=None):  # type: ignore[no-untyped-def]
        """Do not schedule the coroutine: the gather will await it."""
        return coro

    async def gather(  # type: ignore[no-untyped-def]
        self, *coros, return_exceptions: bool = False
    ):
        return await _one_at_a_time(*coros, return_exceptions=return_exceptions)


def _one_pass_at_a_time(runner, steps):  # type: ignore[no-untyped-def]
    """A fan-out that runs its steps one at a time."""
    return [runner(step) for step in steps]


def _witness(obj: object) -> Callable[..., Any]:
    """A test method, seen as a callable — the tests of the tree are untyped."""
    return cast(Callable[..., Any], obj)


def _run(factory: Callable[[], object]) -> None:
    """Run one coroutine (built by ``factory``) on a private event loop."""
    asyncio.run(factory())  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# The seven witnesses.
# ---------------------------------------------------------------------------


def _mixed_failure_witness() -> None:
    """The level of the executor — the phases are gathered one at a time."""
    with mock.patch.object(
        workflow_dsl, "asyncio", _SequentialAsyncio(asyncio)
    ), mock.patch.object(parallel_file, "Rendezvous", _short_meeting):
        witness = (
            parallel_file.TestParallelPhasesExecuteConcurrently().test_parallel_mixed_success_failure
        )
        _run(witness)


def _context_propagation_witness() -> None:
    """The level of the executor — the phases are gathered one at a time."""
    with mock.patch.object(
        workflow_dsl, "asyncio", _SequentialAsyncio(asyncio)
    ), mock.patch.object(parallel_file, "Rendezvous", _short_meeting):
        witness = (
            parallel_file.TestParallelPhasesExecuteConcurrently().test_parallel_context_propagation
        )
        _run(witness)


def _state_writers_witness() -> None:
    """The level of the executor — the phases are gathered one at a time."""
    with mock.patch.object(
        workflow_dsl, "asyncio", _SequentialAsyncio(asyncio)
    ), mock.patch.object(parallel_file, "Rendezvous", _short_meeting):
        witness = (
            parallel_file.TestParallelPhasesExecuteConcurrently().test_state_writers_called_for_parallel_phases
        )
        _run(witness)


def _dag_state_writers_witness() -> None:
    """The level of the executor — the phases are gathered one at a time."""
    registry = getattr(dag_file.parallel_registry, "__wrapped__")()
    with mock.patch.object(
        workflow_dsl, "asyncio", _SequentialAsyncio(asyncio)
    ), mock.patch.object(dag_file, "Rendezvous", _short_meeting):
        witness = _witness(
            dag_file.TestDAGParallelism().test_each_phase_writer_fills_its_own_field
        )
        _run(lambda: witness(registry))


def _benchmark_witness() -> None:
    """The benchmark runner — the cases are gathered one at a time."""
    with tempfile.TemporaryDirectory() as directory:
        with mock.patch.object(asyncio, "gather", _one_at_a_time), mock.patch.object(
            benchmark_file, "Rendezvous", _short_meeting
        ):
            witness = _witness(
                benchmark_file.TestBenchmarkExecution().test_run_benchmark_parallel
            )
            _run(lambda: witness(Path(directory)))


def _parent_harness_witness() -> None:
    """The per-argument harness — the arguments are gathered one at a time."""
    with mock.patch.object(asyncio, "gather", _one_at_a_time), mock.patch.object(
        harness_file, "Rendezvous", _short_meeting
    ):
        witness = (
            harness_file.TestInvokeHierarchicalFallacyPerArgument().test_parallel_execution_with_mocked_plugin
        )
        _run(witness)


def _panel_batch_witness() -> None:
    """The cycle runner — the passes of the group are run one at a time."""
    with tempfile.TemporaryDirectory() as directory:
        with mock.patch.object(
            run_cycle_module, "run_parallel", _one_pass_at_a_time
        ), mock.patch.object(panel_file, "ThreadRendezvous", _short_thread_meeting):
            witness = _witness(
                panel_file.TestCycle().test_a_batch_family_submits_its_passes_together
            )
            witness(Path(directory))


WITNESSES: Tuple[Tuple[str, Callable[[], None]], ...] = (
    ("executor, mixed success/failure", _mixed_failure_witness),
    ("executor, context propagation", _context_propagation_witness),
    ("executor, state writers", _state_writers_witness),
    ("executor, DAG state writers", _dag_state_writers_witness),
    ("benchmark runner, parallel modes", _benchmark_witness),
    ("parent harness, per-argument walks", _parent_harness_witness),
    ("cycle runner, batch family", _panel_batch_witness),
)


def main() -> int:
    """Run every control; return 1 if a witness stayed green."""
    failures: List[str] = []
    for name, control in WITNESSES:
        try:
            control()
        except AssertionError:
            print(f"RED    {name} — the witness went red (as it must)")
        except Exception as error:  # noqa: BLE001 — the reason is reported
            failures.append(f"{name}: {type(error).__name__}: {error}")
            print(f"ERROR  {name} — {type(error).__name__}: {error}")
        else:
            failures.append(f"{name}: stayed green")
            print(f"GREEN  {name} — the witness stayed green: it proves nothing")
    print()
    if failures:
        print(f"{len(failures)} control(s) did not go red:")
        for failure in failures:
            print(f"  - {failure}")
        return 1
    print(f"{len(WITNESSES)} controls: every witness of #4317 goes red.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
