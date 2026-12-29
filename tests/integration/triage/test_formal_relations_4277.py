"""Relation-sensitive witnesses against the real Tweety JVM (#4277)."""

import jpype
import pytest

from argumentation_analysis.agents.core.logic.aba_handler import ABAHandler
from argumentation_analysis.agents.core.logic.af_handler import AFHandler
from argumentation_analysis.agents.core.logic.adf_handler import ADFHandler
from argumentation_analysis.agents.core.logic.aspic_handler import ASPICHandler
from argumentation_analysis.agents.core.logic.bipolar_handler import BipolarHandler
from argumentation_analysis.agents.core.logic.cl_handler import CLHandler
from argumentation_analysis.agents.core.logic.dl_handler import DLHandler
from argumentation_analysis.agents.core.logic.delp_handler import DeLPHandler
from argumentation_analysis.agents.core.logic.dialogue_handler import DialogueHandler
from argumentation_analysis.agents.core.logic.belief_revision_handler import (
    BeliefRevisionHandler,
)
from argumentation_analysis.agents.core.logic.eaf_handler import EAFHandler
from argumentation_analysis.agents.core.logic.fol_handler import FOLHandler
from argumentation_analysis.agents.core.logic.modal_handler import ModalHandler
from argumentation_analysis.agents.core.logic.qbf_handler import QBFHandler
from argumentation_analysis.agents.core.logic.pl_handler import PLHandler
from argumentation_analysis.agents.core.logic.ranking_handler import RankingHandler
from argumentation_analysis.agents.core.logic.sat_handler import SATHandler
from argumentation_analysis.agents.core.logic.social_handler import SocialHandler
from argumentation_analysis.agents.core.logic.probabilistic_handler import (
    ProbabilisticHandler,
)
from argumentation_analysis.agents.core.logic.setaf_handler import SetAFHandler
from argumentation_analysis.agents.core.logic.weighted_handler import WeightedHandler
from argumentation_analysis.agents.core.logic.tweety_initializer import (
    ready_initializer,
)

pytestmark = [pytest.mark.jpype, pytest.mark.tweety]


@pytest.fixture(scope="module", autouse=True)
def real_jvm():
    assert jpype.isJVMStarted(), "This test requires the real session JVM"
    assert jpype.JClass("java.lang.String")("witness") == "witness"


def test_sat_implication_changes_entailment():
    handler = SATHandler()
    assert handler.query(["a"], "b") is False
    assert handler.query(["a", "a => b"], "b") is True


def test_conditional_formula_parser_respects_negation_precedence():
    handler = CLHandler(ready_initializer())
    parser = jpype.JClass("org.tweetyproject.logics.pl.parser.PlParser")()
    reader = jpype.JClass("java.io.StringReader")
    expected = parser.parseFormula(reader("!a && b"))
    assert handler._parse_simple_formula("!a & b") == expected


def test_dialogue_opponent_attack_changes_outcome():
    handler = DialogueHandler(ready_initializer())
    without = handler.execute_dialogue(["a"], [], ["b"], [], "a")
    with_attack = handler.execute_dialogue(["a"], [], ["b"], [["b", "a"]], "a")
    assert without["outcome"] == "accepted"
    assert with_attack["outcome"] == "rejected"
    assert with_attack["dialogue_trace"][1]["target"] == "a"


@pytest.mark.timeout(30)
@pytest.mark.parametrize("criterion", ["generalized_specificity", "empty"])
def test_delp_rule_changes_query_answer(criterion):
    handler = DeLPHandler(ready_initializer())
    without = handler.analyze_delp("p.\nq -< r.", ["q"], criterion)
    with_rule = handler.analyze_delp("p.\nq -< p.", ["q"], criterion)
    assert without["query_results"][0]["answer"] != "YES"
    assert "FUNC_ERROR" not in without["query_results"][0]["message"]
    assert with_rule["query_results"][0]["answer"] == "YES"


