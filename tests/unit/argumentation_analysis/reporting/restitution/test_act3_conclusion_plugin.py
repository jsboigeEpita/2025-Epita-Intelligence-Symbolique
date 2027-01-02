"""Tests for the Acte III generator — actionable conclusion (R4 #1138).

Pins the spec §1.3 contract (gated verdict + balanced appréciations + que-faire)
and the §4 weaving contract (LLM-conducted conclusion passes the readability
gate; enumeration does not). The verdict band is computed from the real
analytical coverage (adapted from #1008 §2) — EXCEEDED/MATCH/PARTIAL/BELOW
govern how strongly the discourse may be characterised.

The G1–G4 non-triviality gates (#1008 §3) gate the synthesis beat: on any gate
failure the conclusion degrades honestly (no fabricated verdict).

All deterministic — no JVM, no LLM service, no network: the LLM is an injectable
async stub and the state is a ``SimpleNamespace`` (the plugin reads attributes
via ``getattr``).

Privacy HARD is asserted: corpus-derived fields are truncated before entering
the prompt, and the prompt carries the opaque-ID directive.
"""

from __future__ import annotations

import asyncio
from dataclasses import fields
from types import SimpleNamespace
from typing import List

import pytest

from argumentation_analysis.reporting.restitution.act3_conclusion_plugin import (
    Act3Result,
    _ABA_CONTRARY_PAIR_CAP,
    _COUNTER_LIST_CAP,
    _FORMALISM_NODE_CAP,
    _SETAF_JOINT_ATTACK_CAP,
    _SUPPORT_NODE_CAP,
    _SUPPORT_PAIR_CAP,
    _fol_verified,
    _is_guest_formal_entry,
    _pl_verified,
    build_act3_conclusion,
    build_act3_evidence,
    build_act3_prompt,
    weave_act3_conclusion,
)
from argumentation_analysis.reporting.restitution.appendix import render_appendix
from argumentation_analysis.reporting.restitution.cited_units import OWN_SENTENCE_CAP
from argumentation_analysis.reporting.restitution.pipeline_adapter import (
    _read_act_degraded,
)
from argumentation_analysis.reporting.restitution.readability_gate import (
    ReadabilityGate,
)

# --- state stubs -------------------------------------------------------------


def _state(**fields: object) -> SimpleNamespace:
    """Build a lightweight state stub with the Acte III-relevant fields."""
    base = dict(
        identified_arguments={},
        identified_fallacies={},
        argument_quality_scores={},
        counter_arguments=[],
        dung_frameworks={},
        fol_analysis_results=[],
        propositional_analysis_results=[],
        modal_analysis_results=[],
        narrative_synthesis="",
        governance_decisions=[],
        debate_transcripts=[],
    )
    base.update(fields)
    return SimpleNamespace(**base)


def _rich_state() -> SimpleNamespace:
    """A state with broad analytical coverage → verdict band EXCEEDED.

    5 non-trivial axes: fallacies + quality + counters + formal_pl + dung.
    Has formal depth (one CONSISTENT PL set; #4207: the contradictory set next
    to it credits nothing) AND quality → EXCEEDED (≥5 axes + formal +
    quality, per the band threshold).
    """
    return _state(
        identified_arguments={
            "arg_1": "Le locuteur disqualifie l'adversaire par une attaque personnelle.",
            "arg_2": "Une revendication défendue par un raisonnement causal étayé.",
        },
        identified_fallacies={
            "fl_1": {
                "target_argument_id": "arg_1",
                "family": "ad hominem",
                "type": "ad hominem circonstanciel",
                "taxonomy_path": "racine > sophismes de pertinence > ad hominem",
                "justification": (
                    "L'argument attaque la personne plutôt que la thèse, "
                    "ce qui détache la conclusion des motifs."
                ),
            }
        },
        argument_quality_scores={
            "arg_1": {
                "overall": 4.2,
                "scores": {"pertinence": 3.0, "clarte": 5.0},
            },
            "arg_2": {
                "overall": 7.8,
                "scores": {"pertinence": 8.0, "coherence": 7.5},
            },
        },
        counter_arguments=[
            {
                "target_arg_id": "arg_1",
                "strategy": "contre-exemple",
                "counter_content": (
                    "On peut attaquer la thèse sans attaquer la personne, ce qui "
                    "montre que le procès personnel est superflu."
                ),
            }
        ],
        raw_text="Une revendication défendue par un raisonnement causal étayé. Le locuteur disqualifie l'adversaire par une attaque personnelle.",
        argument_provenance={
            "arg_2": {
                "source_quote": "Une revendication défendue par un raisonnement causal étayé."
            },
            "arg_1": {
                "source_quote": "Le locuteur disqualifie l'adversaire par une attaque personnelle."
            },
        },
        dung_frameworks={
            "fw_1": {
                # #1912: canonical writer shape — add_dung_framework always
                # stores a name; native evidence = verification_*.
                # #3153: the attack graph must AGREE with the extension —
                # arg_2 is unattacked (in), arg_1 is attacked by it (out).
                # The fixture used to omit ``attacks`` while excluding
                # arg_1, which no grounded solve of the stored graph could
                # produce; the decoder now needs the graph to say WHY.
                "name": "verification_grounded",
                "arguments": ["arg_1", "arg_2"],
                "attacks": [["arg_2", "arg_1"]],
                "extensions": {"all_members": ["arg_2"]},
                "semantics": "grounded",
            }
        },
        propositional_analysis_results=[
            {"satisfiable": True},
            {"satisfiable": False},
        ],
    )


# --- async LLM stubs ---------------------------------------------------------


def _stub_llm(return_value: str) -> object:
    """An async LLM callable stub returning a fixed conclusion."""

    async def _call(_prompt: str) -> str:
        return return_value

    return _call


def _raising_llm(exc: BaseException) -> object:
    async def _call(_prompt: str) -> str:
        raise exc

    return _call


# A §4-compliant woven conclusion (reader-oriented per #1262: names the
# speaker, cites what was said, plain-language verdict, formal as support).
# All framework refs anchored on a beat, no isolated score, no dump heading.
# Must PASS the readability gate.
_WOVEN_CONCLUSION = (
    "### Ce que le discours dit\n\n"
    "Le locuteur défend sa position en disqualifiant l'adversaire par une "
    "attaque personnelle, puis appuie une revendication sur un raisonnement "
    "causal étayé. Le premier mouvement vise à écarter l'opposant plutôt qu'à "
    "prouver la thèse ; le second cherche, lui, à convaincre sur le fond.\n\n"
    "### Ce qui tient et ce qui ne tient pas\n\n"
    "Le second mouvement tient : la vertu de pertinence éclaire un argument "
    "liée à sa conclusion, et le lecteur peut s'y fier. Le premier ne tient "
    "pas : il dérape vers un ad hominem circonstanciel qui détache la "
    "conclusion des motifs. Le cadre d'argumentation traduit cela "
    "mécaniquement — la revendication attaquée est isolée comme rejetée, ne "
    "survivant pas à la réfutation.\n\n"
    "### Comment se faire son avis\n\n"
    "Le lecteur doit recevoir le premier mouvement avec prudence : ce n'est "
    "pas la thèse qui est défendue là, mais la personne qui est écartée. Le "
    "second mouvement, en revanche, mérite d'être pris au sérieux sur le "
    "fond. Un contre-exemple le confirme : on peut attaquer la thèse sans "
    "attaquer la personne, ce qui isole le procès personnel comme superflu."
)

# An enumeration (bare refs + dump headings) — must NOT pass the gate.
_ENUMERATION = (
    "Sophisme 1: ad hominem (0.8)\n"
    "Sophisme 2: ad verecundiam (0.7)\n"
    "Argument 1: quality 0.4\n"
    "Verdict: Tweety 0.8\n"
)


# ============================================================================
# build_act3_evidence — deterministic verdict + weak points
# ============================================================================


