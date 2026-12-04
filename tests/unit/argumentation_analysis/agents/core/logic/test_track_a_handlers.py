"""Unit tests for Track A Tweety handlers (#55-#62).

Tests handler initialization and logic using mocked JPype/JVM classes.
Each handler is tested independently with mock Java objects.
"""

import pytest
from unittest.mock import MagicMock, patch, PropertyMock
import sys
from types import ModuleType

# --- Mock JPype setup ---
# Handlers import jpype at module level, so we mock it before importing.


def _make_mock_jpype():
    """Create a mock jpype module with JClass support."""
    mock_jpype = MagicMock()
    mock_jpype.JException = Exception

    # Track JClass calls so we can verify correct Java classes are loaded
    class_registry = {}

    def mock_jclass(class_name, loader=None):
        if class_name not in class_registry:
            cls = MagicMock(name=f"JClass({class_name})")
            # Make instances callable (constructors)
            instance = MagicMock(name=f"instance({class_name})")
            cls.return_value = instance
            class_registry[class_name] = cls
        return class_registry[class_name]

    mock_jpype.JClass = mock_jclass
    return mock_jpype, class_registry


_HANDLER_MODULES = (
    "argumentation_analysis.agents.core.logic.ranking_handler",
    "argumentation_analysis.agents.core.logic.bipolar_handler",
    "argumentation_analysis.agents.core.logic.aba_handler",
    "argumentation_analysis.agents.core.logic.adf_handler",
    "argumentation_analysis.agents.core.logic.aspic_handler",
    "argumentation_analysis.agents.core.logic.belief_revision_handler",
    "argumentation_analysis.agents.core.logic.probabilistic_handler",
    "argumentation_analysis.agents.core.logic.dialogue_handler",
)


def _restore_module_globals(mod, snapshot):
    """Un-mutate a handler module reloaded under mock jpype (#1785).

    ``reload(mod)`` under a patched ``sys.modules`` mutates the module in
    place: its ``jpype`` global becomes the mock and its handler class is
    redefined on mock JClasses. The module object is the one referenced by
    ``sys.modules`` and by earlier importers (``tweety_bridge``, the lazy
    ``analyze_aba`` import), so the mutation leaks downstream — CI renders
    mock artifacts (e.g. ``extensions: []``) where the real JVM renders
    ``[[]]``. Popping ``sys.modules`` is NOT enough: ``patch.dict`` exits by
    restoring a full snapshot taken at entry, which re-inserts the same
    mutated object. Restoring the pre-reload globals un-mutates it in place.
    """
    mod.__dict__.clear()
    mod.__dict__.update(snapshot)


def _evict_mock_module(mod):
    """Drop a handler module that entered ``sys.modules`` under the mock.

    For a module NOT yet imported at test start there is no pristine
    snapshot to restore — the import itself ran under the mocked ``jpype``.
    Evict it instead so the next import re-executes with the real ``jpype``.
    Safe at teardown: ``patch.dict`` has already exited, so nothing will
    re-insert the mutated object afterwards.
    """
    sys.modules.pop(mod.__name__, None)
    parent_name, _, child = mod.__name__.rpartition(".")
    parent = sys.modules.get(parent_name)
    if parent is not None and hasattr(parent, child):
        delattr(parent, child)


def _evict_dangling_module_attributes():
    """Drop the project modules left dangling on a package attribute (#3840).

    ``_HANDLER_MODULES`` names the eight modules these tests reload. A reload
    also imports the SIBLINGS the handler reads (``aspic_handler`` imports
    ``af_handler`` and ``tweety_initializer``) — inside the mocked window, when
    they were not imported yet. ``patch.dict(sys.modules, …)`` restores the
    entry snapshot on exit: the sibling leaves ``sys.modules`` while the
    attribute its import set on the parent package survives, dangling on the
    mock-built module (#1870). ``mock.patch`` resolves its target by attribute
    walk, production resolves through ``sys.modules``: the two diverge, the
    patch lands on an object production never uses, and the test that follows
    runs the REAL handler. Deleting the dangling attribute lets the next
    import re-execute the module with the real ``jpype``.

    Only the project's own modules are scanned: a third-party package may
    hold a module object it never registered.
    """
    for parent_name, parent in list(sys.modules.items()):
        if not parent_name.startswith("argumentation_analysis"):
            continue
        for attribute, value in list(vars(parent).items()):
            if not isinstance(value, ModuleType):
                continue
            if not value.__name__.startswith("argumentation_analysis"):
                continue
            if value.__name__ in sys.modules:
                continue
            delattr(parent, attribute)


