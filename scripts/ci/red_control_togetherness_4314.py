#!/usr/bin/env python3
"""#4314 — the red control: neutralise the concurrency, the witness must go red.

Each converted witness proves a TOGETHERNESS: the calls flew together. A
witness that cannot go red proves nothing — it would stay green on a
sequential run, which is exactly the defect #4314 removes. This script runs
each of the six converted witnesses with the concurrency neutralised (the
gather runs one call at a time) and checks that the test FAILS.

The timeout of the meeting is shortened (0.4 s instead of the 5 s the tests
use): the control waits for a party that will never come, and how long it
waits is not the point. The verdict — red or green — does not depend on it.

Usage::

    python scripts/ci/red_control_togetherness_4314.py
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from typing import Callable, List, Tuple
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import argumentation_analysis.core.reading_window as reading_window  # noqa: E402
from argumentation_analysis.core.cluedo_oracle_state import (  # noqa: E402
    CluedoOracleState,
)
from tests.integration.workers import (
    worker_oracle_integration as oracle_file,
)  # noqa: E402
from tests.unit.argumentation_analysis.orchestration.rendezvous import (  # noqa: E402
    Rendezvous,
)
from tests.unit.argumentation_analysis.plugins import (  # noqa: E402
    test_k_call_concurrency_3446 as kcall_file,
)
from tests.unit.utils import test_unified_pipeline as pipeline_file  # noqa: E402

#: The timeout the control gives a party that will never come.
CONTROL_TIMEOUT_S = 0.4


def _short_meeting(parties: int, timeout: float = 5.0) -> Rendezvous:
    """The same meeting, with the control's short timeout."""
    return Rendezvous(parties=parties, timeout=CONTROL_TIMEOUT_S)


def _run(factory: Callable[[], object]) -> None:
    """Run one coroutine (built by ``factory``) on a private event loop."""
    asyncio.run(factory())  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# The six witnesses.
# ---------------------------------------------------------------------------


def _helper_witness() -> None:
    """The helper's bound=k half — the gather is forced to one at a time."""
    original = reading_window.gather_k_calls

    async def _one_at_a_time(calls, bound=None):  # type: ignore[no-untyped-def]
        return await original(calls, bound=1)

    with mock.patch.object(
        reading_window, "gather_k_calls", _one_at_a_time
    ), mock.patch.object(kcall_file, "Rendezvous", _short_meeting):
        witness = kcall_file.TestTheHelper().test_the_bound_is_honoured_not_ignored
        _run(witness)


def _extraction_witness() -> None:
    """The extraction site — the bound knob drops to one call in flight."""
    with mock.patch.object(reading_window, "K_CALL_CONCURRENCY", 1), mock.patch.object(
        kcall_file, "Rendezvous", _short_meeting
    ):
        witness = (
            kcall_file.TestExtractionFliesConcurrently().test_k_sleeping_calls_answer_in_ceil_k_over_bound_waves
        )
        witness()  # type: ignore[no-untyped-call]


def _wide_net_witness() -> None:
    """The wide-net site — the bound knob drops to one call in flight."""
    with mock.patch.object(reading_window, "K_CALL_CONCURRENCY", 1), mock.patch.object(
        kcall_file, "Rendezvous", _short_meeting
    ):
        witness = (
            kcall_file.TestWideNetFliesConcurrently().test_k_sleeping_chunks_answer_in_one_wave
        )
        _run(witness)


def _one_shot_witness() -> None:
    """The one-shot site — the bound knob drops to one call in flight."""
    with mock.patch.object(reading_window, "K_CALL_CONCURRENCY", 1), mock.patch.object(
        kcall_file, "Rendezvous", _short_meeting
    ):
        witness = (
            kcall_file.TestOneShotFliesConcurrently().test_k_sleeping_chunks_answer_in_one_wave
        )
        _run(witness)


def _pipeline_witness() -> None:
    """The batch site — the worker bound drops to one worker in flight."""
    real_config = pipeline_file.AnalysisConfig  # type: ignore[attr-defined]

    def _one_worker(**kwargs):  # type: ignore[no-untyped-def]
        kwargs["max_workers"] = 1
        return real_config(**kwargs)

    with mock.patch.object(
        pipeline_file, "AnalysisConfig", _one_worker
    ), mock.patch.object(pipeline_file, "Rendezvous", _short_meeting):
        witness = (
            pipeline_file.TestUnifiedAnalysisPipeline().test_analyze_batch_parallel
        )
        _run(witness)


def _oracle_witness() -> None:
    """The oracle site — the Oracle serialises its dataset calls.

    The control acts on the **Oracle**, not on the test: a lock around the
    dataset call makes the Oracle answer one query at a time, and the
    meeting — which stands inside that call — can no longer be held.
    """
    lock = asyncio.Lock()
    real_query_oracle = CluedoOracleState.query_oracle

    async def _serialised_query_oracle(self, *args, **kwargs):  # type: ignore[no-untyped-def]
        async with lock:
            return await real_query_oracle(self, *args, **kwargs)

    with mock.patch.object(
        CluedoOracleState, "query_oracle", _serialised_query_oracle
    ), mock.patch.object(oracle_file, "Rendezvous", _short_meeting):
        witness = (
            oracle_file.TestOraclePerformanceIntegration().test_concurrent_oracle_operations
        )
        _run(lambda: witness(None))


WITNESSES: Tuple[Tuple[str, Callable[[], None]], ...] = (
    ("helper bound=k", _helper_witness),
    ("fact extraction", _extraction_witness),
    ("wide net", _wide_net_witness),
    ("one-shot", _one_shot_witness),
    ("batch parallel", _pipeline_witness),
    ("oracle concurrent", _oracle_witness),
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
    print(f"{len(WITNESSES)} controls: every converted witness goes red.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
