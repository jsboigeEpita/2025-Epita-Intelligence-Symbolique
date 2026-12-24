"""Checks for the offline #3545 experiment, using no real document or JVM."""

import pytest

from scripts.panel.missing_premise_checks import Checks, Proposal, census, evaluate

PASS = Checks(False, True, True, False, False)


@pytest.mark.parametrize("field", list(Checks.__dataclass_fields__))
def test_each_unknown_blocks_a_candidate(field):
    fields = dict(vars(PASS))
    fields[field] = None
    assert Checks(**fields).disposition() == "unknown"


@pytest.mark.parametrize("field", list(Checks.__dataclass_fields__))
def test_each_wrong_answer_rejects(field):
    fields = dict(vars(PASS))
    fields[field] = not fields[field]
    assert Checks(**fields).disposition() == "rejected"


def test_solver_receives_only_the_intended_premises_for_each_question():
    calls = []

    def entails(axioms, query):
        calls.append((tuple(axioms), query))
        return len(calls) == 2

    def consistent(axioms):
        assert tuple(axioms) == ("P", "R")
        return True

    result = evaluate(Proposal(("P",), "Q", "R"), entails, consistent, False)
    assert calls == [(("P",), "Q"), (("P", "R"), "Q"), (("R",), "Q")]
    assert result == PASS
    assert census([result, Checks(None, True, True, False, False)]) == {
        "rejected": 0,
        "unknown": 1,
        "candidate": 1,
    }


def test_solver_failure_is_not_a_verdict():
    def fail(_axioms, _query):
        raise RuntimeError("failed")

    with pytest.raises(RuntimeError, match="failed"):
        evaluate(Proposal(("P",), "Q", "R"), fail, lambda _: True, False)
