"""The ledger and convergence share the same attributable signals (#4045)."""

from argumentation_analysis.reporting.restitution.lens_convergence import (
    _aspic_signals,
    _jtms_signals,
)
from scripts.panel.credit_items import DISCRIMINATES, UNDECIDED, _aspic, _jtms


def test_jtms_invalid_unit_is_shared_and_unknown_is_not_promoted():
    state = {
        "identified_arguments": {"arg_1": {}, "arg_2": {}},
        "jtms_beliefs": {
            "b1": {"name": "arg_1:invented passage", "valid": False},
            "b2": {"name": "arg_2:another passage", "valid": True},
            "b3": {"name": "arg_3:absent", "valid": False},
        },
    }
    assert set(_jtms_signals(state, {"arg_1", "arg_2"})) == {"arg_1"}
    assert _jtms(state) == DISCRIMINATES
    state["jtms_beliefs"]["b1"]["valid"] = None
    assert not _jtms_signals(state, {"arg_1", "arg_2"})
    assert _jtms(state) == UNDECIDED


def test_fallacy_targeted_invalidation_is_not_counted_twice():
    state = {
        "identified_arguments": {"arg_1": {}, "arg_2": {}},
        "identified_fallacies": {
            "f1": {"target_argument_id": "arg_1", "move_author": "reported"},
        },
        "jtms_beliefs": {
            "b1": {"name": "arg_1:reported passage", "valid": False},
            "b2": {"name": "arg_2:another passage", "valid": False},
        },
    }
    assert set(_jtms_signals(state, {"arg_1", "arg_2"})) == {"arg_2"}
    assert _jtms(state) == DISCRIMINATES
    state["jtms_beliefs"]["b2"]["valid"] = True
    assert not _jtms_signals(state, {"arg_1", "arg_2"})
    assert _jtms(state) == UNDECIDED


def test_aspic_qualified_attack_is_shared_but_unresolved_is_not():
    state = {
        "identified_arguments": {"arg_1": {}},
        "aspic_results": [{"attacks": [{"scope": "rebut", "target": "arg_1"}]}],
    }
    assert set(_aspic_signals(state, {"arg_1"})) == {"arg_1"}
    assert _aspic(state) == DISCRIMINATES
    state["aspic_results"][0]["attacks"][0]["scope"] = "unresolved"
    assert not _aspic_signals(state, {"arg_1"})
    assert _aspic(state) == UNDECIDED
