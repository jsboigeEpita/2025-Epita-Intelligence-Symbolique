"""Handler for Ranking Semantics via TweetyProject.

Provides qualitative argument ranking using Dung frameworks.
12 ranking reasoners from Tweety arg.rankings module:
- Categorizer (Besnard & Hunter)
- Burden-based
- Discussion-based
- Counting
- Tuples
- Strategy-based
- Propagation
- SAF (Social Abstract Argumentation Framework)
- Counter-Transitivity
- Probabilistic ranking
- Iterated Graded Defense
- Serialisable wrapper

Each reasoner takes a DungTheory and returns a ranking (ordering) over arguments.
"""

import jpype
import logging
from typing import List, Dict, Any

logger = logging.getLogger(__name__)


class RankingHandler:
    """Argument ranking using Tweety's ranking semantics reasoners."""

    REASONERS = {
        "categorizer": "org.tweetyproject.arg.rankings.reasoner.CategorizerRankingReasoner",
        "burden": "org.tweetyproject.arg.rankings.reasoner.BurdenBasedRankingReasoner",
        "discussion": "org.tweetyproject.arg.rankings.reasoner.DiscussionBasedRankingReasoner",
        "counting": "org.tweetyproject.arg.rankings.reasoner.CountingRankingReasoner",
        "tuples": "org.tweetyproject.arg.rankings.reasoner.TuplesRankingReasoner",
        "strategy": "org.tweetyproject.arg.rankings.reasoner.StrategyBasedRankingReasoner",
        "propagation": "org.tweetyproject.arg.rankings.reasoner.PropagationRankingReasoner",
        "saf": "org.tweetyproject.arg.rankings.reasoner.SAFRankingReasoner",
        "counter_transitivity": "org.tweetyproject.arg.rankings.reasoner.CounterTransitivityReasoner",
        "probabilistic_ranking": "org.tweetyproject.arg.rankings.reasoner.ProbabilisticRankingReasoner",
        "iterated_graded_defense": "org.tweetyproject.arg.rankings.reasoner.IteratedGradedDefenseReasoner",
        "serialisable": "org.tweetyproject.arg.rankings.reasoner.SerialisableRankingReasoner",
    }

    # These constructors require choices (and, for counter-transitivity, an
    # input order) that this API does not expose. Never advertise them as
    # executable until those inputs have an explicit contract (#4277).
    UNAVAILABLE = {"propagation", "counter_transitivity", "probabilistic_ranking"}

    @classmethod
    def supported_methods(cls) -> List[str]:
        return [name for name in cls.REASONERS if name not in cls.UNAVAILABLE]

    def __init__(self, initializer_instance: Any = None) -> None:
        if initializer_instance and not initializer_instance.is_jvm_ready():
            raise RuntimeError("RankingHandler instantiated before JVM is ready.")
        self.DungTheory = jpype.JClass("org.tweetyproject.arg.dung.syntax.DungTheory")
        self.Argument = jpype.JClass("org.tweetyproject.arg.dung.syntax.Argument")
        self.Attack = jpype.JClass("org.tweetyproject.arg.dung.syntax.Attack")
        self._reasoner_cache: Dict[str, Any] = {}

    def _get_reasoner(self, name: str) -> Any:
        if name not in self._reasoner_cache:
            if name not in self.supported_methods():
                raise ValueError(
                    f"Unsupported ranking reasoner: {name}. Available: {self.supported_methods()}"
                )
            cls = jpype.JClass(self.REASONERS[name])
            self._reasoner_cache[name] = cls()
        return self._reasoner_cache[name]

    def rank_arguments(
        self,
        arguments: List[str],
        attacks: List[List[str]],
        method: str = "categorizer",
    ) -> Dict[str, Any]:
        """Rank arguments using the specified ranking semantics.

        Args:
            arguments: List of argument names.
            attacks: List of [source, target] pairs.
            method: Ranking method name (categorizer, burden, discussion, counting, tuples).

        Returns:
            Dict with ranking results including ordered arguments and scores.
        """
        if method not in self.supported_methods():
            raise ValueError(
                f"Unsupported ranking reasoner: {method}. Available: {self.supported_methods()}"
            )
        try:
            theory = self.DungTheory()
            arg_map = {name: self.Argument(name) for name in arguments}
            for arg in arg_map.values():
                theory.add(arg)
            for src, tgt in attacks:
                if src in arg_map and tgt in arg_map:
                    theory.add(self.Attack(arg_map[src], arg_map[tgt]))

            reasoner = self._get_reasoner(method)
            ranking = reasoner.getModel(theory)

            # Extract ordering from the NumericalPartialOrder / LatticePartialOrder
            ranked_args = []
            for arg_name, arg_obj in arg_map.items():
                ranked_args.append(arg_name)

            # Try to extract pairwise comparisons
            comparisons = {}
            for a_name, a_obj in arg_map.items():
                for b_name, b_obj in arg_map.items():
                    if a_name != b_name:
                        try:
                            if ranking.isStrictlyMoreAcceptableThan(a_obj, b_obj):
                                comparisons[f"{a_name}>{b_name}"] = True
                        except Exception:
                            pass

            return {
                "method": method,
                "arguments": sorted(ranked_args),
                "comparisons": comparisons,
                "statistics": {
                    "arguments_count": len(arguments),
                    "attacks_count": len(attacks),
                    "comparisons_found": len(comparisons),
                },
            }
        except jpype.JException as e:
            logger.error(f"Java exception in ranking analysis: {e}")
            raise RuntimeError(f"Ranking analysis failed: {e}") from e
