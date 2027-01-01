"""#4454 — the external modal solver decides nothing on a base with no modal operator.

Since #4301 the sibling phase (``_invoke_modal_logic``) records a base with no
modal operator as NOT ASKED: the lens was pointed at a propositional base, so
no modal question was asked and no verdict may be decided. The solver lane
read no predicate — it routed the same base to the solver and wrote
"valid: true — Knowledge base is consistent" into ``modal_analysis_results``,
next to the phase that had said the opposite.

This file holds the witness of that line through the executor, on the phase
pair ``formal_extended`` holds (modal → modal_solver), and the witness that
the state writer writes nothing for that answer.

The two other lines of the table — a base that DOES carry an operator, decided
True and decided False — need the JVM and live in
``tests/integration/test_external_modal_solver_decides_4454.py``.

This witness needs no JVM and no model: the whole point is that no solver is
called. Privacy HARD: synthetic atoms only (``type(rain)``, ``type(wet)``),
0 corpus.
"""

import logging

import pytest

from argumentation_analysis.core.shared_state import UnifiedAnalysisState
from argumentation_analysis.orchestration.registry_setup import setup_registry
from argumentation_analysis.orchestration.state_writers import (
    CAPABILITY_STATE_WRITERS,
    _write_external_modal_solver_to_state,
)
from argumentation_analysis.orchestration.workflow_dsl import (
    PhaseStatus,
    WorkflowDefinition,
    WorkflowExecutor,
)
from argumentation_analysis.orchestration.workflows import build_formal_extended_workflow

#: The third line of the table of #4454: a base that carries NO modal
#: operator — the modal parser would read it as propositional.
NO_OPERATOR_KB = ["type(rain)", "type(wet)", "(rain => wet)", "rain"]


def _modal_pair() -> WorkflowDefinition:
    """The phase pair ``formal_extended`` holds, as that workflow defines it.

    The two phases keep their capability, their optionality and their
    dependency on each other. The modal phase's own upstream
    (``nl_to_logic``) is not part of the pair: the witness supplies the base
    directly, the way the modal phase reads it.
    """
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
    """Run the pair through the executor and return (results, state)."""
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


class TestExternalModalSolverOnABaseWithoutOperator:
    """The solver lane must not decide what the modal phase did not ask."""

    async def test_the_solver_phase_decides_nothing(self):
        """The solver phase answers « not asked », with the reason, and no
        verdict — the same words the modal phase uses."""
        results, _state = await _run_the_pair(NO_OPERATOR_KB)

        solver = results["modal_solver"]
        output = solver.output
        assert isinstance(output, dict), (
            f"#4454: the solver phase must answer a dict, got {type(output)!r}."
        )
        assert output.get("valid") is None, (
            f"#4454 REGRESSION: no modal question was asked, so no verdict may "
            f"be decided; got valid={output.get('valid')!r}."
        )
        assert output.get("modal_status") == "not-asked:no-modal-operator", (
            f"#4454: the status must name the cause; got "
            f"{output.get('modal_status')!r}."
        )
        assert output.get("solver") == "not-asked", (
            f"#4454: no solver may be named — none was called; got "
            f"{output.get('solver')!r}."
        )
        assert "no modal operator" in str(output.get("message")), (
            f"#4454: the message must say why; got {output.get('message')!r}."
        )

    async def test_the_modal_phase_says_the_same_thing(self):
        """The pair does not contradict itself: both phases record the same
        question as not asked."""
        results, _state = await _run_the_pair(NO_OPERATOR_KB)

        modal = results["modal"].output
        solver = results["modal_solver"].output
        assert modal.get("modal_status") == "not-asked:no-modal-operator", (
            f"#4454: the modal phase must keep its own answer; got "
            f"{modal.get('modal_status')!r}."
        )
        assert (
            solver.get("modal_status") == modal.get("modal_status")
        ), (
            f"#4454: the pair may not disagree on a base that carries no modal "
            f"operator; modal={modal.get('modal_status')!r}, "
            f"solver={solver.get('modal_status')!r}."
        )
        assert modal.get("valid") is None and solver.get("valid") is None, (
            "#4454: a phase and its solver may not disagree on a base that "
            "carries no modal operator."
        )

    async def test_no_solver_entry_reaches_the_state(self):
        """The state keeps the modal phase's own record and NOTHING from the
        solver: a decided entry (the solver's ``kb_consistency``) would tell
        the reader the base was consistent — about a propositional base."""
        results, state = await _run_the_pair(NO_OPERATOR_KB)

        # The lane ANSWERED — it did not fail. An absent entry then means
        # "nothing was written", not "nothing could be written": without this
        # the witness would pass on a seat where the solver simply crashed.
        solver = results["modal_solver"]
        assert solver.status == PhaseStatus.COMPLETED, (
            f"#4454: the lane must answer, not fail; status={solver.status!r}, "
            f"error={solver.error!r}."
        )
        assert not (isinstance(solver.output, dict) and solver.output.get("error")), (
            f"#4454: the lane must answer, not fail; output={solver.output!r}."
        )

        decided = [
            entry
            for entry in state.modal_analysis_results
            if entry.get("decided_property") == "kb_consistency"
            or entry.get("valid") is True
            or entry.get("valid") is False
        ]
        assert decided == [], (
            f"#4454 REGRESSION: the solver wrote a verdict on a base with no "
            f"modal operator: {decided!r}."
        )