class TestBuildEvidence:
    def test_rich_state_is_exceeded_band(self):
        ev = build_act3_evidence(_rich_state())
        assert ev.verdict is not None
        assert ev.verdict.band == "EXCEEDED"
        assert ev.verdict.axes_count == 5
        assert "formal_pl" in ev.verdict.nontrivial_axes
        assert "quality" in ev.verdict.nontrivial_axes

    def test_counts_and_axes(self):
        ev = build_act3_evidence(_rich_state())
        assert ev.args_total == 2
        assert ev.fallacies_total == 1
        assert ev.counters_total == 1
        assert ev.quality_axis_available is True

    def test_claim_excerpts_carry_real_text(self):
        """#1262 — the reader-oriented conclusion must cite what was said:
        Act3Evidence carries the real (truncated) claim text, not just arg_N
        counts. _rich_state has 2 identified_arguments → 2 excerpts.
        #2965: each excerpt is an (opaque id, capped text) pair, keyed for
        the local join with the weaknesses/counter blocks."""
        ev = build_act3_evidence(_rich_state())
        assert len(ev.claim_excerpts) == 2
        # Real claim text present (not opaque IDs), keyed by its id.
        assert ev.claim_excerpts[0][0] == "arg_1"
        assert "disqualifie" in ev.claim_excerpts[0][1]
        assert ev.claim_excerpts[1][0] == "arg_2"
        assert "causal" in ev.claim_excerpts[1][1]

    def test_claim_excerpts_empty_when_no_arguments(self):
        """#1262 — honest absence: no arguments extracted → empty excerpts
        (G1 not passed), not fabricated."""
        ev = build_act3_evidence(_state())
        assert ev.claim_excerpts == []

    def test_weak_points_collect_fallacy_and_dung_not_a_contradictory_set(self):
        # #4207 — the fixture's unsatisfiable PL set gives no weak point: a
        # contradictory translation is not a weakness of the discourse.
        ev = build_act3_evidence(_rich_state())
        sources = {wp.source for wp in ev.weak_points}
        assert "fallacy" in sources
        assert "dung" in sources
        assert "pl" not in sources
        assert "fol" not in sources

    def test_counter_strategies_collected(self):
        ev = build_act3_evidence(_rich_state())
        assert len(ev.counter_strategies) == 1
        assert ev.counter_strategies[0].strategy == "contre-exemple"

    def test_a_counter_strategy_carries_no_verdict_4279(self):
        """#4279 — the record given to the writer carries neither verdict,
        even when the stored counter does: both were computed without the
        passage the objection answers. This supersedes the two G6 (#1180)
        tests that pinned them on the record."""
        state = _state(
            counter_arguments=[
                {
                    "target_arg_id": "arg_1",
                    "strategy": "contre-exemple",
                    "counter_content": "Attaque la thèse, pas la personne.",
                    "validation": {
                        "is_valid_attack": True,
                        "counter_succeeds": True,
                        "original_survives": False,
                        "logical_consistency": True,
                    },
                }
            ]
        )
        ev = build_act3_evidence(state)
        assert len(ev.counter_strategies) == 1
        cs = ev.counter_strategies[0]
        assert {f.name for f in fields(cs)} == {
            "strategy",
            "target_arg_id",
            "snippet",
            # #4439 — what an objection without a target argument answers.
            "answers",
            "reply_note",
            # #4288 — the note saying the objection rests on a fact from
            # outside the text: a note, not a verdict.
            "outside_note",
        }
        assert cs.strategy == "contre-exemple"
        assert cs.snippet == "Attaque la thèse, pas la personne."

    def test_governance_and_debate_surfaced_sv(self):
        """SV (#1182): governance verdict + debate exchange reach Acte III."""
        state = _state(
            governance_decisions=[
                {"method": "copeland", "winner": "opt_X", "scores": {"opt_X": 0.9}}
            ],
            debate_transcripts=[
                {
                    "topic": "t",
                    "exchanges": [{"point": "la thèse P", "rebuttal": "or Q"}],
                    "winner": "pro",
                }
            ],
        )
        ev = build_act3_evidence(state)
        assert ev.governance_verdict is not None
        assert ev.governance_verdict.winner == "opt_X"
        assert ev.governance_verdict.method == "copeland"
        assert len(ev.debate_exchanges) == 1
        assert ev.debate_exchanges[0].point == "la thèse P"

    def test_governance_trivial_winner_is_none_sv(self):
        """SV fail-loud: a placeholder 'N/A' winner carries no verdict (#1019)."""
        state = _state(
            governance_decisions=[
                {"method": "majority", "winner": "N/A", "scores": {}}
            ],
            debate_transcripts=[{"exchanges": [{"point": "", "rebuttal": ""}]}],
        )
        ev = build_act3_evidence(state)
        assert ev.governance_verdict is None
        assert ev.debate_exchanges == []

    def test_governance_jargon_leak_guarded(self):
        """Regression for po-2023 finding R487 (Acte III half) — the conclusion
        prose leaked raw internal identifiers (« agent_1 » / « social_choice »).

        The governance line has left the prompt (#4322), and its identifiers
        with it; the CONSIGNE keeps the general anti-jargon guardrail for what
        is still handed over. FB-34 source-opacity is orthogonal — describing by
        role deanonymises nothing.
        """
        state = _state(
            governance_decisions=[
                {
                    "method": "social_choice",
                    "winner": "agent_7",
                    "scores": {"agent_7": 0.9},
                }
            ],
        )
        ev = build_act3_evidence(state)
        prompt = build_act3_prompt(ev)
        assert "agent_7" not in prompt
        # CONSIGNE carries the general anti-jargon guardrail.
        assert "JARGON INTERNE INTERDIT" in prompt
        assert "snake_case" in prompt
        # FB-34 source-opacity explicitly preserved.
        assert "déanonymise aucune source" in prompt.lower()

    def test_the_scheme_stays_in_the_state_4431(self):
        """The recorder names a scheme when the exchange's words carry one
        (G8 #1184). The writer gets the exchange, not the scheme's name: it
        recited the textbook question beside the passage (#4431)."""
        state = _state(
            debate_transcripts=[
                {
                    "topic": "t",
                    "exchanges": [
                        {
                            "point": "Selon un expert du domaine, P tient.",
                            "rebuttal": "mais hors domaine",
                            "scheme": "Argument d'autorité (advice of an expert)",
                            "critical_question": "E est-elle experte ?",
                        }
                    ],
                }
            ]
        )
        ev = build_act3_evidence(state)
        ex = ev.debate_exchanges[0]
        assert ex.point == "Selon un expert du domaine, P tient."
        prompt = build_act3_prompt(ev)
        assert "mais hors domaine" in prompt
        assert "advice of an expert" not in prompt
        assert "E est-elle experte ?" not in prompt

    def test_quality_strengths_collected(self):
        ev = build_act3_evidence(_rich_state())
        virtues = {s.virtue for s in ev.quality_strengths}
        assert "pertinence" in virtues
        assert "clarte" in virtues

    def test_gates_pass_on_rich_state(self):
        ev = build_act3_evidence(_rich_state())
        assert ev.gates["G1_arguments_extracted"] is True
        assert ev.gates["G2_one_dimension_nontrivial"] is True
        assert ev.gates["G3_verdict_computed"] is True
        assert ev.gates["G4_no_fabrication"] is True

    def test_empty_state_g1_fails_and_below_band(self):
        ev = build_act3_evidence(_state())
        assert ev.gates["G1_arguments_extracted"] is False
        assert ev.verdict is not None
        assert ev.verdict.band == "BELOW"
        assert ev.verdict.axes_count == 0

    def test_match_band_without_formal_depth(self):
        # 4 axes but no formal depth (no PL/FOL) → MATCH, not EXCEEDED.
        state = _state(
            identified_arguments={"arg_1": "un argument"},
            identified_fallacies={
                "fl_1": {
                    "target_argument_id": "arg_1",
                    "family": "ad hominem",
                    "type": "ad hominem",
                }
            },
            argument_quality_scores={"arg_1": {"scores_par_vertu": {"clarte": 5.0}}},
            counter_arguments=[
                {
                    "target_arg_id": "arg_1",
                    "strategy": "contre-exemple",
                    "counter_content": "réponse",
                }
            ],
            dung_frameworks={
                "fw_1": {
                    # #1912: canonical shape + genuine rejection — the 4th
                    # axis exists (MATCH band pin depends on it).
                    # #3153: a rejection needs the graph to settle it —
                    # arg_2 is unattacked (in), arg_1 is attacked by it
                    # (out). A bare empty extension over an attack-free
                    # graph would say the opposite (everything in), so the
                    # fixture states the graph the exclusion comes from.
                    "name": "verification_grounded",
                    "arguments": ["arg_1", "arg_2"],
                    "attacks": [["arg_2", "arg_1"]],
                    "extensions": {"all_members": ["arg_2"]},
                    "semantics": "grounded",
                }
            },
        )
        ev = build_act3_evidence(state)
        assert ev.verdict is not None
        assert ev.verdict.band == "MATCH"

    def test_partial_band_with_two_axes(self):
        state = _state(
            identified_arguments={"arg_1": "un argument"},
            identified_fallacies={
                "fl_1": {
                    "target_argument_id": "arg_1",
                    "family": "ad hominem",
                    "type": "ad hominem",
                }
            },
            argument_quality_scores={"arg_1": {"scores_par_vertu": {"clarte": 5.0}}},
        )
        ev = build_act3_evidence(state)
        assert ev.verdict is not None
        assert ev.verdict.band == "PARTIAL"

    def test_below_band_with_one_axis(self):
        state = _state(
            identified_arguments={"arg_1": "un argument"},
            identified_fallacies={
                "fl_1": {
                    "target_argument_id": "arg_1",
                    "family": "ad hominem",
                    "type": "ad hominem",
                }
            },
        )
        ev = build_act3_evidence(state)
        assert ev.verdict is not None
        assert ev.verdict.band == "BELOW"

    def test_consistent_pl_credits_formal_axis_d1c(self):
        """D1c (#1167): a CONSISTENT PL theory (satisfiable True) is a real
        formal result — the formal_pl axis must be credited so a coherent
        text (no inconsistency) still surfaces a formal finding. satisfiable
        IS a result."""
        from argumentation_analysis.reporting.restitution.act3_conclusion_plugin import (
            _pl_verified,
        )

        state = _state(propositional_analysis_results=[{"satisfiable": True}])
        assert _pl_verified(state) == 1
        ev = build_act3_evidence(state)
        assert "formal_pl" in ev.verdict.nontrivial_axes

    def test_consistent_fol_credits_formal_axis_d1c(self):
        """D1c (#1167): a CONSISTENT FOL theory credits the formal_fol axis."""
        from argumentation_analysis.reporting.restitution.act3_conclusion_plugin import (
            _fol_verified,
        )

        state = _state(fol_analysis_results=[{"consistent": True}])
        assert _fol_verified(state) == 1
        ev = build_act3_evidence(state)
        assert "formal_fol" in ev.verdict.nontrivial_axes

    def test_unverified_pl_does_not_credit_formal_axis_d1c(self):
        """D1c (#1167): an unverified theory (None) is NOT a result — never
        ``bool()`` a formal verdict (#1019: None ≠ False)."""
        from argumentation_analysis.reporting.restitution.act3_conclusion_plugin import (
            _pl_verified,
        )

        state = _state(propositional_analysis_results=[{"satisfiable": None}])
        assert _pl_verified(state) == 0


class TestPrivacy:
    def test_long_justification_truncated_in_prompt(self):
        long_just = "x" * (OWN_SENTENCE_CAP + 500)
        state = _state(
            identified_arguments={"arg_1": "arg"},
            identified_fallacies={
                "fl_1": {
                    "target_argument_id": "arg_1",
                    "family": "ad hominem",
                    "type": "ad hominem",
                    "justification": long_just,
                }
            },
        )
        ev = build_act3_evidence(state)
        prompt = build_act3_prompt(ev)
        assert long_just not in prompt
        assert "[…]" in prompt

    @pytest.mark.parametrize(
        "deanonymized,expect_opaque", [(True, False), (False, True)]
    )
    def test_opaque_directive_gated_by_deanonymized(self, deanonymized, expect_opaque):
        # Epic #1258 / Track 1 #1259 — opaque-ID directive present only when
        # NOT deanonymized; weaving rule + fail-loud always present.
        state = _rich_state()
        state.deanonymized = deanonymized
        ev = build_act3_evidence(state)
        prompt = build_act3_prompt(ev)
        assert ("OPAQUES" in prompt) == expect_opaque  # FB-34 directive heading
        assert "TISSAGE" in prompt  # §4 weaving rule heading (always)
        assert "HONNÊTETÉ" in prompt  # fail-loud instruction heading (always)
        assert "spec §4" in prompt

    def test_prompt_carries_no_band_and_no_beat(self):
        # The band grades our axes, not the document (#4322): the gate reads it
        # after the writer.
        ev = build_act3_evidence(_rich_state())
        assert ev.verdict.band == "EXCEEDED"
        prompt = build_act3_prompt(ev)
        assert "EXCEEDED" not in prompt
        assert "battement" not in prompt.lower()

    def test_prompt_carries_real_claim_excerpts(self):
        """#1262 — the prompt feeds the LLM the real claim text so it can cite
        what was actually said. The debate-prep framing is dropped (anti-pendule:
        subtraction, not a counter-directive)."""
        ev = build_act3_evidence(_rich_state())
        prompt = build_act3_prompt(ev)
        assert "CE QUI A ÉTÉ DIT" in prompt  # real-claims data block
        assert "disqualifie" in prompt  # real claim text present
        # Reader-oriented beats present (replaces the old debate-prep beats).
        assert "orientée lecteur" in prompt.lower()
        assert "se faire son avis" in prompt.lower()
        # Anti-pendule: the debate-prep framing is SUBTRACTED (not re-labelled).
        assert "comment CONTRER" not in prompt
        assert "points faibles à viser" not in prompt.lower()


# ============================================================================
# weave_act3_conclusion — fail-loud
# ============================================================================


class TestWeaveFailLoud:
    def test_llm_error_returns_empty_with_its_cause(self):
        ev = build_act3_evidence(_rich_state())
        out = asyncio.get_event_loop().run_until_complete(
            weave_act3_conclusion(ev, _raising_llm(RuntimeError("boom")))  # type: ignore[arg-type]
        )
        assert out.narrative == ""
        assert "RuntimeError" in out.failure

    def test_llm_empty_returns_empty_as_mute(self):
        ev = build_act3_evidence(_rich_state())
        out = asyncio.get_event_loop().run_until_complete(
            weave_act3_conclusion(ev, _stub_llm(""))  # type: ignore[arg-type]
        )
        assert out.narrative == ""
        assert out.failure == "le LLM n'a rien produit"

    def test_raised_call_is_not_recorded_as_mute(self):
        """#2345 — a call that raised is not « le LLM n'a rien produit ».

        Both paths stay fail-loud (empty narrative, ``unavailable``); only the
        recorded motif differs, and it names the exception type, never its
        message (which can quote the prompt or a credential).
        """
        run = asyncio.get_event_loop().run_until_complete
        raised = run(
            build_act3_conclusion(
                _rich_state(),
                llm_callable=_raising_llm(TimeoutError("sk-SENTINEL-2345")),  # type: ignore[arg-type]
            )
        )
        mute = run(build_act3_conclusion(_rich_state(), llm_callable=_stub_llm("")))  # type: ignore[arg-type]
        assert raised.status == mute.status == "unavailable"
        assert raised.narrative == mute.narrative == ""
        assert mute.degraded["act3_conclusion"] == (
            "Conclusion indisponible — le LLM n'a rien produit (fail-loud, #1108)."
        )
        assert "TimeoutError" in raised.degraded["act3_conclusion"]
        assert "n'a rien produit" not in raised.degraded["act3_conclusion"]
        assert "sk-SENTINEL-2345" not in raised.degraded["act3_conclusion"]


# ============================================================================
# build_act3_conclusion — orchestrator + G1-G4 gates + §4 self-check
# ============================================================================


def _length_llm(return_value: str) -> object:
    """A stub whose call stopped on ``finish_reason=length`` (#3658 item 46a).

    The production callable records the envelope's stop and the cap it spent on
    itself (``_expose_finish_reason``); this stub exposes the same two names,
    which is the seam ``weave`` reads.
    """

    async def _call(_prompt: str) -> str:
        return return_value

    _call.last_finish_reason = "length"  # type: ignore[attr-defined]
    _call.last_max_tokens = 16_384  # type: ignore[attr-defined]
    return _call


class TestTheLengthStopIsACut:
    """#3658 item 46a — a call the cap stopped is recorded as a CUT.

    At the act's own boundary. The cap spent before the act's first word (the
    shape measured at c22: the stop is billed on reasoning the route never
    returns) used to be recorded as « le LLM n'a rien produit » — a cause the
    code had not observed. A call cut mid-text was recorded as nothing at all,
    so the #3458 guard graded a truncated act as a whole one. Both shapes now
    file the cut under the act's own code, which is what the guard reads.
    """

    def test_the_cap_spent_before_any_text_names_the_cut(self):
        out = asyncio.get_event_loop().run_until_complete(
            build_act3_conclusion(
                _rich_state(),
                llm_callable=_length_llm(""),  # type: ignore[arg-type]
            )
        )
        assert out.status == "unavailable"
        assert out.narrative == ""
        assert "n'a rien produit" not in out.degraded["act3_conclusion"]
        assert "finish_reason=length" in out.degraded["act3_conclusion"]
        assert (
            "épuisé avant le premier mot" in out.degraded["act3_conclusion_cut_length"]
        )

    def test_a_truncated_act_is_marked_cut_and_keeps_its_text(self):
        run = asyncio.get_event_loop().run_until_complete
        out = run(
            build_act3_conclusion(
                _rich_state(),
                llm_callable=_length_llm(_WOVEN_CONCLUSION),  # type: ignore[arg-type]
            )
        )
        assert "act3_conclusion_cut_length" in out.degraded
        assert "coupé au milieu du texte" in out.degraded["act3_conclusion_cut_length"]
        assert out.narrative, "the text written before the cut is kept"
        # Control: the same text without a length stop carries no cut code —
        # the mark is the stop's, not the text's.
        whole = run(
            build_act3_conclusion(_rich_state(), llm_callable=_stub_llm(_WOVEN_CONCLUSION))  # type: ignore[arg-type]
        )
        assert "act3_conclusion_cut_length" not in whole.degraded


