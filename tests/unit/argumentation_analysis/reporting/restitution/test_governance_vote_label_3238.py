"""#3238 — « le vote social-choice » is a code-written English token on the
reader surface.

The R1110c paid pass (issue #3238) showed Act II saying « Le vote
social-choice désigne lui aussi cette réponse comme l'option arrivée en
tête ». The token is not the model's: ``cited_units.governance_origin``
returns ``"le vote social-choice"`` as the origin label of a
``vote_aggregate`` winner (:267), ``render_governance_lead`` grafts it onto
the GOUVERNANCE line of BOTH acts' prompts (act2:1953, act3:3138 — one
shared renderer, R1078), and the writer copies prompt tokens — the #3225
pattern. ``check_reader_vocabulary`` passed the sentence.

Census of the code-written governance lines (the issue's second box —
every literal the renderer and its callees write, verified per constant):

* ``governance_origin`` labels — ``"le vote social-choice"`` (THE defect,
  fixed here); ``"une médiation de conflit"`` ✓ French. The model-strategy
  label, the note ``"méthode de vote recommandée par le modèle"`` and
  ``GOVERNANCE_MODEL_WARNING`` left with the governance phase's model call
  (#4482);
* the « méthode interne « {method} » » interpolations — the producer's
  method value, measured on this seat's 49 stored states:
  ``social_choice`` ×15, ``agent_based`` ×33. DELIBERATE then (anti-pendulum:
  the internal method name stays in the state and on the data side of the
  prompt), and both acts' consignes forbade copying it by name. #4482: that
  value was a method the model recommended, never the vote that ran — a
  decision now records the vote, and the lead prints its French name;
* the robustness band literals (``qualitative_support_band``) and the vote
  tail — French throughout.

So the fix is the label, and the check learns the token class. Both
spellings — the hyphenated label and the snake_case internal name — are
machinery on the reader surface; the vocabulary check FAILs either at
first hit, letter-bounded both sides like the P1/P2/P3 class (#3225).

Population measured on this seat (49 stored states, 144 act bodies): the
token reaches 0 act bodies — the 2 known hits (R1110c Act II and one
campaign state) are on the coordinator's 81-state corpus; this witness
proves the same property locally and the R1110c replay box stays on the
coordinator's seat (#3243 precedent).
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from argumentation_analysis.core.shared_state import UnifiedAnalysisState
from argumentation_analysis.reporting.restitution.cited_units import (
    governance_origin,
    render_governance_lead,
)
from argumentation_analysis.reporting.restitution.reader_vocabulary_check import (
    check_reader_vocabulary,
)
from tests.support.stored_states import CAMPAIGN_STATES


def _method_token_re():
    """Lazy: the class does not exist on unrepaired main — each test that
    needs it reddens on its own instead of failing the whole collection."""
    from argumentation_analysis.reporting.restitution.reader_vocabulary_check import (
        _METHOD_TOKEN_RE,
    )

    return _METHOD_TOKEN_RE


# The R1110c Act II sentence (issue #3238) — writer-produced French about
# the vote, no corpus text.
_R1110C_SENTENCE = (
    "Le vote social-choice désigne lui aussi cette réponse comme "
    "l'option arrivée en tête."
)

# The other origin label of the same function, verbatim — the census asserts
# it already speaks the reader's French. #4482: the model-strategy label and
# the model warning left with the governance phase's model call.
_MEDIATION_LABEL = "une médiation de conflit"

_STORED_STATES = sorted(CAMPAIGN_STATES.glob("state_full_*.json"))

_ACT_KEYS = ("act1_framing", "act2_narrative", "act3_conclusion")


def _stored_act_bodies() -> list[tuple[str, str]]:
    """The stored act bodies (file stem, body) — skipped cleanly on CI."""
    import json

    bodies: list[tuple[str, str]] = []
    for path in _STORED_STATES:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        for key in _ACT_KEYS:
            value = data.get(key)
            if isinstance(value, str) and value:
                bodies.append((f"{os.path.basename(path)}:{key}", value))
    return bodies


class TestTheVoteOriginLabelSpeaksTheReadersFrench:
    def test_the_label_names_the_vote_in_reader_terms(self) -> None:
        """Born red: main returns « le vote social-choice » (:267)."""
        origin, kind = governance_origin("vote_aggregate")
        assert kind == "vote"
        assert origin == "le vote de la délibération"

    def test_the_shared_lead_carries_no_hyphenated_english(self) -> None:
        """The one renderer of the line (the R1110c base was 1 + 1 hyphenated
        tokens). No act receives the line any more (#4322)."""
        lead = render_governance_lead(
            "social_choice",
            "option_a",
            "le texte synthétique de l'unité retenue",
            "vote_aggregate",
        )
        assert "social-choice" not in lead
        assert "social_choice" not in lead, (
            "#4482 — the vote prints under its reader-facing name; the "
            "record's method string is not on this surface"
        )
        # Anti-pendulum: the vote itself stays spoken, as the deliberation's
        # choice — never hidden.
        assert "vote" in lead.lower()

    def test_the_other_origin_label_is_checked_the_same_way(self) -> None:
        """The census's remaining label (#4482: the model-strategy label
        left with the call that produced its origin): French, no hyphenated
        English."""
        origin, kind = governance_origin("conflict_resolution")
        assert kind == "mediation"
        assert origin == _MEDIATION_LABEL
        assert not _method_token_re().search(origin)


class TestTheCheckKnowsTheTokenClass:
    def test_the_r1110c_act2_sentence_flags(self) -> None:
        """Born red: check_reader_vocabulary passes the sentence on main."""
        verdict = check_reader_vocabulary(_R1110C_SENTENCE)
        assert verdict.band == "FAIL"
        assert any("social-choice" in r for r in verdict.reasons)

    def test_the_snake_case_form_flags_too(self) -> None:
        verdict = check_reader_vocabulary(
            "La méthode social_choice a retenu l'option arrivée en tête."
        )
        assert verdict.band == "FAIL"

    def test_the_fixed_sentence_passes(self) -> None:
        """The repaired surface reads clean — the reader keeps the vote."""
        verdict = check_reader_vocabulary(
            "Le vote de la délibération désigne cette réponse comme "
            "l'option arrivée en tête."
        )
        assert verdict.band == "PASS"

    def test_french_social_and_choix_do_not_flag(self) -> None:
        """False-positive control: the French words that share letters."""
        verdict = check_reader_vocabulary(
            "Le climat social du pays pèse sur le choix des mots, dit " "l'orateur."
        )
        assert verdict.band == "PASS"

    def test_reinserted_label_is_caught_by_the_check(self) -> None:
        """Mutation (DoD 3): putting the label back — the writer copying
        the old origin label — reddens here and in the class tests."""
        lead = render_governance_lead(
            "social_choice",
            "option_a",
            "le texte synthétique",
            "vote_aggregate",
        )
        reverted = lead.replace("le vote de la délibération", "le vote social-choice")
        assert "social-choice" in reverted, "the mutation did not take"
        assert check_reader_vocabulary(reverted).band == "FAIL"
        # #4482 — putting the record's method string back on the surface is
        # the same defect: a snake_case token the reader cannot read.
        back = lead.replace("agrégation formelle", "social_choice")
        assert back != lead, "the lead names the vote under its French name"
        assert check_reader_vocabulary(back).band == "FAIL"


class TestTheHierarchyInstructionNamesTheP1Role:
    """The #3225 held edit (this PR's second commit): the Act III hierarchy
    instruction hands the writer the French role BESIDE the label — the
    same gesture as « l'identifiant interne… décris-le par son RÔLE ». The
    P1/P2/P3 vocabulary class catches the copies; this witness pins the
    prompt side that removes the temptation. Born red on the pre-edit
    prompt (« les P1 d'abord », no role named)."""

    def test_both_instruction_sites_carry_the_french_role(self) -> None:
        from argumentation_analysis.reporting.restitution.act3_conclusion_plugin import (
            build_act3_evidence,
            build_act3_prompt,
        )

        def prompt(**fields: object) -> str:
            state = UnifiedAnalysisState("texte synthétique sans valeur de corpus")
            for name, value in fields.items():
                setattr(state, name, value)
            return build_act3_prompt(build_act3_evidence(state))

        target = "Le pont de la vallée doit être refait avant l'hiver."
        attacker = "Le rapport ne relève aucun défaut sur le pont de la vallée."
        ranked = prompt(
            raw_text=f"{target} {attacker}",
            identified_arguments={"arg_1": target, "arg_2": attacker},
            argument_provenance={
                "arg_1": {"source_quote": target},
                "arg_2": {"source_quote": attacker},
            },
            dung_frameworks={
                "fw": {
                    "name": "verification_grounded",
                    "arguments": ["arg_1", "arg_2"],
                    "attacks": [["arg_2", "arg_1"]],
                    "extensions": {"all_members": ["arg_2"]},
                }
            },
        )
        # The HIÉRARCHIE instruction — the ordering site.
        assert "les P1 (points décisifs) d'abord" in ranked
        # The QUESTION instruction — the verdict-derivation site.
        assert "(les points décisifs, P1, d'abord)" in ranked
        # #4322 — nothing is ranked: neither site names a role nothing holds.
        assert "P1" not in prompt()


@pytest.mark.skipif(not _STORED_STATES, reason="no stored states on this seat")
class TestTheStoredActBodies:
    def test_every_carrier_is_flagged(self) -> None:
        """Population form of the no-false-positive measurement: a stored
        act body carrying the token MUST be flagged, never passed. On this
        seat's 144 bodies the carrier count is 0 (the 2 known hits live on
        the coordinator's corpus) — a carrier that appears later is a real
        defect and this witness must hold."""
        carriers = 0
        for _name, body in _stored_act_bodies():
            if _method_token_re().search(body):
                carriers += 1
                assert check_reader_vocabulary(body).band == "FAIL", _name
        # The measurement this test encodes (2026-10-25, 49 states):
        assert carriers == 0