@pytest.mark.timeout(30)
def test_modal_implication_changes_entailment(monkeypatch):
    handler = ModalHandler(ready_initializer())
    monkeypatch.setattr(
        handler, "_get_active_reasoner", lambda: handler._modal_reasoner
    )
    declarations = "type(p)\ntype(q)\n\n[](p)\n"
    without = handler.execute_modal_query(declarations, "[](q)")
    with_rule = handler.execute_modal_query(declarations + "[](p => q)\n", "[](q)")
    assert "REJECTED (False)" in without
    assert "ACCEPTED (True)" in with_rule


@pytest.mark.timeout(30)
def test_fol_rule_changes_entailment():
    handler = FOLHandler(ready_initializer())
    declarations = "entity = {a}\ntype(P(entity))\ntype(Q(entity))\n\nP(a)\n"
    without = handler.create_belief_set_from_string(declarations)
    with_rule = handler.create_belief_set_from_string(
        declarations + "forall X: (P(X) => Q(X))\n"
    )
    assert handler._fol_query_with_tweety(without, "Q(a)") is False
    assert handler._fol_query_with_tweety(with_rule, "Q(a)") is True


def test_pl_implication_changes_entailment():
    handler = PLHandler(ready_initializer())
    assert handler.pl_query_tweety("a\nb", "b") is True
    assert handler.pl_query_tweety("a\na => b", "b") is True
    assert handler.pl_query_tweety("a", "b") is False


@pytest.mark.timeout(30)
def test_dl_equivalence_changes_subsumption():
    handler = DLHandler(ready_initializer())
    facts = [("_test_ind", "A"), ("_test_ind", "B")]
    without = handler.create_knowledge_base(abox_concepts=facts)
    with_relation = handler.create_knowledge_base(
        tbox=[("A", "B")], abox_concepts=facts
    )
    assert handler.query_subsumption(without, "A", "B") is False
    assert handler.query_subsumption(with_relation, "A", "B") is True


def test_conditional_builder_preserves_premise_and_conclusion():
    handler = CLHandler(ready_initializer())
    conditional = handler.conditional(
        handler.proposition("flies"), handler.proposition("bird")
    )
    assert str(conditional.getConclusion()) == "flies"
    assert {str(p) for p in conditional.getPremise()} == {"bird"}
    kb = handler.create_knowledge_base([("flies", "bird")])
    stored = next(iter(kb))
    assert str(stored.getConclusion()) == "flies"
    assert {str(p) for p in stored.getPremise()} == {"bird"}


@pytest.mark.parametrize("reasoner", CLHandler.supported_reasoners())
def test_conditional_query_uses_the_premise(reasoner):
    handler = CLHandler(ready_initializer())
    kb = handler.create_knowledge_base([("flies", "bird"), ("!flies", "fish")])
    positive, positive_message = handler.query(kb, "flies", "bird", reasoner)
    negative, negative_message = handler.query(kb, "flies", "fish", reasoner)
    assert "FUNC_ERROR" not in positive_message
    assert "FUNC_ERROR" not in negative_message
    assert positive is True
    assert negative is False
    source = "(flies | bird)\n(!flies | fish)"
    parsed_positive, positive_message = handler.parse_and_query(
        source, "(flies | bird)", reasoner
    )
    parsed_negative, negative_message = handler.parse_and_query(
        source, "(flies | fish)", reasoner
    )
    assert "FUNC_ERROR" not in positive_message
    assert "FUNC_ERROR" not in negative_message
    assert parsed_positive is True
    assert parsed_negative is False


@pytest.mark.parametrize("reasoner", CLHandler.supported_reasoners())
def test_conditional_fact_changes_unconditional_query(reasoner):
    handler = CLHandler(ready_initializer())
    without = handler.create_knowledge_base([("bird", None)])
    with_fact = handler.create_knowledge_base([("bird", None), ("flies", "bird")])
    absent, absent_message = handler.query(without, "flies", reasoner=reasoner)
    present, present_message = handler.query(with_fact, "flies", reasoner=reasoner)
    assert "FUNC_ERROR" not in absent_message
    assert "FUNC_ERROR" not in present_message
    assert absent is False
    assert present is True
    assert len(without) == 1  # Extending the query signature must not mutate the KB.