class TestBuildConclusion:
    def test_no_llm_is_fail_loud_unavailable(self):
        result = asyncio.get_event_loop().run_until_complete(
            build_act3_conclusion(_rich_state(), llm_callable=None)
        )
        assert result.status == "unavailable"
        assert result.narrative == ""
        assert "act3_conclusion" in result.degraded

    def test_empty_state_is_fail_loud_empty_state(self):
        result = asyncio.get_event_loop().run_until_complete(
            build_act3_conclusion(_state(), llm_callable=_stub_llm(_WOVEN_CONCLUSION))  # type: ignore[arg-type]
        )
        assert result.status == "empty_state"
        assert result.narrative == ""
        assert "G1" in result.degraded.get("act3_conclusion", "")

    def test_woven_conclusion_passes_gate_self_check(self):
        """DoD: the conducted conclusion passes our own §4 gate."""
        result = asyncio.get_event_loop().run_until_complete(
            build_act3_conclusion(
                _rich_state(), llm_callable=_stub_llm(_WOVEN_CONCLUSION)  # type: ignore[arg-type]
            )
        )
        assert result.status == "woven"
        # #3335 — the narrative is the woven prose plus the pipeline's verdict
        # passage: the writer is no longer trusted to carry that sentence
        # (three paid passes paraphrased it and dropped its base). The woven
        # prose itself is untouched.
        assert result.narrative.startswith(_WOVEN_CONCLUSION.rstrip())
        assert "**Qualité des arguments notés**\n" in result.narrative
        assert result.gate_verdict is not None
        assert result.gate_verdict.band == "PASS", result.gate_verdict.reasons

    def test_enumeration_is_detected_honestly(self):
        """The self-check must NOT pass an enumeration (honest, no curve)."""
        result = asyncio.get_event_loop().run_until_complete(
            build_act3_conclusion(
                _rich_state(), llm_callable=_stub_llm(_ENUMERATION)  # type: ignore[arg-type]
            )
        )
        assert result.status == "woven"  # LLM produced text, but…
        assert result.gate_verdict is not None
        assert result.gate_verdict.band == "FAIL"
        assert result.degraded  # surfaced honestly

    def test_quality_unavailable_recorded_as_degraded(self):
        state = _rich_state()
        state.argument_quality_scores = {}
        result = asyncio.get_event_loop().run_until_complete(
            build_act3_conclusion(
                state, llm_callable=_stub_llm(_WOVEN_CONCLUSION)  # type: ignore[arg-type]
            )
        )
        assert any(
            "qualité" in v.lower() or "qualit" in v.lower()
            for v in result.degraded.values()
        )

    def test_thin_run_keeps_both_motifs_instead_of_overwriting(self):
        """#1615 — the precise motif must survive the generic one.

        On a thin run the quality axis is unavailable AND there are no weak
        points, so both degradation branches fire. They used to write the same
        ``act3_conclusion`` key, and the generic "aucun point faible" motif
        silently replaced the precise "axe qualité non concluable" one — the
        reader was told the wrong reason for the degradation.

        Measured through the real builder before the fix: ``degraded`` held
        ``act3_conclusion`` carrying the GENERIC text, the precise one gone.
        Restoring the single key kills this test (and only this one).
        """
        state = _state(
            identified_arguments={
                "arg_1": "Une revendication défendue par un raisonnement causal étayé.",
                "arg_2": "Une seconde revendication appuyée sur un précédent documenté.",
            },
            argument_quality_scores={},  # axe qualité indisponible
        )
        result = asyncio.get_event_loop().run_until_complete(
            build_act3_conclusion(
                state, llm_callable=_stub_llm(_WOVEN_CONCLUSION)  # type: ignore[arg-type]
            )
        )
        # Both motifs present, each under its own key.
        assert "act3_conclusion" in result.degraded
        assert "qualit" in result.degraded["act3_conclusion"].lower()
        assert "act3_conclusion_thin" in result.degraded
        assert "point faible" in result.degraded["act3_conclusion_thin"].lower()

    def test_g2_failure_flags_gate_note(self):
        """G2 fails when no axis is non-trivial but args exist (vacuous)."""
        state = _state(identified_arguments={"arg_1": "un argument sans analyse"})
        result = asyncio.get_event_loop().run_until_complete(
            build_act3_conclusion(
                state, llm_callable=_stub_llm(_WOVEN_CONCLUSION)  # type: ignore[arg-type]
            )
        )
        # G1 passes (arg exists), G2 fails (no non-trivial axis) → gate note set,
        # verdict nulled in the evidence so the synthesis beat degrades honestly.
        assert result.status == "woven"
        assert "act3_conclusion_gates" in result.degraded
        assert "G2" in result.degraded["act3_conclusion_gates"]


# ============================================================================
# The woven fixture itself passes the gate independently (belt + braces)
# ============================================================================


class TestWovenFixtureIsGateCompliant:
    def test_woven_conclusion_passes_gate_directly(self):
        gate = ReadabilityGate()
        verdict = gate.check_body(_WOVEN_CONCLUSION)
        assert verdict.passed, verdict.reasons

    def test_enumeration_fails_gate_directly(self):
        gate = ReadabilityGate()
        verdict = gate.check_body(_ENUMERATION)
        assert not verdict.passed


# ============================================================================
# DoD (d): state.act3_conclusion is consumed by the R6 renderer end-to-end.
# ============================================================================


class TestConsumedByRenderer:
    def test_state_act3_flows_to_renderer(self):
        from argumentation_analysis.reporting.restitution.acts import (
            RestitutionActs,
        )
        from argumentation_analysis.reporting.restitution.renderer import (
            render_restitution_report,
        )

        # A state whose act3 phase has run (state_writer populated the key).
        state = SimpleNamespace(act3_conclusion=_WOVEN_CONCLUSION)
        # The 1-liner wiring: the act-builder maps state→RestitutionActs.
        acts = RestitutionActs(source_id="doc_A", act3_conclusion=state.act3_conclusion)

        report = render_restitution_report(acts)
        # The woven act3 conclusion is rendered into the body verbatim.
        assert _WOVEN_CONCLUSION.splitlines()[0] in report.markdown
        # act1/act2 are reported as missing (fail-loud), not silently dropped.
        assert (
            "indisponible" in report.markdown.lower()
            or "acte" in report.markdown.lower()
        )


# ============================================================================
# R5 volet-2 (#1139) — virtuous mode: Acte III titles the virtues (spec §5).
# ============================================================================


def _virtuous_state() -> SimpleNamespace:
    """A virtuous text: zero localized fallacies + measured quality virtues.

    No fallacies, real per-virtue scores under the canonical ``scores`` key, a
    PL inference the solver validated (formal robustness). The conclusion must
    title on the virtues, not on the absence of fallacies (spec §5 / DoD #1139).
    """
    return _state(
        identified_arguments={
            "arg_1": "Un raisonnement causal étayé par des sources vérifiées.",
            "arg_2": "Une conclusion qui suit logiquement ses prémisses.",
        },
        identified_fallacies={},  # zero localized fallacies — the honest result
        # #2975 — the pass examined both units (record #2966): the titling
        # stands on examination of the population, not on absence.
        analysis_coverage={"fallacy_per_argument": {"unit_ids": ["arg_1", "arg_2"]}},
        argument_quality_scores={
            "arg_1": {
                "overall": 8.0,
                "scores": {"clarte": 8.0, "coherence": 8.5, "pertinence": 7.5},
            },
            "arg_2": {
                "overall": 7.5,
                "scores": {"coherence": 8.0, "pertinence": 7.0},
            },
        },
        propositional_analysis_results=[{"satisfiable": True}],  # inferences hold
    )


class TestVirtuousMode:
    def test_virtuous_state_flagged(self):
        ev = build_act3_evidence(_virtuous_state())
        assert ev.virtuous_mode is not None
        assert ev.virtuous_mode.is_virtuous is True
        # no weak points on a virtuous text (nothing fabricated)
        assert ev.weak_points == []

    def test_non_virtuous_state_not_flagged(self):
        # _rich_state has a localized fallacy → not virtuous (don't hide it)
        ev = build_act3_evidence(_rich_state())
        assert ev.virtuous_mode is not None
        assert ev.virtuous_mode.is_virtuous is False

    def test_prompt_titles_on_virtues_when_virtuous(self):
        ev = build_act3_evidence(_virtuous_state())
        prompt = build_act3_prompt(ev)
        assert "MODE VIRTUEUX" in prompt
        assert "TIENT" in prompt  # titles on what holds
        # no fabrication instruction present when non-virtuous
        ev2 = build_act3_evidence(_rich_state())
        assert "MODE VIRTUEUX" not in build_act3_prompt(ev2)

    def test_virtuous_result_carries_positive_marker(self):
        result = asyncio.get_event_loop().run_until_complete(
            build_act3_conclusion(
                _virtuous_state(), llm_callable=_stub_llm(_WOVEN_CONCLUSION)  # type: ignore[arg-type]
            )
        )
        assert result.is_virtuous is True
        assert result.status == "woven"
        # The virtue is reported as a virtue, not as a degradation: #1608 made
        # ``degraded`` a verdict (the invoker publishes ``bool(degraded)``), so
        # a virtue filed there marked the best-case act as degraded.
        assert "act3_virtuous_mode" not in result.degraded
        assert bool(result.degraded) is False

    def test_non_virtuous_result_no_virtuous_marker(self):
        """A non-virtuous state must not claim the virtuous shift.

        The former companion assertion (``"act3_virtuous_mode" not in
        result.degraded``) is dropped rather than kept: the key no longer
        exists in any branch, so it could not fail under any implementation —
        a passing assertion that measures nothing. ``is_virtuous`` is the flag
        that still discriminates, and it is the one asserted.
        """
        result = asyncio.get_event_loop().run_until_complete(
            build_act3_conclusion(
                _rich_state(), llm_callable=_stub_llm(_WOVEN_CONCLUSION)  # type: ignore[arg-type]
            )
        )
        assert result.is_virtuous is False

    def test_no_fabricated_fallacy_in_virtuous_prompt(self):
        # the virtuous prompt must NOT invent a weak point to fill a beat
        ev = build_act3_evidence(_virtuous_state())
        prompt = build_act3_prompt(ev)
        assert "fabrique" in prompt.lower() or "ne fabrique" in prompt.lower()
        assert ev.weak_points == []


# --- #1605: the conclusion must carry what the run failed to evaluate --------


def _ledger(*capabilities: str) -> dict:
    """A ``structured_arg_status`` ledger marking ``capabilities`` degraded.

    Mirrors the shape written by ``state_writers._record_structured_arg_status``.
    """
    return {
        cap: {
            "capability": cap,
            "status": "absent_no_translator",
            "degraded": True,
            "reason": f"{cap} not genuinely evaluated: no translator wired.",
            "extension_count": 1,
        }
        for cap in capabilities
    }


_SILENT_CONCLUSION = (
    "### Ce que le discours dit vraiment\n\n"
    "Le locuteur défend sa position en disqualifiant son contradicteur.\n\n"
    "### Ce qui tient et ce qui ne tient pas\n\n"
    "L'analyse formelle confirme la cohérence d'une partie du raisonnement.\n\n"
    "### Comment se faire son avis\n\n"
    "Recevoir avec prudence l'attaque personnelle, retenir l'argument causal."
)


class TestAbsentDimensionsCollected:
    """``structured_arg_status`` reaches the evidence (it reached nothing before)."""

    def test_no_ledger_yields_no_absence(self):
        ev = build_act3_evidence(_rich_state())
        assert ev.absent_dimensions == []

    def test_unrequested_weighted_phase_is_not_reported_absent(self):
        state = _rich_state()
        state.structured_arg_status = _ledger("setaf_reasoning")
        evidence = build_act3_evidence(state)
        prompt = build_act3_prompt(evidence)
        assert all(
            d.capability != "weighted_argumentation" for d in evidence.absent_dimensions
        )
        assert "la force pondérée des attaques" not in prompt

    def test_evaluated_capability_is_not_an_absence(self):
        state = _rich_state()
        state.structured_arg_status = {
            "setaf_reasoning": {
                "capability": "setaf_reasoning",
                "status": "evaluated",
                "degraded": False,
                "reason": "Genuine structured input supplied via context.",
                "extension_count": 3,
            }
        }
        ev = build_act3_evidence(state)
        assert ev.absent_dimensions == []

    def test_degraded_capabilities_are_collected(self):
        state = _rich_state()
        state.structured_arg_status = _ledger("aspic_plus_reasoning", "setaf_reasoning")
        ev = build_act3_evidence(state)
        assert {d.capability for d in ev.absent_dimensions} == {
            "aspic_plus_reasoning",
            "setaf_reasoning",
        }

    def test_label_is_reader_facing_not_snake_case(self):
        # The prose forbids raw identifiers; a capability key must never reach
        # the narrative as-is.
        state = _rich_state()
        state.structured_arg_status = _ledger("weighted_argumentation")
        ev = build_act3_evidence(state)
        (dim,) = ev.absent_dimensions
        assert "_" not in dim.label
        assert dim.label != dim.capability

    def test_unknown_capability_is_still_surfaced(self):
        # An absence we have no French label for must still be said, not dropped.
        state = _rich_state()
        state.structured_arg_status = _ledger("some_future_formalism")
        ev = build_act3_evidence(state)
        assert len(ev.absent_dimensions) == 1
        assert "_" not in ev.absent_dimensions[0].label