@pytest.fixture(autouse=True)
def _restore_handler_modules_after_each_test():
    """Keep handler modules pristine for downstream consumers in this session.

    The restore must happen AFTER the test body (the mock-based handler
    instance the test uses reads the module's ``jpype`` global at call time),
    so it runs as teardown, not inside ``_make_handler``.
    """
    snapshots = {}
    missing = []
    for name in _HANDLER_MODULES:
        mod = sys.modules.get(name)
        if mod is not None:
            snapshots[mod] = dict(mod.__dict__)
        else:
            missing.append(name)
    yield
    for mod, snapshot in snapshots.items():
        _restore_module_globals(mod, snapshot)
    for name in missing:
        mod = sys.modules.get(name)
        if mod is None:
            # patch.dict's exit restored the entry snapshot, popping the
            # module from sys.modules BEFORE this teardown runs — but the
            # parent-package attribute set by the import survives, dangling
            # on the mock-reloaded module (#1870). Downstream ``from logic
            # import <handler>`` resolves that orphan while a fresh
            # ``import <handler>`` builds another module: monkeypatch/mock
            # land on one, production on the other. Reach the orphan through
            # the package to finish the eviction.
            parent_name, _, child = name.rpartition(".")
            parent = sys.modules.get(parent_name)
            if parent is not None:
                mod = getattr(parent, child, None)
        if mod is not None:
            _evict_mock_module(mod)
    # The siblings the reload imported under the mock are not handler modules:
    # they leave the same dangling attribute (#3840).
    _evict_dangling_module_attributes()


# =====================================================================
# Ranking Handler Tests (#55)
# =====================================================================


class TestRankingHandler:
    """Test RankingHandler with mocked JVM."""

    def _make_handler(self):
        mock_jpype, registry = _make_mock_jpype()
        with patch.dict(sys.modules, {"jpype": mock_jpype}):
            # Force reimport
            from importlib import reload
            import argumentation_analysis.agents.core.logic.ranking_handler as mod

            reload(mod)

            handler = mod.RankingHandler()
            return handler, mock_jpype, registry

    def test_init_loads_dung_classes(self):
        handler, mock_jpype, registry = self._make_handler()
        assert "org.tweetyproject.arg.dung.syntax.DungTheory" in registry
        assert "org.tweetyproject.arg.dung.syntax.Argument" in registry
        assert "org.tweetyproject.arg.dung.syntax.Attack" in registry

    def test_rank_arguments_basic(self):
        handler, mock_jpype, registry = self._make_handler()

        # Setup mock ranking result
        mock_ranking = MagicMock()
        mock_ranking.isStrictlyMoreAcceptableThan.return_value = True

        reasoner_cls = registry.get(
            "org.tweetyproject.arg.rankings.reasoner.CategorizerRankingReasoner"
        )
        if reasoner_cls:
            reasoner_cls.return_value.getModel.return_value = mock_ranking

        result = handler.rank_arguments(
            arguments=["a", "b", "c"],
            attacks=[["b", "a"]],
            method="categorizer",
        )
        assert result["method"] == "categorizer"
        assert "a" in result["arguments"]
        assert "b" in result["arguments"]
        assert "c" in result["arguments"]
        assert result["statistics"]["arguments_count"] == 3
        assert result["statistics"]["attacks_count"] == 1

    def test_invalid_reasoner_raises(self):
        handler, _, _ = self._make_handler()
        with pytest.raises((ValueError, RuntimeError)):
            handler.rank_arguments(["a"], [], method="nonexistent")

    def test_available_reasoners(self):
        handler, _, _ = self._make_handler()
        expected = {
            "categorizer",
            "burden",
            "discussion",
            "counting",
            "tuples",
            "strategy",
            "propagation",
            "saf",
            "counter_transitivity",
            "probabilistic_ranking",
            "iterated_graded_defense",
            "serialisable",
        }
        assert set(handler.REASONERS.keys()) == expected

    def test_rank_with_saf_method(self):
        handler, mock_jpype, registry = self._make_handler()
        mock_ranking = MagicMock()
        mock_ranking.isStrictlyMoreAcceptableThan.return_value = True
        reasoner_cls = registry.get(
            "org.tweetyproject.arg.rankings.reasoner.SAFRankingReasoner"
        )
        if reasoner_cls:
            reasoner_cls.return_value.getModel.return_value = mock_ranking

        result = handler.rank_arguments(
            arguments=["a", "b"], attacks=[["b", "a"]], method="saf"
        )
        assert result["method"] == "saf"
        assert result["statistics"]["arguments_count"] == 2

    def test_rank_with_counter_transitivity(self):
        handler, mock_jpype, registry = self._make_handler()
        mock_ranking = MagicMock()
        mock_ranking.isStrictlyMoreAcceptableThan.return_value = False
        reasoner_cls = registry.get(
            "org.tweetyproject.arg.rankings.reasoner.CounterTransitivityReasoner"
        )
        if reasoner_cls:
            reasoner_cls.return_value.getModel.return_value = mock_ranking

        result = handler.rank_arguments(
            arguments=["x", "y", "z"],
            attacks=[["x", "y"], ["y", "z"]],
            method="counter_transitivity",
        )
        assert result["method"] == "counter_transitivity"
        assert result["statistics"]["attacks_count"] == 2

    def test_rank_with_probabilistic_ranking(self):
        handler, mock_jpype, registry = self._make_handler()
        mock_ranking = MagicMock()
        mock_ranking.isStrictlyMoreAcceptableThan.return_value = True
        reasoner_cls = registry.get(
            "org.tweetyproject.arg.rankings.reasoner.ProbabilisticRankingReasoner"
        )
        if reasoner_cls:
            reasoner_cls.return_value.getModel.return_value = mock_ranking

        result = handler.rank_arguments(
            arguments=["p", "q"], attacks=[["p", "q"]], method="probabilistic_ranking"
        )
        assert result["method"] == "probabilistic_ranking"
        assert len(result["arguments"]) == 2

    def test_rank_with_iterated_graded_defense(self):
        handler, mock_jpype, registry = self._make_handler()
        mock_ranking = MagicMock()
        mock_ranking.isStrictlyMoreAcceptableThan.return_value = True
        reasoner_cls = registry.get(
            "org.tweetyproject.arg.rankings.reasoner.IteratedGradedDefenseReasoner"
        )
        if reasoner_cls:
            reasoner_cls.return_value.getModel.return_value = mock_ranking

        result = handler.rank_arguments(
            arguments=["a", "b", "c"],
            attacks=[["a", "b"]],
            method="iterated_graded_defense",
        )
        assert result["method"] == "iterated_graded_defense"
        assert result["statistics"]["arguments_count"] == 3

    def test_rank_with_serialisable(self):
        handler, mock_jpype, registry = self._make_handler()
        mock_ranking = MagicMock()
        mock_ranking.isStrictlyMoreAcceptableThan.return_value = False
        reasoner_cls = registry.get(
            "org.tweetyproject.arg.rankings.reasoner.SerialisableRankingReasoner"
        )
        if reasoner_cls:
            reasoner_cls.return_value.getModel.return_value = mock_ranking

        result = handler.rank_arguments(
            arguments=["a", "b"], attacks=[], method="serialisable"
        )
        assert result["method"] == "serialisable"
        assert result["statistics"]["attacks_count"] == 0

    def test_reasoner_count_is_12(self):
        handler, _, _ = self._make_handler()
        assert len(handler.REASONERS) == 12

    def test_all_reasoner_java_classes_are_distinct(self):
        handler, _, _ = self._make_handler()
        java_classes = list(handler.REASONERS.values())
        assert len(java_classes) == len(set(java_classes))

    def test_comparisons_for_all_methods(self):
        """Each method should produce comparison results when ranking is available."""
        handler, mock_jpype, registry = self._make_handler()
        mock_ranking = MagicMock()
        mock_ranking.isStrictlyMoreAcceptableThan.return_value = True

        for method_name, java_cls in handler.REASONERS.items():
            cls = registry.get(java_cls)
            if cls:
                cls.return_value.getModel.return_value = mock_ranking

            result = handler.rank_arguments(
                arguments=["a", "b"], attacks=[["a", "b"]], method=method_name
            )
            assert result["method"] == method_name
            assert isinstance(result["comparisons"], dict)