@pytest.mark.parametrize("reasoner", CLHandler.supported_reasoners())
def test_conditional_query_with_unseen_atoms_is_not_entailed(reasoner):
    handler = CLHandler(ready_initializer())
    kb = handler.create_knowledge_base([("bird", None)])
    result, message = handler.query(kb, "flies", "penguin", reasoner)
    parsed, parsed_message = handler.parse_and_query(
        "(bird | TRUE)", "(flies | penguin)", reasoner
    )
    assert "FUNC_ERROR" not in message
    assert "FUNC_ERROR" not in parsed_message
    assert result is False
    assert parsed is False
    assert len(kb) == 1


@pytest.mark.parametrize("reasoner", CLHandler.supported_reasoners())
def test_conditional_signature_extension_preserves_existing_conclusion(reasoner):
    handler = CLHandler(ready_initializer())
    kb = handler.create_knowledge_base([("bird", None)])
    selected = handler._select_reasoner(reasoner)
    bird = handler._Conditional(handler.proposition("bird"))
    extended = handler._model_for_query(selected, kb, handler.proposition("penguin"))
    assert bool(selected.getModel(kb).satisfies(bird)) is True
    assert bool(extended.satisfies(bird)) is True
    assert len(kb) == 1
    assert extended.getSignature().contains(handler.proposition("penguin"))


def test_conditional_rejects_unknown_reasoner():
    handler = CLHandler(ready_initializer())
    kb = handler.create_knowledge_base([("flies", "bird")])
    with pytest.raises(ValueError, match="Unsupported CL reasoner"):
        handler.query(kb, "flies", "bird", "unknown")
    with pytest.raises(ValueError, match="Unsupported CL reasoner"):
        handler.parse_and_query("(flies | bird)", "(flies | bird)", "unknown")


@pytest.mark.parametrize("method", sorted(BeliefRevisionHandler.REVISION_METHODS))
def test_revision_new_information_changes_beliefs(method):
    handler = BeliefRevisionHandler(ready_initializer())
    compatible = handler.revise(["a"], "b", method)
    conflicting = handler.revise(["a"], "!a", method)
    parser = handler.PlParser()
    reasoner = jpype.JClass("org.tweetyproject.logics.pl.reasoner.SimplePlReasoner")()
    compatible_kb = handler._parse_belief_set(compatible["revised"])
    conflicting_kb = handler._parse_belief_set(conflicting["revised"])
    assert bool(reasoner.query(compatible_kb, parser.parseFormula("a"))) is True
    assert bool(reasoner.query(compatible_kb, parser.parseFormula("b"))) is True
    assert bool(reasoner.query(conflicting_kb, parser.parseFormula("a"))) is False
    assert bool(reasoner.query(conflicting_kb, parser.parseFormula("!a"))) is True


def test_levi_accepts_compound_new_information():
    handler = BeliefRevisionHandler(ready_initializer())
    result = handler.revise(["a", "b"], "!a || !b", "levi")
    revised = handler._parse_belief_set(result["revised"])
    parser = handler.PlParser()
    formula = jpype.JObject(parser.parseFormula("!a || !b"), handler.PlFormula)
    reasoner = jpype.JClass("org.tweetyproject.logics.pl.reasoner.SimplePlReasoner")()
    assert bool(reasoner.query(revised, formula)) is True


@pytest.mark.parametrize("semantics", list(ADFHandler.REASONERS))
def test_adf_acceptance_relation_changes_interpretations(semantics):
    handler = ADFHandler(ready_initializer())
    without = handler.analyze_adf(
        ["a", "b"], {"a": "tautology", "b": "tautology"}, semantics
    )
    with_attack = handler.analyze_adf(
        ["a", "b"], {"a": "tautology", "b": "negation:a"}, semantics
    )
    assert not without.get("degraded") and not with_attack.get("degraded")
    assert set(without["interpretations"]) != set(with_attack["interpretations"])