class TestTheStateWriterSaysWhatItDidNotWrite:
    """The writer says why it wrote nothing."""

    def test_it_writes_nothing_and_says_so(self, caplog):
        state = UnifiedAnalysisState("synthetic")
        answer = {
            "formulas": list(NO_OPERATOR_KB),
            "valid": None,
            "modalities": ["none_detected"],
            "logic_type": "modal",
            "solver": "not-asked",
            "degraded": False,
            "message": (
                "not-asked:no-modal-operator — the base holds no modal "
                "operator ([] / <>), so no modal question was asked and no "
                "verdict was decided (#4454)."
            ),
            "modal_status": "not-asked:no-modal-operator",
        }

        with caplog.at_level(logging.INFO, logger="UnifiedPipeline"):
            _write_external_modal_solver_to_state(answer, state, {})

        assert state.modal_analysis_results == [], (
            f"#4454: nothing may be written for a « not asked » answer; got "
            f"{state.modal_analysis_results!r}."
        )
        said = [record.getMessage() for record in caplog.records]
        assert any(
            "not-asked:no-modal-operator" in message and "nothing" in message
            for message in said
        ), f"#4454: the writer must say that it wrote nothing; log said {said!r}."

    def test_a_decided_answer_is_written_as_before(self):
        """The guard touches only the « not asked » answer: a decided answer
        still reaches the state, with what it decided."""
        state = UnifiedAnalysisState("synthetic")
        answer = {
            "formulas": ["type(rain)", "[](rain)"],
            "valid": True,
            "modalities": ["necessity"],
            "logic_type": "modal",
            "solver": "tweety",
            "degraded": False,
            "message": "Knowledge base is consistent",
            "decided_property": "kb_consistency",
        }

        _write_external_modal_solver_to_state(answer, state, {})

        assert len(state.modal_analysis_results) == 1, (
            f"#4454: a decided answer must still be written; got "
            f"{state.modal_analysis_results!r}."
        )
        entry = state.modal_analysis_results[0]
        assert entry.get("valid") is True
        assert entry.get("decided_property") == "kb_consistency"


@pytest.mark.parametrize(
    "formulas",
    [
        ["type(rain)", "type(wet)", "[](rain => wet)", "rain"],
        ["type(rain)", "[](rain)", "<>(!rain)"],
    ],
)
def test_a_base_with_an_operator_is_not_refused(formulas):
    """The predicate reads the operator, not the number of formulas: a base
    that carries one is not the « not asked » case — it goes to the solver."""
    from argumentation_analysis.core.modal_axis import has_modal_operator

    assert has_modal_operator(formulas) is True