# =====================================================================
# Bipolar Handler Tests (#60)
# =====================================================================


class TestBipolarHandler:
    """Test BipolarHandler with mocked JVM."""

    def _make_handler(self):
        mock_jpype, registry = _make_mock_jpype()
        with patch.dict(sys.modules, {"jpype": mock_jpype}):
            from importlib import reload
            import argumentation_analysis.agents.core.logic.bipolar_handler as mod

            reload(mod)
            return mod.BipolarHandler(), mock_jpype, registry

    @staticmethod
    def _wire_framework_query(
        registry, n_attacks=1, n_supports=1, model_args=("a", "b")
    ):
        """#1965: the handler reads counts and the grounded model from the
        framework -- wire the mock JVM so those calls return sized values.
        Without this, ``len(framework.getAttacks())`` raises TypeError on a
        bare MagicMock and the analysis path fails before reaching the model.
        """
        fw = registry[
            "org.tweetyproject.arg.bipolar.syntax.BipolarArgumentationFramework"
        ].return_value
        fw.getAttacks.return_value = [object()] * n_attacks
        fw.getSupports.return_value = [object()] * n_supports
        reasoner = registry[
            "org.tweetyproject.arg.dung.reasoner.SimpleGroundedReasoner"
        ].return_value
        model = reasoner.getModel.return_value
        model.size.return_value = len(model_args)
        model.__iter__.return_value = iter(
            [MagicMock(getName=MagicMock(return_value=name)) for name in model_args]
        )
        return fw, model

    def test_init_loads_bipolar_classes(self):
        handler, _, registry = self._make_handler()
        # #1959 (1.31 migration, R896 rework): the three AF classes
        # (Evidential/Necessity/Deductive) are unified into
        # BipolarArgumentationFramework; the whole argument/edge vocabulary was
        # replaced by Dung's. The five names the handler resolves here are the
        # migrated ones, in 1.31 coordinates.
        assert (
            "org.tweetyproject.arg.bipolar.syntax.BipolarArgumentationFramework"
            in registry
        )
        assert "org.tweetyproject.arg.bipolar.syntax.Support" in registry
        assert "org.tweetyproject.arg.dung.syntax.Argument" in registry
        assert "org.tweetyproject.arg.dung.syntax.Attack" in registry

    def test_analyze_necessity_framework(self):
        handler, _, registry = self._make_handler()
        self._wire_framework_query(registry, n_attacks=1, n_supports=1)
        result = handler.analyze_bipolar_framework(
            arguments=["a", "b", "c"],
            attacks=[["a", "b"]],
            supports=[["c", "a"]],
            framework_type="necessity",
        )
        assert result["framework_type"] == "necessity"
        assert result["statistics"]["arguments_count"] == 3
        assert result["statistics"]["attacks_count"] == 1
        assert result["statistics"]["supports_count"] == 1
        # #1965: the framework is queried, not echoed -- a non-trivial result
        # derived from the (mocked) grounded model.
        assert result["semantic"] == "grounded"
        assert result["model_size"] == 2
        assert result["extensions"] == [["a", "b"]]

    def test_analyze_evidential_framework(self):
        handler, _, registry = self._make_handler()
        self._wire_framework_query(registry, n_attacks=0, n_supports=1)
        result = handler.analyze_bipolar_framework(
            arguments=["x", "y"],
            attacks=[],
            supports=[["x", "y"]],
            framework_type="evidential",
        )
        assert result["framework_type"] == "evidential"
        assert result["statistics"]["supports_count"] == 1
        assert result["model_size"] == 2


