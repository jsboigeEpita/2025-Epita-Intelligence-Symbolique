# -*- coding: utf-8 -*-
"""#4152: with no formulas, the external FOL phase calls no reasoner.

The FOL phase returns ``{"formulas": []}`` when it could not translate. The
external phase then built a belief set holding only the sort line, which Tweety
refuses; with no ``formulas`` key at all it sent the raw input text. Both left
a parser failure as the recorded reason for a document nothing was translated
from. The modal sibling already says ``unavailable:no-translation`` (#2993).
"""

import asyncio
from typing import Any, Dict
from unittest.mock import MagicMock, patch

import pytest

TWEETY_BRIDGE_PATH = (
    "argumentation_analysis.agents.core.logic.tweety_bridge.TweetyBridge"
)

#: What the FOL phase hands on when it translated nothing, and the two shapes a
#: context without that hand-over can take.
_NOTHING_TRANSLATED = {
    "empty list": {"phase_fol_output": {"formulas": []}},
    "blank entries": {"phase_fol_output": {"formulas": ["", "   "]}},
    "no formulas key": {"phase_fol_output": {"fol_status": "unavailable:parse-fail"}},
    "no FOL phase output": {},
}


@pytest.mark.parametrize(
    "context", _NOTHING_TRANSLATED.values(), ids=_NOTHING_TRANSLATED
)
def test_no_formulas_means_no_reasoner_and_says_why(context: Dict[str, Any]) -> None:
    from argumentation_analysis.orchestration.invoke_callables import (
        _invoke_external_fol_solver,
    )

    bridge = MagicMock()
    bridge.fol_handler.check_consistency_by.return_value = (True, "consistent", "x")
    with patch(TWEETY_BRIDGE_PATH, return_value=bridge):
        result = asyncio.run(
            _invoke_external_fol_solver("The bridge was repaired.", context)
        )

    bridge.fol_handler.check_consistency_by.assert_not_called()
    assert result["formulas"] == []
    assert result["consistent"] is None and result["degraded"] is True
    assert result["solver"] == "none"
    assert result["fol_status"] == "unavailable:no-translation"
    assert result["message"].startswith("unavailable:no-translation")
    assert result["logic_type"] == "first_order"


def test_an_unknown_solver_is_still_reported_as_such() -> None:
    """A configuration defect is named even when nothing was translated."""
    from argumentation_analysis.orchestration.invoke_callables import (
        _invoke_external_fol_solver,
    )

    result = asyncio.run(
        _invoke_external_fol_solver("", {"fol_solver": "no-such-solver"})
    )

    assert "no-such-solver" in result["error"]
    assert result["formulas"] == []


def test_the_state_entry_records_the_reason() -> None:
    """What the reader of the state sees: an undecided entry, no formula."""
    from argumentation_analysis.core.shared_state import UnifiedAnalysisState
    from argumentation_analysis.orchestration.invoke_callables import (
        _invoke_external_fol_solver,
    )
    from argumentation_analysis.orchestration.state_writers import (
        _write_external_fol_solver_to_state,
    )

    state = UnifiedAnalysisState("The bridge was repaired.")
    output = asyncio.run(
        _invoke_external_fol_solver(
            "The bridge was repaired.", {"phase_fol_output": {"formulas": []}}
        )
    )
    _write_external_fol_solver_to_state(output, state, {})

    [entry] = state.fol_analysis_results
    assert entry["formulas"] == [] and entry["consistent"] is None
    assert "unavailable:no-translation" in entry["message"]
