# -*- coding: utf-8 -*-
"""#4290 — the FOL formulas the Tweety parser refuses are repaired, and the
belief set declares what it uses.

Measured on the real JVM (2026-12-29, the probes of ``.tmp/p4290/``):

* the parser reads the DOUBLE operators ``&&``, ``||``, ``=>``, ``<=>``; the
  single forms are swallowed into a name (``Predicate 'P&Q->P' has not been
  declared``) — so a formula that writes ``&``/``|``/``->`` is mapped ONTO the
  double forms, not the other way round;
* a name used in TERM position — an application that is the ARGUMENT of
  another application — is read as a FUNCTOR and must be declared
  (``Functor 'MendBridge' has not been declared``);
* the declaration is ``type(thing=mendbridge(thing))``: **no space around
  ``=``** (a space is an illegal character of the functor definition), and a
  predicate declaration does not serve there;
* the name is not the defect — a capitalised functor name is accepted.

The night-337 run died on exactly that: its 42 formulas carry four nested
applications, the parser refused the belief set, and the state carried
``consistency_undetermined: True`` instead of a verdict.

The formulas below are synthetic, in the same shape — no corpus text.
"""

import asyncio
import re
from unittest.mock import MagicMock

from argumentation_analysis.agents.core.logic.fol_formula_sanitizer import (
    FOLFormulaSanitizer,
    map_operators,
    scan_formula,
)
from argumentation_analysis.agents.core.logic.fol_logic_agent import FOLLogicAgent

# A name in TERM position, of the shape the recorded run used (invented names).
NESTED = "Hope(town_council, MendBridge(night_crew))"
# The two-argument shape, and the single one.
NESTED_TWO = "Impossible(ReopenFootpath(night_crew, riverside)) => OnlyChoice(night_crew, detour)"
SINGLE = "Delayed(weather_service, PostponeFestival(lakeside))"


class TestTheOperatorsTheParserReads:
    def test_the_single_forms_are_mapped_onto_the_double_ones(self):
        assert map_operators("P(a) & Q(a) -> P(a)") == "P(a) && Q(a) => P(a)"
        assert map_operators("P(a) | Q(a)") == "P(a) || Q(a)"
        assert map_operators("P(a) <-> Q(a)") == "P(a) <=> Q(a)"

    def test_the_double_forms_are_left_alone(self):
        formula = "P(a) && Q(a) => P(a)"
        assert map_operators(formula) == formula

    def test_the_unicode_forms_are_mapped(self):
        assert map_operators("P(a) ∧ Q(a)") == "P(a) && Q(a)"
        assert map_operators("P(a) → Q(a)") == "P(a) => Q(a)"

    def test_a_name_is_never_touched(self):
        # A name may hold a dash: ``jean-paul`` must survive the mapping.
        assert map_operators("P(jean-paul)") == "P(jean-paul)"
        assert map_operators("QuickReturnTo(night_crew, riverside)") == (
            "QuickReturnTo(night_crew, riverside)"
        )


class TestTheScan:
    def test_an_application_in_term_position_is_told_from_a_predicate(self):
        scan = scan_formula(NESTED)
        assert scan.predicates == {"Hope": 2}
        assert scan.functors == {"MendBridge": 1}

    def test_the_constant_of_a_nested_application_is_found(self):
        # The flat scan never saw it: the constant lives inside the argument.
        assert "night_crew" in scan_formula(NESTED).constants

    def test_a_variable_is_not_a_constant(self):
        scan = scan_formula("forall X: (Soldier(X) => WillFight(X))")
        assert scan.constants == set()
        assert "X" in scan.variables

    def test_a_number_is_a_constant(self):
        assert "400" in scan_formula("HasWheels(X, 400)").constants


class TestTheSanitizer:
    def test_the_name_in_term_position_is_kept_and_declared(self):
        result = FOLFormulaSanitizer().sanitize_batch([NESTED])
        assert result.sanitized_formulas == [NESTED]
        assert result.functors == {"MendBridge": 1}
        assert result.declaration_lines() == ["type(thing=MendBridge(thing))"]

    def test_the_declaration_carries_no_space_around_the_equal_sign(self):
        # Measured: a space is an illegal character of the functor definition.
        for line in FOLFormulaSanitizer().sanitize_batch([NESTED]).declaration_lines():
            assert " = " not in line
            assert "= " not in line
            assert " =" not in line

    def test_a_two_argument_functor_is_declared_with_two_sorts(self):
        result = FOLFormulaSanitizer().sanitize_batch([NESTED_TWO])
        assert result.functors == {"ReopenFootpath": 2}
        assert result.declaration_lines() == [
            "type(thing=ReopenFootpath(thing, thing))"
        ]

    def test_the_count_is_reported_the_way_the_pl_lane_reports_it(self):
        result = FOLFormulaSanitizer().sanitize_batch([NESTED, SINGLE])
        assert result.total_input == 2
        assert result.total_sanitized == 2
        assert result.skipped_formulas == []
        assert "2/2" in result.report()

    def test_a_formula_that_cannot_be_read_is_named_not_swallowed(self):
        broken = "Hope(town_council, MendBridge(night_crew)"
        result = FOLFormulaSanitizer().sanitize_batch([broken, NESTED])
        assert result.sanitized_formulas == [NESTED]
        assert len(result.skipped_formulas) == 1
        assert result.skipped_formulas[0][0] == broken
        assert "1 formula(s) left unread" in result.report()


