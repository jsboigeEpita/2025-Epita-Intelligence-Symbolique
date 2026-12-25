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
        return False, ""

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


def test_disjoint_query_is_unknown():
    handler = Handler()
    solver = FolSolver(handler, metadata)
    solver.prepare(Proposal(("P(a)",), "Q(a)", "Q(b)"))
    assert solver.entails(("P(a)",), "Q(a)") is None
    assert handler.queries == 0
    assert solver.entails(("Q(b)",), "Q(a)") is False
    assert handler.queries == 1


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

    with pytest.raises(ValueError, match="quotations"):
        await Experiment(generation, document_check).inspect(
            "first", ["first"], lambda: FolSolver(Handler(), metadata)
        )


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
    with pytest.raises(ValueError):
        solver.prepare(Proposal(("P(a)",), "P(a)", "forall X: (P(X) => )"))
