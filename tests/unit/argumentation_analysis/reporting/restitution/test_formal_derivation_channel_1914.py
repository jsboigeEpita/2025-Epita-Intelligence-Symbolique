# -*- coding: utf-8 -*-
"""#1914 (constat 1, tranche Acte II) — the formal-derivation channel.

« Solver badges without derivations » : the reader used to receive
« N inférences PL inconsistantes sur M vérifiées » with no hint of WHAT was
tested. The state records carry the tested content (``formulas``) — these
tests pin that both Acte II surfaces now hand it over, and that a
placeholder-only record yields the honest absence instead of a dressed-up
counter.

The synthetic records below mirror the shapes measured on real dumps
(underscored atom identifiers, operator clauses, and the CL/DL/QBF
placeholder strings the writers emit when they carried no real formula).
Opaque/neutral atoms only — no corpus content (privacy HARD).
"""

from types import SimpleNamespace

import pytest

from argumentation_analysis.reporting.restitution.act2_narrative_plugin import (
    _collect_formal_findings,
    build_act2_evidence,
    build_act2_prompt,
)
from argumentation_analysis.reporting.restitution.formal_derivation import (
    extract_tested_content,
)
from argumentation_analysis.reporting.restitution.specialist_roles import (
    ROLE_DECISIF,
    classify_specialist_roles,
)


def _pl_verdict(r):
    sat = r.get("satisfiable")
    if sat is None:
        sat = r.get("consistent")
    return sat if isinstance(sat, bool) else None


def _fol_verdict(r):
    v = r.get("consistent")
    return v if isinstance(v, bool) else None


def _modal_verdict(r):
    v = r.get("valid")
    return v if isinstance(v, bool) else None


class TestExtraction:
    """The extraction helper itself — anti-fabrication contract."""

    def test_refuted_record_yields_the_conflict_not_the_first_formulas(self):
        """#2960: a whole-KB refutation names the formulas IN CONFLICT, not
        the record's first formulas in list order."""
        records = [
            {
                "formulas": [
                    "device_is_broken",
                    "!device_is_broken",
                    "economy_strong || borders_safe",
                ],
                "satisfiable": False,
            }
        ]
        out = extract_tested_content(records, _pl_verdict, refuted=True)
        assert out is not None
        assert "device is broken" in out
        # the third formula is not in conflict: pinning the refutation on it
        # (the old ``real[:max_atoms]`` shape) is exactly the #2960 defect
        assert "economy strong" not in out

    def test_conflict_in_the_last_formulas_is_still_named(self):
        """The issue's witness: a refuted record whose conflict lies in its
        LAST two formulas must not render its first formula."""
        records = [
            {
                "formulas": ["first_standing_claim", "p", "!p"],
                "satisfiable": False,
            }
        ]
        out = extract_tested_content(records, _pl_verdict, refuted=True)
        assert out is not None
        assert "first standing claim" not in out
        assert "p" in out

    def test_non_localizable_conflict_yields_none(self):
        """A conflict spread over compound formulas is not localizable
        offline: the honest absence — never a refutation pinned on the
        record's first formulas. The caller then withholds the decisive
        role instead of naming an inference the solver never singled out."""
        records = [
            {
                "formulas": [
                    "alliance_holds & trade_open",
                    "!alliance_holds || !trade_open",
                ],
                "satisfiable": False,
            }
        ]
        assert extract_tested_content(records, _pl_verdict, refuted=True) is None

    def test_refuted_selection_ignores_verified_records(self):
        """The derivation of a refutation is WHAT FAILED — the verified
        record's formulas must not be quoted as the tested content."""
        records = [
            {"formulas": ["verified_atom_a"], "satisfiable": True},
            {
                "formulas": ["refuted_atom_b", "!refuted_atom_b"],
                "satisfiable": False,
            },
        ]
        out = extract_tested_content(records, _pl_verdict, refuted=True)
        assert "refuted atom b" in out
        assert "verified atom a" not in out

    def test_placeholder_only_yields_none(self):
        """CL(/DL:/QBF: status strings and URL-bearing pastes are not
        derivations — None, never a dressed-up counter."""
        records = [
            {
                "formulas": [
                    "CL(0 conditionals): No query specified — KB constructed.",
                    "DL: Knowledge base is consistent.",
                    "QBF: Title: some title | Rev URL Source: https://example.test/x",
                ],
                "satisfiable": False,
            }
        ]
        assert extract_tested_content(records, _pl_verdict, refuted=True) is None

    def test_underscores_become_readable_and_counts_pluralize(self):
        """#2960: readability and the pluralized surplus live on the VERIFIED
        sample path — the refuted path renders the localized conflict only."""
        records = [
            {
                "formulas": [
                    "a_first_atom",
                    "b_second_atom",
                    "c_third_atom",
                    "d_fourth_atom",
                    "e_fifth_atom",
                ],
                "satisfiable": True,
            }
        ]
        out = extract_tested_content(records, _pl_verdict, refuted=False)
        assert "a first atom" in out
        assert "(+2 autres formules)" in out

    def test_atom_cap_truncates_long_formulas(self):
        records = [{"formulas": ["x" * 200], "satisfiable": True}]
        out = extract_tested_content(records, _pl_verdict, refuted=False)
        assert out is not None
        assert len(out) < 100  # bounded, never a wall of formula


