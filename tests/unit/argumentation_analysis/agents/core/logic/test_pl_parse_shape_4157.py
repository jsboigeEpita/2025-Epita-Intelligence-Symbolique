"""#4157 — the PL parser must refuse what the grammar forbids.

Measured on trunk (``7258e1ff0``) with the real JVM: ``PlParser`` reads
``a b`` as the single atom ``ab``, and reads ``a => => b`` and ``a => b =>``
as ``(a=>b)``. ``PLHandler.parse_pl_formula`` passed them through, so every
validation surface (``WatsonTools.validate_formula``,
``TweetyBridge.validate_pl_formula``, the logic plugin) reported "valid" for
strings that are not formulas — and a knowledge base writing ``a b`` in one
line and ``ab`` in another silently shared one proposition.

Born-red: on the unfixed trunk ``parse_pl_formula("a b")`` returns a formula
and the assertions below fail.

The shape check itself is JVM-free (it reads the token stream); the parser
that consumes it is not, so the class that drives ``parse_pl_formula`` rides
the session JVM (``jvm_session``) and skips honestly when it is unavailable.
"""

import pytest

from argumentation_analysis.agents.core.logic.pl_handler import formula_shape_defect

#: The three strings the issue names, with the defect each one carries.
MALFORMED = [
    ("a b", "two operands with no operator between them"),
    ("a => => b", "doubled binary operator"),
    ("a => b =>", "trailing binary operator"),
]

#: Formulas the grammar accepts — the change must not touch them.
WELL_FORMED = [
    "a",
    "a && b",
    "a || b",
    "a => b",
    "a <=> b",
    "(a => b) && c",
    "! a",
    "a => ! b",
    "! (a && b)",
    "((a => b) => c) => d",
]


class TestShapeDefect:
    """The token-level check, without a JVM."""

    @pytest.mark.parametrize("raw,defect", MALFORMED)
    def test_malformed_is_named(self, raw, defect):
        assert formula_shape_defect(raw.split()) == defect

    @pytest.mark.parametrize("raw", WELL_FORMED)
    def test_well_formed_has_no_defect(self, raw):
        assert formula_shape_defect(raw.split()) is None


@pytest.mark.jpype
@pytest.mark.tweety
class TestParsePlFormulaRefusesTheMalformed:
    """End-to-end on the real parser (skipped when the JVM is unavailable)."""

    @pytest.fixture(autouse=True)
    def _require_jvm(self, jvm_session):
        from argumentation_analysis.core.jvm_setup import initialize_jvm

        initialize_jvm()
        from argumentation_analysis.agents.core.logic.pl_handler import PLHandler
        from argumentation_analysis.agents.core.logic.tweety_bridge import TweetyBridge

        bridge = TweetyBridge.get_instance()
        try:
            bridge.initialize_jvm()
        except RuntimeError:
            pass
        init = bridge.initializer
        init.initialize_pl_components()
        self.handler = PLHandler(init)

    @pytest.mark.parametrize("raw,_defect", MALFORMED)
    def test_malformed_is_refused(self, raw, _defect):
        assert self.handler.parse_pl_formula(raw) is None

    @pytest.mark.parametrize("raw", WELL_FORMED)
    def test_well_formed_still_parses(self, raw):
        assert self.handler.parse_pl_formula(raw) is not None

    def test_two_operands_do_not_become_one_atom(self, raw="a b"):
        """The glued atom is gone: the parse is refused, not silently renamed."""
        assert self.handler.parse_pl_formula(raw) is None

    def test_the_bridge_validator_agrees(self):
        from argumentation_analysis.agents.core.logic.tweety_bridge import TweetyBridge

        bridge = TweetyBridge.get_instance()
        for raw, _defect in MALFORMED:
            assert bridge.validate_pl_formula(raw) is False, raw

    def test_watsons_tool_agrees(self):
        """The surface the issue names: the tool that validates syntax."""
        from argumentation_analysis.agents.core.logic.watson_logic_assistant import (
            WatsonTools,
        )

        tools = WatsonTools(constants=[])
        for raw, _defect in MALFORMED:
            assert tools.validate_formula(raw) is False, raw
