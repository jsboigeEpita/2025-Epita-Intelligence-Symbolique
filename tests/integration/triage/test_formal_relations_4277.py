"""Relation-sensitive witnesses against the real Tweety JVM (#4277)."""

import jpype
import pytest

from argumentation_analysis.agents.core.logic.aba_handler import ABAHandler
from argumentation_analysis.agents.core.logic.tweety_initializer import ready_initializer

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