# =====================================================================
# ABA Handler Tests (#58)
# =====================================================================


class TestABAHandler:
    """Test ABAHandler with mocked JVM."""

    def _make_handler(self):
        mock_jpype, registry = _make_mock_jpype()
        with patch.dict(sys.modules, {"jpype": mock_jpype}):
            from importlib import reload
            import argumentation_analysis.agents.core.logic.aba_handler as mod

            reload(mod)
            return mod.ABAHandler(), mock_jpype, registry

    def test_init_loads_aba_classes(self):
        handler, _, registry = self._make_handler()
        assert "org.tweetyproject.arg.aba.syntax.AbaTheory" in registry
        assert "org.tweetyproject.arg.aba.syntax.Assumption" in registry

    def test_analyze_aba_basic(self):
        handler, _, registry = self._make_handler()
        # Mock the reasoner to return empty extensions
        mock_extensions = []
        reasoner_cls = registry.get(
            "org.tweetyproject.arg.aba.reasoner.PreferredReasoner"
        )
        if reasoner_cls:
            reasoner_cls.return_value.getModels.return_value = mock_extensions

        result = handler.analyze_aba_framework(
            assumptions=["a", "b"],
            rules=[{"head": "c", "body": ["a", "b"]}],
            semantics="preferred",
        )
        assert result["semantics"] == "preferred"
        assert result["statistics"]["assumptions_count"] == 2
        assert result["statistics"]["rules_count"] == 1

    def test_available_semantics(self):
        handler, _, _ = self._make_handler()
        expected = {"preferred", "stable", "complete", "well_founded", "ideal", "flat"}
        assert set(handler.REASONERS.keys()) == expected

    def test_invalid_semantics_raises(self):
        handler, _, _ = self._make_handler()
        with pytest.raises((ValueError, RuntimeError)):
            handler.analyze_aba_framework(["a"], [], semantics="nonexistent")


# =====================================================================
# ADF Handler Tests (#61)
# =====================================================================


class TestADFHandler:
    """Test ADFHandler with mocked JVM."""

    def _make_handler(self):
        mock_jpype, registry = _make_mock_jpype()
        with patch.dict(sys.modules, {"jpype": mock_jpype}):
            from importlib import reload
            import argumentation_analysis.agents.core.logic.adf_handler as mod

            reload(mod)
            return mod.ADFHandler(), mock_jpype, registry

    def test_init_loads_adf_classes(self):
        handler, _, registry = self._make_handler()
        assert (
            "org.tweetyproject.arg.adf.syntax.adf.GraphAbstractDialecticalFramework"
            in registry
        )
        assert "org.tweetyproject.arg.adf.syntax.Argument" in registry

    def test_analyze_adf_basic(self):
        handler, _, registry = self._make_handler()
        # Mock builder pattern
        mock_builder = MagicMock()
        mock_adf = MagicMock()
        mock_builder.build.return_value = mock_adf

        adf_cls = registry.get(
            "org.tweetyproject.arg.adf.syntax.adf.GraphAbstractDialecticalFramework"
        )
        if adf_cls:
            adf_cls.builder.return_value = mock_builder

        # Mock reasoner
        reasoner_cls = registry.get("org.tweetyproject.arg.adf.reasoner.GroundReasoner")
        if reasoner_cls:
            reasoner_cls.return_value.getModels.return_value = []

        result = handler.analyze_adf(
            statements=["s1", "s2"],
            acceptance_conditions={"s1": "tautology", "s2": "negation:s1"},
            semantics="grounded",
        )
        assert result["semantics"] == "grounded"
        assert result["statistics"]["statements_count"] == 2

    def test_available_semantics(self):
        handler, _, _ = self._make_handler()
        expected = {
            "grounded",
            "complete",
            "preferred",
            "admissible",
            "model",
            "naive",
            "conflict_free",
        }
        assert set(handler.REASONERS.keys()) == expected


