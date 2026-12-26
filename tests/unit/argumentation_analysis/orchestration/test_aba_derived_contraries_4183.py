"""Derived ABA contraries travel from rule closure to the Act III reader."""

from argumentation_analysis.core.shared_state import UnifiedAnalysisState
from argumentation_analysis.orchestration.invoke_callables import (
    _aba_derived_contraries,
)
from argumentation_analysis.orchestration.state_writers import _write_aba_to_state
from argumentation_analysis.reporting.restitution.act3_conclusion_plugin import (
    _aba_finding,
)


def test_forward_closure_reaches_only_supported_contraries():
    atoms = {"a": "not_a", "b": "not_b"}
    sentences = {"a": "opposite of a", "b": "opposite of b"}
    rules = [{"head": "middle", "body": ["a"]}, {"head": "not_a", "body": ["middle"]}]
    assert _aba_derived_contraries(["a", "b"], rules, atoms, sentences) == {
        "a": "opposite of a"
    }
    assert (
        _aba_derived_contraries(
            ["a", "b"], [{"head": "middle", "body": ["a"]}], atoms, sentences
        )
        == {}
    )


def test_writer_reader_requires_derived_contrary():
    output = {"assumptions": ["a"], "contraries": {"a": "opposite of a"}}
    recorded = UnifiedAnalysisState("synthetic")
    _write_aba_to_state(output, recorded, {})
    assert _aba_finding(recorded) is None
    positive = UnifiedAnalysisState("synthetic")
    _write_aba_to_state(
        {**output, "derived_contraries": {"a": "opposite of a"}}, positive, {}
    )
    finding = _aba_finding(positive)
    assert finding is not None
    assert "opposite of a" in finding.statement
    assert "écrits par l'analyse" in finding.statement
    assert next(iter(positive.dung_frameworks.values()))["attacks"] == []
