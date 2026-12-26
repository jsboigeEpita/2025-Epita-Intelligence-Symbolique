"""#2307/#4207 — no phantom role, with a sourced Dung non-vacuity control."""

from types import SimpleNamespace

from argumentation_analysis.reporting.restitution import conclusion_salience as cs
from argumentation_analysis.reporting.restitution.specialist_roles import (
    ROLE_DECISIF,
    classify_specialist_roles,
)


def _state(pl_records=(), modal_records=()):
    return SimpleNamespace(
        identified_arguments={"arg_1": "these A"},
        identified_fallacies={},
        argument_quality_scores={},
        counter_arguments=[],
        jtms_beliefs={},
        dung_frameworks={},
        propositional_analysis_results=list(pl_records),
        fol_analysis_results=[],
        modal_analysis_results=list(modal_records),
        workflow_results={},
    )


class TestContentlessRefutationIsNotDecisive:
    def test_placeholder_refutation_earns_no_decisive_role(self):
        # The dead-JVM shape: a false verdict over placeholder-only records.
        state = _state(
            [{"satisfiable": False, "formulas": ["KB analysis unavailable"]}]
        )
        roles = classify_specialist_roles(state)
        decisif = [r for r in roles if r.role == ROLE_DECISIF]
        assert decisif == [], (
            "#2307: a refutation whose tested content is unavailable "
            "(placeholder-only records, solver never ran) must not earn the "
            "decisive role"
        )

    def test_placeholder_refutation_earns_no_decisif_formel_surplus(self):
        state = _state(
            [{"satisfiable": False, "formulas": ["KB analysis unavailable"]}]
        )
        sal = cs.assess_conclusion_salience(state)
        assert sal.surplus.established == [], (
            "an outage must not flatter the #1644 gate with a phantom "
            "decisif_formel item"
        )

    def test_no_formula_key_refutation_earns_no_decisive_role(self):
        # Same shape without the formulas key at all (the #1914 fixture
        # historically pinned this as decisive — the defect's own shape).
        state = _state([{"satisfiable": False, "message": "incoherent"}])
        roles = classify_specialist_roles(state)
        assert [r for r in roles if r.role == ROLE_DECISIF] == []


def _sourced_dung_state():
    state = _state()
    state.identified_arguments = {"arg_1": "these A", "arg_2": "these B"}
    state.raw_text = "these A these B"
    state.argument_provenance = {
        "arg_1": {"source_quote": "these A"},
        "arg_2": {"source_quote": "these B"},
    }
    state.dung_frameworks = {
        "fw": {
            "name": "verification_grounded",
            "arguments": ["arg_1", "arg_2"],
            "attacks": [["arg_2", "arg_1"]],
            "extensions": {"all_members": ["arg_2"]},
        }
    }
    return state


class TestSourcedDungRejectionStaysDecisive:
    def test_sourced_rejection_is_decisive(self):
        state = _sourced_dung_state()
        roles = classify_specialist_roles(state)
        decisif = [r for r in roles if r.role == ROLE_DECISIF]
        assert decisif, "a sourced Dung rejection must stay decisive"
        assert "arg_1" in decisif[0].cites
        assert "« these A »" in decisif[0].statement
        assert "« these B »" in decisif[0].statement

    def test_real_refutation_still_reaches_the_surplus(self):
        state = _sourced_dung_state()
        sal = cs.assess_conclusion_salience(state)
        decisif_formel = [
            s for s in sal.surplus.established if s.cites and "arg_1" in s.cites
        ]
        assert decisif_formel, "the healthy decisive finding must still count"