@pytest.mark.timeout(30)
@pytest.mark.parametrize("method", RankingHandler.supported_methods())
def test_ranking_attack_changes_order(method):
    handler = RankingHandler(ready_initializer())
    without = handler.rank_arguments(["a", "b"], [], method)["comparisons"]
    with_attack = handler.rank_arguments(["a", "b"], [["a", "b"]], method)[
        "comparisons"
    ]
    assert "a>b" not in without
    assert with_attack.get("a>b") is True


@pytest.mark.parametrize("method", sorted(RankingHandler.UNAVAILABLE))
def test_ranking_unconfigured_methods_are_not_advertised(method):
    handler = RankingHandler(ready_initializer())
    assert method not in handler.supported_methods()
    with pytest.raises(ValueError, match="Unsupported ranking reasoner"):
        handler.rank_arguments(["a", "b"], [["a", "b"]], method)


def test_social_attack_changes_score():
    handler = SocialHandler(ready_initializer())
    votes = {"a": (5, 1), "b": (5, 1)}
    without = handler.analyze_social_framework(["a", "b"], [], votes)["scores"]
    with_attack = handler.analyze_social_framework(["a", "b"], [["a", "b"]], votes)[
        "scores"
    ]
    assert without["a"] == pytest.approx(without["b"])
    assert with_attack["a"] > with_attack["b"]


def test_probabilistic_attack_changes_acceptance():
    handler = ProbabilisticHandler(ready_initializer())
    probabilities = {"a": 0.5, "b": 1.0}
    without = handler.analyze_probabilistic_framework(["a", "b"], [], probabilities)
    with_attack = handler.analyze_probabilistic_framework(
        ["a", "b"], [["a", "b"]], probabilities
    )
    assert without["acceptance_probabilities"]["b"] == pytest.approx(1.0)
    assert with_attack["acceptance_probabilities"]["b"] == pytest.approx(0.5)


def test_bipolar_direct_attack_changes_grounded_extension():
    handler = BipolarHandler(ready_initializer())
    without = handler.analyze_bipolar_framework(["a", "c"], [], [], "necessity")
    with_attack = handler.analyze_bipolar_framework(
        ["a", "c"], [["c", "a"]], [], "necessity"
    )
    assert without["extensions"] == [["a", "c"]]
    assert with_attack["extensions"] == [["c"]]


def test_bipolar_evidential_support_is_not_silently_ignored():
    handler = BipolarHandler(ready_initializer())
    with pytest.raises(NotImplementedError, match="evidential support"):
        handler.analyze_bipolar_framework(
            ["a", "b", "c"], [["a", "b"]], [["c", "b"]], "evidential"
        )


def test_bipolar_necessity_support_changes_grounded_extension():
    handler = BipolarHandler(ready_initializer())
    args = ["a", "b", "c"]
    attacks = [["a", "b"]]
    without = handler.analyze_bipolar_framework(args, attacks, [], "necessity")
    with_support = handler.analyze_bipolar_framework(
        args, attacks, [["b", "c"]], "necessity"
    )
    assert without["extensions"] == [["a", "c"]]
    assert with_support["extensions"] == [["a"]]


def test_weighted_conflict_free_uses_attack():
    handler = WeightedHandler(ready_initializer())
    without = handler.analyze_weighted_framework(
        ["a", "b"], [], "conflict_free", weight_threshold=1.0
    )
    with_attack = handler.analyze_weighted_framework(
        ["a", "b"], [("a", "b", 0.9)], "conflict_free", weight_threshold=1.0
    )
    assert ["a", "b"] in without["extensions"]
    assert ["a", "b"] not in with_attack["extensions"]
    assert ["a"] in with_attack["extensions"]
    assert ["b"] in with_attack["extensions"]


@pytest.mark.parametrize("reasoner_type", ["simple", "directional"])
def test_aspic_opposing_rules_change_extensions(reasoner_type):
    handler = ASPICHandler(ready_initializer())
    rule = {"head": "p", "body": [], "name": "r1"}
    contrary = {"head": "p", "head_negated": True, "body": [], "name": "r2"}
    with pytest.raises(ValueError, match="requires a query"):
        handler.analyze_aspic_framework([], [rule], reasoner_type="directional")
    without = handler.analyze_aspic_framework(
        [], [rule], reasoner_type=reasoner_type, query="p"
    )
    with_attack = handler.analyze_aspic_framework(
        [], [rule, contrary], reasoner_type=reasoner_type, query="p"
    )
    assert without["statistics"]["dung_attacks_count"] == 0
    assert with_attack["statistics"]["dung_attacks_count"] > 0
    assert without["extensions"] != with_attack["extensions"]