class TestAct2AnchorChannel:
    """The TENUE FORMELLE anchor carries the derivation (or its absence)."""

    def test_refuted_axis_finding_carries_tested(self):
        # #4207: a contradictory PL/FOL set gives no finding — the refuted
        # axis that still renders a finding is the modal one.
        state = SimpleNamespace(
            propositional_analysis_results=None,
            fol_analysis_results=None,
            modal_analysis_results=[
                {
                    "formulas": ["device_is_broken", "!device_is_broken"],
                    "valid": False,
                }
            ],
        )
        findings = _collect_formal_findings(state)
        modal = next(f for f in findings if f.kind == "modal")
        assert modal.tested is not None
        assert "device is broken" in modal.tested

    def test_placeholder_axis_finding_tested_is_none(self):
        # #4207: same refusal on the axis that still reaches the finding.
        state = SimpleNamespace(
            propositional_analysis_results=None,
            fol_analysis_results=None,
            modal_analysis_results=[
                {"formulas": ["DL: Knowledge base is consistent."], "valid": False}
            ],
        )
        findings = _collect_formal_findings(state)
        modal = next(f for f in findings if f.kind == "modal")
        assert modal.tested is None

    def test_all_verified_axis_carries_sample_of_what_passed(self):
        state = SimpleNamespace(
            propositional_analysis_results=[
                {"formulas": ["verified_atom"], "satisfiable": True}
            ],
            fol_analysis_results=None,
            modal_analysis_results=None,
        )
        findings = _collect_formal_findings(state)
        pl = next(f for f in findings if f.kind == "pl")
        assert pl.tested is not None
        assert "verified atom" in pl.tested


class TestPromptWeaving:
    """The conducted prompt carries the derivation AND the contract."""

    @staticmethod
    def _state():
        # #4207: the tested fragment comes from the modal refutation; the
        # honest absence from a consistent FOL theory whose formulas were all
        # placeholders (nothing real to show).
        return SimpleNamespace(
            propositional_analysis_results=None,
            fol_analysis_results=[
                {"formulas": ["DL: Knowledge base is consistent."], "consistent": True}
            ],
            modal_analysis_results=[
                {
                    "formulas": ["device_is_broken", "!device_is_broken"],
                    "valid": False,
                }
            ],
            identified_arguments={"arg_1": {"id": "arg_1", "description": "d"}},
            identified_fallacies=None,
            argument_quality_scores=None,
        )

    @staticmethod
    def _prompt():
        from argumentation_analysis.reporting.restitution.act2_narrative_plugin import (
            build_act2_prompt,
        )

        return build_act2_prompt(build_act2_evidence(TestPromptWeaving._state()))

    def test_prompt_carries_tested_fragment_and_absence(self):
        prompt = self._prompt()
        assert "testé : « device is broken »" in prompt
        # the placeholder-only axis says the honest absence, not a derivation
        assert "contenu testé non disponible dans l'état" in prompt

    def test_prompt_carries_the_derivation_contract(self):
        prompt = self._prompt()
        # the three-part contract binds the conductor
        assert "CE QUI A ÉTÉ TESTÉ" in prompt
        assert "CE QUI A ÉTÉ ÉTABLI" in prompt
        assert "CE QUE ÇA CHANGE" in prompt
        # and forbids inventing a derivation for a bare counter
        assert "INTERDIT de lui inventer" in prompt


class TestDecisifRoleCarriesDerivation:
    """The #1914 role statement — the badge becomes a derivation."""

    def test_decisif_statement_carries_tested_content(self):
        # #4207: the refutation that still earns a decisive role is the modal one.
        state = SimpleNamespace(
            propositional_analysis_results=None,
            fol_analysis_results=None,
            modal_analysis_results=[
                {
                    "formulas": ["device_is_broken", "!device_is_broken"],
                    "valid": False,
                }
            ],
            identified_arguments={},
            identified_fallacies=None,
            argument_quality_scores=None,
        )
        assignments = classify_specialist_roles(state)
        decisif = [a for a in assignments if a.role == ROLE_DECISIF]
        assert decisif, "a settled modal refutation must classify decisif"
        assert "à l'épreuve : « device is broken »" in decisif[0].statement

    def test_placeholder_refutation_earns_no_decisive_role_2307(self):
        """#2307 reversed this contract: a placeholder-only refutation used
        to classify decisive while its statement apologized for the missing
        content — the dead-JVM shape that flattered the #1644 surplus gate.
        A refutation without tested content earns NO role (tri-state #1019).
        """
        state = SimpleNamespace(
            propositional_analysis_results=None,
            fol_analysis_results=None,
            modal_analysis_results=[
                {"formulas": ["DL: Knowledge base is consistent."], "valid": False}
            ],
            identified_arguments={},
            identified_fallacies=None,
            argument_quality_scores=None,
        )
        assignments = classify_specialist_roles(state)
        decisif = [
            a for a in assignments if a.role == ROLE_DECISIF and "modal" in a.cites
        ]
        assert decisif == []