# =====================================================================
# ASPIC+ Handler Tests (#56)
# =====================================================================


class TestASPICHandler:
    """Test ASPICHandler with mocked JVM."""

    def _make_handler(self):
        mock_jpype, registry = _make_mock_jpype()
        with patch.dict(sys.modules, {"jpype": mock_jpype}):
            from importlib import reload
            import argumentation_analysis.agents.core.logic.aspic_handler as mod

            reload(mod)
            return mod.ASPICHandler(), mock_jpype, registry

    def test_init_loads_aspic_classes(self):
        handler, _, registry = self._make_handler()
        assert "org.tweetyproject.arg.aspic.syntax.AspicArgumentationTheory" in registry
        assert "org.tweetyproject.arg.aspic.syntax.StrictInferenceRule" in registry
        assert "org.tweetyproject.arg.aspic.syntax.DefeasibleInferenceRule" in registry

    def test_analyze_aspic_basic(self):
        handler, _, registry = self._make_handler()
        # Mock reasoner
        reasoner_cls = registry.get(
            "org.tweetyproject.arg.aspic.reasoner.SimpleAspicReasoner"
        )
        if reasoner_cls:
            reasoner_cls.return_value.getModels.return_value = []

        result = handler.analyze_aspic_framework(
            strict_rules=[{"head": "c", "body": ["a", "b"]}],
            defeasible_rules=[{"head": "d", "body": ["c"], "name": "r1"}],
            axioms=["a", "b"],
        )
        assert result["statistics"]["strict_rules_count"] == 1
        assert result["statistics"]["defeasible_rules_count"] == 1
        assert result["statistics"]["axioms_count"] == 2

    def test_directional_reasoner(self):
        handler, _, registry = self._make_handler()
        reasoner_cls = registry.get(
            "org.tweetyproject.arg.aspic.reasoner.DirectionalAspicReasoner"
        )
        if reasoner_cls:
            reasoner_cls.return_value.getModels.return_value = []

        result = handler.analyze_aspic_framework(
            strict_rules=[],
            defeasible_rules=[{"head": "a", "body": []}],
            reasoner_type="directional",
        )
        assert result["reasoner_type"] == "directional"


# =====================================================================
# Belief Revision Handler Tests (#57)
# =====================================================================


