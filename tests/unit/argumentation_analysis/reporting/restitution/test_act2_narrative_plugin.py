"""Tests for the Acte II generator — dialectical narrative by movement (R3 #1137).

Pins the spec §1.2 contract (cut by movement, not dimension) and the §4 weaving
contract (LLM-conducted narrative passes the readability gate; enumeration does
not). All deterministic — no JVM, no LLM service, no network: the LLM is an
injectable async stub and the state is a ``SimpleNamespace`` (the plugin reads
attributes via ``getattr``, same as ``compute_argument_convergence``).

Privacy HARD is asserted: corpus-derived fields are truncated before entering
the prompt, and the prompt carries the opaque-ID directive.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import List

import pytest

from argumentation_analysis.reporting.restitution.act2_narrative_plugin import (
    Act2Result,
    build_act2_evidence,
    build_act2_narrative,
    build_act2_prompt,
    weave_act2_narrative,
)
from argumentation_analysis.reporting.restitution.readability_gate import (
    ReadabilityGate,
)

# --- state stubs -------------------------------------------------------------


def _state(**fields: object) -> SimpleNamespace:
    """Build a lightweight state stub with the Acte II-relevant fields."""
    base = dict(
        identified_arguments={},
        identified_fallacies={},
        argument_quality_scores={},
        counter_arguments=[],
        dung_frameworks={},
        fol_analysis_results=[],
        propositional_analysis_results=[],
        modal_analysis_results=[],
        governance_decisions=[],
        debate_transcripts=[],
    )
    base.update(fields)
    return SimpleNamespace(**base)


def _rich_state() -> SimpleNamespace:
    """A state with two movements: an ad-hominem attack + a clean soutien."""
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
        # Canonical Dung shape: the writer add_dung_framework stores NO
        # ``semantics`` key (it folds it into ``name``, state_writers.py:717).
        # Finding D (#1153): the reader must recover it from ``name``.
        dung_frameworks={
            "fw_1": {
                "name": "verification_preferred",
                "arguments": ["arg_1", "arg_2"],
                "attacks": [["arg_2", "arg_1"]],
                "extensions": {"all_members": ["arg_2"]},
            }
        },
        # Canonical PL shape: the writer stores ``satisfiable``, NOT
        # ``consistent`` (shared_state.py:801). Finding C (#1153): the reader
        # must read ``satisfiable`` to collect PL findings.
        propositional_analysis_results=[
            {"satisfiable": True},
            {"satisfiable": False},
        ],
    )


# --- async LLM stubs ---------------------------------------------------------


def _stub_llm(return_value: str) -> object:
    """An async LLM callable stub returning a fixed narrative."""

    async def _call(_prompt: str) -> str:
        return return_value

    return _call


def _raising_llm(exc: BaseException) -> object:
    async def _call(_prompt: str) -> str:
        raise exc

    return _call


# A §4-compliant woven narrative (all framework refs anchored on a beat, no
# isolated score, no dump heading). Must PASS the readability gate — including
# its no-raw-id rule (#2980) and its printed-letter rule (#3317): a compliant
# narrative never prints an opaque state id, and the Dung verdict names its
# subject by what the act says about it. This fixture used to say « l'argument
# α » — a thread letter whose legend lives in the PROMPT only, so the reader
# met an undecodable designation (#3317's measured defect).
_WOVEN_NARRATIVE = (
    "### Le mouvement ad hominem\n\n"
    "Le premier mouvement appuie la thèse en disqualifiant l'adversaire plutôt "
    "que sa position. Cette attaque personnelle ne satisfait pas la question "
    "critique de pertinence: c'est un dérapage de la famille ad hominem "
    "(descente taxonomique racine > sophismes de pertinence > ad hominem), et "
    "le solveur Tweety confirme l'inconsistance de l'inférence sous-jacente. "
    "Un contre-exemple montre qu'on peut attaquer la thèse sans attaquer la "
    "personne, ce qui isole le procès personnel comme superflu. Le cadre de "
    "Dung traduit cela mécaniquement: l'argument attaqué est rejeté par la "
    "sémantique grounded, ne survivant pas à l'attaque.\n\n"
    "### Les soutiens qui tiennent\n\n"
    "Le second mouvement défend une revendication par un raisonnement causal "
    "étayé; la vertu de pertinence éclaire un argument qui reste lié à sa "
    "conclusion. Aucun sophisme n'est localisé ici, et la tenue formelle "
    "appuie le battement sans réserve."
)

# An enumeration (bare refs + dump headings) — must NOT pass the gate.
_ENUMERATION = (
    "Sophisme 1: ad hominem (0.8)\n"
    "Sophisme 2: ad verecundiam (0.7)\n"
    "Argument 1: quality 0.4\n"
    "Argument 2: quality 0.8\n"
)


# ============================================================================
# build_act2_evidence — deterministic grouping
# ============================================================================


class TestBuildEvidence:
    def test_groups_attacked_args_by_family_and_soutiens_last(self):
        state = _rich_state()
        # #2966 — a soutien must have been EXAMINED. This test's own subject is
        # the ORDER, so the sample is recorded here: both units were submitted,
        # arg_1 came back with a fallacy, arg_2 clean.
        state.analysis_coverage = {
            "fallacy_per_argument": {
                "k": 2,
                "N": 2,
                "bands_covered": 1,
                "bands_total": 1,
                "unit_ids": ["arg_1", "arg_2"],
            }
        }
        ev = build_act2_evidence(state)
        themes = [m.theme for m in ev.movements]
        # attack movement first, soutiens last
        assert themes == ["ad hominem", "soutiens"]
        assert ev.movements[-1].arguments[0].arg_id == "arg_2"

    def test_unrecorded_sample_is_never_called_holding(self):
        """#2966 back-compat — the pre-#2966 state shape (no sampled ids) must
        NOT present its un-attacked units as holding: the reader then cannot
        tell "examined, clean" from "never examined". Degrading to the plain
        pre-fix theme here is exactly the defect this issue repairs."""
        ev = build_act2_evidence(_rich_state())
        assert [m.theme for m in ev.movements] == [
            "ad hominem",
            "échantillon non enregistré",
        ]
        assert ev.movements[-1].arguments[0].fallacy_examined is None

    def test_attacked_arg_carries_fallacy_counter_and_dung(self):
        ev = build_act2_evidence(_rich_state())
        mvt = ev.movements[0]
        arg1 = mvt.arguments[0]
        assert arg1.arg_id == "arg_1"
        assert len(arg1.fallacies) == 1
        assert arg1.fallacies[0].family == "ad hominem"
        assert len(arg1.counter_args) == 1
        assert arg1.counter_args[0].strategy == "contre-exemple"
        assert arg1.dung_rejected == "preferred"  # Finding D: parsed from name

    def test_quality_axis_available_flag(self):
        ev = build_act2_evidence(_rich_state())
        assert ev.quality_axis_available is True
        arg1 = ev.movements[0].arguments[0]
        assert arg1.quality_available is True
        assert arg1.quality_overall == pytest.approx(4.2)

    def test_quality_axis_unavailable_caveat(self):
        state = _rich_state()
        state.argument_quality_scores = {}
        ev = build_act2_evidence(state)
        assert ev.quality_axis_available is False
        arg1 = ev.movements[0].arguments[0]
        assert arg1.quality_available is False

    def test_empty_state(self):
        ev = build_act2_evidence(_state())
        assert ev.movements == []
        assert ev.args_total == 0
        assert ev.fallacies_total == 0

    def test_formal_findings_collect_pl_consistency_and_dung(self):
        ev = build_act2_evidence(_rich_state())
        kinds = {f.kind for f in ev.formal_findings}
        assert "pl" in kinds
        assert "dung" in kinds
        pl = next(f for f in ev.formal_findings if f.kind == "pl")
        # #4207: only the consistent set is told, as « jeu de phrases » (the
        # agreement is computed: 1 → singular); the contradictory set gives
        # no finding and nothing here says « inférence ».
        assert "1 jeu de phrases PL consistant" in pl.verdict
        assert "inconsistant" not in pl.verdict
        assert "inférence" not in pl.verdict


class TestFolHonestAbsent:
    """#1278/#1290: when FOL produced no *decided* verdict, the axis must be
    surfaced as honestly absent — never silently dropped (#1019). BOTH degraded
    message conventions count: 'unavailable:' (caller-side gate #1278) AND
    'Degraded:' (solver-side parse-fail / reasoner-unavailable, #1290)."""

    def test_unavailable_prefix_surfaces_fol_indisponible(self):
        state = _state(
            fol_analysis_results=[
                {"consistent": None, "message": "unavailable:no-translation"},
            ],
        )
        ev = build_act2_evidence(state)
        fol = next((f for f in ev.formal_findings if f.kind == "fol"), None)
        assert fol is not None
        assert "indisponible" in fol.verdict.lower()

    def test_degraded_prefix_surfaces_fol_indisponible(self):
        # #1290: a 100%-parse-fail corpus yields consistent=None with a
        # "Degraded: FOL consistency check error (...)" message. Without the
        # Degraded-prefix branch this emitted NO fol finding (silent #1019).
        state = _state(
            fol_analysis_results=[
                {
                    "consistent": None,
                    "message": "Degraded: FOL consistency check error (parse); no verdict.",
                },
            ],
        )
        ev = build_act2_evidence(state)
        fol = next((f for f in ev.formal_findings if f.kind == "fol"), None)
        assert (
            fol is not None
        ), "Degraded solver verdict must surface honest-absent, not be dropped"
        assert "indisponible" in fol.verdict.lower()

    def test_decided_entry_takes_precedence_over_degraded(self):
        # One decided + one degraded → the axis is DECIDED (the degraded entry
        # does not downgrade a real verdict).
        state = _state(
            fol_analysis_results=[
                {"consistent": True, "message": None},
                {"consistent": None, "message": "Degraded: parse error"},
            ],
        )
        ev = build_act2_evidence(state)
        fol = next((f for f in ev.formal_findings if f.kind == "fol"), None)
        assert fol is not None
        assert "consistante" in fol.verdict.lower()
        assert "indisponible" not in fol.verdict.lower()


class TestReaderWriterContracts:
    """#1153: prove each reader↔writer schema fix (Finding A/C/D + note(a) + §5).

    These tests assert against the CANONICAL writer schema (the shape the
    state-writers + shared_state.add_* actually produce), not the legacy shape
    the old reader keys expected — the prior tests passed only because the
    stubs mirrored the buggy reader.
    """

    def test_finding_a_quality_virtues_read_from_canonical_scores_key(self):
        # Writer add_quality_score stores per-virtue scores under 'scores'.
        state = _state(
            identified_arguments={"arg_1": "Claim."},
            argument_quality_scores={
                "arg_1": {"overall": 3.5, "scores": {"pertinence": 2.0, "clarte": 5.0}},
            },
        )
        ev = build_act2_evidence(state)
        arg1 = ev.movements[0].arguments[0]
        assert arg1.virtues == {"pertinence": 2.0, "clarte": 5.0}  # NOT {}
        assert arg1.quality_available is True
        assert arg1.quality_overall == pytest.approx(3.5)

    def test_finding_a_quality_virtues_legacy_scores_par_vertu_still_works(self):
        # Legacy / external writers using 'scores_par_vertu' still surface.
        state = _state(
            identified_arguments={"arg_1": "Claim."},
            argument_quality_scores={
                "arg_1": {"overall": 3.0, "scores_par_vertu": {"coherence": 4.0}},
            },
        )
        ev = build_act2_evidence(state)
        assert ev.movements[0].arguments[0].virtues == {"coherence": 4.0}

    def test_finding_c_pl_verdict_collected_from_satisfiable_key(self):
        # Writer stores 'satisfiable'; reader MUST collect PL findings.
        state = _state(
            propositional_analysis_results=[
                {"satisfiable": True},
                {"satisfiable": False},
            ],
        )
        ev = build_act2_evidence(state)
        pl = next((f for f in ev.formal_findings if f.kind == "pl"), None)
        assert pl is not None
        assert (
            "1 jeu de phrases PL consistant" in pl.verdict
        )  # #4207: only the True entry surfaces (1 → singular)

    def test_finding_c_pl_none_verdict_not_treated_as_inconsistent(self):
        # #1019: a None (unverified) verdict must NOT collapse to False.
        state = _state(
            propositional_analysis_results=[
                {"satisfiable": None},  # unverified
            ],
        )
        ev = build_act2_evidence(state)
        assert not any(f.kind == "pl" for f in ev.formal_findings)

    def test_finding_c_pl_legacy_consistent_key_still_collected(self):
        # Backward-compat: a writer using the legacy 'consistent' key still works.
        state = _state(
            propositional_analysis_results=[{"consistent": True}],
        )
        ev = build_act2_evidence(state)
        pl = next((f for f in ev.formal_findings if f.kind == "pl"), None)
        # #4207: the reader says « jeu de phrases PL consistant » (1 → singular)
        assert pl is not None and "1 jeu de phrases PL consistant" in pl.verdict

    def test_finding_d_dung_semantics_parsed_from_name(self):
        # Writer folds semantics into name=verification_<sem>; no 'semantics' key.
        state = _state(
            identified_arguments={"arg_1": "Claim A.", "arg_2": "Claim B."},
            dung_frameworks={
                "fw_1": {
                    "name": "verification_preferred",
                    "arguments": ["arg_1", "arg_2"],
                    "attacks": [["arg_2", "arg_1"]],
                    "extensions": {"all_members": ["arg_2"]},
                }
            },
        )
        ev = build_act2_evidence(state)
        # arg_1 rejected; label must be 'preferred', not the wrong 'grounded'.
        arg1 = next(a for m in ev.movements for a in m.arguments if a.arg_id == "arg_1")
        assert arg1.dung_rejected == "preferred"

    def test_finding_d_dung_semantics_explicit_key_preferred(self):
        # When an explicit 'semantics' key is present, it wins over the name.
        state = _state(
            identified_arguments={"arg_1": "Claim."},
            dung_frameworks={
                "fw_1": {
                    "name": "verification_grounded",
                    "semantics": "stable",
                    # #3153: arg_1 must be genuinely OUT of the labelling —
                    # an attack-free graph with an empty extension says the
                    # opposite (nothing attacks it, so it is in). The
                    # contract under test is the semantics LABEL; the graph
                    # only has to make the exclusion real.
                    "arguments": ["arg_1", "arg_2"],
                    "attacks": [["arg_2", "arg_1"]],
                    "extensions": {"all_members": ["arg_2"]},
                }
            },
        )
        ev = build_act2_evidence(state)
        arg1 = next(a for m in ev.movements for a in m.arguments if a.arg_id == "arg_1")
        assert arg1.dung_rejected == "stable"

    # --- Track D #1280 — Dung trace + honest framing (no oracle wording) ---

    def test_collect_dung_trace_reads_concrete_graph_opaque(self):
        """The trace surfaces the real graph (size, accepted, rejected, sample
        attacks) so the restitution can frame Dung honestly (#1280)."""
        from argumentation_analysis.reporting.restitution.act2_narrative_plugin import (
            _collect_dung_trace,
        )

        trace = _collect_dung_trace(_rich_state())
        assert trace.available is True
        assert trace.semantics_label == "preferred"
        assert trace.n_arguments == 2  # arg_1, arg_2
        assert trace.n_attacks == 1  # [arg_2, arg_1]
        assert trace.accepted_members == ["arg_2"]
        assert "arg_1" in trace.rejected_args  # arg_1 absent from the extension
        assert trace.sample_attacks == [["arg_2", "arg_1"]]

    def test_collect_dung_trace_absent_when_no_framework(self):
        from argumentation_analysis.reporting.restitution.act2_narrative_plugin import (
            _collect_dung_trace,
        )

        trace = _collect_dung_trace(_state())
        assert trace.available is False

    def test_dung_finding_framed_as_built_graph_not_oracle(self):
        """Track D #1280 — the Dung finding must frame the graph as BUILT from
        the extracted arguments (reorganisation, not external corroboration),
        and surface the concrete computation. The old oracle wording « le cadre
        de Dung isole » must NOT survive. #1908: the body carries the DIGESTED
        consequence — the count is phrased in prose, and the raw machinery
        (extension list, ids, edges) lives in the appendix, not in the verdict."""
        ev = build_act2_evidence(_rich_state())
        dung = next((f for f in ev.formal_findings if f.kind == "dung"), None)
        assert dung is not None
        # Honest framing: the graph is constructed from extracted arguments.
        assert "construit" in dung.verdict.lower()
        assert "arguments extraits" in dung.verdict.lower()
        # The concrete computation is surfaced as a DIGESTED prose consequence
        # ("fragilisant N des M"), with the semantics named — no raw count dump.
        assert "fragilisant" in dung.verdict
        assert "preferred" in dung.verdict
        # Not an external oracle (#1280): the caveat at the first mention
        # states the verdict is internal to the constructed graph.
        assert "verdict interne au graphe" in dung.verdict.lower()
        # The reader detail carries only the appendix reference + the meaning.
        assert "Annexe Dung[preferred]" in dung.detail
        # The old black-box oracle wording and the machine count dump are gone.
        assert "isole" not in dung.verdict.lower()
        assert "retenu" not in dung.verdict.lower()
        assert "oracle externe" not in dung.verdict.lower()
        assert "oracle externe" not in dung.detail.lower()

    def test_governance_and_debate_surfaced_sv(self):
        """SV (#1182): governance verdict + debate exchange reach Acte II."""
        state = _state(
            identified_arguments={"arg_1": "Claim."},
            governance_decisions=[
                {"method": "copeland", "winner": "opt_X", "scores": {"opt_X": 0.9}}
            ],
            debate_transcripts=[
                {
                    "topic": "t",
                    "exchanges": [{"point": "position A", "rebuttal": "réplique B"}],
                    "winner": "pro",
                }
            ],
        )
        ev = build_act2_evidence(state)
        assert ev.governance_verdict is not None
        assert ev.governance_verdict.winner == "opt_X"
        assert len(ev.debate_exchanges) == 1
        assert ev.debate_exchanges[0].rebuttal == "réplique B"

    def test_governance_trivial_and_empty_debate_fail_loud_sv(self):
        """SV fail-loud: N/A winner → None; empty exchange → [] (#1019)."""
        state = _state(
            identified_arguments={"arg_1": "Claim."},
            governance_decisions=[
                {"method": "majority", "winner": "N/A", "scores": {}}
            ],
            debate_transcripts=[{"exchanges": [{"point": "", "rebuttal": ""}]}],
        )
        ev = build_act2_evidence(state)
        assert ev.governance_verdict is None
        assert ev.debate_exchanges == []

    # --- Track E #1281 — de-theatralise governance (the record carries the
    # field; the FRAMING keys on the origin, see test_governance_origin_2965) ---

    def test_governance_carries_llm_extraction_method(self):
        """The record's `extraction_method` reaches the verdict — as a record of
        whether an LLM assessment ran on the method, not as the verdict's origin
        (GE-4 #1462 emptied that meaning; #2965/#3002)."""
        state = _state(
            identified_arguments={"arg_1": "Claim."},
            governance_decisions=[
                {
                    "method": "copeland",
                    "winner": "opt_X",
                    "scores": {"opt_X": 0.9},
                    "extraction_method": "llm",
                }
            ],
        )
        ev = build_act2_evidence(state)
        assert ev.governance_verdict is not None
        assert ev.governance_verdict.extraction_method == "llm"

    def test_governance_extraction_method_none_preserves_legacy(self):
        """Track E #1281 — backward compat: no extraction_method → None."""
        state = _state(
            identified_arguments={"arg_1": "Claim."},
            governance_decisions=[
                {"method": "copeland", "winner": "opt_X", "scores": {"opt_X": 0.9}}
            ],
        )
        ev = build_act2_evidence(state)
        assert ev.governance_verdict is not None
        assert ev.governance_verdict.extraction_method is None

    def test_prompt_frames_a_model_resolution_as_a_recommended_strategy(self):
        """Track E #1281, corrected by R1077 then R1078 — the model framing
        belongs to ``winner_provenance == "llm_resolution"``, NOT to
        ``extraction_method == "llm"``. And the producer of that origin
        writes a STRATEGY into ``winner`` (``compromise``), never a ranked
        unit: the prompt must frame it as a recommended strategy — the
        R1078 blocker was exactly « compromise » dressed as « l'argument
        arrivé en tête ». The social-choice wording must not survive."""
        state = _state(
            identified_arguments={"arg_1": "Claim."},
            governance_decisions=[
                {
                    "method": "copeland",
                    "winner": "compromise",
                    "scores": {},
                    "winner_provenance": "llm_resolution",
                }
            ],
        )
        ev = build_act2_evidence(state)
        prompt = build_act2_prompt(ev)
        # Honest framing surfaced for the reader: a recommended STRATEGY.
        assert "recommande la stratégie de résolution « compromise »" in prompt.lower()
        assert "recommandation de stratégie" in prompt.lower()
        assert "pas comme une caution de légitimité procédurale" in prompt.lower()
        # The ranked-argument framing must NOT survive for model-origin verdicts.
        assert "vote social-choice" not in prompt.lower()
        assert "option d'identifiant interne" not in prompt

    def test_prompt_does_not_dress_an_unrecorded_origin_as_a_vote(self):
        """R1077 — with no ``winner_provenance`` (a pre-#2969 record) the
        origin is unrecorded: the prompt states that, and claims neither a
        vote nor a model ranking. Anti-pendulum: the vote wording is removed,
        not swapped for its opposite."""
        state = _state(
            identified_arguments={"arg_1": "Claim."},
            governance_decisions=[
                {"method": "copeland", "winner": "opt_X", "scores": {"opt_X": 0.9}}
            ],
        )
        ev = build_act2_evidence(state)
        prompt = build_act2_prompt(ev)
        assert "origine non enregistrée" in prompt
        assert "vote social-choice" not in prompt.lower()
        assert "évaluation d'un modèle" not in prompt.lower()

    def test_deliberation_block_in_prompt_sv(self):
        """SV: the deliberation block reaches the Acte II conducted prompt."""
        state = _state(
            identified_arguments={"arg_1": "Claim."},
            governance_decisions=[
                {"method": "copeland", "winner": "opt_X", "scores": {"opt_X": 0.9}}
            ],
            debate_transcripts=[
                {"topic": "t", "exchanges": [{"point": "p", "rebuttal": "r"}]}
            ],
        )
        ev = build_act2_evidence(state)
        prompt = build_act2_prompt(ev)
        assert "DÉLIBÉRATION COLLECTIVE" in prompt
        assert "opt_X" in prompt

    def test_note_a_unresolved_fallacy_traced_not_dropped(self):
        # A fallacy with no target_argument_id must be counted apart, not lost.
        state = _state(
            identified_arguments={"arg_1": "Claim."},
            identified_fallacies={
                "fl_1": {
                    "target_argument_id": "arg_1",
                    "family": "ad hominem",
                    "type": "ad hominem",
                    "justification": "x",
                },
                "fl_2": {
                    "target_argument_id": "",
                    "family": "fuite",
                    "type": "fuite en avant",
                    "justification": "y",
                },
            },
        )
        ev = build_act2_evidence(state)
        assert ev.fallacies_total == 1  # only the attributed one
        assert ev.unattributed_fallacies == 1  # traced, not dropped

    def test_section5_gate_usable_content_not_bool_dict(self):
        # A non-empty dict with NO usable entry → axis unavailable (Finding A
        # hid here). Partial-but-empty must fail-loud, not pass as available.
        state = _state(
            identified_arguments={"arg_1": "Claim."},
            argument_quality_scores={"arg_1": {}},  # present but unusable
        )
        ev = build_act2_evidence(state)
        assert ev.quality_axis_available is False

    def test_section5_gate_legit_partial_state_still_available(self):
        # Anti-pendule: a single usable entry (overall only, no virtues) is
        # a legitimate partial state → axis stays available, no false fail-loud.
        state = _state(
            identified_arguments={"arg_1": "Claim."},
            argument_quality_scores={"arg_1": {"overall": 2.5}},
        )
        ev = build_act2_evidence(state)
        assert ev.quality_axis_available is True


class TestPrivacy:
    def test_long_description_truncated_in_prompt(self):
        long_desc = "x" * 500  # well over the _DESC_CAP
        state = _state(identified_arguments={"arg_1": long_desc})
        ev = build_act2_evidence(state)
        prompt = build_act2_prompt(ev)
        # The full 500-char string must not appear; the truncation marker must.
        assert long_desc not in prompt
        assert "[…]" in prompt

    @pytest.mark.parametrize(
        "deanonymized,expect_opaque", [(True, False), (False, True)]
    )
    def test_opaque_directive_gated_by_deanonymized(self, deanonymized, expect_opaque):
        # Epic #1258 / Track 1 #1259 — opaque-ID directive present only when
        # NOT deanonymized; weaving rule always present.
        state = _rich_state()
        state.deanonymized = deanonymized
        ev = build_act2_evidence(state)
        prompt = build_act2_prompt(ev)
        assert ("OPAQUES" in prompt) == expect_opaque  # FB-34 directive heading
        assert "TISSAGE" in prompt  # §4 weaving rule heading (always)
        assert "spec §4" in prompt


# ============================================================================
# weave_act2_narrative — fail-loud
# ============================================================================


class TestWeaveFailLoud:
    def test_llm_error_returns_empty_with_its_cause(self):
        ev = build_act2_evidence(_rich_state())
        out = asyncio.get_event_loop().run_until_complete(
            weave_act2_narrative(ev, _raising_llm(RuntimeError("boom")))  # type: ignore[arg-type]
        )
        assert out.narrative == ""
        assert "RuntimeError" in out.failure

    def test_llm_empty_returns_empty_as_mute(self):
        ev = build_act2_evidence(_rich_state())
        out = asyncio.get_event_loop().run_until_complete(
            weave_act2_narrative(ev, _stub_llm(""))  # type: ignore[arg-type]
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
            build_act2_narrative(
                _rich_state(),
                llm_callable=_raising_llm(TimeoutError("sk-SENTINEL-2345")),  # type: ignore[arg-type]
            )
        )
        mute = run(build_act2_narrative(_rich_state(), llm_callable=_stub_llm("")))  # type: ignore[arg-type]
        assert raised.status == mute.status == "unavailable"
        assert raised.narrative == mute.narrative == ""
        assert mute.degraded["act2_narrative"] == (
            "Récit dialectique indisponible — le LLM n'a rien produit (fail-loud, #1108)."
        )
        assert "TimeoutError" in raised.degraded["act2_narrative"]
        assert "n'a rien produit" not in raised.degraded["act2_narrative"]
        assert "sk-SENTINEL-2345" not in raised.degraded["act2_narrative"]


# ============================================================================
# build_act2_narrative — orchestrator + §4 self-check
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
            build_act2_narrative(
                _rich_state(),
                llm_callable=_length_llm(""),  # type: ignore[arg-type]
            )
        )
        assert out.status == "unavailable"
        assert out.narrative == ""
        assert "n'a rien produit" not in out.degraded["act2_narrative"]
        assert "finish_reason=length" in out.degraded["act2_narrative"]
        assert (
            "épuisé avant le premier mot" in out.degraded["act2_narrative_cut_length"]
        )

    def test_a_truncated_act_is_marked_cut_and_keeps_its_text(self):
        run = asyncio.get_event_loop().run_until_complete
        out = run(
            build_act2_narrative(
                _rich_state(),
                llm_callable=_length_llm(_WOVEN_NARRATIVE),  # type: ignore[arg-type]
            )
        )
        assert "act2_narrative_cut_length" in out.degraded
        assert "coupé au milieu du texte" in out.degraded["act2_narrative_cut_length"]
        assert out.narrative, "the text written before the cut is kept"
        # Control: the same text without a length stop carries no cut code —
        # the mark is the stop's, not the text's.
        whole = run(
            build_act2_narrative(_rich_state(), llm_callable=_stub_llm(_WOVEN_NARRATIVE))  # type: ignore[arg-type]
        )
        assert "act2_narrative_cut_length" not in whole.degraded
        # The road the guard reads, on the producer's own writer: the invoker
        # surfaces ``degraded`` as ``degraded_reasons`` (a dict copy) and the
        # state writer files the motifs under the act — the state then carries
        # the code the guard counts.
        from argumentation_analysis.orchestration.state_writers import (
            _write_act2_narrative_to_state,
        )

        state = _rich_state()
        state.restitution_acts_degraded = {}
        _write_act2_narrative_to_state(
            {"degraded_reasons": dict(out.degraded)}, state, {}
        )
        assert (
            "act2_narrative_cut_length"
            in state.restitution_acts_degraded["act2_narrative"]
        )


class TestBuildNarrative:
    def test_no_llm_is_fail_loud_unavailable(self):
        result = asyncio.get_event_loop().run_until_complete(
            build_act2_narrative(_rich_state(), llm_callable=None)
        )
        assert result.status == "unavailable"
        assert result.narrative == ""
        assert "act2_narrative" in result.degraded

    def test_empty_state_is_fail_loud_empty_state(self):
        result = asyncio.get_event_loop().run_until_complete(
            build_act2_narrative(_state(), llm_callable=_stub_llm(_WOVEN_NARRATIVE))  # type: ignore[arg-type]
        )
        assert result.status == "empty_state"
        assert result.narrative == ""

    def test_woven_narrative_passes_gate_self_check(self):
        """DoD: the conducted narrative passes our own §4 gate."""
        result = asyncio.get_event_loop().run_until_complete(
            build_act2_narrative(
                _rich_state(), llm_callable=_stub_llm(_WOVEN_NARRATIVE)  # type: ignore[arg-type]
            )
        )
        assert result.status == "woven"
        assert result.narrative == _WOVEN_NARRATIVE
        assert result.gate_verdict is not None
        # A woven narrative is PASS (no bare refs, no dump headings).
        assert result.gate_verdict.band == "PASS", result.gate_verdict.reasons

    def test_enumeration_is_detected_honestly(self):
        """The self-check must NOT pass an enumeration (honest, no curve)."""
        result = asyncio.get_event_loop().run_until_complete(
            build_act2_narrative(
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
            build_act2_narrative(
                state, llm_callable=_stub_llm(_WOVEN_NARRATIVE)  # type: ignore[arg-type]
            )
        )
        assert any(
            "qualité" in v.lower() or "qualit" in v.lower()
            for v in result.degraded.values()
        )


# ============================================================================
# The woven fixture itself passes the gate independently (belt + braces)
# ============================================================================


class TestWovenFixtureIsGateCompliant:
    def test_woven_narrative_passes_gate_directly(self):
        gate = ReadabilityGate()
        verdict = gate.check_body(_WOVEN_NARRATIVE)
        assert verdict.passed, verdict.reasons

    def test_enumeration_fails_gate_directly(self):
        gate = ReadabilityGate()
        verdict = gate.check_body(_ENUMERATION)
        assert not verdict.passed


# ============================================================================
# DoD (d): state.act2_narrative is consumed by the R6 renderer end-to-end.
# The full state→RestitutionActs bridge is assembled once R2/R4 land (their
# lane); this proves the act2 key flows to the renderer via the contract today.
# ============================================================================


class TestConsumedByRenderer:
    def test_state_act2_flows_to_renderer(self):
        from argumentation_analysis.reporting.restitution.acts import RestitutionActs
        from argumentation_analysis.reporting.restitution.renderer import (
            render_restitution_report,
        )

        # A state whose act2 phase has run (state_writer populated the key).
        state = SimpleNamespace(act2_narrative=_WOVEN_NARRATIVE)
        # The 1-liner wiring: the act-builder maps state→RestitutionActs. R2/R4
        # add act1/act3; today only act2 is produced (act1/act3 → missing,
        # reported honestly by the renderer, never silent).
        acts = RestitutionActs(source_id="doc_A", act2_narrative=state.act2_narrative)

        report = render_restitution_report(acts)
        # The woven act2 narrative is rendered into the body verbatim.
        assert _WOVEN_NARRATIVE.splitlines()[0] in report.markdown
        # act1/act3 are reported as missing (fail-loud), not silently dropped.
        assert (
            "indisponible" in report.markdown.lower()
            or "acte" in report.markdown.lower()
        )


# ============================================================================
# R5 volet-2 (#1139) — virtuous mode: Acte II narrates why the argumentation
# holds (spec §5). The soutiens movement becomes the centrepiece.
# ============================================================================


def _virtuous_state() -> SimpleNamespace:
    """A virtuous text: two clean arguments, no fallacies, measured virtues.

    No attacks → both arguments form the 'soutiens' movement (what holds).
    #2966 — the fallacy sample is recorded and covers BOTH units: on a virtuous
    text the detector has read what it cleared, which is what makes the word
    « tiennent » a verdict rather than the absence of an entry.
    """
    return _state(
        identified_arguments={
            "arg_1": "Un raisonnement causal étayé par des sources vérifiées.",
            "arg_2": "Une conclusion qui suit logiquement ses prémisses.",
        },
        identified_fallacies={},  # zero localized fallacies
        argument_quality_scores={
            "arg_1": {"overall": 8.0, "scores": {"clarte": 8.0, "coherence": 8.5}},
            "arg_2": {"overall": 7.5, "scores": {"coherence": 8.0, "pertinence": 7.0}},
        },
        analysis_coverage={
            "fallacy_per_argument": {
                "k": 2,
                "N": 2,
                "bands_covered": 1,
                "bands_total": 1,
                "unit_ids": ["arg_1", "arg_2"],
            },
            "quality": {
                "k": 2,
                "N": 2,
                "bands_covered": 1,
                "bands_total": 1,
                "unit_ids": ["arg_1", "arg_2"],
            },
        },
    )


class TestVirtuousMode:
    def test_virtuous_state_flagged(self):
        ev = build_act2_evidence(_virtuous_state())
        assert ev.virtuous_mode is not None
        assert ev.virtuous_mode.is_virtuous is True
        # no dérapages on a virtuous text — the single mouvement is the soutiens
        assert ev.fallacies_total == 0
        assert all(m.theme == "soutiens" for m in ev.movements)

    def test_non_virtuous_state_not_flagged(self):
        # _rich_state has a localized fallacy → not virtuous
        ev = build_act2_evidence(_rich_state())
        assert ev.virtuous_mode is not None
        assert ev.virtuous_mode.is_virtuous is False

    def test_prompt_leads_with_why_it_holds(self):
        ev = build_act2_evidence(_virtuous_state())
        prompt = build_act2_prompt(ev)
        assert "MODE VIRTUEUX" in prompt
        assert "tient" in prompt  # "pourquoi ça tient"
        # non-virtuous: no virtuous lead
        ev2 = build_act2_evidence(_rich_state())
        assert "MODE VIRTUEUX" not in build_act2_prompt(ev2)

    def test_virtuous_result_carries_positive_marker(self):
        import asyncio

        result = asyncio.get_event_loop().run_until_complete(
            build_act2_narrative(
                _virtuous_state(), llm_callable=_stub_llm(_WOVEN_NARRATIVE)  # type: ignore[arg-type]
            )
        )
        assert result.is_virtuous is True
        assert result.status == "woven"
        # The virtue is reported as a virtue, not as a degradation: #1608 made
        # ``degraded`` a verdict (the invoker publishes ``bool(degraded)``), so
        # a virtue filed there marked the best-case act as degraded.
        assert "act2_virtuous_mode" not in result.degraded
        assert bool(result.degraded) is False


class TestTweetyInconsistanceGapRegression:
    """Regression for po-2023 finding R487 — «Tweety inconsistency gap».

    When FOL formal_findings says 'consistantes' (0 inconsistantes), the LLM
    prompt MUST NOT contain the phrasing 'confirme l'inconsistance' as a
    ready-to-use template that the model can copy regardless of the actual
    verdict (#1019 theatre — prose claiming inconsistance when annex shows
    0 inconsistantes).

    build_act2_prompt is deterministic (no LLM) so we pin the prompt contract
    directly: the removed example phrasing ('confirme l'inconsistance de cette
    inférence') must not appear in the prompt, replaced by a guardrail that
    instructs the model to cite the verified verdict verbatim.
    """

    def _fol_consistent_state(self) -> SimpleNamespace:
        """State where all FOL results are consistent (0 inconsistantes)."""
        return _state(
            identified_arguments={
                "arg_1": "Un argument défendu par un raisonnement causal.",
                "arg_2": "Une affirmation appuyée par des preuves factuelles.",
            },
            fol_analysis_results=[
                {"consistent": True, "message": None},
                {"consistent": True, "message": None},
            ],
        )

    def test_prompt_does_not_contain_inconsistance_template_phrasing(self):
        """The priming phrasing 'confirme l'inconsistance de cette inférence'
        must be absent from the prompt — it was the root cause of the finding."""
        ev = build_act2_evidence(self._fol_consistent_state())
        prompt = build_act2_prompt(ev)
        assert "battement" not in prompt.lower()
        assert "confirme l'inconsistance de cette inférence" not in prompt, (
            "The priming template 'confirme l'inconsistance de cette inférence' "
            "must not appear in the prompt when FOL shows only consistent results "
            "(po-2023 finding R487 regression)"
        )

    def test_prompt_contains_guardrail_against_fabricated_inconsistance(self):
        """The prompt must include the explicit prohibition against inverting the
        formal verdict."""
        ev = build_act2_evidence(self._fol_consistent_state())
        prompt = build_act2_prompt(ev)
        assert "INTERDIT" in prompt and "inconsistant" in prompt, (
            "Prompt must contain an explicit INTERDIT guardrail against "
            "fabricating inconsistance when the formal verdict says consistant"
        )

    def test_formal_block_with_consistent_fol_says_consistantes(self):
        """Verify the formal_block passed to the prompt correctly says
        'consistantes' (not 'inconsistantes') when all FOL are consistent."""
        ev = build_act2_evidence(self._fol_consistent_state())
        fol = next((f for f in ev.formal_findings if f.kind == "fol"), None)
        assert fol is not None
        assert "consistante" in fol.verdict.lower()
        assert "inconsistante" not in fol.verdict.lower()


class TestGovernanceJargonLeakRegression:
    """Regression for po-2023 finding R487 — internal-jargon leak in the prose.

    The render leaked raw internal identifiers into the reader-facing Acte II
    prose (« l'analyste-LLM a classé **agent_1** sous **social_choice** »): the
    governance block injected ``gv.winner``/``gv.method`` verbatim and the LLM
    echoed them. Those snake_case tokens are opaque to the non-technical reader
    the spectacular restitution targets.

    build_act2_prompt is deterministic, so we pin the prompt contract: the
    governance data line must flag its identifiers as INTERNAL and instruct a
    role-based description, and the CONSIGNE must carry a general anti-jargon
    guardrail. (FB-34 source-opacity is orthogonal — describing by role
    deanonymises nothing.)
    """

    def _governance_state(self) -> SimpleNamespace:
        # Mirror the leaked shape: a numbered-agent winner + snake_case method.
        return _state(
            identified_arguments={"arg_1": "Une thèse appuyée par un raisonnement."},
            governance_decisions=[
                {
                    "method": "social_choice",
                    "winner": "agent_1",
                    "scores": {"agent_1": 0.9},
                    "extraction_method": "llm",
                }
            ],
        )

    def test_governance_block_flags_winner_id_as_internal(self):
        """The governance data line must label the raw winner id as an INTERNAL
        identifier and instruct a role-based description, not a bare echo."""
        ev = build_act2_evidence(self._governance_state())
        prompt = build_act2_prompt(ev)
        assert "identifiant interne" in prompt.lower()
        # The instruction to describe by role (not echo the raw id) is present.
        assert "rôle" in prompt.lower()
        assert "ne recopie pas" in prompt.lower() or "ne recopie PAS" in prompt

    def test_consigne_contains_anti_jargon_guardrail(self):
        """The static CONSIGNE must carry the general anti-jargon guardrail so
        the LLM is told not to echo snake_case tokens / numbered-agent ids."""
        ev = build_act2_evidence(self._governance_state())
        prompt = build_act2_prompt(ev)
        assert "JARGON INTERNE INTERDIT" in prompt
        assert "snake_case" in prompt
        assert "agent_1" in prompt  # cited as a concrete example to avoid

    def test_anti_jargon_guardrail_preserves_source_opacity(self):
        """The guardrail must explicitly state it does not weaken FB-34 source
        opacity (describing a winner by role deanonymises no source)."""
        ev = build_act2_evidence(self._governance_state())
        prompt = build_act2_prompt(ev)
        assert "fb-34" in prompt.lower()
        assert "déanonymise aucune source" in prompt.lower()


# ============================================================================
# ATT-3 restitution polish — #1421 (famille-inconnu leak + Dung opaque-ID wall)
# ============================================================================


class TestAtt3RestitutionPolish1421:
    """Defect 1 (famille inconnu) + Defect 2 (Dung opaque-ID wall) — #1421."""

    def test_reconcile_family_keeps_explicit_family(self):
        """An explicit non-empty family is never overridden."""
        from argumentation_analysis.reporting.restitution.act2_narrative_plugin import (
            _reconcile_family,
        )

        assert _reconcile_family({"family": "ad hominem", "type": "x"}) == "ad hominem"

    def test_reconcile_family_resolvable_name_uses_taxonomy(self):
        """An empty family with a name present in the taxonomy CSV recovers its
        family (option 1 — reconcile by name, fixes the cause)."""
        from argumentation_analysis.reporting.restitution.act2_narrative_plugin import (
            _reconcile_family,
        )

        # « généralisation hâtive » is a taxonomy node under « Insuffisance ».
        fam = _reconcile_family({"family": "", "type": "généralisation hâtive"})
        assert fam  # resolvable → real family, NOT hors taxonomie
        assert fam.lower() != "inconnu"

    def test_reconcile_family_unresolvable_labels_hors_taxonomie(self):
        """An empty family with a name absent from the taxonomy is labelled
        « hors taxonomie » (the honest gap), NEVER « inconnu » (#1421-1)."""
        from argumentation_analysis.reporting.restitution.act2_narrative_plugin import (
            _HORS_TAXONOMIE,
            _reconcile_family,
        )

        fam = _reconcile_family(
            {"family": "", "type": "Sophisme totalement inventé 42"}
        )
        assert fam == _HORS_TAXONOMIE
        assert fam.lower() != "inconnu"

    def test_reconcile_family_legacy_inconnu_is_reconciled(self):
        """A legacy ``family == "inconnu"`` is treated as empty and reconciled
        (not propagated as the buggy label)."""
        from argumentation_analysis.reporting.restitution.act2_narrative_plugin import (
            _HORS_TAXONOMIE,
            _reconcile_family,
        )

        fam = _reconcile_family({"family": "inconnu", "type": "inexistant"})
        assert fam == _HORS_TAXONOMIE  # unresolvable → honest label

    def test_evidence_no_famille_inconnu_in_rendered_families(self):
        """End-to-end: an unresolved LLM-named fallacy surfaces « hors taxonomie »
        in the built evidence, never « inconnu »."""
        state = _state(
            identified_arguments={"arg_1": "Un argument attaqué."},
            identified_fallacies={
                "fl_1": {
                    "target_argument_id": "arg_1",
                    "family": "",  # unresolved → was « inconnu », now « hors taxonomie »
                    "type": "Sophisme bidon inexistant",
                    "taxonomy_path": "",
                    "justification": "Justification.",
                }
            },
        )
        ev = build_act2_evidence(state)
        families = {
            f.family
            for mvt in ev.movements
            for arg in mvt.arguments
            for f in arg.fallacies
        }
        assert "inconnu" not in families
        assert any(f.lower() == "hors taxonomie" for f in families)
        # The movement theme itself is the honest label, not « inconnu ».
        themes = {mvt.theme for mvt in ev.movements}
        assert "inconnu" not in themes


class Test2031TaxonomyAddressNeverEntersPrompt:
    """#2031: the dotted taxonomy address is internal plumbing.

    A real-corpus state carries numeric ``taxonomy_path`` values
    (``6.1.3.1.2``); rendering them into the conducted-LLM evidence leaked
    raw codes into reader prose (measured 9 on the July artifact, 16 on the
    September one). The evidence must carry the fallacy NAME only.
    """

    _CODE_RE = __import__("re").compile(r"(?<![0-9.])\d+(?:\.\d+){2,}(?![0-9.])")

    def test_numeric_taxonomy_path_not_rendered_in_prompt(self):
        state = _state(
            identified_arguments={"arg_1": "Un argument attaqué."},
            identified_fallacies={
                "fl_1": {
                    "target_argument_id": "arg_1",
                    "family": "confusion de causalité",
                    "type": "Tirer une mauvaise conclusion",
                    "taxonomy_path": "4.3.1.1.3",
                    "justification": "La conclusion ne suit pas les prémisses.",
                }
            },
        )
        prompt = build_act2_prompt(build_act2_evidence(state))
        assert "[descente:" not in prompt
        assert not self._CODE_RE.search(
            prompt
        ), "a dotted taxonomy address reached the Act II prompt"
        # The fallacy stays NAMED for the reader (anti-pendule: no silence).
        assert "Tirer une mauvaise conclusion" in prompt
        assert "famille confusion de causalité" in prompt

    def test_evidence_dataclass_carries_the_path_only_through_the_resolver(self):
        # #3224 deliberately reverses the "no field at all" form of this guard:
        # the carrier is back, because the branch that names the category can
        # only be resolved FROM it. What #2031 protects is unchanged and is
        # still witnessed above — the raw address never enters the prompt —
        # so the carrier's contract is now that resolution is its only reader:
        # the field is optional (a record without one is the norm) and the
        # printed label never contains it.
        import dataclasses

        from argumentation_analysis.reporting.restitution.act2_narrative_plugin import (
            FallacyEvidence,
        )
        from argumentation_analysis.utils.taxonomy_loader import (
            fallacy_taxonomy_label,
        )

        fields = {f.name: f for f in dataclasses.fields(FallacyEvidence)}
        assert "taxonomy_path" in fields
        assert fields["taxonomy_path"].default is None
        label = fallacy_taxonomy_label(
            "Tirer une mauvaise conclusion", "inconnu", "4.3.1.1.3"
        )
        assert not self._CODE_RE.search(label)
        assert "Déduction invalide" in label


class TestDungDetailPrivacy:
    def test_dung_detail_no_position_text_leak(self):
        """Defect 2: when ``accepted_members`` leaks full position descriptions
        (real-corpus case), the rendered Dung detail must NOT echo any position
        text — only opaque arg_ids + counts + key attacks (FB-34, #1421-2)."""
        from argumentation_analysis.reporting.restitution.act2_narrative_plugin import (
            _collect_formal_findings,
        )

        leak_text = "Position text one (long description that should NOT appear)."
        state = _state(
            identified_arguments={
                "arg_1": leak_text,
                "arg_2": "Position text two.",
            },
            dung_frameworks={
                "fw_1": {
                    "name": "verification_preferred",
                    "arguments": ["arg_1", "arg_2"],
                    "attacks": [["arg_2", "arg_1"]],
                    # LEAK: descriptions instead of opaque ids
                    "extensions": {"all_members": [leak_text, "Position text two."]},
                }
            },
        )
        findings = _collect_formal_findings(state)
        dung = next((f for f in findings if f.kind == "dung"), None)
        assert dung is not None
        # No position text leaks into the detail or the verdict.
        assert "Position text" not in dung.detail
        assert "should NOT appear" not in dung.detail
        assert "Position text" not in dung.verdict
        # #1908: the machinery (opaque ids/edges) is off the reader surface —
        # it lives in the appendix. The detail carries only the reference.
        assert "arg_" not in dung.detail
        assert "Annexe Dung" in dung.detail

    def test_dung_detail_renders_opaque_ids_when_clean(self):
        """When ``accepted_members`` stores canonical opaque ids (nominal case),
        they render in the APPENDIX — #1908 moved the machinery off the reader
        surface, so the body never echoes the extension list. The detail keeps
        the appendix reference + the meaning; the clean path is not regressed,
        just relocated to its engineering home."""
        ev = build_act2_evidence(_rich_state())
        dung = next((f for f in ev.formal_findings if f.kind == "dung"), None)
        assert dung is not None
        # The reader detail references the appendix; it never dumps the graph.
        assert "Annexe Dung[preferred]" in dung.detail
        assert "arg_" not in dung.detail
        # The appendix (engineering surface) reconstructs the canonical id/edge.
        from argumentation_analysis.reporting.restitution.appendix import (
            render_appendix,
        )

        html = render_appendix({"dung_frameworks": _rich_state().dung_frameworks})
        assert "arg_2" not in html
        assert "passage 2 (texte non retrouvé) → passage 1 (texte non retrouvé)" in html


def _state_with_unattributed(n_unattributed: int) -> SimpleNamespace:
    """One attributed fallacy, plus ``n_unattributed`` with no resolvable target.

    The attributed one is held constant so the ONLY difference between two
    states built here is the number of unattributed detections.
    """
    fallacies = {
        "fl_att": {
            "target_argument_id": "arg_1",
            "family": "ad hominem",
            "type": "ad hominem",
            "justification": "attaque la personne",
        }
    }
    for i in range(n_unattributed):
        fallacies[f"fl_orphan_{i}"] = {
            "target_argument_id": "",
            "family": "fuite",
            "type": "fuite en avant",
            "justification": "sans cible résolvable",
        }
    return _state(
        identified_arguments={"arg_1": "Claim."},
        identified_fallacies=fallacies,
    )


class TestUnattributedFallaciesReachTheReader:
    """#1621 — the field added to fix #1019 was itself an instance of it.

    ``unattributed_fallacies`` was computed, stored, and never read. Its comment
    promised the report would surface these detections as "non rattaché(s) à un
    argument identifié"; that string existed only in the comment that promised
    it.

    These tests pin the *difference* rather than the computation. The pre-#1621
    test (``test_note_a_unattributed_fallacies_traced``) asserts
    ``ev.unattributed_fallacies == 1`` — true both before and after the defect
    was introduced, which is exactly why it survived. An assertion on the
    evidence object cannot see whether anything downstream consumes it.
    """

    def test_the_count_reaches_the_prompt(self):
        ev = build_act2_evidence(_state_with_unattributed(2))
        prompt = build_act2_prompt(ev)
        assert "NON RATTACHÉES" in prompt
        assert "2 sophismes détectés" in prompt  # #2046: agreement computed
        # The honest wording the comment promised, now actually emitted.
        # #2046: computed agreement — no « rattaché(s) » alternation.
        assert "sans argument cible résolvable" in prompt

    def test_silent_when_every_fallacy_is_attributed(self):
        """Anti-pendule: absence of unattributed detections is not a gap to fill.

        A systematic mention would be a false alarm on every clean run — the
        pendulum swing (replacing a missing line with an always-present one).
        """
        ev = build_act2_evidence(_state_with_unattributed(0))
        assert ev.unattributed_fallacies == 0
        prompt = build_act2_prompt(ev)
        assert "NON RATTACHÉES" not in prompt
        assert "non rattaché" not in prompt

    def test_prompts_differ_on_one_unattributed_detection(self):
        """THE item of #1621: the same state ± one orphan fallacy ⇒ two prompts.

        This is the property the wiring exists for. It fails if the count is
        computed but not consumed — no matter how correct the computation is.
        """
        p0 = build_act2_prompt(build_act2_evidence(_state_with_unattributed(0)))
        p1 = build_act2_prompt(build_act2_evidence(_state_with_unattributed(1)))
        assert p0 != p1
        # Guard against a vacuous pass: the difference must be the orphan line,
        # not incidental noise elsewhere in the prompt.
        assert "NON RATTACHÉES" in p1 and "NON RATTACHÉES" not in p0

    def test_the_movement_enumeration_cannot_carry_them(self):
        """Why the line is not redundant with the movements block.

        The orphan is excluded from every movement by construction (the
        ``continue`` fires before the insertion into ``fallacy_by_arg``) AND
        excluded from ``fallacies_total`` (incremented after it). If a later
        change ever attached orphans to an argument by heuristic — which G4 and
        #1019 forbid, since no anchor exists — this test fails and says so.
        """
        ev = build_act2_evidence(_state_with_unattributed(3))
        assert ev.unattributed_fallacies == 3
        assert ev.fallacies_total == 1  # the attributed one only
        enumerated = [
            fl.type for mvt in ev.movements for a in mvt.arguments for fl in a.fallacies
        ]
        assert "fuite en avant" not in enumerated
        assert enumerated == ["ad hominem"]

    def test_count_is_not_folded_into_fallacies_total(self):
        """``fallacies_total`` means "attributed" and is read as such elsewhere.

        Folding the orphans in would put two meanings behind one key — the
        defect #1615/#1616 just cost us on the act III side.
        """
        ev = build_act2_evidence(_state_with_unattributed(5))
        assert ev.fallacies_total == 1
        assert ev.unattributed_fallacies == 5