@pytest.mark.parametrize("semantics", SetAFHandler.supported_semantics())
def test_setaf_collective_attack_changes_extensions(semantics):
    handler = SetAFHandler(ready_initializer())
    args = ["a", "b", "c"]
    without = handler.analyze_setaf(args, [], semantics)["extensions"]
    with_attack = handler.analyze_setaf(
        args, [{"attackers": ["a", "b"], "target": "c"}], semantics
    )["extensions"]
    assert ["a", "b", "c"] in without
    assert ["a", "b", "c"] not in with_attack
    assert ["a", "b"] in with_attack


def test_setaf_eager_respects_disabled_collective_attacker():
    handler = SetAFHandler(ready_initializer())
    result = handler.analyze_setaf(
        ["a", "b", "c", "d"],
        [{"attackers": ["a", "b"], "target": "c"}, {"attackers": ["d"], "target": "a"}],
        "eager",
    )
    assert result["extensions"] == [["b", "c", "d"]]


@pytest.mark.parametrize("semantics", AFHandler.supported_semantics())
def test_dung_attack_changes_extensions(semantics):
    handler = AFHandler(ready_initializer())
    without = handler.analyze_dung_framework(["a", "b"], [], semantics)["extensions"][
        semantics
    ]
    with_attack = handler.analyze_dung_framework(["a", "b"], [["a", "b"]], semantics)[
        "extensions"
    ][semantics]
    assert ["a", "b"] in without
    assert ["a", "b"] not in with_attack


async def test_aba_invocation_derives_contrary_and_keeps_facts(monkeypatch):
    from argumentation_analysis.orchestration import invoke_callables as ic

    monkeypatch.setattr(
        ic,
        "_af_family_frame",
        lambda text, context: (["a", "b"], ["a", "b"], {"a": "a", "b": "b"}, {}),
    )
    context = {
        "assumptions": ["a", "b"],
        "contraries": {"a": "opposite of a"},
        "rules": [{"head": "opposite of a", "body": []}],
    }
    result = await ic._invoke_aba("synthetic", context)
    assert result["derived_contraries"] == {"a": "opposite of a"}
    assert ["a", "b"] not in result["extensions"]
    assert ["b"] in result["extensions"]

    context["rules"] = [{"head": "opposite of a", "body": ["missing"]}]
    result = await ic._invoke_aba("synthetic", context)
    assert result["derived_contraries"] == {}
    assert ["a", "b"] in result["extensions"]
    assert result["dropped_unresolved"] == 1


@pytest.mark.parametrize(
    "semantics", ["preferred", "stable", "complete", "well_founded", "ideal", "flat"]
)
def test_aba_contrary_changes_extensions(semantics):
    handler = ABAHandler(ready_initializer())
    args = ["a", "b"]
    rules = [{"head": "na", "body": ["b"]}]
    without = handler.analyze_aba_framework(args, rules, {}, semantics)["extensions"]
    with_attack = handler.analyze_aba_framework(args, rules, {"a": "na"}, semantics)[
        "extensions"
    ]
    assert without != with_attack
    assert ["a", "b"] not in with_attack
    assert ["b"] in with_attack


@pytest.mark.parametrize(
    "quantifiers, formula, expected",
    [
        ([{"type": "forall", "vars": ["x"]}], "x", False),
        ([{"type": "exists", "vars": ["x"]}], "x", True),
        ([{"type": "forall", "vars": ["x"]}], "x | !x", True),
        ([{"type": "exists", "vars": ["x"]}], "x & !x", False),
        (
            [{"type": "forall", "vars": ["x"]}, {"type": "exists", "vars": ["y"]}],
            "x | y",
            True,
        ),
        (
            [{"type": "exists", "vars": ["x"]}, {"type": "forall", "vars": ["y"]}],
            "x & y",
            False,
        ),
        ([{"type": "forall", "vars": ["x", "y"]}], "!(x && y) || x", True),
    ],
)
def test_qbf_quantifiers_affect_validity(quantifiers, formula, expected):
    value, message = QBFHandler(ready_initializer()).check_validity(
        quantifiers, formula
    )
    assert "FUNC_ERROR" not in message
    assert value is expected