class TestBeliefRevisionHandler:
    """Test BeliefRevisionHandler with mocked JVM."""

    def _make_handler(self):
        mock_jpype, registry = _make_mock_jpype()
        with patch.dict(sys.modules, {"jpype": mock_jpype}):
            from importlib import reload
            import argumentation_analysis.agents.core.logic.belief_revision_handler as mod

            reload(mod)
            return mod.BeliefRevisionHandler(), mock_jpype, registry

    def test_init_loads_revision_classes(self):
        handler, _, registry = self._make_handler()
        assert "org.tweetyproject.logics.pl.syntax.PlBeliefSet" in registry
        # Contract (corrected #1168 E1b): the prior code referenced a fabricated
        # ``org.tweetyproject.beliefdynamics.revops.DalalRevision`` (no such
        # package/class in Tweety 1.28) and the 2-arg KernelContractionOperator
        # ctor. The self-contained revision operator is
        # RandomKernelContractionOperator (operators pkg, no-arg ctor).
        assert (
            "org.tweetyproject.beliefdynamics.operators.RandomKernelContractionOperator"
            in registry
        )
        assert (
            "org.tweetyproject.beliefdynamics.LeviMultipleBaseRevisionOperator"
            in registry
        )
        # The fabricated DalalRevision / revops package must NOT be loaded.
        assert "org.tweetyproject.beliefdynamics.revops.DalalRevision" not in registry

    def test_revise_dalal(self):
        handler, _, registry = self._make_handler()
        # Mock revision operator
        mock_revised = MagicMock()
        mock_revised.__iter__ = MagicMock(
            return_value=iter(
                [MagicMock(__str__=lambda s: "a"), MagicMock(__str__=lambda s: "b")]
            )
        )

        # Contract (corrected #1168 E1b): both ``dalal`` and ``levi`` methods
        # now use the Levi pattern (RandomKernelContractionOperator +
        # DefaultExpansion + LeviMultipleBaseRevisionOperator). The fabricated
        # DalalRevision class is gone; we mock the Levi operator's revise().
        levi = registry.get(
            "org.tweetyproject.beliefdynamics.LeviMultipleBaseRevisionOperator"
        )
        if levi:
            levi.return_value.revise.return_value = mock_revised

        result = handler.revise(
            belief_set=["a", "b"],
            new_belief="c",
            method="dalal",
        )
        assert result["method"] == "dalal"
        assert result["original"] == ["a", "b"]
        assert result["new_belief"] == "c"

    def test_revise_levi(self):
        handler, _, _ = self._make_handler()
        # Levi uses KernelContraction + DefaultExpansion internally
        result = handler.revise(
            belief_set=["p"],
            new_belief="q",
            method="levi",
        )
        assert result["method"] == "levi"

    def test_contract(self):
        handler, _, registry = self._make_handler()
        mock_contracted = MagicMock()
        mock_contracted.__iter__ = MagicMock(return_value=iter([]))

        # Contract (corrected #1168 E1b): self.KernelContraction now holds
        # RandomKernelContractionOperator (no-arg, self-contained) instead of
        # the 2-arg kernels.KernelContractionOperator.
        kernel = registry.get(
            "org.tweetyproject.beliefdynamics.operators.RandomKernelContractionOperator"
        )
        if kernel:
            kernel.return_value.contract.return_value = mock_contracted

        result = handler.contract(
            belief_set=["a", "b"],
            formula_to_remove="a",
        )
        assert result["operation"] == "contraction"
        assert result["removed"] == "a"

    def test_revise_returns_statistics(self):
        handler, _, registry = self._make_handler()
        mock_revised = MagicMock()
        mock_revised.__iter__ = MagicMock(
            return_value=iter(
                [MagicMock(__str__=lambda s: "a"), MagicMock(__str__=lambda s: "b")]
            )
        )
        # Contract (corrected #1168 E1b): both ``dalal`` and ``levi`` methods
        # now use the Levi pattern (RandomKernelContractionOperator +
        # DefaultExpansion + LeviMultipleBaseRevisionOperator). The fabricated
        # DalalRevision class is gone; we mock the Levi operator's revise().
        levi = registry.get(
            "org.tweetyproject.beliefdynamics.LeviMultipleBaseRevisionOperator"
        )
        if levi:
            levi.return_value.revise.return_value = mock_revised

        result = handler.revise(["a"], "b", method="dalal")
        assert "statistics" in result
        assert result["statistics"]["original_size"] == 1
        assert result["statistics"]["revised_size"] == 2

    def test_contract_returns_statistics(self):
        handler, _, registry = self._make_handler()
        mock_contracted = MagicMock()
        mock_contracted.__iter__ = MagicMock(return_value=iter([]))
        # Contract (corrected #1168 E1b): self.KernelContraction now holds
        # RandomKernelContractionOperator (no-arg, self-contained) instead of
        # the 2-arg kernels.KernelContractionOperator.
        kernel = registry.get(
            "org.tweetyproject.beliefdynamics.operators.RandomKernelContractionOperator"
        )
        if kernel:
            kernel.return_value.contract.return_value = mock_contracted

        result = handler.contract(["a", "b", "c"], "b")
        assert result["statistics"]["original_size"] == 3
        assert result["statistics"]["contracted_size"] == 0

    def test_revise_with_negated_formula(self):
        handler, _, registry = self._make_handler()
        mock_revised = MagicMock()
        mock_revised.__iter__ = MagicMock(
            return_value=iter([MagicMock(__str__=lambda s: "!a")])
        )
        # Contract (corrected #1168 E1b): both ``dalal`` and ``levi`` methods
        # now use the Levi pattern (RandomKernelContractionOperator +
        # DefaultExpansion + LeviMultipleBaseRevisionOperator). The fabricated
        # DalalRevision class is gone; we mock the Levi operator's revise().
        levi = registry.get(
            "org.tweetyproject.beliefdynamics.LeviMultipleBaseRevisionOperator"
        )
        if levi:
            levi.return_value.revise.return_value = mock_revised

        result = handler.revise(["a"], "!a", method="dalal")
        assert result["new_belief"] == "!a"

    def test_revise_empty_belief_set(self):
        handler, _, registry = self._make_handler()
        mock_revised = MagicMock()
        mock_revised.__iter__ = MagicMock(
            return_value=iter([MagicMock(__str__=lambda s: "p")])
        )
        # Contract (corrected #1168 E1b): both ``dalal`` and ``levi`` methods
        # now use the Levi pattern (RandomKernelContractionOperator +
        # DefaultExpansion + LeviMultipleBaseRevisionOperator). The fabricated
        # DalalRevision class is gone; we mock the Levi operator's revise().
        levi = registry.get(
            "org.tweetyproject.beliefdynamics.LeviMultipleBaseRevisionOperator"
        )
        if levi:
            levi.return_value.revise.return_value = mock_revised

        result = handler.revise([], "p", method="dalal")
        assert result["statistics"]["original_size"] == 0
        assert result["statistics"]["revised_size"] == 1

    def test_contract_single_formula(self):
        handler, _, registry = self._make_handler()
        mock_contracted = MagicMock()
        mock_contracted.__iter__ = MagicMock(return_value=iter([]))
        # Contract (corrected #1168 E1b): self.KernelContraction now holds
        # RandomKernelContractionOperator (no-arg, self-contained) instead of
        # the 2-arg kernels.KernelContractionOperator.
        kernel = registry.get(
            "org.tweetyproject.beliefdynamics.operators.RandomKernelContractionOperator"
        )
        if kernel:
            kernel.return_value.contract.return_value = mock_contracted

        result = handler.contract(["x"], "x")
        assert result["removed"] == "x"
        assert result["statistics"]["contracted_size"] == 0

    def test_revise_dalal_vs_levi_different_results(self):
        """Both methods should work on the same input without errors."""
        handler, _, registry = self._make_handler()
        mock_revised_dalal = MagicMock()
        mock_revised_dalal.__iter__ = MagicMock(
            return_value=iter([MagicMock(__str__=lambda s: "a")])
        )
        # Contract (corrected #1168 E1b): both ``dalal`` and ``levi`` methods
        # now use the Levi pattern (RandomKernelContractionOperator +
        # DefaultExpansion + LeviMultipleBaseRevisionOperator). The fabricated
        # DalalRevision class is gone; we mock the Levi operator's revise().
        levi = registry.get(
            "org.tweetyproject.beliefdynamics.LeviMultipleBaseRevisionOperator"
        )
        if levi:
            levi.return_value.revise.return_value = mock_revised_dalal

        result_d = handler.revise(["a", "b"], "c", method="dalal")
        result_l = handler.revise(["a", "b"], "c", method="levi")
        assert result_d["method"] == "dalal"
        assert result_l["method"] == "levi"
        assert result_d["original"] == result_l["original"]

    def test_revised_formulas_are_sorted(self):
        handler, _, registry = self._make_handler()
        mock_revised = MagicMock()
        mock_revised.__iter__ = MagicMock(
            return_value=iter(
                [
                    MagicMock(__str__=lambda s: "c"),
                    MagicMock(__str__=lambda s: "a"),
                    MagicMock(__str__=lambda s: "b"),
                ]
            )
        )
        # Contract (corrected #1168 E1b): both ``dalal`` and ``levi`` methods
        # now use the Levi pattern (RandomKernelContractionOperator +
        # DefaultExpansion + LeviMultipleBaseRevisionOperator). The fabricated
        # DalalRevision class is gone; we mock the Levi operator's revise().
        levi = registry.get(
            "org.tweetyproject.beliefdynamics.LeviMultipleBaseRevisionOperator"
        )
        if levi:
            levi.return_value.revise.return_value = mock_revised

        result = handler.revise(["a"], "b", method="dalal")
        assert result["revised"] == sorted(result["revised"])