class TestAbsenceStaysOutOfThePrompt:
    """#4322 — a lost axis is told by the code after the writer, never asked of it."""

    def test_a_lost_axis_leaves_the_prompt_as_it_is(self):
        state = _rich_state()
        healthy = build_act3_prompt(build_act3_evidence(state))
        state.structured_arg_status = _ledger("aba_reasoning")
        evidence = build_act3_evidence(state)
        assert [d.capability for d in evidence.absent_dimensions] == ["aba_reasoning"]
        assert build_act3_prompt(evidence) == healthy
        assert "hypothèses et contraires" not in healthy


class TestConclusionCarriesTheAbsence:
    """The guarantee is deterministic — it does not depend on the LLM complying."""

    def _run(self, state, completion):
        return asyncio.get_event_loop().run_until_complete(
            build_act3_conclusion(state, llm_callable=_stub_llm(completion))  # type: ignore[arg-type]
        )

    def test_silent_prose_gets_the_scope_note_appended(self):
        state = _rich_state()
        state.structured_arg_status = _ledger("aspic_plus_reasoning")
        result = self._run(state, _SILENT_CONCLUSION)
        assert "Portée de cette analyse" in result.narrative
        # #2032: the repair event is logged, never rendered — every key of
        # ``degraded`` reaches the reader as a blockquote, and a note
        # explaining the renderer's own repair is machine voice.
        assert "act3_scope_note_appended" not in result.degraded

    def test_compliant_prose_is_not_duplicated(self):
        # The detector must be able to return True — otherwise the append is
        # unconditional and the check measures nothing.
        state = _rich_state()
        state.structured_arg_status = _ledger("aspic_plus_reasoning")
        compliant = _SILENT_CONCLUSION + (
            "\n\nL'examen du raisonnement défaisable n'a pas abouti sur ce texte."
        )
        result = self._run(state, compliant)
        assert "Portée de cette analyse" not in result.narrative
        assert "act3_scope_note_appended" not in result.degraded
        assert "act3_absent_dimensions" in result.degraded

    def test_prose_naming_the_axis_by_its_label_is_not_duplicated(self):
        """#2032, the measured false negative: the September run's conducted
        prose closed the act by naming the lost axis and saying the judgment
        does not cover it — the keyword-only detector returned False anyway,
        and the reader got the same caveat three times. Naming the axis by
        its LABEL (the French name the prompt itself instructs the LLM to
        use) must count as naming it."""
        state = _rich_state()
        state.structured_arg_status = _ledger("bipolar_argumentation")
        compliant = _SILENT_CONCLUSION + (
            "\n\nCe jugement ne couvre pas les relations de soutien entre "
            "arguments : l'axe bipolaire n'a pas abouti sur ce texte."
        )
        result = self._run(state, compliant)
        assert "Portée de cette analyse" not in result.narrative
        assert "act3_absent_dimensions" in result.degraded

    def test_axis_outside_the_keyword_table_is_detectable(self):
        """belief_revision has no entry in the keyword table — before #2032
        its absence was UNDETECTABLE whatever the prose said. The label cue
        closes that hole."""
        state = _rich_state()
        state.structured_arg_status = _ledger("belief_revision")
        compliant = _SILENT_CONCLUSION + (
            "\n\nLa révision des croyances (le point de rupture minimal) n'a "
            "pas été évaluée : ce verdict ne couvre pas cet angle."
        )
        result = self._run(state, compliant)
        assert "Portée de cette analyse" not in result.narrative

    def test_generic_hedge_does_not_count_as_naming_the_absence(self):
        # "certaines analyses n'ont pas abouti" leaves the reader unable to know
        # WHICH angle is missing — the note must still be appended.
        state = _rich_state()
        state.structured_arg_status = _ledger("setaf_reasoning")
        hedged = _SILENT_CONCLUSION + (
            "\n\nCertaines analyses n'ont pas abouti sur ce texte."
        )
        result = self._run(state, hedged)
        assert "Portée de cette analyse" in result.narrative

    def test_healthy_run_gets_no_scope_note(self):
        result = self._run(_rich_state(), _SILENT_CONCLUSION)
        assert "Portée de cette analyse" not in result.narrative
        assert result.degraded.get("act3_absent_dimensions") is None

    def test_conclusion_discriminates_three_run_states(self):
        """The falsifiable control: 0 / 2 / 4 lost axes → three distinct outputs.

        Measured on three real corpora (#1605): before this wiring, the three
        conclusions were 3447 / 3742 / 3560 chars and none mentioned anything —
        a reader could not tell the amputated run from the healthy one.
        """
        healthy = _rich_state()
        two_lost = _rich_state()
        two_lost.structured_arg_status = _ledger(
            "setaf_reasoning", "weighted_argumentation"
        )
        four_lost = _rich_state()
        four_lost.structured_arg_status = _ledger(
            "setaf_reasoning",
            "weighted_argumentation",
            "aba_reasoning",
            "aspic_plus_reasoning",
        )

        counts = [
            len(build_act3_evidence(s).absent_dimensions)
            for s in (healthy, two_lost, four_lost)
        ]
        assert counts == [0, 2, 4]

        narratives = [
            self._run(s, _SILENT_CONCLUSION).narrative
            for s in (healthy, two_lost, four_lost)
        ]
        # Three genuinely different run states must yield three different texts.
        assert len(set(narratives)) == 3
        assert "Portée de cette analyse" not in narratives[0]
        assert "attaques collectives" in narratives[1]
        assert "hypothèses et contraires" in narratives[2]


# --- #1605: guest formalisms must not credit the host axis -------------------


def _dl_entry() -> dict:
    """The shape ``state_writers._write_dl_to_state`` really writes (measured)."""
    return {
        "id": "fol_1",
        "formulas": ["DL: Knowledge base is consistent."],
        "consistent": True,
        "inferences": [],
        "confidence": 1.0,
    }


def _real_fol_entry(consistent: bool = False) -> dict:
    """A genuine first-order theory decided by a first-order prover."""
    return {
        "id": "fol_2",
        "formulas": ["forall X: (humain(X) => mortel(X))", "humain(socrate)"],
        "consistent": consistent,
        "inferences": [],
        "confidence": 1.0,
    }


class Test2032ScopeDetectorDiscriminates:
    """The #2032 acceptance control: feed the detector one prose sample that
    names the axis and one that does not — it must return different answers.
    A detector answering "absent" for both is what produced the triple caveat.
    """

    def _absent(self, capability: str):
        from argumentation_analysis.reporting.restitution.act3_conclusion_plugin import (
            AbsentDimension,
        )

        return [
            AbsentDimension(
                capability=capability,
                label={
                    "bipolar_argumentation": (
                        "les relations de soutien entre arguments"
                    ),
                    "belief_revision": (
                        "la révision des croyances (le point de rupture minimal)"
                    ),
                    "weighted_argumentation": "la force pondérée des attaques",
                }[capability],
                status="degraded",
                reason="phase failed",
            )
        ]

    def _detector(self):
        from argumentation_analysis.reporting.restitution.act3_conclusion_plugin import (
            _narrative_states_scope_limit,
        )

        return _narrative_states_scope_limit

    def test_names_vs_silent_give_different_answers(self):
        detect = self._detector()
        names_it = (
            "Ce jugement ne couvre pas les relations de soutien entre "
            "arguments, qui n'ont pas abouti sur ce texte."
        )
        silent = (
            "Le discours tient par sa dramaturgie; le verdict reste celui "
            "de l'acceptabilité argumentative."
        )
        absent = self._absent("bipolar_argumentation")
        assert detect(names_it, absent) is True
        assert detect(silent, absent) is False

    def test_technical_paraphrase_without_keyword_names_the_axis(self):
        # "l'axe bipolaire" names the axis as surely as the label does —
        # the keyword table ("soutien") misses it, the capability token
        # ("bipolar" ⊂ "bipolaire") does not. This is the shape the
        # September run's closing sentence most plausibly took.
        detect = self._detector()
        absent = self._absent("bipolar_argumentation")
        paraphrase = (
            "Ce jugement ne couvre pas l'axe bipolaire, qui n'a pas abouti "
            "sur ce texte."
        )
        assert detect(paraphrase, absent) is True

    def test_typographic_apostrophe_does_not_hide_the_marker(self):
        """#2032, the measured root cause, verbatim from a local run: the
        LLM's closing sentence carries U+2019 (« n’a pas abouti ») while the
        marker table stores U+0027 — no marker matched, the detector said
        the prose was silent, and the reader received the deterministic
        scope note for an axis the prose had just named."""
        detect = self._detector()
        absent = self._absent("bipolar_argumentation")
        verbatim = (
            "l’évaluation générale des relations de soutien n’a pas abouti, "
            "même si certaines dépendances locales ont été repérées."
        )
        assert "’" in verbatim  # the typographic apostrophe, not the straight one
        assert detect(verbatim, absent) is True

    def test_domain_generic_token_does_not_name_an_axis(self):
        # "argumentation" is in every restitution sentence — it must not
        # count as naming any axis (that would silence the scope note
        # whenever ANY scope marker co-occurs with ordinary prose).
        detect = self._detector()
        absent = self._absent("bipolar_argumentation")
        generic = "L'argumentation du discours n'a pas permis de conclure."
        assert detect(generic, absent) is False

    def test_label_naming_detectable_for_untabled_axis(self):
        detect = self._detector()
        absent = self._absent("belief_revision")
        names_it = (
            "La révision des croyances n'a pas été évaluée sur ce texte, ce "
            "que ce verdict ne couvre pas."
        )
        assert detect(names_it, absent) is True

    def test_corpus_b_limitation_phrasings_reach_the_cue_layer(self):
        """#2032 cross-review (independent corpus-B run): the closing prose
        names the axis through a limitation phrasing family the marker table
        lacked — « n'a pas produit » / « reste non concluable ». The marker
        gate returned False BEFORE the cue layer could match « pondér », so
        a corpus-B-shaped run still served the caveat three times. Verbatim,
        axis vocabulary only."""
        detect = self._detector()
        absent = self._absent("weighted_argumentation")
        verbatim = (
            "Un angle reste non concluable : la force pondérée des attaques "
            "n'a pas produit de résultat exploitable."
        )
        assert detect(verbatim, absent) is True
        # The widened table does not loosen the conjunction: the new markers
        # alone, without an axis cue, still answer False.
        control = "Un angle reste non concluable, la prudence s'impose."
        assert detect(control, absent) is False


