"""Tests verifying DAG-level parallelism in WorkflowExecutor (#505).

The executor already uses asyncio.gather() to run independent phases
within a DAG level concurrently. These tests verify this behavior.
"""

import asyncio
from unittest.mock import MagicMock, AsyncMock

import pytest

from argumentation_analysis.orchestration.workflow_dsl import (
    WorkflowBuilder,
    WorkflowExecutor,
)
from tests.unit.argumentation_analysis.orchestration.rendezvous import Rendezvous


@pytest.fixture
def parallel_registry():
    """Registry with slow async invoke callables for parallelism testing."""
    registry = MagicMock()

    async def slow_invoke_A(input_text, ctx):
        await asyncio.sleep(0.1)
        return {"phase": "A", "slept": 0.1}

    async def slow_invoke_B(input_text, ctx):
        await asyncio.sleep(0.1)
        return {"phase": "B", "slept": 0.1}

    async def slow_invoke_C(input_text, ctx):
        await asyncio.sleep(0.1)
        return {"phase": "C", "slept": 0.1}

    async def slow_invoke_D(input_text, ctx):
        await asyncio.sleep(0.1)
        return {"phase": "D", "slept": 0.1}

    invokers = {
        "cap_A": slow_invoke_A,
        "cap_B": slow_invoke_B,
        "cap_C": slow_invoke_C,
        "cap_D": slow_invoke_D,
    }

    registry.invokers = invokers

    def find_for_capability(cap):
        provider = MagicMock()
        provider.invoke = invokers.get(cap)
        provider.name = f"provider_{cap}"
        return [provider] if provider.invoke else []

    registry.find_for_capability = find_for_capability
    return registry


class TestDAGParallelism:
    """Verify phases at same DAG level execute concurrently."""

    async def test_parallel_phases_run_concurrently(self, parallel_registry):
        """Two independent phases (A, B) are both started before either ends."""
        meeting = Rendezvous(parties=2)
        for name in ("A", "B"):
            parallel_registry.invokers[f"cap_{name}"] = meeting.invoke({"phase": name})
        wf = (
            WorkflowBuilder("test_parallel")
            .add_phase("A", capability="cap_A")
            .add_phase("B", capability="cap_B")
            .build()
        )

        executor = WorkflowExecutor(parallel_registry)
        results = await executor.execute(wf, "test input")

        assert results["A"].status.value == "completed"
        assert results["B"].status.value == "completed"

    async def test_diamond_dag_parallel(self, parallel_registry):
        """Diamond DAG: A → B,C → D. B and C should run concurrently."""
        meeting = Rendezvous(parties=2)
        for name in ("B", "C"):
            parallel_registry.invokers[f"cap_{name}"] = meeting.invoke({"phase": name})
        wf = (
            WorkflowBuilder("test_diamond")
            .add_phase("A", capability="cap_A")
            .add_phase("B", capability="cap_B", depends_on=["A"])
            .add_phase("C", capability="cap_C", depends_on=["A"])
            .add_phase("D", capability="cap_D", depends_on=["B", "C"])
            .build()
        )

        executor = WorkflowExecutor(parallel_registry)
        results = await executor.execute(wf, "test input")

        for name in ["A", "B", "C", "D"]:
            assert results[name].status.value == "completed", f"{name} not completed"

    async def test_execution_order_groups(self, parallel_registry):
        """Verify get_execution_order produces correct level groups."""
        wf = (
            WorkflowBuilder("test_order")
            .add_phase("A", capability="cap_A")
            .add_phase("B", capability="cap_B", depends_on=["A"])
            .add_phase("C", capability="cap_C", depends_on=["A"])
            .add_phase("D", capability="cap_D", depends_on=["B", "C"])
            .build()
        )

        levels = wf.get_execution_order()
        assert levels == [["A"], ["B", "C"], ["D"]]

    async def test_each_phase_writer_fills_its_own_field(self, parallel_registry):
        """Each phase of the level writes its own field.

        The two phases of the level meet before either ends — the witness is
        the meeting. What this does NOT prove: that the writers are free of
        a race. The executor calls them one after the other, once the level
        is over, so no race can be observed here; the claim would need a
        writer that runs while the other one writes.
        """
        meeting = Rendezvous(parties=2, timeout=5.0)
        for name in ("A", "B"):
            parallel_registry.invokers[f"cap_{name}"] = meeting.invoke_arrive(
                {"phase": name}
            )

        state = MagicMock()
        state.field_A = None
        state.field_B = None

        def writer_A(output, st, ctx):
            st.field_A = output.get("phase")

        def writer_B(output, st, ctx):
            st.field_B = output.get("phase")

        wf = (
            WorkflowBuilder("test_state_race")
            .add_phase("A", capability="cap_A")
            .add_phase("B", capability="cap_B")
            .build()
        )

        executor = WorkflowExecutor(parallel_registry)
        await executor.execute(
            wf,
            "test input",
            state=state,
            state_writers={"cap_A": writer_A, "cap_B": writer_B},
        )

        assert meeting.held
        assert state.field_A == "A"
        assert state.field_B == "B"
