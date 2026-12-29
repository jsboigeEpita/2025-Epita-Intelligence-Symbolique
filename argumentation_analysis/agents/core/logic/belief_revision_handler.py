"""Handler for Belief Revision via TweetyProject.

Implements AGM-style belief revision operators:
- Levi revision (contraction + expansion)
- Kernel contraction
- Credibility-based multi-agent revision (CrMas)

All operators work on propositional logic belief sets.

#4303 — the distance-based revision is NOT among them, and its name is
withdrawn rather than advertised. Tweety 1.31 ships the metric
(``org.tweetyproject.logics.pl.analysis.DalalDistance``) but no revision
operator that uses it: ``DalalRevisionOperator``,
``DalalBaseRevisionOperator`` and the old ``beliefdynamics.revops`` package
are all absent from the jars. This handler used to answer under that name
while running the Levi pattern, so a state carried ``method=dalal`` for what
was a contraction — the reader was told the operator it did not run. The
queue's rule for the row (implement it only if a question of row 352 of
#3533 needs it; none does) is applied: the name is refused by name (see
:meth:`revise`) and the pipeline asks for the operator that actually runs.
"""

import jpype
import logging
from typing import List, Dict, Any, Optional

logger = logging.getLogger(__name__)


class BeliefRevisionHandler:
    """AGM belief revision using Tweety's beliefdynamics module."""

    #: The revision operators this handler runs, by the name they answer
    #: under — one name, one operator (#4303). The distance-based revision
    #: is not among them: Tweety 1.31 ships the metric
    #: (``logics.pl.analysis.DalalDistance``) but no operator that uses it,
    #: and the name used to answer here while the Levi pattern ran.
    REVISION_METHODS = {"levi"}

    def __init__(self, initializer_instance=None):
        if initializer_instance and not initializer_instance.is_jvm_ready():
            raise RuntimeError(
                "BeliefRevisionHandler instantiated before JVM is ready."
            )
        # PL classes
        self.PlBeliefSet = jpype.JClass(
            "org.tweetyproject.logics.pl.syntax.PlBeliefSet"
        )
        self.PlParser = jpype.JClass("org.tweetyproject.logics.pl.parser.PlParser")
        self.PlFormula = jpype.JClass("org.tweetyproject.logics.pl.syntax.PlFormula")
        self.Proposition = jpype.JClass(
            "org.tweetyproject.logics.pl.syntax.Proposition"
        )
        self.PlNegation = jpype.JClass("org.tweetyproject.logics.pl.syntax.Negation")
        # Revision operators. NB: a prior revision referenced a fabricated
        # ``org.tweetyproject.beliefdynamics.revops.DalalRevision`` class here
        # — that class does NOT exist in Tweety 1.28 (there is no ``revops``
        # package at all). The lookup crashed __init__ on every real run → the
        # ``belief_revision`` phase FAILED, and because it is the FIRST
        # revision operator loaded, the 4 valid operators below were never
        # reached. A second, deeper bug was hidden behind it: the prior code
        # constructed ``KernelContractionOperator(RandomIncision())`` but that
        # ctor requires (IncisionFunction, KernelProvider) — 2 args, not 1.
        # The self-contained ctor is
        # ``org.tweetyproject.beliefdynamics.operators.RandomKernelContractionOperator``
        # (no-arg: wires its own incision + kernel provider), so we use that.
        # Tweety exposes no distance-based revision operator class: the metric
        # exists (``logics.pl.analysis.DalalDistance``) but no operator uses
        # it, so there is nothing to load under that name. The name was
        # withdrawn rather than advertised (#4303); see ``revise()`` below.
        self.KernelContraction = jpype.JClass(
            "org.tweetyproject.beliefdynamics.operators.RandomKernelContractionOperator"
        )
        self.DefaultExpansion = jpype.JClass(
            "org.tweetyproject.beliefdynamics.DefaultMultipleBaseExpansionOperator"
        )
        self.LeviRevision = jpype.JClass(
            "org.tweetyproject.beliefdynamics.LeviMultipleBaseRevisionOperator"
        )

    def _parse_belief_set(self, formulas: List[str]) -> Any:
        """Parse a list of PL formula strings into a PlBeliefSet."""
        parser = self.PlParser()
        bs = self.PlBeliefSet()
        for formula_str in formulas:
            formula = parser.parseFormula(formula_str)
            bs.add(formula)
        return bs

    def revise(
        self,
        belief_set: List[str],
        new_belief: str,
        method: str = "levi",
    ) -> Dict[str, Any]:
        """Revise a belief set with new information.

        Args:
            belief_set: List of PL formula strings (current beliefs).
            new_belief: Formula to incorporate.
            method: Revision method — one of :attr:`REVISION_METHODS`.

        Returns:
            Dict with revised belief set and statistics.

        Raises:
            ValueError: the method is not offered here. The refusal names
                the reason — the distance-based revision has no operator in
                Tweety 1.31, and the withdrawn name used to answer here
                while the Levi pattern ran — instead of answering under a
                name it does not implement (#4303).
        """
        if method not in self.REVISION_METHODS:
            raise ValueError(
                f"revision method {method!r} is not offered: "
                f"{', '.join(sorted(self.REVISION_METHODS))} is. "
                "The distance-based revision has no operator in Tweety 1.31 "
                "(DalalDistance is a metric, not an operator), and this name "
                "used to answer here while the Levi pattern ran — it is "
                "refused, not answered under a name it does not implement."
            )
        try:
            bs = self._parse_belief_set(belief_set)
            parser = self.PlParser()
            new_formula = parser.parseFormula(new_belief)

            # The one offered method runs the Levi pattern (see the
            # class-loading note above). Cast PL formulas to disambiguate
            # JPype overloads for compound formulas, which also implement
            # Collection.
            contraction = self.KernelContraction()
            expansion = self.DefaultExpansion()
            operator = self.LeviRevision(contraction, expansion)
            revised = operator.revise(bs, jpype.JObject(new_formula, self.PlFormula))
            revised_formulas = [str(f) for f in revised]

            return {
                "method": method,
                "original": belief_set,
                "new_belief": new_belief,
                "revised": sorted(revised_formulas),
                "statistics": {
                    "original_size": len(belief_set),
                    "revised_size": len(revised_formulas),
                },
            }
        except jpype.JException as e:
            logger.error(f"Java exception in belief revision: {e}")
            raise RuntimeError(f"Belief revision failed: {e}") from e

    def contract(
        self,
        belief_set: List[str],
        formula_to_remove: str,
    ) -> Dict[str, Any]:
        """Contract a belief set by removing a formula.

        Args:
            belief_set: List of PL formula strings.
            formula_to_remove: Formula to contract.

        Returns:
            Dict with contracted belief set.
        """
        try:
            bs = self._parse_belief_set(belief_set)
            parser = self.PlParser()
            formula = parser.parseFormula(formula_to_remove)

            contraction = self.KernelContraction()
            contracted = contraction.contract(bs, formula)

            contracted_formulas = [str(f) for f in contracted]

            return {
                "operation": "contraction",
                "original": belief_set,
                "removed": formula_to_remove,
                "contracted": sorted(contracted_formulas),
                "statistics": {
                    "original_size": len(belief_set),
                    "contracted_size": len(contracted_formulas),
                },
            }
        except jpype.JException as e:
            logger.error(f"Java exception in belief contraction: {e}")
            raise RuntimeError(f"Belief contraction failed: {e}") from e