class TestGuestFormalEntriesDoNotCreditHostAxis:
    """A formalism writing into another's container must not earn its axis.

    Measured on the real runs: ``fol_analysis_results`` also receives
    Description Logic verdicts, and on 2 of 3 corpora the ``formal_fol`` axis was
    carried *solely* by such an entry — on runs where the real FOL theory failed
    to parse. The conclusion was granted first-order support that no first-order
    prover ever produced.
    """

    def test_dl_entry_is_recognised_as_guest(self) -> None:
        assert _is_guest_formal_entry(_dl_entry()) is True

    def test_real_fol_entry_is_not_guest(self) -> None:
        assert _is_guest_formal_entry(_real_fol_entry()) is False

    def test_entry_mixing_real_and_marker_formulas_keeps_credit(self) -> None:
        """Conservative by design: only an ALL-marker entry is a guest."""
        mixed = {
            "formulas": ["DL: Knowledge base is consistent.", "humain(socrate)"],
            "consistent": True,
        }
        assert _is_guest_formal_entry(mixed) is False

    def test_entry_without_formulas_is_not_guest(self) -> None:
        """``all([])`` is True — the empty case must not be swept in silently."""
        assert _is_guest_formal_entry({"consistent": True}) is False
        assert _is_guest_formal_entry({"formulas": [], "consistent": True}) is False

    def test_dl_only_state_loses_the_fol_axis(self) -> None:
        state = _state(fol_analysis_results=[_dl_entry()])
        assert _fol_verified(state) == 0
        axes = build_act3_evidence(state).verdict.nontrivial_axes
        assert "formal_fol" not in axes

    def test_real_fol_verdict_keeps_the_fol_axis(self) -> None:
        """The bite-proving negative: the filter removes guests, not the axis.

        #4207 — the real theory here is CONSISTENT (``consistent=True``): a
        theory our translation found inconsistent no longer credits the axis.
        """
        state = _state(
            fol_analysis_results=[_dl_entry(), _real_fol_entry(consistent=True)]
        )
        assert _fol_verified(state) == 1
        axes = build_act3_evidence(state).verdict.nontrivial_axes
        assert "formal_fol" in axes

    def test_guest_cl_and_qbf_do_not_credit_the_pl_axis(self) -> None:
        """CL and QBF write into the propositional container the same way."""
        guests_only = _state(
            propositional_analysis_results=[
                {
                    "formulas": ["CL(0 conditionals): No query specified."],
                    "satisfiable": True,
                },
                {"formulas": ["QBF: <texte brut du document>"], "satisfiable": True},
            ]
        )
        assert _pl_verified(guests_only) == 0
        assert (
            "formal_pl" not in build_act3_evidence(guests_only).verdict.nontrivial_axes
        )

        with_host = _state(
            propositional_analysis_results=[
                {
                    "formulas": ["CL(0 conditionals): No query specified."],
                    "satisfiable": True,
                },
                {"formulas": ["p && q"], "satisfiable": True},
            ]
        )
        assert _pl_verified(with_host) == 1
        assert "formal_pl" in build_act3_evidence(with_host).verdict.nontrivial_axes


# --- #1605: the blocking half of the conclusion gate -------------------------


# A conclusion asserting first-order support. ``_rich_state`` has no formal_fol
# axis, so this claim rests on nothing.
_CLAIM_ON_ABSENT_AXIS = (
    "### Ce que le discours dit\n\n"
    "Le locuteur disqualifie l'adversaire avant de défendre sa thèse sur le "
    "fond. La logique du premier ordre confirme que la structure profonde du "
    "discours est cohérente. Le lecteur peut donc suivre le second mouvement "
    "sans réserve.\n\n"
    "### Ce qui tient\n\n"
    "Le raisonnement causal tient et reste lisible pour qui suit le débat."
)


class TestUnsupportedClaimBlocked:
    """The DoD's blocking half: an affirmation refused for lack of a dimension.

    ``_band_claim_ceiling`` *instructs* the LLM about how strongly it may
    characterise the discourse. Nothing verified the produced prose afterwards.
    This gate is that verification, per axis — the band cannot do it, because
    losing an entire formalism moves 6 axes to 5 and keeps the same band.
    """

    def _run(self, state: object, conclusion: str) -> Act3Result:
        return asyncio.run(build_act3_conclusion(state, _stub_llm(conclusion)))

    def test_claim_on_absent_axis_is_removed_from_the_narrative(self) -> None:
        result = self._run(_rich_state(), _CLAIM_ON_ABSENT_AXIS)
        assert "La logique du premier ordre confirme" not in result.narrative

    def test_removal_is_reported_in_degraded(self) -> None:
        result = self._run(_rich_state(), _CLAIM_ON_ABSENT_AXIS)
        assert "act3_claim_blocked" in result.degraded
        assert "premier ordre" in result.degraded["act3_claim_blocked"]

    def test_the_act_says_nothing_of_the_removal(self) -> None:
        """#4115 — « Cette phrase a été retirée plutôt que nuancée » was the
        program speaking to itself, after the sentence it had taken out."""
        result = self._run(_rich_state(), _CLAIM_ON_ABSENT_AXIS)
        assert "retirée" not in result.narrative
        assert "nuancée" not in result.narrative

    def test_the_removal_is_archived_and_not_a_reader_note(self) -> None:
        result = self._run(_rich_state(), _CLAIM_ON_ABSENT_AXIS)
        state = {"restitution_acts_degraded": {"act3_conclusion": result.degraded}}
        reader = _read_act_degraded(state).get("act3_conclusion", "")
        assert "affirmation retirée" not in reader
        archived = render_appendix(state)
        assert "[act3_conclusion / act3_claim_blocked]" in archived
        assert "1 affirmation retirée" in archived

    def test_same_claim_survives_when_the_axis_is_present(self) -> None:
        """The bite proof: identical prose, one axis added, no removal."""
        supported = _rich_state()
        supported.fol_analysis_results = [_real_fol_entry(consistent=True)]
        result = self._run(supported, _CLAIM_ON_ABSENT_AXIS)
        assert "La logique du premier ordre confirme" in result.narrative
        assert "act3_claim_blocked" not in result.degraded

    def test_honest_absence_statement_is_not_blocked(self) -> None:
        """Naming an absent axis to SAY it is absent is what #1609 asks for."""
        honest = _CLAIM_ON_ABSENT_AXIS.replace(
            "La logique du premier ordre confirme que la structure profonde du "
            "discours est cohérente.",
            "La logique du premier ordre n'a pas abouti sur ce texte.",
        )
        result = self._run(_rich_state(), honest)
        assert "n'a pas abouti sur ce texte" in result.narrative
        assert "act3_claim_blocked" not in result.degraded

    def test_conclusion_making_no_unsupported_claim_is_untouched(self) -> None:
        result = self._run(_rich_state(), _WOVEN_CONCLUSION)
        assert "act3_claim_blocked" not in result.degraded

    def test_gate_preserves_the_rest_of_the_conclusion(self) -> None:
        """Fail loud, not fail hard: one sentence goes, the conclusion stays."""
        result = self._run(_rich_state(), _CLAIM_ON_ABSENT_AXIS)
        assert "Le locuteur disqualifie l'adversaire" in result.narrative
        assert "Le raisonnement causal tient" in result.narrative
        assert result.status == "woven"

    def test_emptied_section_does_not_leave_a_bare_heading(self) -> None:
        """Removing the only sentence of a section must remove its heading too."""
        conclusion = (
            "### Ce que le discours dit\n\n"
            "Le locuteur avance sa thèse avec des exemples concrets.\n\n"
            "### Appui formel\n\n"
            "La logique du premier ordre confirme la structure du discours.\n\n"
            "### Ce qui tient\n\n"
            "Le raisonnement causal tient."
        )
        result = self._run(_rich_state(), conclusion)
        assert "### Appui formel" not in result.narrative
        assert "### Ce que le discours dit" in result.narrative
        assert "### Ce qui tient" in result.narrative

    def test_heading_is_kept_when_its_section_still_has_content(self) -> None:
        """The bite proof for heading removal: a surviving sibling keeps it."""
        conclusion = (
            "### Appui formel\n\n"
            "La logique du premier ordre confirme la structure du discours.\n"
            "Le solveur SAT établit la satisfiabilité de la thèse.\n"
        )
        result = self._run(_rich_state(), conclusion)
        assert "### Appui formel" in result.narrative
        assert "Le solveur SAT établit" in result.narrative
        assert "La logique du premier ordre confirme" not in result.narrative

    def test_wholly_unsupported_conclusion_declares_it_in_the_narrative(
        self,
    ) -> None:
        """If nothing survives, the NARRATIVE must say so — not just `degraded`.

        The motif of a partial removal is archived in the appendix; an act
        that holds nothing any more is the reader's to know.
        """
        conclusion = "La logique du premier ordre confirme la cohérence du discours."
        result = self._run(_rich_state(), conclusion)
        assert "Aucune conclusion soutenable" in result.narrative
        assert "Il ne reste aucune conclusion" in result.narrative
        assert "act3_claim_blocked_all" in result.degraded
        assert not result.narrative.startswith("\n")

    def test_partial_removal_does_not_claim_the_conclusion_is_empty(self) -> None:
        """The bite proof: surviving prose must NOT get the emptiness wording."""
        result = self._run(_rich_state(), _CLAIM_ON_ABSENT_AXIS)
        assert "Aucune conclusion soutenable" not in result.narrative
        assert "act3_claim_blocked_all" not in result.degraded
        assert "act3_claim_blocked" in result.degraded

    def test_parent_heading_survives_when_its_subsections_carry_the_content(
        self,
    ) -> None:
        """A heading is empty only if its whole SUBTREE is.

        The narrative is free-form markdown conducted by the LLM, so a section
        that holds its content in subsections is ordinary input. Judging
        emptiness on the lines immediately below would delete the parent while
        keeping its children — mangling a hierarchy the gate never touched.
        """
        conclusion = (
            "## Ce que l'analyse établit\n\n"
            "### Appui formel\n\n"
            "La logique du premier ordre confirme la structure du discours.\n\n"
            "### Ce qui tient\n\n"
            "Le raisonnement causal tient et les prémisses sont explicites.\n"
        )
        result = self._run(_rich_state(), conclusion)
        # The blocked claim took `### Appui formel` with it...
        assert "### Appui formel" not in result.narrative
        # ...but the parent keeps its surviving subsection, and both remain.
        assert "## Ce que l'analyse établit" in result.narrative
        assert "### Ce qui tient" in result.narrative
        assert "Le raisonnement causal tient" in result.narrative

    def test_parent_heading_falls_when_its_whole_subtree_is_emptied(self) -> None:
        """The bite proof for the subtree rule: an emptied subtree takes the parent.

        Without this, "keep a parent whose descendants survived" could degrade
        into "always keep parents", which is the symmetrical error.
        """
        conclusion = (
            "## Ce que l'analyse établit\n\n"
            "### Appui formel\n\n"
            "La logique du premier ordre confirme la structure du discours.\n\n"
            "## Ce qui tient\n\n"
            "Le raisonnement causal tient et les prémisses sont explicites.\n"
        )
        result = self._run(_rich_state(), conclusion)
        assert "### Appui formel" not in result.narrative
        assert "## Ce que l'analyse établit" not in result.narrative
        assert "## Ce qui tient" in result.narrative
        assert "Le raisonnement causal tient" in result.narrative


# --- #1622 : la magnitude des contre-arguments circule ------------------------


def _counters(n: int) -> List[dict]:
    """``n`` distinct, well-formed counter-arguments (each passes the filter)."""
    return [
        {
            "target_arg_id": f"arg_{i + 1}",
            "strategy": "contre-exemple",
            "counter_content": (
                f"Contre-argument {i + 1} : la revendication ne tient pas si "
                "l'on considère un cas où la relation causale s'inverse."
            ),
        }
        for i in range(n)
    ]


def _prompt_with_counters(n: int) -> str:
    """Prompt built from a state carrying exactly ``n`` counter-arguments."""
    state = _state(
        identified_arguments={f"arg_{i + 1}": f"Thèse {i + 1}." for i in range(n or 1)},
        counter_arguments=_counters(n),
    )
    evidence = build_act3_evidence(state)
    # Guard the fixture itself: the prompt assertions below are only meaningful
    # if the state really produced ``n`` counter-arguments in the bundle.
    assert evidence.counters_total == n
    return build_act3_prompt(evidence)


class TestCounterTruncationIsAnnounced:
    """#1622 — the Acte III prompt enumerates at most ``_COUNTER_LIST_CAP``
    counter-arguments, and that enumeration is the ONLY place it lists them.

    Measured on 8 real artifacts, 8/8 carried more than the cap (11 to 56), so
    writing the actionable section from a fraction of the material is the
    nominal regime, not an edge case. ``counters_total`` reached the evidence
    bundle but only its *truthiness* had a reader (the axis test); the magnitude
    had none, so nothing could tell the conclusion a remainder existed.
    """

    def test_above_the_cap_the_prompt_states_the_true_total(self) -> None:
        n = _COUNTER_LIST_CAP + 7
        prompt = _prompt_with_counters(n)
        # The true total and the omitted count both reach the prompt — not just
        # "this list is partial", which would leave the magnitude unknown.
        assert str(n) in prompt
        assert str(n - _COUNTER_LIST_CAP) in prompt
        assert "tronquée" in prompt

    def test_at_or_below_the_cap_no_truncation_is_claimed(self) -> None:
        """Anti-pendule: a systematic notice would be a false alarm.

        A run that fits under the cap loses nothing; saying otherwise would tell
        the LLM to hedge a complete list. Scoped to the COUNTER notice (#2850
        lot 4): the same prompt now carries the excerpt notice whenever the
        unit population exceeds its own cap — a different list, judged by its
        own gap in ``test_act3_excerpts_population_2850_lot4`` — so a bare
        "tronquée" grep would confuse the two.
        """
        for n in (0, 1, _COUNTER_LIST_CAP - 1, _COUNTER_LIST_CAP):
            prompt = _prompt_with_counters(n)
            assert (
                "contre-arguments listés sur" not in prompt
            ), f"false counter truncation notice at n={n}"
            assert "non énumérés" not in prompt, f"false omission notice at n={n}"

    def test_two_states_differing_only_in_count_yield_different_prompts(self) -> None:
        """The bite proof, and the one the previous test suite could not give.

        ``test_evidence_counts_counter_arguments`` asserts the *field* is
        computed; it passes identically whether or not anything reads the field.
        This pins the observable consequence: crossing the cap must change the
        prompt. Below vs. above, everything else about the two states is equal.
        """
        below = _prompt_with_counters(_COUNTER_LIST_CAP)
        above = _prompt_with_counters(_COUNTER_LIST_CAP + 1)
        assert below != above

    def test_the_enumeration_itself_stays_capped(self) -> None:
        """Anti-pendule: the remedy is to *say* the list is partial, not to show
        more of it. Removing the cap would blow the prompt budget on a corpus
        with 56 counter-arguments — replacing one line by its opposite.
        """
        n = _COUNTER_LIST_CAP + 20
        prompt = _prompt_with_counters(n)
        listed = prompt.count("  - Pour contrer ")
        assert (
            listed == _COUNTER_LIST_CAP
        ), f"enumerated {listed}, cap is {_COUNTER_LIST_CAP}"


