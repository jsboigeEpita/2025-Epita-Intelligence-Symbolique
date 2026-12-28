"""ASPIC attacks written by the report are not attacks from the document."""

from types import SimpleNamespace

from argumentation_analysis.reporting.restitution.act3_conclusion_plugin import (
    _aspic_finding,
)
from argumentation_analysis.reporting.restitution.lens_convergence import _aspic_signals


def _attack(premises, scope="rebut"):
    return {"scope": scope, "target": "arg_1", "attacker_premises": premises}


def _state(attacks, extensions=None):
    return SimpleNamespace(
        aspic_results=[{"attacks": attacks, "extensions": extensions or []}]
    )


def test_report_only_attack_does_not_reach_writer_even_with_competing_extensions():
    state = _state([_attack(["wk_ca_objection"])], [["a"], ["b"]])
    assert _aspic_finding(state) is None
    assert _aspic_signals(state, {"arg_1"}) == {}


def test_mixed_attacks_count_only_document_attack():
    state = _state([_attack(["wk_ca_objection"]), _attack(["arg_2"], "undermine")])
    finding = _aspic_finding(state)
    assert finding is not None
    assert "1 « undermine »" in finding.statement
    assert "rebut" not in finding.statement
    assert finding.reader_statement == ""
    assert len(_aspic_signals(state, {"arg_1", "arg_2"})["arg_1"]) == 1


def test_missing_or_mixed_premises_are_not_proof_of_report_origin():
    state = _state([_attack([]), _attack(["wk_ca_objection", "arg_2"])])
    finding = _aspic_finding(state)
    assert finding is not None
    assert "2 « rebut »" in finding.statement
