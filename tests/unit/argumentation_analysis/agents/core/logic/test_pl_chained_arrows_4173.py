"""#4173 — a chain of one arrow is refused, not read.

Tweety 1.31 reads ``a => b => c`` as ``(a=>bc)`` and ``a <=> b <=> c`` as
``(a<=>bc)``: ``bc`` is an atom written nowhere. PySAT folded the same strings
to the left, so the two solvers answered different questions. Both refuse the
chain; the formula is not regrouped, because the writer's grouping is unknown.

The accepted rows are the control: one ``<=>`` with one ``=>`` on each side is
read correctly by Tweety, so refusing "two ``=>``" alone would be wrong.
"""

import itertools
import re

import pytest

REFUSED = [
    "a => b => c",
    "a <=> b <=> c",
    "a <=> b <=> c <=> d",
    "a=>b=>c",
    "( a => b => c ) && d",
    "a => b && c => d",
]

ACCEPTED = [
    "a => b <=> c",
    "a => ( b => c )",
    "( a => b ) => c",
    "a => b <=> c => d",
    "( a => b ) && ( c => d )",
]


class TestTheRetryReceivesTheDefect:
    """The writer of the formula is told what to change (no JVM)."""

    @pytest.mark.parametrize("formula", REFUSED)
    def test_the_python_validator_names_the_chain(self, formula):
        from argumentation_analysis.services.nl_to_logic import NLToLogicTranslator

        valid, message = NLToLogicTranslator()._validate_pl_python(formula)
        assert valid is False
        assert re.match(r"chained (=>|<=>), add parentheses", message), message

    @pytest.mark.parametrize("formula", ACCEPTED)
    def test_the_python_validator_keeps_the_others(self, formula):
        from argumentation_analysis.services.nl_to_logic import NLToLogicTranslator

        valid, message = NLToLogicTranslator()._validate_pl_python(formula)
        assert valid is True, message


#: Invented text: three sentences, so the no-LLM fallback writes two implications.
HEURISTIC_TEXT = "The road is wet. It rained last night. The match is off."


def _heuristic():
    from argumentation_analysis.services.nl_to_logic import NLToLogicTranslator

    translator = NLToLogicTranslator()
    return translator, translator._translate_heuristic(HEURISTIC_TEXT, "propositional")


def test_the_fallback_formula_is_not_a_chain():
    """It was ``a && a => b && b => c``: one chain for the whole text."""
    translator, result = _heuristic()

    assert result.formula.count("=>") == 2
    valid, message = translator._validate_pl_python(result.formula)
    assert valid is True, message


@pytest.mark.jpype
@pytest.mark.tweety
class TestBothSolversRefuseTheChain:
    """The wired solver (PySAT) and the reasoner read the same strings."""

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
        self.bridge = bridge

    @pytest.mark.parametrize("formula", REFUSED)
    def test_the_chain_is_refused(self, formula):
        assert self.handler.parse_pl_formula(formula) is None
        assert self.bridge.validate_pl_formula(formula) is False
        with pytest.raises(ValueError, match="add parentheses"):
            self.handler.pl_query("a", formula)
        with pytest.raises(ValueError, match="add parentheses"):
            self.handler.check_consistency_detailed(formula)

    @pytest.mark.parametrize("formula", ACCEPTED)
    def test_the_grouped_forms_get_one_verdict(self, formula):
        assert self.handler.parse_pl_formula(formula) is not None
        names = sorted(set(re.findall(r"[a-z]+", formula)))
        verdicts = set()
        for values in itertools.product((True, False), repeat=len(names)):
            kb = "\n".join(n if v else f"! {n}" for n, v in zip(names, values))
            tweety = self.handler.pl_query_tweety(kb, formula)
            assert self.handler.pl_query(kb, formula) is tweety, values
            verdicts.add(tweety)
        assert verdicts == {True, False}, "the witness must be able to differ"

    def test_the_fallback_formula_entails_its_last_sentence(self):
        _translator, result = _heuristic()
        last = list(result.variables)[-1]

        assert self.handler.pl_query_tweety(result.formula, last) is True

    async def test_the_translator_passes_the_defect_on(self):
        from argumentation_analysis.services.nl_to_logic import NLToLogicTranslator

        valid, message = await NLToLogicTranslator()._validate_with_tweety(
            "a => b => c", "propositional"
        )
        assert valid is False
        assert "chained =>, add parentheses" in message, message
