"""Synthetic, offline checks of the missing-premise experiment."""

import asyncio

import pytest

from scripts.panel.missing_premise_checks import Proposal
from scripts.panel.missing_premise_experiment import (
    Experiment,
    FolSolver,
    GeneratedProposal,
)


class Base:
    def getSignature(self):
        return self


class Handler:
    def __init__(self):
        self.queries = 0
        self.validation = []

    def create_belief_set_from_string(self, text):
        return Base()

    def validate_formula_with_signature(self, signature, formula):
        self.validation.append(formula)
        return formula != "bad", ""

    def execute_fol_query(self, base, query):
        self.queries += 1
        return self.queries % 3 == 2, ""

    def check_consistency(self, base):
        return True, ""


def metadata(formulas):
    return {
        "formulas": formulas,
        "signature_lines": ["type(thing)"],
        "predicate_map": {f[0]: 1 for f in formulas},
    }


def test_invalid_formula_stops_before_solver():
    handler = Handler()
    solver = FolSolver(handler, metadata)
    with pytest.raises(ValueError, match="invalid FOL"):
        solver.prepare(Proposal(("P(a)",), "P(b)", "bad"))
    assert handler.queries == 0


def test_disjoint_premise_reaches_solver_when_rule_has_query_predicate():
    handler = Handler()
    solver = FolSolver(handler, metadata)
    proposal = Proposal(("P(a)",), "Q(a)", "Q(b)")
    solver.prepare(proposal)
    assert solver.has_conclusion_predicate(proposal)
    assert solver.entails(proposal.premises, proposal.conclusion) is False
    assert handler.queries == 1
    assert not solver.has_conclusion_predicate(Proposal(("P(a)",), "Q(a)", "P(b)"))


@pytest.mark.asyncio
async def test_whole_document_and_concurrency():
    active = 0
    maximum = 0
    documents = []

    async def generation(unit):
        nonlocal active, maximum
        active += 1
        maximum = max(maximum, active)
        await asyncio.sleep(0.01)
        active -= 1
        return GeneratedProposal(
            Proposal(("P(a)",), "P(b)", "P(c)"), (unit,), unit, "rule"
        )

    async def document_check(document, rule):
        nonlocal active, maximum
        active += 1
        maximum = max(maximum, active)
        documents.append(document)
        await asyncio.sleep(0.01)
        active -= 1
        return False

    experiment = Experiment(generation, document_check)
    results = await experiment.inspect(
        "first second third",
        ["first", "second", "third"],
        lambda: FolSolver(Handler(), metadata),
    )
    assert len(results) == 3
    assert documents == ["first second third"] * 3
    assert maximum == 2


@pytest.mark.asyncio
async def test_unanchored_quote_is_rejected():
    async def generation(unit):
        return GeneratedProposal(
            Proposal(("P(a)",), "P(b)", "P(c)"), ("absent",), unit, "rule"
        )

    async def document_check(document, rule):
        raise AssertionError("must not run")

    records = await Experiment(generation, document_check).inspect(
        "first", ["first"], lambda: FolSolver(Handler(), metadata)
    )
    assert records[0].reason == "quote_not_anchored"


@pytest.mark.parametrize(
    "answers, expected",
    [
        ((True, True, True, False), "premises_entail"),
        ((False, False, True, False), "augmented_entail"),
        ((False, True, False, False), "augmented_consistent"),
        ((False, True, True, True), "rule_entails"),
        ((None, True, True, False), "solver_unknown_premises_entail"),
    ],
)
@pytest.mark.asyncio
async def test_each_solver_rejection_skips_document_question(answers, expected):
    class Solver:
        def __init__(self):
            self.index = 0

        def prepare(self, proposal):
            pass

        def has_conclusion_predicate(self, proposal):
            return True

        def entails(self, axioms, query):
            index = self.index
            self.index += 1
            return answers[{0: 0, 1: 1, 2: 3}[index]]

        def consistent(self, axioms):
            return answers[2]

    async def generation(unit):
        return GeneratedProposal(
            Proposal(("P(a)",), "P(b)", "P(c)"), (unit,), unit, "rule"
        )

    async def document_check(document, rule):
        raise AssertionError("document check must not run")

    results = await Experiment(generation, document_check).inspect(
        "unit", ["unit"], Solver
    )
    assert results[0].reason == expected


@pytest.mark.asyncio
async def test_one_invalid_proposal_does_not_abort_the_other():
    async def generation(unit):
        rule = "bad" if unit == "first" else "P(c)"
        return GeneratedProposal(
            Proposal(("P(a)",), "P(b)", rule), (unit,), unit, "rule"
        )

    calls = []

    async def document_check(document, rule):
        calls.append(document)
        return True

    results = await Experiment(generation, document_check).inspect(
        "first second", ["first", "second"], lambda: FolSolver(Handler(), metadata)
    )
    assert [r.reason for r in results] == ["invalid_formula", "rule_stated"]
    assert calls == ["first second"]


def test_real_tweety_solver_when_jvm_is_available():
    import jpype
    from unittest.mock import MagicMock

    if isinstance(jpype, MagicMock) or not jpype.isJVMStarted():
        pytest.skip("real JVM not running")
    from argumentation_analysis.agents.core.logic.fol_handler import FOLHandler
    from argumentation_analysis.agents.core.logic.fol_logic_agent import FOLLogicAgent
    from argumentation_analysis.agents.core.logic.tweety_initializer import (
        TweetyInitializer,
    )

    initializer = TweetyInitializer()
    initializer.ensure_jvm_and_components_are_ready()
    solver = FolSolver(FOLHandler(initializer), FOLLogicAgent.extract_fol_metadata)
    proposal = Proposal(("P(a)", "R(a)"), "P(a)", "forall X: (R(X) => P(X))")
    solver.prepare(proposal)
    assert solver.entails(proposal.premises, proposal.conclusion) is True
    assert solver.consistent((*proposal.premises, proposal.missing_rule)) is True
    missing = Proposal(("P(b)", "R(a)"), "P(a)", "forall X: (R(X) => P(X))")
    solver.prepare(missing)
    from scripts.panel.missing_premise_checks import evaluate, Checks

    assert evaluate(missing, solver.entails, solver.consistent, False) == Checks(
        False, True, True, False, False
    )
    enthymeme = Proposal(("R(a)",), "P(a)", "forall X: (R(X) => P(X))")
    solver.prepare(enthymeme)
    assert solver.has_conclusion_predicate(enthymeme)
    assert evaluate(enthymeme, solver.entails, solver.consistent, False) == Checks(
        False, True, True, False, False
    )
    with pytest.raises(ValueError):
        solver.prepare(Proposal(("P(a)",), "P(a)", "forall X: (P(X) => )"))
