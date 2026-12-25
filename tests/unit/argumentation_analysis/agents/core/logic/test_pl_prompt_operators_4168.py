"""#4168 — every operator the PL prompt lists must reach the solver, with its meaning.

The prompt of the propositional agent gives Tweety's grammar and tells the
model to write ``^^``; ``_normalize_formula`` sanitised every character it did
not know into ``_``, so ``a ^^ b`` became ``a __ b`` — ONE atom — and ``+`` /
``-`` became the proposition name ``_``. Measured on the pinned Tweety 1.31
parser: ``^^`` parses to an ``ExclusiveDisjunction``, ``+`` to a ``Tautology``
and ``-`` to a ``Contradiction``. The parser accepts the three; the
normaliser was the one destroying them.

This test reads the operator list **FROM THE PROMPT** — not from a table
written here — and checks each of them against a truth table, on the wired
solver (PySAT) and on the Tweety reasoner. An operator added to the prompt
without support turns it red: the test that says which operators have a
truth table fails, naming it.
"""

import itertools
import re
from typing import Dict, List, Set
from unittest.mock import MagicMock, patch

import pytest

from argumentation_analysis.agents.core.logic.propositional_logic_agent import (
    PROMPT_GEN_PL_QUERIES_IDEAS,
    PROMPT_INTERPRET_PL,
    PROMPT_TEXT_TO_PL_DEFS,
    PROMPT_TEXT_TO_PL_FORMULAS,
    SYSTEM_PROMPT_PL,
)

#: Every prompt of the module, read once.
_PROMPTS = "\n".join(
    [
        SYSTEM_PROMPT_PL,
        PROMPT_TEXT_TO_PL_DEFS,
        PROMPT_TEXT_TO_PL_FORMULAS,
        PROMPT_GEN_PL_QUERIES_IDEAS,
        PROMPT_INTERPRET_PL,
    ]
)

#: The characters an operator is made of. A dash is in the set because the
#: grammar's constants are "+" and "-".
_OPERATOR_CHARS = set("<>=!&|+^-")


def _is_operator(token: str) -> bool:
    """True for a token that can only be an operator of the PL grammar."""
    return bool(token) and len(token) <= 3 and set(token) <= _OPERATOR_CHARS


def _bnf_block() -> str:
    """The grammar block of the system prompt (the ````bnf`` fenced part)."""
    match = re.search(r"```bnf\n(.*?)```", _PROMPTS, re.DOTALL)
    return match.group(1) if match else ""


def _operators_listed_by_the_prompt() -> Set[str]:
    """The operators the prompts list.

    Three places, all read from the prompt text:

    * the grammar block (the quoted tokens of the BNF);
    * the connectors of the formula prompt (the backticked tokens);
    * the "Utilisez" list of the system prompt.
    """
    listed: Set[str] = set()
    for token in re.findall(r'"([^"]*)"', _bnf_block()):
        if _is_operator(token):
            listed.add(token)
    for line in _PROMPTS.splitlines():
        if "Connecteurs" in line:
            for token in re.findall(r"`([^`]*)`", line):
                if _is_operator(token):
                    listed.add(token)
    for line in _PROMPTS.splitlines():
        if "Utilisez" in line:
            for token in re.findall(r"[<>=!&|^+]+", line.split("Utilisez", 1)[1]):
                listed.add(token)
    return listed


def _operators_forbidden_by_the_prompt() -> Set[str]:
    """The operators the prompt explicitly forbids ("N'utilisez PAS ...").

    A forbidden operator is not part of the contract: the prompt says the
    parser rejects it, so demanding it would demand a parser change nobody
    asked for. It is read from the prompt too.
    """
    forbidden: Set[str] = set()
    for line in _PROMPTS.splitlines():
        if "N'utilisez PAS" in line:
            tail = line.split("N'utilisez PAS", 1)[1].split("(")[0]
            for token in re.findall(r"[<>=!&|^+]+", tail):
                forbidden.add(token)
    return forbidden


#: The operators the prompt asks the model to use.
REQUIRED_OPERATORS: Set[str] = _operators_listed_by_the_prompt() - (
    _operators_forbidden_by_the_prompt()
)

#: The truth table of each binary operator, as a function of the two atoms.
BINARY_TRUTH_TABLES: Dict[str, object] = {
    "&&": lambda a, b: a and b,
    "||": lambda a, b: a or b,
    "=>": lambda a, b: (not a) or b,
    "<=>": lambda a, b: a == b,
    # #4168: measured on the pinned 1.31 parser — the truth table of
    # "a ^^ b" is (T,T)(T,F)(F,T)(F,F) = F T T F. Longer chains are a
    # parity, witnessed against Tweety in the chain test below.
    "^^": lambda a, b: a != b,
}

#: The unary operator: the value is the negation of the atom's.
UNARY_TRUTH_TABLES: Dict[str, object] = {"!": lambda a: not a}

#: The two constants: a value that does not depend on the atoms.
CONSTANT_VALUES: Dict[str, bool] = {"+": True, "-": False}


def _known_operators() -> Set[str]:
    return set(BINARY_TRUTH_TABLES) | set(UNARY_TRUTH_TABLES) | set(CONSTANT_VALUES)


def _formula_with(operator: str) -> str:
    """A formula that uses the operator, in the shape the grammar gives it."""
    if operator in CONSTANT_VALUES:
        return operator
    if operator in UNARY_TRUTH_TABLES:
        return "! a"
    return f"a {operator} b"