class TestTheBeliefSet:
    def test_the_signature_declares_the_functor(self):
        meta = FOLLogicAgent.extract_fol_metadata([NESTED])
        assert "type(thing=MendBridge(thing))" in meta["signature_lines"]

    def test_a_functor_is_not_declared_as_a_predicate(self):
        meta = FOLLogicAgent.extract_fol_metadata([NESTED])
        assert "MendBridge" not in meta["predicates"]
        assert meta["functors"] == {"MendBridge": 1}

    def test_the_constant_of_the_nested_application_is_declared(self):
        meta = FOLLogicAgent.extract_fol_metadata([NESTED])
        assert "night_crew" in meta["constants"]
        assert meta["signature_lines"][0].startswith("thing = {")

    def test_a_numeric_constant_is_renamed(self):
        meta = FOLLogicAgent.extract_fol_metadata(["HasWheels(van, 400)"])
        assert meta["constant_map"]["400"] == "c_400"
        assert meta["formulas"] == ["HasWheels(van, c_400)"]

    def test_the_formulas_keep_the_name_the_signature_declares(self):
        meta = FOLLogicAgent.extract_fol_metadata([NESTED])
        assert meta["formulas"] == [NESTED]

    def test_a_functor_may_not_carry_the_name_of_a_predicate(self):
        # Both fold the same way, so the legaliser may land on the functor's
        # name: the collision is settled, not declared twice.
        meta = FOLLogicAgent.extract_fol_metadata(
            ["P(Mend_Bridge(x))", "Q(MendBridge(x))"]
        )
        assert len(set(meta["predicates"]) & set(meta["functors"])) == 0

    def test_the_renaming_is_idempotent(self):
        # #2468's invariant: a second pass renames nothing.
        meta = FOLLogicAgent.extract_fol_metadata([NESTED, "A_Fait(socrate)"])
        again = FOLLogicAgent.extract_fol_metadata(meta["formulas"])
        assert again["formulas"] == meta["formulas"]

    def test_the_belief_set_the_agent_builds_declares_what_it_uses(self):
        belief_set = FOLLogicAgent.build_signature_prefixed_formulas([NESTED])
        assert belief_set[0].startswith("thing = {")
        assert "type(thing=MendBridge(thing))" in belief_set
        assert NESTED in belief_set

    def test_the_signature_and_the_formulas_come_from_one_pass(self):
        text, formulas, meta = FOLLogicAgent.signature_and_formulas([NESTED])
        assert formulas == [NESTED]
        assert "type(thing=MendBridge(thing))" in text
        assert meta["functors"] == {"MendBridge": 1}


class TestTheReasonTheStateCarries:
    @staticmethod
    def _agent(bridge):
        from semantic_kernel import Kernel
        from semantic_kernel.connectors.ai.open_ai import OpenAIChatCompletion

        kernel = Kernel()
        kernel.add_service(
            OpenAIChatCompletion(
                service_id="default", ai_model_id="gpt-4", api_key="test-key"
            )
        )
        return FOLLogicAgent(kernel=kernel, agent_name="TestFOLAgent4290")

    def test_the_reason_names_what_was_repaired(self):
        bridge = MagicMock()
        bridge.check_consistency.return_value = (True, "consistent")
        agent = self._agent(bridge)
        agent._tweety_bridge = bridge
        result = asyncio.run(agent._analyze_with_tweety([NESTED]))
        assert result.consistency_check is True
        assert "FOL sanitizer" in result.consistency_message
        assert "1/1 formulas read" in result.consistency_message
        assert "functor(s) declared" in result.consistency_message

    def test_the_other_phases_read_the_repaired_formulas(self):
        # A phase that read the raw formulas would parse a formula the
        # parser refuses.
        bridge = MagicMock()
        bridge.check_consistency.return_value = (True, "consistent")
        bridge.derive_inferences.return_value = []
        bridge.generate_models.return_value = []
        agent = self._agent(bridge)
        agent._tweety_bridge = bridge
        asyncio.run(agent._analyze_with_tweety([NESTED]))
        read = bridge.derive_inferences.call_args[0][0]
        assert read == [NESTED]
        assert (
            "type(thing=MendBridge(thing))" in bridge.check_consistency.call_args[0][0]
        )


class TestTheGrammarOfTheBeliefSet:
    """The declarations and the formulas agree, read by a local checker."""

    _PRED_DECL = re.compile(r"^type\((?P<name>[^()=]+)\((?P<sorts>[^()]*)\)\)$")
    _FUNCTOR_DECL = re.compile(
        r"^type\((?P<sort>[^()=]+)=(?P<name>[^()]+)\((?P<sorts>[^()]*)\)\)$"
    )
    _SORT_DECL = re.compile(r"^(?P<sort>\w+)\s*=\s*\{(?P<consts>[^}]*)\}$")

    def test_every_name_a_formula_uses_is_declared(self):
        belief_set = "\n".join(
            FOLLogicAgent.build_signature_prefixed_formulas(
                [
                    NESTED,
                    "Rested(night_crew)",
                    "forall X: (Soldier(X) => WillFight(X))",
                ]
            )
        )
        predicates, functors, constants = set(), set(), set()
        body = []
        for line in (raw.strip() for raw in belief_set.splitlines()):
            if not line:
                continue
            functor = self._FUNCTOR_DECL.match(line)
            if functor:
                functors.add(functor["name"])
                continue
            predicate = self._PRED_DECL.match(line)
            if predicate:
                predicates.add(predicate["name"])
                continue
            sort = self._SORT_DECL.match(line)
            if sort:
                constants.update(
                    c.strip() for c in sort["consts"].split(",") if c.strip()
                )
                continue
            body.append(line)
        for formula in body:
            for name in re.findall(r"([A-Za-z][A-Za-z0-9]*)\(", formula):
                assert name in predicates or name in functors, name
