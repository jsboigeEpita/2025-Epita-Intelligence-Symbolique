"""Independent penalty check for the #4400 partial statement census."""

from argumentation_analysis.reporting.restitution.specialist_roles import RoleAssignment
from scripts.panel import code_statement_census_4400 as census
from scripts.panel.code_statement_census_4400 import measure, penalty_verdict


def _state(applied):
    return {
        "identified_arguments": {"a": "first", "b": "second"},
        "identified_fallacies": {"f": {"target_argument_id": "a", "type": "test"}},
        "argument_quality_scores": {
            "a": {
                "overall": 0.1,
                "scores": {"clarity": 0.2},
                "fallacy_penalty": {"applied": applied, "original_score": 0.2},
            },
            "b": {"overall": 0.9, "scores": {"clarity": 0.9}},
        },
    }


def test_restored_penalised_corroboration_is_detected(monkeypatch):
    # Restore the withdrawn output at the producer boundary, even after #4398.
    restored = RoleAssignment(
        role="corroborant",
        statement="deux méthodes indépendantes s'accordent",
        cites=("a", "sophisme", "qualite"),
    )
    monkeypatch.setattr(census, "classify_specialist_roles", lambda state: [restored])
    counts = measure(_state(True))
    assert counts["said"] == 1
    assert counts["false"] == 1
    assert counts["unknown"] == 0


def test_unpenalised_is_not_proof_of_independence():
    counts = measure(_state(False))
    assert counts["said"] == 1
    assert counts["false"] == 0
    assert counts["unknown"] == 1


def test_missing_or_malformed_penalty_is_unknown():
    assert penalty_verdict({}, "a") == "unknown"
    assert penalty_verdict({"argument_quality_scores": {"a": {}}}, "a") == "unknown"
