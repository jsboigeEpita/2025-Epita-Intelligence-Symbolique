"""#4303 — the distance witness, run against the real JVM.

The issue's discriminating case: base ``a, b`` and new information
``!a || !b``. The two closest satisfying worlds are ``a && !b`` and
``!a && b``, so a revision by minimum distance entails ``a || b`` and
entails neither ``a`` nor ``b``.

The operator that runs here is the Levi one (contraction of the new
information's negation, then expansion by it). On the real JVM it returns
``["!a||!b", "b"]`` and entails ``b`` — it does not satisfy the
distance-based conditions, which is why the name that described it was
withdrawn (the name-only contract is in
``test_belief_revision_method_name_4303.py``).

Tweety's own metric is used for the distances: ``DalalDistance`` is the
metric, and no revision operator ships that uses it.
"""

from __future__ import annotations

from typing import Any, Sequence

import pytest

from argumentation_analysis.agents.core.logic.belief_revision_handler import (
    BeliefRevisionHandler,
)
from argumentation_analysis.core.jvm_setup import initialize_jvm

pytestmark = [pytest.mark.jpype, pytest.mark.tweety]


@pytest.fixture(scope="module", autouse=True)
def _jvm() -> None:
    """Idempotent: the session conftest normally started it already."""
    initialize_jvm()


def _belief_set(parser: Any, formulas: Sequence[str]) -> Any:
    import jpype

    PlBeliefSet = jpype.JClass("org.tweetyproject.logics.pl.syntax.PlBeliefSet")
    PlFormula = jpype.JClass("org.tweetyproject.logics.pl.syntax.PlFormula")
    belief_set = PlBeliefSet()
    for text in formulas:
        belief_set.add(jpype.JObject(parser.parseFormula(text), PlFormula))
    return belief_set


def _entails(parser: Any, reasoner: Any, formulas: Sequence[str], target: str) -> bool:
    import jpype

    PlFormula = jpype.JClass("org.tweetyproject.logics.pl.syntax.PlFormula")
    belief_set = _belief_set(parser, formulas)
    return bool(
        reasoner.query(
            belief_set, jpype.JObject(parser.parseFormula(target), PlFormula)
        )
    )


def _distances(base: Sequence[str], new_belief: str) -> list[tuple[str, str, int]]:
    """The distance from each model of the base to each world of the new one."""
    import jpype

    JClass = jpype.JClass
    PlSignature = JClass("org.tweetyproject.logics.pl.syntax.PlSignature")
    Proposition = JClass("org.tweetyproject.logics.pl.syntax.Proposition")
    Iterator = JClass("org.tweetyproject.logics.pl.semantics.PossibleWorldIterator")
    DalalDistance = JClass("org.tweetyproject.logics.pl.analysis.DalalDistance")
    parser = JClass("org.tweetyproject.logics.pl.parser.PlParser")()
    PlFormula = JClass("org.tweetyproject.logics.pl.syntax.PlFormula")

    signature = PlSignature()
    for name in base:
        signature.add(Proposition(name))
    worlds = list(Iterator(signature))
    base_set = _belief_set(parser, base)
    new_formula = jpype.JObject(parser.parseFormula(new_belief), PlFormula)
    distance = DalalDistance()

    pairs = []
    for world in worlds:
        if not world.satisfies(new_formula):
            continue
        for model in worlds:
            if model.satisfies(base_set):
                pairs.append(
                    (
                        str(model),
                        str(world),
                        int(distance.distance(model, world)),
                    )
                )
    pairs.sort(key=lambda row: (row[2], row[1]))
    return pairs


def test_the_issue_witness_the_running_operator_fails_the_distance_conditions() -> None:
    import jpype

    parser = jpype.JClass("org.tweetyproject.logics.pl.parser.PlParser")()
    reasoner = jpype.JClass("org.tweetyproject.logics.pl.reasoner.SatReasoner")()
    handler = BeliefRevisionHandler()  # type: ignore[no-untyped-call]

    result = handler.revise(["a", "b"], "!a || !b", method="levi")
    assert result["method"] == "levi"
    assert result["revised"] == ["!a||!b", "b"]

    # The distance-based conditions the issue names: entails ``a || b``, and
    # entails neither ``a`` nor ``b``. The first holds, the last does not:
    # the operator that runs entails ``b``.
    assert _entails(parser, reasoner, result["revised"], "a || b") is True
    assert _entails(parser, reasoner, result["revised"], "a") is False
    assert _entails(parser, reasoner, result["revised"], "b") is True


def test_the_metric_ranks_the_closest_worlds_of_the_witness() -> None:
    pairs = _distances(["a", "b"], "!a || !b")
    assert pairs == [
        ("[a, b]", "[a]", 1),
        ("[a, b]", "[b]", 1),
        ("[a, b]", "[]", 2),
    ]


def test_a_second_distance_sensitive_case() -> None:
    """Three atoms, same new information: the closest worlds move with it.

    The closest worlds are ``[a, c]`` and ``[b, c]`` (distance 1), so the
    revision by minimum distance entails ``c`` and ``a || b``, and entails
    neither ``a`` nor ``b``. The operator that runs entails ``b`` here too.
    """
    import jpype

    parser = jpype.JClass("org.tweetyproject.logics.pl.parser.PlParser")()
    reasoner = jpype.JClass("org.tweetyproject.logics.pl.reasoner.SatReasoner")()
    handler = BeliefRevisionHandler()  # type: ignore[no-untyped-call]

    result = handler.revise(["a", "b", "c"], "!a || !b", method="levi")
    assert result["revised"] == ["!a||!b", "b", "c"]
    assert _entails(parser, reasoner, result["revised"], "a || b") is True
    assert _entails(parser, reasoner, result["revised"], "a") is False
    assert _entails(parser, reasoner, result["revised"], "b") is True
    assert _entails(parser, reasoner, result["revised"], "c") is True
    assert _entails(parser, reasoner, result["revised"], "a && b") is False

    pairs = _distances(["a", "b", "c"], "!a || !b")
    assert pairs[:2] == [("[a, b, c]", "[a, c]", 1), ("[a, b, c]", "[b, c]", 1)]


def test_the_withdrawn_name_is_refused_on_the_real_jvm() -> None:
    handler = BeliefRevisionHandler()  # type: ignore[no-untyped-call]
    with pytest.raises(ValueError, match="is not offered"):
        handler.revise(["a", "b"], "!a || !b", method="dalal")