@pytest.mark.parametrize("semantics", EAFHandler.supported_semantics())
def test_eaf_belief_filters_per_agent(semantics):
    handler = EAFHandler(ready_initializer())
    args = ["a", "b"]
    attacks = [["a", "b"]]
    result = handler.analyze_epistemic_framework(
        args, attacks, {"alice": ["a"], "bob": ["b"]}, semantics
    )
    assert ["a"] in result["agent_extensions"]["alice"]
    assert result["agent_extensions"]["bob"] == []


def test_eaf_possibility_differs_from_necessity_on_mixed_epistemic_state():
    handler = EAFHandler(ready_initializer())
    framework = handler._EpistemicAF()
    atom_in = handler._FolAtom(handler._Predicate("in", 1), handler._Constant("a"))
    atom_out = handler._FolAtom(handler._Predicate("out", 1), handler._Constant("a"))
    knowledge = jpype.JClass("org.tweetyproject.logics.ml.syntax.MlBeliefSet")()
    knowledge.add(atom_in)
    knowledge.add(atom_out)
    framework.setConstraint(handler._Possibility(atom_in))
    assert bool(framework.satisfiesConstraint(knowledge)) is True
    necessity = jpype.JClass("org.tweetyproject.logics.ml.syntax.Necessity")
    framework.setConstraint(necessity(atom_in))
    assert bool(framework.satisfiesConstraint(knowledge)) is False


def test_eaf_two_agents_keep_distinct_extensions():
    handler = EAFHandler(ready_initializer())
    args = ["a", "b"]
    attacks = [["a", "b"], ["b", "a"]]
    result = handler.analyze_epistemic_framework(
        args, attacks, {"alice": ["a"], "bob": ["b"]}, "preferred"
    )
    assert result["agent_extensions"]["alice"] == [["a"]]
    assert result["agent_extensions"]["bob"] == [["b"]]
    assert result["extensions"] == [["a"], ["b"]]


def test_eaf_explicit_empty_beliefs_leave_agent_unconstrained():
    handler = EAFHandler(ready_initializer())
    result = handler.analyze_epistemic_framework(
        ["a", "b"],
        [["a", "b"], ["b", "a"]],
        {"alice": ["a"], "bob": []},
        "preferred",
    )
    assert result["agent_extensions"]["alice"] == [["a"]]
    assert result["agent_extensions"]["bob"] == [["a"], ["b"]]
    assert result["extensions"] == [["a"], ["b"]]


def test_eaf_unlisted_arguments_are_not_rejected():
    handler = EAFHandler(ready_initializer())
    result = handler.analyze_epistemic_framework(
        ["a", "b"], [], {"alice": ["a"]}, "grounded"
    )
    assert result["agent_extensions"]["alice"] == [["a", "b"]]


def test_eaf_rejects_unknown_belief():
    handler = EAFHandler(ready_initializer())
    with pytest.raises(ValueError, match="Unknown believed arguments"):
        handler.analyze_epistemic_framework(["a"], [], {"alice": ["missing"]})


def test_qbf_expansion_bound_reports_failure_not_invalidity():
    variables = [f"x{i}" for i in range(11)]
    value, message = QBFHandler(ready_initializer()).check_validity(
        [{"type": "forall", "vars": variables}], "x0"
    )
    assert value is False
    assert "FUNC_ERROR" in message and "10-variable bound" in message
    analysis = QBFHandler(ready_initializer()).analyze_qbf(
        [{"type": "forall", "vars": variables}], "x0"
    )
    assert analysis["valid"] is None
    assert analysis["status"] == "error"
