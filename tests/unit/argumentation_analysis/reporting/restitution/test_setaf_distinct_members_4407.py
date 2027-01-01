# -*- coding: utf-8 -*-
"""#4407 — a coalition is a SET of members, and the set is what is shown.

The SETAF projection read the frame's attacker LIST as the coalition's
membership: the same attacker twice made « une coalition de 2 arguments
(« claim_alpha », « claim_alpha ») » — a collective of one member, announced
as two. A coalition is collective only if it holds at least two DISTINCT
recorded members; the count it shows is the count of that distinct
membership; the irreducibility check reads the same membership.

Synthetic atoms only (privacy HARD): no corpus text, no LLM, no JVM.
"""

from __future__ import annotations

from argumentation_analysis.reporting.restitution.act3_conclusion_plugin import (
    build_act3_evidence,
)

from .test_act3_conclusion_plugin import _formalism_specific_state

_TARGET = "claim_gamma"


def _state(attacks):
    """The SETAF fixture, with the three units the reader can quote.

    The passages are long enough for the citation rule (six words, twenty-four
    characters) — a shorter one is not quotable, and the reader would print
    nothing to compare.
    """
    state = _formalism_specific_state({"set_attacks": attacks})
    state.identified_arguments = {
        "claim_alpha": "Le premier passage affirme que la these avance.",
        "claim_beta": "Le second passage repond a cette premiere objection.",
        "claim_gamma": "La cible est la these que la coalition renverse.",
    }
    state.raw_text = (
        "Le premier passage affirme que la these avance. "
        "Le second passage repond a cette premiere objection. "
        "La cible est la these que la coalition renverse."
    )
    state.argument_provenance = {
        "claim_alpha": {
            "source_quote": "Le premier passage affirme que la these avance."
        },
        "claim_beta": {
            "source_quote": "Le second passage repond a cette premiere objection."
        },
        "claim_gamma": {
            "source_quote": "La cible est la these que la coalition renverse."
        },
    }
    return state


def _setaf_findings(attacks):
    return [
        finding
        for finding in build_act3_evidence(_state(attacks)).structured_findings
        if finding.capability == "setaf_reasoning"
    ]


class TestTheCoalitionIsASetOfDistinctMembers:
    def test_the_same_attacker_twice_is_not_a_coalition(self) -> None:
        """Born red on main: one attacker twice was announced as a coalition
        of two arguments."""
        findings = _setaf_findings(
            [{"attackers": ["claim_alpha", "claim_alpha"], "target": _TARGET}]
        )
        assert findings == [], (
            "#4407: one distinct attacker is a unary attack — nothing "
            "SETAF-specific — and the frame says no coalition exists"
        )

    def test_the_count_is_the_count_of_the_distinct_members(self) -> None:
        """Born red on main: the count was the length of the list."""
        (finding,) = _setaf_findings(
            [
                {
                    "attackers": ["claim_alpha", "claim_alpha", "claim_beta"],
                    "target": _TARGET,
                }
            ]
        )
        assert "une coalition de 2 arguments" in finding.statement
        assert finding.statement.count("claim_alpha") == 1

    def test_the_reader_quotes_each_member_once(self) -> None:
        """Born red on main: the reader quoted the same passage twice."""
        (finding,) = _setaf_findings(
            [
                {
                    "attackers": ["claim_alpha", "claim_alpha", "claim_beta"],
                    "target": _TARGET,
                }
            ]
        )
        assert finding.reader_statement.count("Le premier passage") == 1

    def test_a_genuine_coalition_is_still_projected(self) -> None:
        """The control: two distinct members are a collective, and SETAF's
        singularity (what binary Dung cannot say) stays said."""
        (finding,) = _setaf_findings(
            [{"attackers": ["claim_alpha", "claim_beta"], "target": _TARGET}]
        )
        assert "une coalition de 2 arguments" in finding.statement
        assert "qu'aucun ne renverse seul" in finding.statement
        assert "claim_gamma" in finding.statement

    def test_a_repeated_member_does_not_break_a_genuine_coalition(self) -> None:
        """The control: the same coalition, one member repeated, still reads as
        the two distinct members it is."""
        (finding,) = _setaf_findings(
            [
                {
                    "attackers": ["claim_alpha", "claim_beta", "claim_alpha"],
                    "target": _TARGET,
                }
            ]
        )
        assert "une coalition de 2 arguments" in finding.statement
