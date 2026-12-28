"""Relation-sensitive witnesses against the real Tweety JVM (#4277)."""

import jpype
import pytest

from argumentation_analysis.agents.core.logic.aba_handler import ABAHandler
from argumentation_analysis.agents.core.logic.qbf_handler import QBFHandler
from argumentation_analysis.agents.core.logic.tweety_initializer import (
    ready_initializer,
)

pytestmark = [pytest.mark.jpype, pytest.mark.tweety]


@pytest.fixture(scope="module", autouse=True)
def real_jvm():
    assert jpype.isJVMStarted(), "This test requires the real session JVM"
    assert jpype.JClass("java.lang.String")("witness") == "witness"


@pytest.mark.parametrize(
    "semantics", ["preferred", "stable", "complete", "well_founded", "ideal", "flat"]
)
def test_aba_contrary_changes_extensions(semantics):
    handler = ABAHandler(ready_initializer())
    args = ["a", "b"]
    rules = [{"head": "na", "body": ["b"]}]
    without = handler.analyze_aba_framework(args, rules, {}, semantics)["extensions"]
    with_attack = handler.analyze_aba_framework(args, rules, {"a": "na"}, semantics)[
        "extensions"
    ]
    assert without != with_attack
    assert ["a", "b"] not in with_attack
    assert ["b"] in with_attack


@pytest.mark.parametrize(
    "quantifiers, formula, expected",
    [
        ([{"type": "forall", "vars": ["x"]}], "x", False),
        ([{"type": "exists", "vars": ["x"]}], "x", True),
        ([{"type": "forall", "vars": ["x"]}], "x | !x", True),
        ([{"type": "exists", "vars": ["x"]}], "x & !x", False),
        (
            [{"type": "forall", "vars": ["x"]}, {"type": "exists", "vars": ["y"]}],
            "x | y",
            True,
        ),
        (
            [{"type": "exists", "vars": ["x"]}, {"type": "forall", "vars": ["y"]}],
            "x & y",
            False,
        ),
        ([{"type": "forall", "vars": ["x", "y"]}], "!(x && y) || x", True),
    ],
)
def test_qbf_quantifiers_affect_validity(quantifiers, formula, expected):
    value, message = QBFHandler(ready_initializer()).check_validity(
        quantifiers, formula
    )
    assert "FUNC_ERROR" not in message
    assert value is expected


def test_qbf_expansion_bound_reports_failure_not_invalidity():
    variables = [f"x{i}" for i in range(11)]
    value, message = QBFHandler(ready_initializer()).check_validity(
        [{"type": "forall", "vars": variables}], "x0"
    )
    assert value is False
    assert "FUNC_ERROR" in message and "10-variable bound" in message
