# -*- coding: utf-8 -*-
"""
#4307 — the modal base reaches the solver with its operator.

The PL leg's sanitiser was run over the KB of the modal solver, and it eats the
modal operator: ``[]heavy_rain`` → ``__heavy_rain`` (measured). The solver was
then handed a **propositional** question while the record kept the operator —
the shape #4301 removes.

The witness reads the KB the solver is given. No JVM, no LLM: the handler is
replaced by one that keeps the belief set and decides nothing.
"""

from unittest.mock import MagicMock, patch

from argumentation_analysis.agents.core.logic import modal_handler as mh
from argumentation_analysis.agents.core.logic import (
    tweety_initializer as tweety_initializer_module,
)


def _handler_capturing(captured):
    class _CapturingHandler:
        def __init__(self, initializer_instance=None):
            self._initializer = initializer_instance

        def is_modal_kb_consistent(self, belief_set):
            captured.append(belief_set)
            return None, "not decided (witness)"

    return _CapturingHandler


async def test_the_solver_is_handed_the_modal_base():
    """The belief set the modal solver receives holds its operator.

    Before the repair the sanitiser had already eaten it (``[]heavy_rain`` →
    ``__heavy_rain``), so the solver was asked a propositional question under a
    modal record.
    """
    from argumentation_analysis.orchestration.invoke_callables import (
        _invoke_modal_logic,
    )

    captured = []
    context = {
        "phase_nl_to_logic_output": {
            "translations": [{"is_valid": True, "formula": "[]heavy_rain"}]
        }
    }
    with patch.object(mh, "ModalHandler", _handler_capturing(captured)), patch.object(
        tweety_initializer_module, "TweetyInitializer", MagicMock()
    ):
        result = await _invoke_modal_logic("ignored", context)

    assert captured, "the solver was never reached"
    kb = captured[0]
    assert "[]" in kb, kb
    assert "HeavyRain" in kb, kb
    assert "__" not in kb, kb
    # The phase was asked a modal question, so it is not the « not asked »
    # record of #4301: the base holds an operator.
    assert result["modal_status"] != "not-asked:no-modal-operator", result
    assert "[]" in " ".join(result["formulas"]), result


async def test_a_propositional_base_is_still_sanitised():
    """The control: the PL leg's sanitiser still runs on a base that holds no
    modal operator (``!heavy_rain`` → ``! HeavyRain``). The repair narrows the
    sanitiser's reach; it does not remove it."""
    from argumentation_analysis.agents.core.logic.modal_kb_identifier_normalizer import (
        build_modal_kb_for_solver,
    )

    _declarations, formulas = build_modal_kb_for_solver(["!heavy_rain"])
    assert formulas == ["! HeavyRain"], formulas


async def test_a_propositional_base_never_reaches_the_solver():
    """The other control: on a propositional base the not-asked gate of #4301
    fires before the solver, so the KB is never handed over."""
    from argumentation_analysis.orchestration.invoke_callables import (
        _invoke_modal_logic,
    )

    captured = []
    context = {
        "phase_nl_to_logic_output": {
            "translations": [{"is_valid": True, "formula": "!heavy_rain"}]
        }
    }
    with patch.object(mh, "ModalHandler", _handler_capturing(captured)), patch.object(
        tweety_initializer_module, "TweetyInitializer", MagicMock()
    ):
        result = await _invoke_modal_logic("ignored", context)

    assert captured == [], captured
    assert result["modal_status"] == "not-asked:no-modal-operator", result


def test_the_builder_keeps_the_operator_and_legalises_the_atom():
    """The builder of the solver's KB, on its own: the operator survives, the
    atom is legal, and the declaration is there."""
    from argumentation_analysis.agents.core.logic.modal_kb_identifier_normalizer import (
        build_modal_kb_for_solver,
    )

    declarations, formulas = build_modal_kb_for_solver(["[]heavy_rain"])
    belief_set = "\n".join(list(declarations) + list(formulas))
    assert "[]HeavyRain" in belief_set, belief_set
    assert "type(HeavyRain)" in belief_set, belief_set
    assert "__" not in belief_set, belief_set


def test_the_modal_route_and_the_nl_path_agree():
    """One builder, one result: the KB the coverage review builds (the modal
    route that works) and the KB the nl path builds are the same KB."""
    from argumentation_analysis.agents.core.logic.modal_kb_identifier_normalizer import (
        build_modal_kb,
        build_modal_kb_for_solver,
    )

    modal_base = ["[]heavy_rain", "<>rain"]
    review = build_modal_kb(list(modal_base))
    nl_path = build_modal_kb_for_solver(list(modal_base))
    assert review == nl_path, (review, nl_path)