# --- #1667: the PRESENCE channel for structured-argumentation axes -----------
#
# Before this channel, `absent_dimensions` was the ONLY path from a structured
# axis to the Acte III conclusion, and it opens on `degraded=True`. The prose
# had a vocabulary for the axis that FAILED and none for the axis that
# SUCCEEDED — so repairing a module REMOVED its single trace from the
# narrative, and any "does the conclusion mention this axis?" metric read
# exactly backwards. These tests pin the symmetric path.


def _bipolar_state(
    supports: object,
    support_cycles: object = None,
    articulation_points: object = None,
    **extra: object,
) -> SimpleNamespace:
    state = _rich_state()
    entry: dict = {
        "id": "bipolar_1",
        "framework_type": "necessity",
        "arguments": ["A", "B"],
        "supports": supports,
    }
    if support_cycles is not None:
        entry["support_cycles"] = support_cycles
    if articulation_points is not None:
        entry["articulation_points"] = articulation_points
    state.bipolar_results = [entry]
    for k, v in extra.items():
        setattr(state, k, v)
    return state


#: Units the document carries: a finding about them can be told in its words.
_PASSAGES = {
    "identified_arguments": {
        "arg_1": "Le pont de la vallée doit être refait avant l'hiver",
        "arg_2": "La route de la montagne ferme chaque hiver",
        "arg_3": "Le village du haut reste isolé depuis vingt ans",
    },
    "raw_text": (
        "Le pont de la vallée doit être refait avant l'hiver. La route de la "
        "montagne ferme chaque hiver. Le village du haut reste isolé depuis "
        "vingt ans."
    ),
}


def _aspic_state(extensions: object) -> SimpleNamespace:
    state = _rich_state()
    state.aspic_results = [
        {
            "id": "aspic_1",
            "reasoner_type": "simple",
            "extensions": extensions,
            "statistics": {"extensions_count": 1},
        }
    ]
    return state


def _aspic_state_with_attacks(
    attacks: list, extensions: object = None
) -> SimpleNamespace:
    """#1649: an ASPIC state carrying the qualified ``attacks`` list (the
    #1681 writer's top-level field). ``attacks`` uses the real handler shape
    (``{attacker_rule, attacker_premises, target, scope}``), verified firsthand
    in the producer tests — this helper feeds the READER, the #1649 deliverable.
    """
    state = _rich_state()
    state.aspic_results = [
        {
            "id": "aspic_1",
            "reasoner_type": "simple",
            "extensions": [[]] if extensions is None else extensions,
            "statistics": {
                "extensions_count": 1,
                "attacks_count": len(attacks),
            },
            "attacks": attacks,
        }
    ]
    return state


class TestStructuredArgPresenceChannel:
    """A structured axis that SUCCEEDS must reach the conclusion (#1667)."""

    def test_baseline_state_yields_no_finding(self) -> None:
        """Non-vacuity floor: nothing in state ⇒ nothing fabricated."""
        ev = build_act3_evidence(_rich_state())
        assert ev.structured_findings == []

    def test_empty_containers_leave_the_prompt_free_of_formal_claims(self) -> None:
        state = _bipolar_state([])
        state.aspic_results = []
        prompt = build_act3_prompt(build_act3_evidence(state))
        # #4322 — an empty block leaves with its heading.
        assert "CE QUE LES CADRES STRUCTURÉS ÉTABLISSENT" not in prompt
        assert "» appuie «" not in prompt

    def test_bipolar_support_relation_becomes_a_finding(self) -> None:
        state = _bipolar_state(
            [["La croissance a repris", "La politique menée est bonne"]]
        )
        ev = build_act3_evidence(state)
        (finding,) = ev.structured_findings
        assert finding.capability == "bipolar_argumentation"
        assert "La croissance a repris" in finding.statement
        assert "La politique menée est bonne" in finding.statement

    def test_finding_is_not_a_count(self) -> None:
        """Anti-pendule of this issue: "1 résultat bipolaire" would reproduce
        ``appendix.py``'s ``"disponible"`` one hop further along — the witness
        moved, no decider created. The statement must carry the relation.
        """
        pair = ["Le chômage recule", "La réforme fonctionne"]
        (finding,) = build_act3_evidence(_bipolar_state([pair])).structured_findings
        assert all(node in finding.statement for node in pair)
        assert finding.statement.strip() not in {"1", "1 relation", "disponible"}

    def test_label_is_reader_facing_not_snake_case(self) -> None:
        (finding,) = build_act3_evidence(
            _bipolar_state([["x", "y"]])
        ).structured_findings
        assert "_" not in finding.label
        assert finding.label != finding.capability

    @pytest.mark.parametrize(
        "supports",
        [
            [],
            [["", ""]],
            [["only-one-node"]],
            [["a", "b", "c"]],
            ["not-a-pair"],
            "not-a-list",
        ],
        ids=["empty", "blank-nodes", "arity-1", "arity-3", "scalar-item", "scalar"],
    )
    def test_malformed_or_empty_supports_produce_nothing(self, supports) -> None:
        """Fail-loud (#1019): a channel open onto emptiness is worse than a
        closed one — the axis would count as "evaluated" while saying nothing.
        """
        assert build_act3_evidence(_bipolar_state(supports)).structured_findings == []

    def test_support_pairs_are_capped(self) -> None:
        pairs = [[f"source {i}", f"target {i}"] for i in range(_SUPPORT_PAIR_CAP + 5)]
        (finding,) = build_act3_evidence(_bipolar_state(pairs)).structured_findings
        assert finding.statement.count(" appuie ") == _SUPPORT_PAIR_CAP

    def test_long_support_nodes_are_truncated(self) -> None:
        long_node = "m" * (_SUPPORT_NODE_CAP + 200)
        (finding,) = build_act3_evidence(
            _bipolar_state([[long_node, "court"]])
        ).structured_findings
        assert long_node not in finding.statement
        assert "[…]" in finding.statement

    def test_aspic_empty_extension_produces_nothing(self) -> None:
        """The measured production shape, unanimous on 8 real state artifacts:
        ``extensions: [[]]`` with ``axioms_count: 0``. ``_invoke_aspic`` reads
        ``context["axioms"]``, a key no producer in the orchestration writes, so
        ASPIC+ builds no argument at all and its single extension is empty.
        Emitting here would dress an argument-free theory as a result. This is
        the regression sentinel for the day that producer is repaired.
        """
        assert build_act3_evidence(_aspic_state([[]])).structured_findings == []

    def test_aspic_single_all_inclusive_extension_produces_nothing(self) -> None:
        """The state one hop after the premises are repaired — measured, not
        hypothesised (JVM probe, R766): supplying ordinary premises yields 11
        arguments, **0 attacks**, and ONE extension holding all 11.

        Zero attacks because ``ASPICHandler`` only ever builds
        ``Proposition(head)``, never a ``Negation``: a head string of ``"!x"``
        becomes a proposition *named* ``!x``, conflicting with nothing. An
        extension that excludes no argument arbitrated nothing, and emitting it
        would hand the conclusion a formally-authorised statement with no
        discriminating content (#1631). Fixing premises alone must NOT open this
        channel.
        """
        state = _aspic_state([["def_arg_1: p => c", "def_arg_2: q => d"]])
        assert build_act3_evidence(state).structured_findings == []

    def test_aspic_competing_extensions_become_a_finding(self) -> None:
        """Two extensions that disagree ⇒ a real arbitration happened. The
        finding is the CONTESTED set (union − intersection), because what ASPIC+
        brings that no other axis does is naming which derivations cannot be
        held together — not which ones survived.
        """
        state = _aspic_state(
            [
                ["socle_partagé", "def_arg_1: prémisse => conclusion_plausible"],
                ["socle_partagé", "rebuttal_1: sophisme => conclusion_contraire"],
            ]
        )
        (finding,) = build_act3_evidence(state).structured_findings
        assert finding.capability == "aspic_plus_reasoning"
        assert "def_arg_1: prémisse => conclusion_plausible" in finding.statement
        assert "rebuttal_1: sophisme => conclusion_contraire" in finding.statement
        # The uncontested member is not the finding — it is what both sides keep.
        assert "socle_partagé" not in finding.statement

    def test_aspic_duplicate_extensions_are_not_a_disagreement(self) -> None:
        """Two entries carrying the SAME extension arbitrate nothing. Guards the
        cheap reading of the rule above ("len(extensions) >= 2").
        """
        ext = ["def_arg_1: p => c"]
        assert (
            build_act3_evidence(_aspic_state([ext, list(ext)])).structured_findings
            == []
        )

    def test_both_axes_are_carried_by_one_channel(self) -> None:
        """One channel, not one reader per axis (the eight-half-fixes lesson)."""
        state = _bipolar_state([["s", "t"]])
        state.aspic_results = [
            {
                "extensions": [["socle", "derivation_1"], ["socle", "derivation_2"]],
                "statistics": {},
            },
        ]
        ev = build_act3_evidence(state)
        assert {f.capability for f in ev.structured_findings} == {
            "aspic_plus_reasoning",
            "bipolar_argumentation",
        }

    # ------------------------------------------------------------------
    # #1649 — ASPIC+ attack SCOPE (undercut/rebut/undermine) is the axis's
    # singular contribution: no other axis names HOW a derivation is attacked.
    # The producer (#1678 handler ``_qualify_attacks`` + #1679 translator
    # emitting ``head_negated`` rules) populates ``attacks[*].scope`` ONLY on a
    # real LLM-translator run (CI / no-API-key ⇒ honest empty). These tests use
    # the real handler output shape (verified firsthand: producer tests
    # ``test_aspic_negation_scope_1678`` + ``test_aspic_translator_contradictions_1678``,
    # 13 passed) — they exercise the READER (the #1649 deliverable), not the
    # producer. Coord R782 anti-#1019: the deliverable is that the RENDERED
    # output changes when ``attacks`` changes, verified consumer-side below.
    # ------------------------------------------------------------------

    def test_aspic_qualified_attacks_reach_the_conclusion_1649(self) -> None:
        """Qualified attacks ⇒ the finding names the SCOPE, undercut leading."""
        state = _aspic_state_with_attacks(
            [
                {
                    "attacker_rule": "d_undercut",
                    "attacker_premises": ["arg_d"],
                    "target": "d_main",
                    "scope": "undercut",
                },
                {
                    "attacker_rule": "d_rebut",
                    "attacker_premises": ["arg_b"],
                    "target": "concl_x",
                    "scope": "rebut",
                },
            ]
        )
        (finding,) = build_act3_evidence(state).structured_findings
        assert finding.capability == "aspic_plus_reasoning"
        stmt = finding.statement
        assert "undercut" in stmt
        assert "rebut" in stmt
        # The singular scope (undercut) leads the sentence.
        assert stmt.index("undercut") < stmt.index("rebut")
        # Privacy HARD: raw source-derived atoms never reach the prose.
        assert "d_main" not in stmt
        assert "concl_x" not in stmt

    def test_aspic_rendered_statement_changes_when_attacks_change_1649(self) -> None:
        """Anti-#1019 (coord R782): same state with vs without ``attacks``
        yields DIFFERENT rendered conclusions — the field genuinely drives the
        prose, not just the writer/bundle (the witness-is-not-the-decider trap).
        """
        attacks = [
            {
                "attacker_rule": "d_u",
                "attacker_premises": ["a"],
                "target": "rule_x",
                "scope": "undercut",
            }
        ]
        with_stmt = (
            build_act3_evidence(_aspic_state_with_attacks(attacks))
            .structured_findings[0]
            .statement
        )
        # Same state minus the attacks field (producer honest-empty, vacuous ext).
        without = build_act3_evidence(_aspic_state([[]])).structured_findings
        assert "undercut" in with_stmt
        assert without == []
        assert with_stmt != ""

    def test_aspic_empty_attacks_do_not_open_the_scope_channel_1649(self) -> None:
        """The producer's honest-empty ``attacks=[]`` (ran, no attack) must NOT
        fabricate a scope statement — mirrors the contested-sets honest-absence
        gate. Tri-state safe: an empty list must read as "no attack".
        """
        state = _aspic_state_with_attacks([], extensions=[[]])
        assert build_act3_evidence(state).structured_findings == []

    def test_aspic_attacks_take_priority_over_contested_sets_1649(self) -> None:
        """When BOTH attacks and contested extensions are present, the singular
        contribution (scope) leads; contested sets (Dung-equivalent) defer.
        """
        state = _aspic_state_with_attacks(
            [
                {
                    "attacker_rule": "d_u",
                    "attacker_premises": ["a"],
                    "target": "r",
                    "scope": "undercut",
                }
            ],
            extensions=[["socle", "d1"], ["socle", "d2"]],
        )
        (finding,) = build_act3_evidence(state).structured_findings
        assert "undercut" in finding.statement
        assert "s'excluent mutuellement" not in finding.statement

    def test_an_axis_that_speaks_of_the_document_reaches_the_prompt(self) -> None:
        """The contract this issue exists to pin: it FAILS if a non-trivial axis
        stops before the Acte III prompt — which is where all of them stopped.
        """
        prompt = build_act3_prompt(
            build_act3_evidence(
                _bipolar_state([["arg_1", "arg_2"], ["arg_1", "arg_3"]], **_PASSAGES)
            )
        )
        assert "CE QUE LES CADRES STRUCTURÉS ÉTABLISSENT" in prompt
        assert (
            "Le texte appuie au moins un autre argument sur le passage qui dit "
            "« Le pont de la vallée doit être refait avant l'hiver »"
        ) in prompt

    def test_rival_sets_of_the_rule_lens_reach_the_prompt(self) -> None:
        prompt = build_act3_prompt(
            build_act3_evidence(
                _aspic_state(
                    [["socle", "chaine_defaisable_7"], ["socle", "chaine_rivale_2"]]
                )
            )
        )
        assert "CE QUE LES CADRES STRUCTURÉS ÉTABLISSENT" in prompt
        assert "chaine_defaisable_7" in prompt

    def test_a_record_of_our_own_frame_is_kept_and_not_handed(self) -> None:
        """#4322 — a bare support pair says nothing of the document: the evidence
        keeps it for the annex, the writer does not receive it."""
        evidence = build_act3_evidence(
            _bipolar_state([["la reprise est réelle", "le cap est bon"]])
        )
        assert any(
            "la reprise est réelle" in f.statement for f in evidence.structured_findings
        )
        assert "la reprise est réelle" not in build_act3_prompt(evidence)

    def test_presence_and_absence_are_additive_not_substitutive(self) -> None:
        """Anti-pendule: the absence ledger stays correct and useful. An axis
        that really degraded must keep being named; we ADD the presence lane.
        """
        state = _bipolar_state([["s", "t"]])
        state.structured_arg_status = _ledger("setaf_reasoning")
        ev = build_act3_evidence(state)
        assert [d.capability for d in ev.absent_dimensions] == ["setaf_reasoning"]
        assert [f.capability for f in ev.structured_findings] == [
            "bipolar_argumentation"
        ]