# =====================================================================
# Probabilistic Handler Tests (#59)
# =====================================================================


class TestProbabilisticHandler:
    """Test ProbabilisticHandler with mocked JVM."""

    def _make_handler(self):
        mock_jpype, registry = _make_mock_jpype()
        with patch.dict(sys.modules, {"jpype": mock_jpype}):
            from importlib import reload
            import argumentation_analysis.agents.core.logic.probabilistic_handler as mod

            reload(mod)
            return mod.ProbabilisticHandler(), mock_jpype, registry

    def test_init_loads_probability_classes(self):
        handler, _, registry = self._make_handler()
        assert "org.tweetyproject.arg.dung.syntax.DungTheory" in registry
        assert "org.tweetyproject.math.probability.Probability" in registry

    def test_analyze_basic(self):
        handler, _, registry = self._make_handler()
        # Mock grounded reasoner for subgraph computation
        grounded_cls = registry.get(
            "org.tweetyproject.arg.dung.reasoner.SimpleGroundedReasoner"
        )
        if grounded_cls:
            mock_ext = MagicMock()
            mock_ext.__iter__ = MagicMock(return_value=iter([]))
            grounded_cls.return_value.getModel.return_value = mock_ext

        result = handler.analyze_probabilistic_framework(
            arguments=["a", "b"],
            attacks=[["a", "b"]],
            probabilities={"a": 0.8, "b": 0.6},
        )
        assert result["statistics"]["arguments_count"] == 2
        assert result["statistics"]["attacks_count"] == 1
        assert "acceptance_probabilities" in result


# =====================================================================
# Dialogue Handler Tests (#62)
# =====================================================================


