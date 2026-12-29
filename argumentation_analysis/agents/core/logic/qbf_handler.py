"""Handler for Quantified Boolean Formulas (QBF) via TweetyProject.

QBF extends propositional logic with universal (∀) and existential (∃)
quantification over Boolean variables. Useful for formal verification:
checking whether a property holds for ALL possible inputs or EXISTS
a satisfying assignment.

Uses Tweety's logics.qbf module: org.tweetyproject.logics.qbf
"""

import jpype
import logging
import re
from typing import Dict, List, Any, Optional, Tuple

from .tweety_initializer import TweetyInitializer

logger = logging.getLogger(__name__)


class QBFHandler:
    """Quantified Boolean Formula analysis using Tweety.

    Supports:
    - QBF formula construction (∀/∃ quantifiers over PL formulas)
    - Naive QBF reasoning (truth-table enumeration)
    - External QBF solvers (if configured)
    """

    def __init__(self, initializer_instance: TweetyInitializer):
        if not initializer_instance.is_jvm_ready():
            raise RuntimeError("QBFHandler instantiated before JVM is ready.")
        self._initializer = initializer_instance
        self._load_classes()

    def _load_classes(self) -> None:
        """Load required Java classes."""
        qbf_pkg = "org.tweetyproject.logics.qbf"
        self._ExistsQuantifiedFormula = jpype.JClass(
            f"{qbf_pkg}.syntax.ExistsQuantifiedFormula"
        )
        self._ForallQuantifiedFormula = jpype.JClass(
            f"{qbf_pkg}.syntax.ForallQuantifiedFormula"
        )
        self._NaiveQbfReasoner = jpype.JClass(f"{qbf_pkg}.reasoner.NaiveQbfReasoner")

        # PL classes for building formulas
        pl_pkg = "org.tweetyproject.logics.pl.syntax"
        self._Proposition = jpype.JClass(f"{pl_pkg}.Proposition")
        self._Negation = jpype.JClass(f"{pl_pkg}.Negation")
        self._Conjunction = jpype.JClass(f"{pl_pkg}.Conjunction")
        self._Disjunction = jpype.JClass(f"{pl_pkg}.Disjunction")
        self._Implication = jpype.JClass(f"{pl_pkg}.Implication")
        self._PlBeliefSet = jpype.JClass(f"{pl_pkg}.PlBeliefSet")
        self._PlParser = jpype.JClass("org.tweetyproject.logics.pl.parser.PlParser")
        # #1178: Disjunction/Conjunction have both (PlFormula, PlFormula) and
        # (PlFormula...) varargs ctors — JPype cannot resolve the overload when
        # passed two concrete formulas. Casting the args to the declared
        # PlFormula supertype disambiguates to the binary ctor.
        self._PlFormula = jpype.JClass(f"{pl_pkg}.PlFormula")

        # QBF parser
        try:
            self._QbfParser = jpype.JClass(f"{qbf_pkg}.parser.QbfParser")
        except Exception:
            self._QbfParser = None
            logger.debug("QbfParser not available.")

        logger.info("QBF classes loaded successfully.")

    def _cast_formula(self, formula: Any) -> Any:
        """Cast a built PL formula to the PlFormula supertype.

        #1178: disambiguates the binary (PlFormula, PlFormula) ctor of
        Disjunction/Conjunction from their (PlFormula...) varargs overload.
        """
        return jpype.JObject(formula, self._PlFormula)

    def _parse_simple_formula(self, formula_str: str) -> Any:
        """Parse a simple PL formula string (supports !, &, |, =>)."""
        normalized = re.sub(r"(?<!&)&(?!&)", "&&", formula_str.strip())
        normalized = re.sub(r"(?<!\|)\|(?!\|)", "||", normalized)
        return self._PlParser().parseFormula(
            jpype.JClass("java.io.StringReader")(normalized)
        )

    def check_validity(
        self,
        quantifiers: List[Dict[str, Any]],
        formula_str: str,
    ) -> Tuple[bool, str]:
        """Check QBF validity.

        Args:
            quantifiers: List of {"type": "forall"|"exists", "vars": ["x","y"]}.
            formula_str: The matrix formula (propositional, using var names).

        Returns:
            (is_valid, message)
        """
        try:
            # Build the matrix formula
            matrix = self._parse_simple_formula(formula_str)

            # Expand quantifiers from inside out. Tweety's QBF world evaluator
            # does not correctly evaluate even ``exists x: x`` in this version.
            # Bound expansion explicitly rather than allowing exponential growth
            # on untrusted input. Free variables retain universal validity.
            variable_count = sum(len(q.get("vars", [])) for q in quantifiers)
            if variable_count > 10:
                raise ValueError("QBF expansion exceeds the 10-variable bound")
            expanded = matrix
            true_formula = jpype.JClass(
                "org.tweetyproject.logics.pl.syntax.Tautology"
            )()
            false_formula = jpype.JClass(
                "org.tweetyproject.logics.pl.syntax.Contradiction"
            )()
            for q in reversed(quantifiers):
                q_type = q.get("type", "forall")
                if q_type not in ("forall", "exists"):
                    raise ValueError(f"Unknown quantifier: {q_type}")
                for name in q.get("vars", []):
                    variable = self._Proposition(name)
                    positive, negative = expanded, expanded
                    while positive.numberOfOccurrences(variable):
                        positive = positive.replace(variable, true_formula, 1)
                    while negative.numberOfOccurrences(variable):
                        negative = negative.replace(variable, false_formula, 1)
                    operator = (
                        self._Conjunction if q_type == "forall" else self._Disjunction
                    )
                    expanded = operator(
                        self._cast_formula(positive), self._cast_formula(negative)
                    )

            # Validity asks whether the empty theory entails the expansion.
            bs = self._PlBeliefSet()
            reasoner = self._NaiveQbfReasoner()
            result = reasoner.query(bs, expanded)
            is_valid = bool(result)

            return is_valid, f"QBF {'VALID' if is_valid else 'INVALID'}: {formula_str}"
        except jpype.JException as e:
            error_msg = f"QBF error: {e.getMessage()}"
            logger.error(error_msg)
            return False, f"FUNC_ERROR: {error_msg}"
        except Exception as e:
            logger.error(f"Unexpected QBF error: {e}")
            return False, f"FUNC_ERROR: {e}"

    def analyze_qbf(
        self,
        quantifiers: List[Dict[str, Any]],
        formula_str: str,
    ) -> Dict[str, Any]:
        """Full QBF analysis.

        Args:
            quantifiers: List of {"type": "forall"|"exists", "vars": ["x","y"]}.
            formula_str: The matrix formula.

        Returns:
            Dict with validity result and statistics.
        """
        is_valid, message = self.check_validity(quantifiers, formula_str)
        return {
            "formula": formula_str,
            "quantifiers": quantifiers,
            "valid": None if message.startswith("FUNC_ERROR:") else is_valid,
            "status": "error" if message.startswith("FUNC_ERROR:") else "evaluated",
            "message": message,
            "statistics": {
                "quantifier_count": len(quantifiers),
                "handler": "QBFHandler",
                "reasoner": "NaiveQbfReasoner",
            },
        }

    @staticmethod
    def supported_reasoners() -> List[str]:
        """Return list of supported QBF reasoners."""
        return ["naive"]