class TestBipolarSupportCycleInsight:
    """#1645 — the bipolar axis's distinctive insight is the support cycle
    (circular authority). The reader must NAME it, not recopy it as innocuous
    pairs. Measured firsthand (E pass 1): before wiring, a planted cycle
    ``prop_alpha <-> prop_beta`` was rendered byte-for-byte identically to an
    acyclic control pair — structurally present in the input, invisible in the
    prose (anti-théâtre #1019).
    """

    def test_support_cycle_is_named_not_recopied(self) -> None:
        """DoD #1501-style differentiation: the singular insight (#1645 section
        A) — two arguments backing each other with no external anchor — must be
        NAMED ('autorité circulaire'), never rendered as two 'appuie' pairs.
        """
        cycle = [["prop_alpha", "prop_beta"], ["prop_beta", "prop_alpha"]]
        (finding,) = build_act3_evidence(
            _bipolar_state(cycle, support_cycles=[["prop_alpha", "prop_beta"]])
        ).structured_findings
        assert "autorité circulaire" in finding.statement
        assert "prop_alpha" in finding.statement
        assert "prop_beta" in finding.statement
        # Named, not recopied: the cycle marker is gone.
        assert " appuie " not in finding.statement

    def test_cycle_takes_priority_over_acyclic_recopy(self) -> None:
        """When a cycle sits alongside ordinary supports, the cycle IS the
        finding — the descriptive recopy must not dilute the named insight.
        """
        supports = [
            ["prop_alpha", "prop_beta"],
            ["prop_beta", "prop_alpha"],
            ["prop_gamma", "prop_concl"],
        ]
        (finding,) = build_act3_evidence(
            _bipolar_state(supports, support_cycles=[["prop_alpha", "prop_beta"]])
        ).structured_findings
        assert "autorité circulaire" in finding.statement
        # The acyclic control pair is dropped when the cycle is named.
        assert "prop_concl" not in finding.statement

    def test_no_cycle_falls_back_to_descriptive_recopy(self) -> None:
        """Backward-compat (#1667): without a cycle the reader recopies pairs.
        The cycle path is strictly additive.
        """
        (finding,) = build_act3_evidence(
            _bipolar_state([["prop_alpha", "prop_beta"]])
        ).structured_findings
        assert " appuie " in finding.statement
        assert "autorité circulaire" not in finding.statement

    def test_empty_cycle_list_falls_back_to_recopy(self) -> None:
        """An explicit empty ``support_cycles`` is an honest 'no cycle detected'
        — the reader recopies, never fabricates a cycle (fail-loud #1019).
        """
        (finding,) = build_act3_evidence(
            _bipolar_state([["prop_a", "prop_b"]], support_cycles=[])
        ).structured_findings
        assert " appuie " in finding.statement
        assert "autorité circulaire" not in finding.statement

    def test_three_node_cycle_is_named(self) -> None:
        """A longer cycle (A->B->C->A) is named 'forment un cycle ... autorité
        circulaire'.
        """
        (finding,) = build_act3_evidence(
            _bipolar_state([], support_cycles=[["prop_a", "prop_b", "prop_c"]])
        ).structured_findings
        assert "forment un cycle" in finding.statement
        assert "autorité circulaire" in finding.statement

    def test_cycle_reaches_the_act3_prompt(self) -> None:
        """DoD item 3: the insight must reach a reader that states it in the
        prose — not only the appendix.
        """
        prompt = build_act3_prompt(
            build_act3_evidence(
                _bipolar_state(
                    [["arg_1", "arg_2"], ["arg_2", "arg_1"]],
                    support_cycles=[["arg_1", "arg_2"]],
                    **_PASSAGES,
                )
            )
        )
        assert (
            "Deux passages s'appuient l'un sur l'autre : « Le pont de la vallée "
            "doit être refait avant l'hiver » et « La route de la montagne ferme "
            "chaque hiver »"
        ) in prompt


class TestBipolarMultiDependentInsight:
    """#1645 PR2, #4060 — the second distinctive insight: the passage several
    others rest on. A passage that at least two distinct others directly
    support is NAMED with its dependents' text but without a count, never recopied
    as innocuous pairs. The sole-support claim is no longer told: the recorded
    ``articulation_points`` stay readable for old cycles but the reader
    computes the multi-dependent unit from ``supports``.
    """

    def test_multi_dependent_passage_is_named_not_recopied(self) -> None:
        """A passage two others rest on is NAMED without a count, never
        rendered as an 'appuie' pair.
        """
        (finding,) = build_act3_evidence(
            _bipolar_state([["shared_backer", "dep_a"], ["shared_backer", "dep_b"]])
        ).structured_findings
        assert "point d'articulation" not in finding.statement
        assert "shared_backer" in finding.statement
        assert "dep_a" in finding.statement
        assert "dep_b" in finding.statement
        assert "au moins un argument parmi" in finding.statement
        assert "2 arguments s'appuient" not in finding.statement
        # Named, not recopied.
        assert " appuie " not in finding.statement
        for exclusive in ("seul appui", "perdre tout soutien", "s'effondrer"):
            assert exclusive not in finding.statement

    def test_sole_support_is_no_longer_an_exclusive_claim(self) -> None:
        """#4060: one recorded support is not enough for the positive figure;
        the recorded sole-support articulation point is not read, and the
        fallback states the pair descriptively with no exclusivity.
        """
        (finding,) = build_act3_evidence(
            _bipolar_state(
                [["sole_backer", "dependent_a"]],
                articulation_points=[
                    {"node": "sole_backer", "dependents": ["dependent_a"]}
                ],
            )
        ).structured_findings
        assert "point d'articulation" not in finding.statement
        assert "s'appuient sur ce passage" not in finding.statement
        assert "« sole_backer » appuie « dependent_a »" in finding.statement
        for exclusive in ("seul appui", "perdre tout soutien", "s'effondrer"):
            assert exclusive not in finding.statement

    def test_multi_dependent_takes_priority_over_acyclic_recopy(self) -> None:
        """A multi-dependent passage sitting alongside ordinary supports IS
        the finding — the descriptive recopy must not dilute the named figure.
        """
        supports = [
            ["shared_backer", "dep_a"],
            ["shared_backer", "dep_b"],
            ["prop_gamma", "prop_concl"],
        ]
        (finding,) = build_act3_evidence(_bipolar_state(supports)).structured_findings
        assert "au moins un argument parmi" in finding.statement
        assert "2 arguments s'appuient" not in finding.statement
        # The ordinary acyclic pair is dropped when the figure is named.
        assert "prop_concl" not in finding.statement

    def test_cycle_takes_priority_over_multi_dependent(self) -> None:
        """Priority order: cycle > multi-dependent passage > recopy. When both
        a cycle and a multi-dependent passage are present, the cycle wins and
        is the sole finding.
        """
        (finding,) = build_act3_evidence(
            _bipolar_state(
                [
                    ["prop_a", "prop_b"],
                    ["prop_b", "prop_a"],
                    ["hub", "dep_a"],
                    ["hub", "dep_b"],
                ],
                support_cycles=[["prop_a", "prop_b"]],
            )
        ).structured_findings
        assert "autorité circulaire" in finding.statement
        # The multi-dependent wording does not co-occur with the cycle.
        assert "s'appuient sur ce passage" not in finding.statement

    def test_no_multi_dependent_falls_back_to_recopy(self) -> None:
        """Backward-compat: without a multi-dependent passage the reader
        recopies pairs. The multi-dependent path is strictly additive.
        """
        (finding,) = build_act3_evidence(
            _bipolar_state([["prop_alpha", "prop_beta"]])
        ).structured_findings
        assert " appuie " in finding.statement
        assert "s'appuient sur ce passage" not in finding.statement

    def test_shared_backer_is_not_a_multi_dependent_passage(self) -> None:
        """Anti-over-detection: each backer supports only one distinct
        target, so neither is a multi-dependent passage. The reader recopies,
        never fabricates a named figure that does not hold (fail-loud #1019).
        """
        supports = [["backer_one", "shared_target"], ["backer_two", "shared_target"]]
        (finding,) = build_act3_evidence(_bipolar_state(supports)).structured_findings
        assert "s'appuient sur ce passage" not in finding.statement
        assert " appuie " in finding.statement

    def test_multi_dependent_passage_does_not_name_the_count(self) -> None:
        """The finding says at least one listed argument rests on the passage."""
        (finding,) = build_act3_evidence(
            _bipolar_state(
                [["shared_backer", "dep_a"], ["shared_backer", "dep_b"]],
            )
        ).structured_findings
        assert "au moins un argument parmi" in finding.statement
        assert "2 arguments s'appuient" not in finding.statement
        assert "point d'articulation" not in finding.statement

    def test_multi_dependent_reaches_the_act3_prompt(self) -> None:
        """DoD item 3: the insight must reach a reader that states it in the
        prose — not only the appendix.
        """
        prompt = build_act3_prompt(
            build_act3_evidence(
                _bipolar_state([["arg_1", "arg_2"], ["arg_1", "arg_3"]], **_PASSAGES)
            )
        )
        assert "au moins un autre argument sur le passage qui dit" in prompt
        assert "2 arguments s'appuient" not in prompt
        assert "point d'articulation" not in prompt


# #1667 axes 3/5 — ABA / SETAF / pondéré : the presence channel for the three
# axes whose container is the ``dung_frameworks[*].formalism_specific`` sidecar
# (there is no first-level ``aba_results`` / ``setaf_results`` /
# ``weighted_results`` — the #1702 triage established it writer-by-writer).
# Opaque synthetic atoms only (privacy HARD — the sidecar is the exact surface
# #1702 scrubbed, so its atoms are corpus-derived and must not be echoed in a
# GitHub-indexed surface; the projectors truncate them in the rendered prompt).
# ---------------------------------------------------------------------------


