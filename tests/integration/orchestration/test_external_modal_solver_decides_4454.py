"""#4454 — the external modal solver still decides a base that carries an operator.

The repair of #4454 puts a guard on the solver lane: a base with NO modal
operator is not a modal question, so the lane decides nothing. The two other
lines of the table of #4454 must keep deciding, through the executor, on the
phase pair ``formal_extended`` holds:

  * a consistent base carrying an operator   → decided True
  * an inconsistent base carrying an operator → decided False

These two need a real JVM (the reasoner decides), so they live here and not
in the unit file, which needs no solver at all.

Anti-théâtre #1019: where the JVM is available the test must pass GREEN; the
``jvm_session`` autouse fixture in conftest skips a module whose JVM failed to
start. A skip-everywhere outcome = re-théâtre and defeats the guard.

Privacy HARD: synthetic atoms only (``type(rain)``, ``type(wet)``), 0 corpus.
"""

import pytest

from argumentation_analysis.core.config import ModalSolverChoice, settings
from argumentation_analysis.core.jvm_setup import initialize_jvm, is_jvm_started
from argumentation_analysis.core.shared_state import UnifiedAnalysisState
from argumentation_analysis.orchestration.registry_setup import setup_registry
from argumentation_analysis.orchestration.state_writers import (
    CAPABILITY_STATE_WRITERS,
)
from argumentation_analysis.orchestration.workflow_dsl import (
    WorkflowDefinition,
    WorkflowExecutor,
)
from argumentation_analysis.orchestration.workflows import build_formal_extended_workflow

#: The first two lines of the table of #4454 — both bases carry an operator.
CONSISTENT_KB = ["type(rain)", "type(wet)", "[](rain => wet)", "rain"]
INCONSISTENT_KB = ["type(rain)", "[](rain)", "<>(!rain)"]


@pytest.fixture(scope="module")
def jvm():
    """Start the JVM once (idempotent) and require that it started.

    The ``jvm_session`` autouse fixture in conftest skips a module whose JVM
    failed to start, but under ``--disable-jvm-session`` it yields without
    starting anything (jpype is then a stand-in, #4249): this fixture is the
    one that skips."""
    initialize_jvm()
    if not is_jvm_started():
        pytest.skip("the JVM is not started — the modal solver needs a real one")
    return True


@pytest.fixture
def tweety_solver():
    """Force the pure-Java default (TWEETY / SimpleMlReasoner) — the
    always-available, always-deciding modal path (no external binary).

    Track C #1279: the pipeline prefers a vendored SPASS when detected; to
    keep the pure-Java reasoner in the test, opt out of the preference too.
    """
    previous = settings.modal_solver
    previous_prefer = settings.modal_prefer_spass_when_available
    settings.modal_solver = ModalSolverChoice.TWEETY
    object.__setattr__(settings, "modal_prefer_spass_when_available", False)
    try:
        yield
    finally:
        settings.modal_solver = previous
        object.__setattr__(
            settings, "modal_prefer_spass_when_available", previous_prefer
        )


def _modal_pair() -> WorkflowDefinition:
    """The phase pair ``formal_extended`` holds (modal → modal_solver)."""
    from dataclasses import replace

    workflow = build_formal_extended_workflow()
    phases = {phase.name: phase for phase in workflow.phases}
    modal = replace(phases["modal"], depends_on=[])
    solver = phases["modal_solver"]
    assert solver.depends_on == ["modal"]
    return WorkflowDefinition(
        name="formal_extended_modal_pair", phases=[modal, solver]
    )


async def _run_the_pair(formulas):
    registry = setup_registry()
    state = UnifiedAnalysisState("synthetic")
    executor = WorkflowExecutor(registry)
    results = await executor.execute(
        _modal_pair(),
        "ignored",
        context={"formulas": list(formulas)},
        state=state,
        state_writers=CAPABILITY_STATE_WRITERS,
    )
    return results, state


class TestTheSolverStillDecidesABaseWithAnOperator:
    """The guard of #4454 touches only the base without an operator."""

    async def test_a_consistent_base_is_decided_true(self, jvm, tweety_solver):
        results, state = await _run_the_pair(CONSISTENT_KB)

        output = results["modal_solver"].output
        assert output.get("valid") is True, (
            f"#4454: the guard must not touch a base that carries an operator; "
            f"got valid={output.get('valid')!r}, solver={output.get('solver')!r}."
        )
        decided = [
            entry
            for entry in state.modal_analysis_results
            if entry.get("decided_property") == "kb_consistency"
        ]
        assert decided, (
            f"#4454: a decided verdict must reach the state; got "
            f"{state.modal_analysis_results!r}."
        )
        assert decided[0].get("valid") is True

    async def test_an_inconsistent_base_is_decided_false(self, jvm, tweety_solver):
        results, state = await _run_the_pair(INCONSISTENT_KB)

        output = results["modal_solver"].output
        assert output.get("valid") is False, (
            f"#4454: the guard must not touch a base that carries an operator; "
            f"got valid={output.get('valid')!r}, solver={output.get('solver')!r}."
        )
        decided = [
            entry
            for entry in state.modal_analysis_results
            if entry.get("decided_property") == "kb_consistency"
        ]
        assert decided, (
            f"#4454: a decided verdict must reach the state; got "
            f"{state.modal_analysis_results!r}."
        )
        assert decided[0].get("valid") is False