def _make_handler():
    """A PLHandler with mocked jpype (no JVM needed).

    Same pattern as ``test_pl_handler_normalize.py``.
    """
    with patch(
        "argumentation_analysis.agents.core.logic.pl_handler.jpype"
    ) as mock_jpype, patch(
        "argumentation_analysis.agents.core.logic.pl_handler.TweetyInitializer"
    ):
        mock_jpype.JClass.return_value = MagicMock
        mock_jpype.JString.return_value = "mock"
        mock_jpype.JException = Exception
        mock_init = MagicMock()
        mock_init.get_pl_parser.return_value = MagicMock()
        from argumentation_analysis.agents.core.logic.pl_handler import PLHandler

        return PLHandler(mock_init)


class TestThePromptIsTheContract:
    """The operator list is read from the prompt — and it is not empty."""

    def test_the_prompt_lists_operators(self):
        assert (
            REQUIRED_OPERATORS
        ), "no operator read from the prompt — the reading broke"

    def test_the_forbidden_operator_is_not_demanded(self):
        # ">>" is in the grammar but the prompt forbids it: it must not be
        # part of the contract, or the test would demand a parser change.
        assert ">>" not in REQUIRED_OPERATORS

    def test_the_issue_three_are_listed(self):
        # #4168 names them: the exclusive disjunction and the two constants.
        assert {"^^", "+", "-"} <= REQUIRED_OPERATORS

    def test_every_operator_the_prompt_lists_has_a_truth_table(self):
        """An operator added to the prompt without support turns this red."""
        for operator in sorted(REQUIRED_OPERATORS):
            assert operator in _known_operators(), (
                f"the prompt lists {operator!r} and no truth table says what it "
                f"means — the solver cannot be checked against it"
            )


class TestTheNormaliserKeepsTheOperators:
    """The operator must reach the solver, not be renamed (#4168)."""

    @pytest.mark.parametrize("operator", sorted(REQUIRED_OPERATORS))
    def test_the_operator_survives_the_normaliser(self, operator):
        handler = _make_handler()
        normalised = handler._normalize_formula(_formula_with(operator))
        assert (
            operator in normalised.split()
        ), f"{operator!r} was destroyed by the normaliser: {normalised!r}"

    @pytest.mark.parametrize("operator", sorted(REQUIRED_OPERATORS))
    def test_the_operator_survives_a_glued_formula(self, operator):
        """A formula the model wrote glued still reaches the parser."""
        if operator in CONSTANT_VALUES or operator in UNARY_TRUTH_TABLES:
            pytest.skip("a constant and a unary operator have no glued form")
        handler = _make_handler()
        normalised = handler._normalize_formula(f"a{operator}b")
        assert (
            operator in normalised.split()
        ), f"{operator!r} was destroyed by the normaliser: {normalised!r}"


@pytest.mark.jpype
@pytest.mark.tweety
class TestEveryOperatorReachesTheSolver:
    """The truth table of each operator, on the wired solver and on Tweety."""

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

    def _assert_entailed(self, operator, kb, query, expected, solver):
        verdict = solver("\n".join(kb), query)
        assert verdict is expected, (
            f"{operator!r}: the solver said {verdict!r} for {query!r} under "
            f"{kb!r}, the truth table says {expected!r}"
        )

    def _both_solvers(self, operator, kb, query, expected):
        # The wired path (PySAT) and the reasoner that owns the semantics.
        self._assert_entailed(operator, kb, query, expected, self.handler.pl_query)
        self._assert_entailed(
            operator, kb, query, expected, self.handler.pl_query_tweety
        )

    @pytest.mark.parametrize("operator", sorted(REQUIRED_OPERATORS))
    def test_the_truth_table(self, operator):
        if operator in CONSTANT_VALUES:
            expected = CONSTANT_VALUES[operator]
            for kb in (["a"], ["! a"]):
                self._both_solvers(operator, kb, operator, expected)
            return
        if operator in UNARY_TRUTH_TABLES:
            for value in (True, False):
                kb = ["a"] if value else ["! a"]
                self._both_solvers(
                    operator, kb, "! a", UNARY_TRUTH_TABLES[operator](value)
                )
            return
        expected_of = BINARY_TRUTH_TABLES[operator]
        for first in (True, False):
            for second in (True, False):
                kb = [
                    "a" if first else "! a",
                    "b" if second else "! b",
                ]
                self._both_solvers(
                    operator, kb, f"a {operator} b", expected_of(first, second)
                )

    @pytest.mark.parametrize("atoms", ["a b c", "a b c d"])
    def test_a_chain_reads_as_tweety_reads_it(self, atoms):
        """The wired path gives Tweety's verdict on every assignment of a chain.

        Two operands cannot tell "exactly one" from a parity; three can. The
        expected value is Tweety's answer, not a table written here.
        """
        names = atoms.split()
        chain = " ^^ ".join(names)
        verdicts = set()
        for values in itertools.product((True, False), repeat=len(names)):
            kb = "\n".join(n if v else f"! {n}" for n, v in zip(names, values))
            tweety = self.handler.pl_query_tweety(kb, chain)
            assert self.handler.pl_query(kb, chain) is tweety, (chain, values)
            verdicts.add(tweety)
        assert verdicts == {True, False}, "the witness must be able to differ"

    @pytest.mark.parametrize("operator", sorted(REQUIRED_OPERATORS))
    def test_the_formula_is_accepted_by_the_parser(self, operator):
        """The operator must also pass the validation surfaces."""
        formula = _formula_with(operator)
        assert self.handler.parse_pl_formula(formula) is not None, formula
        from argumentation_analysis.agents.core.logic.tweety_bridge import TweetyBridge

        bridge = TweetyBridge.get_instance()
        assert bridge.validate_pl_formula(formula) is True, formula