def _formalism_specific_state(
    sidecar: dict, name: str = "setaf_grounded"
) -> SimpleNamespace:
    """Build a state carrying ONE dung_frameworks entry with a sidecar.

    Mirrors the real writer assignment
    ``state.dung_frameworks[df_id]["formalism_specific"] = {...}`` (the #1648
    Wave-2 writers attach it by direct assignment, not via ``add_dung_framework``
    — verified at each ``_write_*_to_state`` site for #1702). Isolates the three
    #1667 readers from the aspic/bipolar containers (which live elsewhere).
    """
    state = _rich_state()
    state.dung_frameworks = {"dung_1": {"name": name, "formalism_specific": sidecar}}
    return state


class TestAbaPresenceChannel:
    """ABA's contrary relation reaches the conclusion when populated (#1667).

    ABA is the ONLY one of the three axes whose sidecar is populated on real
    corpora (coord R795 measured 8/8/4 contrary pairs across the 3 corpora; the
    other two leaves are absent). So this channel is the one with real exposure
    today — the other two are canary-only.
    """

    def test_no_contraries_yields_no_finding(self) -> None:
        assert (
            build_act3_evidence(_formalism_specific_state({})).structured_findings == []
        )

    def test_contrary_relation_becomes_a_finding(self) -> None:
        state = _formalism_specific_state(
            {"derived_contraries": {"claim_alpha": "claim_beta"}}
        )
        (finding,) = build_act3_evidence(state).structured_findings
        assert finding.capability == "aba_reasoning"
        assert "contraires écrits par l'analyse" in finding.statement
        assert "claim_alpha" in finding.statement
        assert "claim_beta" in finding.statement

    def test_finding_is_not_a_count(self) -> None:
        """Anti-pendule #1667: "1 résultat ABA" = the witness moved, no decider."""
        state = _formalism_specific_state(
            {"derived_contraries": {"claim_alpha": "claim_beta"}}
        )
        (finding,) = build_act3_evidence(state).structured_findings
        assert (
            "contraires écrits par l'analyse" in finding.statement
        )  # the relation, not a tally
        assert finding.statement.strip() not in {"1", "disponible", "1 résultat"}

    def test_label_is_reader_facing(self) -> None:
        state = _formalism_specific_state({"derived_contraries": {"a": "b"}})
        (finding,) = build_act3_evidence(state).structured_findings
        assert "_" not in finding.label
        assert finding.label != finding.capability

    @pytest.mark.parametrize(
        "contraries",
        [{}, {"": "x"}, {"x": ""}, "not-a-dict", None],
        ids=["empty", "blank-key", "blank-val", "scalar", "none"],
    )
    def test_malformed_or_empty_produce_nothing(self, contraries) -> None:
        assert (
            build_act3_evidence(
                _formalism_specific_state({"derived_contraries": contraries})
            ).structured_findings
            == []
        )

    def test_long_atoms_are_truncated(self) -> None:
        long_atom = "z" * (_FORMALISM_NODE_CAP + 200)
        state = _formalism_specific_state({"derived_contraries": {long_atom: "court"}})
        (finding,) = build_act3_evidence(state).structured_findings
        assert long_atom not in finding.statement
        assert "[…]" in finding.statement

    def test_pairs_are_capped(self) -> None:
        contraries = {
            f"claim_{i}": f"claim_{i}_c" for i in range(_ABA_CONTRARY_PAIR_CAP + 5)
        }
        (finding,) = build_act3_evidence(
            _formalism_specific_state({"derived_contraries": contraries})
        ).structured_findings
        assert finding.statement.count(" a pour contraire ") == _ABA_CONTRARY_PAIR_CAP
        assert "extrait partiel" in finding.statement

    def test_present_axis_reaches_the_prompt(self) -> None:
        """DoD: an axis present and non-trivial MUST reach the Acte III prompt."""
        prompt = build_act3_prompt(
            build_act3_evidence(
                _formalism_specific_state(
                    {"derived_contraries": {"claim_alpha": "claim_beta"}}
                )
            )
        )
        assert "ABA" in prompt or "hypothèses et contraires" in prompt
        assert "claim_alpha" in prompt  # the contrary relation reached the prompt


class TestSetafPresenceChannel:
    """SETAF's collective attack reaches the conclusion when joint attacks exist.

    Anti-pendule: a unary set-attack IS a Dung attack — it carries nothing
    SETAF-specific, so it produces no finding (honest absence, #1019). Only
    joint coalitions (arity ≥ 2) are projected: the singularity SETAF adds over
    binary Dung. Canary-only on real corpora today (leaf absent in 3/3, R795).
    """

    def test_no_set_attacks_yields_no_finding(self) -> None:
        assert (
            build_act3_evidence(_formalism_specific_state({})).structured_findings == []
        )

    def test_unary_attacks_produce_nothing(self) -> None:
        """A 1-attacker set-attack is a Dung attack — SETAF added nothing."""
        state = _formalism_specific_state(
            {"set_attacks": [{"attackers": ["claim_alpha"], "target": "claim_beta"}]}
        )
        assert build_act3_evidence(state).structured_findings == []

    def test_joint_attack_becomes_a_finding(self) -> None:
        state = _formalism_specific_state(
            {
                "set_attacks": [
                    {
                        "attackers": ["claim_alpha", "claim_beta"],
                        "target": "claim_gamma",
                    }
                ]
            }
        )
        (finding,) = build_act3_evidence(state).structured_findings
        assert finding.capability == "setaf_reasoning"
        assert "coalition" in finding.statement
        assert "renverse" in finding.statement
        assert "claim_gamma" in finding.statement  # the target reached

    def test_finding_is_not_a_count(self) -> None:
        state = _formalism_specific_state(
            {
                "set_attacks": [
                    {
                        "attackers": ["claim_alpha", "claim_beta"],
                        "target": "claim_gamma",
                    }
                ]
            }
        )
        (finding,) = build_act3_evidence(state).structured_findings
        assert "coalition" in finding.statement
        assert finding.statement.strip() not in {"1", "disponible", "1 attaque"}

    def test_joint_attacks_are_capped(self) -> None:
        attacks = [
            {"attackers": [f"a{i}", f"b{i}"], "target": f"t{i}"}
            for i in range(_SETAF_JOINT_ATTACK_CAP + 3)
        ]
        (finding,) = build_act3_evidence(
            _formalism_specific_state({"set_attacks": attacks})
        ).structured_findings
        # "coalition" appears once per projected joint attack (the header carries
        # none), so it counts the rendered coalitions — not "renverse", which
        # appears twice per coalition ("… renverse « t » … ne renverse seul").
        assert finding.statement.count("coalition") == _SETAF_JOINT_ATTACK_CAP


class TestWeightedPresenceChannel:
    """Weighted AF's weight distribution reaches the conclusion when weighted
    attacks exist. Privacy: only numeric weights reach the prose (the
    source/target atoms are corpus-derived and stay out). Canary-only on real
    corpora today (leaf absent in 3/3, R795)."""

    def test_no_weights_yields_no_finding(self) -> None:
        assert (
            build_act3_evidence(_formalism_specific_state({})).structured_findings == []
        )

    def test_weight_distribution_becomes_a_finding(self) -> None:
        state = _formalism_specific_state(
            {
                "attack_weights": [
                    {"source": "claim_alpha", "target": "claim_beta", "weight": 0.3},
                    {"source": "claim_gamma", "target": "claim_delta", "weight": 0.9},
                ]
            }
        )
        (finding,) = build_act3_evidence(state).structured_findings
        assert finding.capability == "weighted_argumentation"
        assert "0.30" in finding.statement and "0.90" in finding.statement
        assert "moyenne" in finding.statement

    def test_finding_is_numeric_only_no_atoms(self) -> None:
        """Privacy HARD: the source/target atoms must NOT reach the prose —
        only the numeric weights. The atoms are corpus-derived (scrubbed by
        #1702) and carry source text via ``_pl_atom``."""
        state = _formalism_specific_state(
            {
                "attack_weights": [
                    {"source": "claim_alpha", "target": "claim_beta", "weight": 0.5}
                ]
            }
        )
        (finding,) = build_act3_evidence(state).structured_findings
        assert "claim_" not in finding.statement  # atoms never echoed
        assert "0.50" in finding.statement  # the weight did

    def test_statistics_describe_recorded_weights_even_if_aggregate_differs(
        self,
    ) -> None:
        state = _formalism_specific_state(
            {
                "attack_weights": [{"source": "a", "target": "b", "weight": 0.5}],
                "weight_statistics": {
                    "min_weight": 0.1,
                    "max_weight": 0.9,
                    "avg_weight": 0.42,
                },
            }
        )
        (finding,) = build_act3_evidence(state).structured_findings
        assert "poids de 0.50 à 0.50, moyenne 0.50" in finding.statement

    def test_consistent_aggregate_agrees_with_recorded_weights(self) -> None:
        state = _formalism_specific_state(
            {
                "attack_weights": [{"weight": 0.2}, {"weight": 0.8}],
                "weight_statistics": {
                    "min_weight": 0.2,
                    "max_weight": 0.8,
                    "avg_weight": 0.5,
                },
            }
        )
        (finding,) = build_act3_evidence(state).structured_findings
        assert "poids de 0.20 à 0.80, moyenne 0.50" in finding.statement

    def test_distribution_combines_sidecars_and_rounds(self) -> None:
        state = _formalism_specific_state(
            {
                "attack_weights": [{"weight": 0.2}],
                "weight_statistics": {
                    "min_weight": 0.2,
                    "max_weight": 0.2,
                    "avg_weight": 0.2,
                },
            }
        )
        state.dung_frameworks["another"] = {
            "formalism_specific": {"attack_weights": [{"weight": 0.81}]}
        }
        (finding,) = build_act3_evidence(state).structured_findings
        assert "2 attaques" in finding.statement
        assert "poids de 0.20 à 0.81, moyenne 0.51" in finding.statement

    def test_malformed_weight_does_not_make_a_partial_distribution(self) -> None:
        for invalid in (None, True, float("nan"), float("inf")):
            state = _formalism_specific_state(
                {"attack_weights": [{"weight": 0.5}, {"weight": invalid}]}
            )
            assert build_act3_evidence(state).structured_findings == []


class TestFormalismSidecarNonVacuityAndSubstitution:
    """DoD items: non-vacuity (empty sidecar ⇒ nothing fabricated) and the
    surgical-substitution control (revert the production change ⇒ the finding
    disappears, kill-set in numbers)."""

    def test_empty_sidecar_across_three_axes_fabricates_nothing(self) -> None:
        """Non-vacuity: a sidecar present but empty (or with only leaves that
        stay inert — complements without their trigger, or leaves no projector
        reads) produces no finding. #2952 note: this test's original exemplar
        was ``criterion``+``program_size`` — chosen as "closed-vocab/numeric
        leaves the projectors don't read", which was true while nobody read
        them (the exact debt #2952 measured). Site 1a now reads exactly those
        two, so the exemplar moved to leaves that remain inert on their own:
        ``program_size`` without its criterion (1a's trigger), a
        ``weight_statistics`` aggregate without any ``attack_weights`` entry,
        and an unread ``note``."""
        state = _formalism_specific_state(
            {
                "program_size": 7,
                "weight_statistics": {"min_weight": 0.1, "max_weight": 0.9},
                "note": "context only",
            }
        )
        assert build_act3_evidence(state).structured_findings == []

    def test_substitution_revert_kills_the_three_findings(self) -> None:
        """DoD substitution control: with the three projectors removed from the
        collector (the surgical revert), the three axes disappear from the
        findings. Kill-set = the 3 capabilities; spare-set = aspic/bipolar/
        belief-revision (untouched). Measures the channel end-to-end."""
        from argumentation_analysis.reporting.restitution import (
            act3_conclusion_plugin as mod,
        )

        original = mod._collect_structured_arg_findings

        def _reverted(state):  # the pre-#1667-axes-3/5 collector
            out = []
            for projector in (
                mod._aspic_finding,
                mod._bipolar_finding,
                mod._belief_revision_finding,
            ):
                finding = projector(state)
                if finding is not None:
                    out.append(finding)
            return sorted(out, key=lambda f: f.label)

        state = _formalism_specific_state(
            {
                "derived_contraries": {"claim_alpha": "claim_beta"},
                "set_attacks": [
                    {"attackers": ["claim_a", "claim_b"], "target": "claim_c"}
                ],
                "attack_weights": [{"source": "x", "target": "y", "weight": 0.5}],
            }
        )
        full = {f.capability for f in original(state)}
        reverted = {f.capability for f in _reverted(state)}
        # The 3 new axes are present with the projectors, absent without.
        assert {"aba_reasoning", "setaf_reasoning", "weighted_argumentation"} <= full
        kill_set = full - reverted
        assert kill_set == {
            "aba_reasoning",
            "setaf_reasoning",
            "weighted_argumentation",
        }
        # Spare-set: the pre-existing 2/5+ axes are untouched by the revert.
        # (They are not fired by THIS sidecar-only state, so the spare-set is
        # measured by capability-presence parity, not counts — documented.)
