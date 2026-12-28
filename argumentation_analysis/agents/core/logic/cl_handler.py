"""Conditional Logic (CL) handler — TweetyProject integration.

Provides non-monotonic reasoning with conditional logic:
- Conditional statements: (B|A) meaning "if A then normally B"
- Knowledge base construction with defaults and exceptions
- Reasoning via System Z / ranking functions
- Consistency checking

Uses Tweety's CL module: org.tweetyproject.logics.cl
"""

import jpype
import logging
import re
from typing import Any, Dict, List, Optional, Tuple

from .tweety_initializer import TweetyInitializer

logger = logging.getLogger(__name__)


class CLHandler:
    """Handles Conditional Logic operations using TweetyProject.

    Supports non-monotonic reasoning with:
    - Conditional statements (B|A): "if A then normally B"
    - System Z ranking
    - Default reasoning with exceptions
    """

    def __init__(self, initializer_instance: TweetyInitializer):
        if not initializer_instance.is_jvm_ready():
            raise RuntimeError("JVM not ready — cannot initialize CLHandler.")
        self._initializer_instance = initializer_instance
        self._reasoner = None  # Lazy-loaded
        self._z_reasoner = None  # Lazy-loaded
        self._load_classes()

    def _load_classes(self) -> None:
        """Load all required CL Java classes."""
        try:
            cl_pkg = "org.tweetyproject.logics.cl.syntax"
            self._Conditional = jpype.JClass(f"{cl_pkg}.Conditional")
            self._ClBeliefSet = jpype.JClass(f"{cl_pkg}.ClBeliefSet")

            self._ClParser = jpype.JClass("org.tweetyproject.logics.cl.parser.ClParser")
            self._PlParser = jpype.JClass("org.tweetyproject.logics.pl.parser.PlParser")
            self._SimpleCReasoner = jpype.JClass(
                "org.tweetyproject.logics.cl.reasoner.SimpleCReasoner"
            )

            # PL classes needed for conditional formulas
            pl_pkg = "org.tweetyproject.logics.pl.syntax"
            self._Proposition = jpype.JClass(f"{pl_pkg}.Proposition")
            self._Negation = jpype.JClass(f"{pl_pkg}.Negation")
            self._Conjunction = jpype.JClass(f"{pl_pkg}.Conjunction")
            self._Disjunction = jpype.JClass(f"{pl_pkg}.Disjunction")
            # #1178: PlFormula supertype — casting to it disambiguates the
            # (PlFormula, PlFormula) ctor from the (PlFormula...) varargs
            # overload of Conjunction/Disjunction. Also used to cast the
            # conclusion passed to SimpleCReasoner.query (which expects a
            # PlFormula, NOT a Conditional).
            self._PlFormula = jpype.JClass(f"{pl_pkg}.PlFormula")

            logger.info("CL classes loaded successfully.")
        except Exception as e:
            logger.error(f"Failed to load CL classes: {e}")
            raise RuntimeError(f"CL classes not available in Tweety: {e}") from e

    def _get_reasoner(self) -> Any:
        """Create a fresh reasoner: Tweety retains kappa across belief bases."""
        self._reasoner = self._SimpleCReasoner()
        return self._reasoner

    def _try_load_z_reasoner(self) -> Any:
        """Try to load ZReasoner (System Z) if available."""
        if self._z_reasoner is None:
            try:
                ZReasoner = jpype.JClass(
                    "org.tweetyproject.logics.cl.reasoner.ZReasoner"
                )
                self._z_reasoner = ZReasoner()
                logger.info("ZReasoner (System Z) loaded.")
            except Exception as e:
                logger.warning(f"ZReasoner not available: {e}")
                raise RuntimeError(f"ZReasoner not available: {e}") from e
        return self._z_reasoner

    # ── Formula builders ─────────────────────────────────────────────

    def proposition(self, name: str) -> Any:
        """Create a propositional atom."""
        return self._Proposition(name)

    def negation(self, formula: Any) -> Any:
        """Negate a formula."""
        return self._Negation(formula)

    def conjunction(self, *formulas: Any) -> Any:
        """Conjunction of formulas."""
        result = formulas[0]
        for f in formulas[1:]:
            # #1178: cast to PlFormula to disambiguate the binary ctor.
            result = self._Conjunction(
                jpype.JObject(result, self._PlFormula),
                jpype.JObject(f, self._PlFormula),
            )
        return result

    def disjunction(self, *formulas: Any) -> Any:
        """Disjunction of formulas."""
        result = formulas[0]
        for f in formulas[1:]:
            # #1178: cast to PlFormula to disambiguate the binary ctor.
            result = self._Disjunction(
                jpype.JObject(result, self._PlFormula),
                jpype.JObject(f, self._PlFormula),
            )
        return result

    def conditional(self, conclusion: Any, premise: Any = None) -> Any:
        """Create a conditional (conclusion | premise).

        If premise is None, creates a fact (unconditional).
        """
        if premise is None:
            return self._Conditional(conclusion)
        return self._Conditional(premise, conclusion)

    # ── KB construction ──────────────────────────────────────────────

    def create_knowledge_base(
        self,
        conditionals: Optional[List[Tuple[str, Optional[str]]]] = None,
    ) -> object:
        """Build a CL knowledge base from simplified specification.

        Args:
            conditionals: List of (conclusion, premise) pairs.
                         premise=None for unconditional facts.
                         Example: [("flies", "bird"), ("!flies", "penguin")]

        Returns:
            ClBeliefSet Java object.
        """
        kb = self._ClBeliefSet()

        if conditionals:
            for conclusion_str, premise_str in conditionals:
                conclusion = self._parse_simple_formula(conclusion_str)
                if premise_str:
                    premise = self._parse_simple_formula(premise_str)
                    cond = self._Conditional(premise, conclusion)
                else:
                    cond = self._Conditional(conclusion)
                kb.add(cond)

        return kb

    def _parse_simple_formula(self, formula_str: str) -> Any:
        """Parse PL syntax with Tweety, accepting single or doubled connectives."""
        normalized = re.sub(r"(?<!&)&(?!&)", "&&", formula_str.strip())
        normalized = re.sub(r"(?<!\|)\|(?!\|)", "||", normalized)
        return self._PlParser().parseFormula(
            jpype.JClass("java.io.StringReader")(normalized)
        )

    # ── Reasoning ────────────────────────────────────────────────────

    def _select_reasoner(self, name: str) -> Any:
        if name == "simple":
            return self._get_reasoner()
        if name == "z_reasoner":
            return self._try_load_z_reasoner()
        raise ValueError(f"Unsupported CL reasoner: {name}")

    def _model_for_query(self, reasoner: Any, kb: Any, formula: Any) -> Any:
        """Lift the ranking to query atoms without changing the belief base."""
        # Tweety's SimpleCReasoner may rewrite its input during filtering.
        model = reasoner.getModel(kb.clone())
        original = model.getSignature()
        missing = [atom for atom in formula.getAtoms() if not original.contains(atom)]
        if not missing:
            return model
        if len(missing) > 10:
            raise ValueError("CL query introduces more than 10 new atoms")
        signature = jpype.JClass("org.tweetyproject.logics.pl.syntax.PlSignature")(
            original
        )
        for atom in missing:
            signature.add(atom)
        ranking = jpype.JClass("org.tweetyproject.logics.cl.semantics.RankingFunction")(
            signature
        )
        world_type = jpype.JClass("org.tweetyproject.logics.pl.semantics.PossibleWorld")
        for world in ranking.getPossibleWorlds():
            projection = world_type(world)
            projection.retainAll(original.toCollection())
            ranking.setRank(world, model.rank(projection))
        return ranking

    def query(
        self,
        kb: Any,
        conclusion_str: str,
        premise_str: Optional[str] = None,
        reasoner: str = "simple",
    ) -> Tuple[bool, str]:
        """Query a conditional from the knowledge base.

        Args:
            kb: ClBeliefSet
            conclusion_str: The conclusion to check
            premise_str: The premise (None for unconditional)
            reasoner: Either "simple" or "z_reasoner".

        Returns:
            (entailed, message)
        """
        selected = self._select_reasoner(reasoner)
        try:
            conclusion = self._parse_simple_formula(conclusion_str)
            if premise_str:
                premise = self._parse_simple_formula(premise_str)
                conditional = self._Conditional(premise, conclusion)
                model = self._model_for_query(selected, kb, conditional)
                result = model.satisfies(conditional)
            else:
                model = self._model_for_query(selected, kb, conclusion)
                result = model.satisfies(self._Conditional(conclusion))
            entailed = bool(result)
            query_repr = (
                f"({conclusion_str} | {premise_str})" if premise_str else conclusion_str
            )
            msg = f"CL query {query_repr}: {'ACCEPTED' if entailed else 'REJECTED'}"
            return entailed, msg
        except jpype.JException as e:
            error_msg = f"CL query error: {e.getMessage()}"
            logger.error(error_msg)
            return False, f"FUNC_ERROR: {error_msg}"
        except Exception as e:
            logger.error(f"Unexpected CL error: {e}")
            return False, f"FUNC_ERROR: {e}"

    def parse_and_query(
        self, kb_string: str, query_string: str, reasoner: str = "simple"
    ) -> Tuple[bool, str]:
        """Parse a CL knowledge base and query from strings.

        The Tweety ClParser requires every formula to be a conditional
        ``(conclusion | premise)``. A bare fact like ``flies`` is wrapped as
        ``(flies | TRUE)``. Evaluate the full parsed conditional against the
        reasoner's ranking model, including its premise.
        """
        selected = self._select_reasoner(reasoner)
        try:
            parser = self._ClParser()
            StringReader = jpype.JClass("java.io.StringReader")

            kb = parser.parseBeliefBase(StringReader(kb_string))
            # #1178: wrap bare facts as unconditional conditionals.
            normalized_query = (
                query_string
                if query_string.strip().startswith("(")
                else f"({query_string.strip()} | TRUE)"
            )
            parsed = parser.parseFormula(jpype.JString(normalized_query))
            model = self._model_for_query(selected, kb, parsed)
            result = model.satisfies(parsed)

            if bool(result):
                return True, f"CL query '{query_string}' is ACCEPTED."
            else:
                return False, f"CL query '{query_string}' is REJECTED."
        except jpype.JException as e:
            error_msg = f"CL parse/query error: {e.getMessage()}"
            logger.error(error_msg)
            return False, f"FUNC_ERROR: {error_msg}"
        except Exception as e:
            logger.error(f"Unexpected CL error: {e}")
            return False, f"FUNC_ERROR: {e}"

    @staticmethod
    def supported_reasoners() -> List[str]:
        """List available CL reasoners."""
        return ["simple", "z_reasoner"]