class TestDialogueHandler:
    """Test DialogueHandler with mocked JVM."""

    def _make_handler(self):
        mock_jpype, registry = _make_mock_jpype()
        with patch.dict(sys.modules, {"jpype": mock_jpype}):
            from importlib import reload
            import argumentation_analysis.agents.core.logic.dialogue_handler as mod

            reload(mod)
            return mod.DialogueHandler(), mock_jpype, registry

    def test_init_loads_dung_classes(self):
        handler, _, registry = self._make_handler()
        assert "org.tweetyproject.arg.dung.syntax.DungTheory" in registry
        assert "org.tweetyproject.arg.dung.reasoner.SimpleGroundedReasoner" in registry

    def test_execute_dialogue_basic(self):
        handler, _, registry = self._make_handler()
        # Mock grounded extension
        grounded_cls = registry.get(
            "org.tweetyproject.arg.dung.reasoner.SimpleGroundedReasoner"
        )
        if grounded_cls:
            mock_ext = MagicMock()
            mock_arg = MagicMock()
            mock_arg.getName.return_value = "a"
            mock_ext.__iter__ = MagicMock(return_value=iter([mock_arg]))
            grounded_cls.return_value.getModel.return_value = mock_ext

        result = handler.execute_dialogue(
            proponent_args=["a", "c"],
            proponent_attacks=[["c", "b"]],
            opponent_args=["b"],
            opponent_attacks=[["b", "a"]],
            topic="a",
            max_rounds=5,
        )
        assert result["topic"] == "a"
        assert result["outcome"] in ("accepted", "rejected")
        assert len(result["dialogue_trace"]) >= 1
        assert result["dialogue_trace"][0]["speaker"] == "proponent"
        assert result["statistics"]["total_arguments"] >= 2

    def test_empty_dialogue(self):
        handler, _, registry = self._make_handler()
        grounded_cls = registry.get(
            "org.tweetyproject.arg.dung.reasoner.SimpleGroundedReasoner"
        )
        if grounded_cls:
            mock_ext = MagicMock()
            mock_ext.__iter__ = MagicMock(return_value=iter([]))
            grounded_cls.return_value.getModel.return_value = mock_ext

        result = handler.execute_dialogue(
            proponent_args=["topic"],
            proponent_attacks=[],
            opponent_args=[],
            opponent_attacks=[],
            topic="topic",
        )
        assert result["statistics"]["total_arguments"] == 1
        assert result["statistics"]["total_attacks"] == 0


# =====================================================================
# Registry Integration Test
# =====================================================================


class TestTrackARegistration:
    """Test that Track A handlers are properly registered."""

    def test_tweety_slots_registered_as_services(self):
        """Verify _declare_tweety_slots registers services, not just slots."""
        from unittest.mock import MagicMock
        from argumentation_analysis.orchestration.unified_pipeline import (
            _declare_tweety_slots,
        )

        mock_registry = MagicMock()
        _declare_tweety_slots(mock_registry)

        # Should call register_service for each handler
        assert mock_registry.register_service.call_count == 17

        # Check capability names
        registered_caps = set()
        for call in mock_registry.register_service.call_args_list:
            _, kwargs = call
            for cap in kwargs["capabilities"]:
                registered_caps.add(cap)

        expected_caps = {
            "ranking_semantics",
            "bipolar_argumentation",
            "aba_reasoning",
            "adf_reasoning",
            "aspic_plus_reasoning",
            "belief_revision",
            "probabilistic_argumentation",
            "dialogue_protocols",
            "description_logic",
            "conditional_logic",
            "setaf_reasoning",
            "weighted_argumentation",
            "social_argumentation",
            "epistemic_argumentation",
            "defeasible_logic",
            "qbf_reasoning",
            "asp_reasoning",
            # "answer_set_programming" — retired #1604: undemanded alias,
            # same retirement as the #2733 aliases.
        }
        assert registered_caps == expected_caps

    def test_tweety_slots_have_invoke_functions(self):
        """Each registered handler has an invoke callable."""
        from argumentation_analysis.orchestration.unified_pipeline import (
            _declare_tweety_slots,
        )

        mock_registry = MagicMock()
        _declare_tweety_slots(mock_registry)

        for call in mock_registry.register_service.call_args_list:
            _, kwargs = call
            assert kwargs["invoke"] is not None
            assert callable(kwargs["invoke"])


# =====================================================================
# TweetyBridge Integration Test
# =====================================================================


class TestTweetyBridgeTrackA:
    """Test that TweetyBridge exposes Track A handler properties."""

    def test_bridge_has_all_handler_properties(self):
        """TweetyBridge class has properties for all 8 Track A handlers."""
        from argumentation_analysis.agents.core.logic.tweety_bridge import TweetyBridge

        expected_properties = [
            "ranking_handler",
            "bipolar_handler",
            "aba_handler",
            "adf_handler",
            "aspic_handler",
            "belief_revision_handler",
            "probabilistic_handler",
            "dialogue_handler",
        ]
        for prop_name in expected_properties:
            assert hasattr(TweetyBridge, prop_name), f"Missing property: {prop_name}"
            # Verify it's a property descriptor
            assert isinstance(
                getattr(TweetyBridge, prop_name), property
            ), f"{prop_name} is not a property"
