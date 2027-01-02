"""Tests for the Acte I generator — mise en situation / framing (R2 #1136).

Pins the spec §1.1 contract (4 framing beats, before the microscope; the only
act that may anticipate) and the §4 weaving contract. The fallacies to watch
for are chosen by the writer in a list **read** from the taxonomy — never
hardcoded — and the prompt says nothing of how that list was made (#4444).

Deterministic — no JVM, no LLM service, no network: the LLM is an injectable
async stub and the state is a ``SimpleNamespace``.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from argumentation_analysis.reporting.restitution.act1_framing_plugin import (
    _derive_expected_spectrum,
    _derive_genre,
    _load_families,
    build_act1_evidence,
    build_act1_framing,
    build_act1_prompt,
    weave_act1_framing,
)
from argumentation_analysis.reporting.restitution.readability_gate import (
    ReadabilityGate,
)

# --- state stubs -------------------------------------------------------------


def _state(**fields: object) -> SimpleNamespace:
    base = dict(
        source_metadata={},
        stakes_and_stakeholders={
            "stakes": [],
            "stakeholders": [],
            "rhetorical_register": "",
            "discursive_arena": "",
        },
        identified_arguments={},
    )
    base.update(fields)
    return SimpleNamespace(**base)


def _political_state() -> SimpleNamespace:
    return _state(
        source_metadata={
            "genre": "discours politique",
            "speaker_role": "locuteur en autorité",
            "channel": "arène publique",
        },
        stakes_and_stakeholders={
            "rhetorical_register": "délibératif",
            "discursive_arena": "politique",
            "stakes": [
                {
                    "stake_type": "décision",
                    "description": "Mobiliser l'auditoire sur une décision controversée.",
                },
            ],
            "stakeholders": [
                {"role": "locuteur", "interest": "Faire adopter la décision."},
                {"role": "adversaire", "interest": "Bloquer la décision."},
            ],
        },
        identified_arguments={"arg_1": "thèse", "arg_2": "support"},
    )


# --- async LLM stubs ---------------------------------------------------------


def _stub_llm(return_value: str) -> object:
    async def _call(_prompt: str) -> str:
        return return_value

    return _call


def _raising_llm(exc: BaseException) -> object:
    async def _call(_prompt: str) -> str:
        raise exc

    return _call


# A §4-compliant woven Acte I (4 thematic beats, families anchored to the
# genre, no isolated score, no dump heading). Must PASS the readability gate.
_WOVEN_FRAMING = (
    "### Le texte\n\n"
    "Le discours analysé (source doc_A) est un propos politique prononcé par "
    "un locuteur en position d'autorité dans une arène publique. Le registre "
    "délibératif borne ce qu'on peut attendre de la suite.\n\n"
    "### Les enjeux\n\n"
    "Ce qui se joue est l'adoption d'une décision controversée; l'asymétrie "
    "d'information joue en faveur du locuteur, qui dispose de cadres que "
    "l'auditoire ne peut vérifier immédiatement.\n\n"
    "### Ce qu'il faut guetter\n\n"
    "Pour un discours politique, un auditeur averti doit guetter l'appel à "
    "l'autorité et l'attaque personnelle, typiques de l'arène où la "
    "disqualification prime sur le raisonnement. L'appel à la peur y est aussi "
    "probable, car l'émotion fait levier sur une décision controversée. C'est "
    "une anticipation, non une détection : l'Acte II dira ce qui a été "
    "réellement trouvé.\n\n"
    "### La lecture game-theoretic\n\n"
    "Les joueurs sont le locuteur, l'auditoire cible et un adversaire implicite; "
    "leurs intérêts divergent sur la décision, et le coup attendu du locuteur "
    "est la disqualification de l'adversaire. L'information asymétrique est son "
    "atout principal."
)

# An enumeration (bare refs + dump headings) — must NOT pass the gate.
_ENUMERATION = (
    "Argument 1: Speaker_A\n"
    "Sophisme 1: ad verecundiam (0.8)\n"
    "Sophisme 2: ad populum (0.7)\n"
)


# ============================================================================
# the families offered to the writer (load-bearing DoD: read, not hardcoded)
# ============================================================================


class TestFamiliesOffered:
    def test_political_genre_offers_its_four_families(self):
        offered = _derive_expected_spectrum(_load_families(), "politique")
        # All four families whose common_contexts include "politique".
        assert {f.family_id for f in offered} == {
            "authority_popularity",
            "emotional_appeals",
            "diversion_attack",
            "false_dilemma_simplification",
        }
        assert all(f.matched_contexts for f in offered)

    @pytest.mark.parametrize("genre", ["__unknown__", "", "quantique_inédit_genre"])
    def test_a_genre_that_matches_nothing_offers_every_family(self, genre):
        families = _load_families()
        offered = _derive_expected_spectrum(families, genre)
        assert len(offered) == len(families)
        assert not any(f.matched_contexts for f in offered)

    @pytest.mark.parametrize("genre", ["scientifique", "__unknown__"])
    def test_the_most_severe_families_come_first(self, genre):
        weights = [
            f.severity_weight
            for f in _derive_expected_spectrum(_load_families(), genre)
        ]
        assert weights == sorted(weights, reverse=True)

    def test_no_taxonomy_offers_nothing(self):
        assert _derive_expected_spectrum([], "politique") == []


def _paragraph_three(prompt):
    start = prompt.index("[FAMILLES DE SOPHISMES")
    return prompt[start : prompt.index("[LECTURE STRATÉGIQUE", start)]


class TestTheWriterChoosesItsWarnings:
    """#4444 — eight families of equal weight single out nothing, and the note
    on our table was repeated to the reader by every writer."""

    @pytest.mark.parametrize(
        "state",
        [
            _state(),
            _state(
                stakes_and_stakeholders={"discursive_arena": "parliamentary debate"}
            ),
            _state(source_metadata={"genre": "politique"}),
        ],
        ids=["no genre", "a genre no context matches", "a genre four families match"],
    )
    def test_the_prompt_says_nothing_of_our_table(self, state):
        prompt = build_act1_prompt(build_act1_evidence(state))
        for ours in ("spectre", "taxonomie", "sévérité", "genre renseigné"):
            assert ours not in prompt.lower()
        assert "genre non renseigné" not in prompt
        assert "DEUX OU TROIS" in prompt
        assert "qui parle, à qui, pour quel enjeu" in prompt

    def test_every_family_is_offered_by_its_name_alone(self):
        block = _paragraph_three(build_act1_prompt(build_act1_evidence(_state())))
        names = [line[4:] for line in block.splitlines() if line.startswith("  - ")]
        assert sorted(names) == sorted(f["name_fr"] for f in _load_families())

    def test_a_matched_family_says_where_it_is_frequent(self):
        state = _state(source_metadata={"genre": "politique"})
        block = _paragraph_three(build_act1_prompt(build_act1_evidence(state)))
        lines = [line for line in block.splitlines() if line.startswith("  - ")]
        assert len(lines) == 4
        assert all("(fréquents dans : politique)" in line for line in lines)

    def test_without_the_taxonomy_the_act_still_warns(self):
        evidence = build_act1_evidence(_state())
        evidence.spectrum_available, evidence.expected_spectrum = False, []
        block = _paragraph_three(build_act1_prompt(evidence))
        assert "aucune liste" in block
        assert "dis en une phrase ce qu'il faut surveiller" in block


class TestTheGenreInThePrompt:
    @pytest.mark.parametrize("value", ["other", " Other "])
    def test_catch_all_discourse_type_is_omitted_from_act1(self, value):
        state = _state(
            source_metadata={"discourse_type": value},
            stakes_and_stakeholders={"discursive_arena": "parliamentary debate"},
        )
        prompt = build_act1_prompt(build_act1_evidence(state))
        assert "parliamentary debate" in prompt
        assert "type de discours" not in prompt
        assert "other" not in prompt.lower()

    @pytest.mark.parametrize("value", ["unknown", "None", "n/a"])
    def test_placeholder_type_is_left_out_once_the_genre_is_known(self, value):
        """The type line said « non renseigné » above a genre the state names:
        three panel documents of ten, and both first acts of the one re-read
        wrote that the genre is not recorded."""
        state = _state(
            source_metadata={"discourse_type": value, "era": value},
            stakes_and_stakeholders={"discursive_arena": "parliamentary debate"},
        )
        view = build_act1_evidence(state).metadata
        assert "type de discours" not in view
        assert view["époque"] == "non renseigné"

    def test_placeholder_type_stays_when_no_genre_is_known(self):
        view = build_act1_evidence(
            _state(source_metadata={"discourse_type": "unknown"})
        ).metadata
        assert view["type de discours"] == "non renseigné"

    def test_specific_discourse_type_remains_visible(self):
        state = _state(source_metadata={"discourse_type": "scientific"})
        prompt = build_act1_prompt(build_act1_evidence(state))
        assert "type de discours" in prompt
        assert "scientific" in prompt


class TestGenreDerivation:
    def test_arena_takes_precedence(self):
        # The arena (concrete domain) wins over the register (Aristotelian mode)
        # because taxonomy common_contexts encode domains — a register alone
        # never narrows the families offered.
        state = _state(
            stakes_and_stakeholders={
                "rhetorical_register": "Polémique",
                "discursive_arena": "marketing",
            }
        )
        genre, src = _derive_genre(state)
        assert genre == "marketing"
        assert src == "discursive_arena"

    def test_register_used_when_arena_absent(self):
        state = _state(
            stakes_and_stakeholders={
                "rhetorical_register": "Délibératif",
                "discursive_arena": "",
            }
        )
        genre, src = _derive_genre(state)
        assert genre == "délibératif"
        assert src == "rhetorical_register"

    def test_metadata_fallback(self):
        state = _state(
            source_metadata={"genre": "Plaidoyer"},
            stakes_and_stakeholders={"rhetorical_register": "", "discursive_arena": ""},
        )
        genre, src = _derive_genre(state)
        assert genre == "plaidoyer"
        assert "source_metadata" in src

    def test_unknown_when_nothing_present(self):
        genre, src = _derive_genre(_state())
        assert genre == "__unknown__"
        assert src == ""


# ============================================================================
# build_act1_evidence — deterministic framing bundle
# ============================================================================


class TestBuildEvidence:
    def test_metadata_is_opaque_view(self):
        ev = build_act1_evidence(_political_state())
        # #3311 — the view is keyed by READER LABELS, never the raw keys.
        assert ev.metadata["speaker role"] == "locuteur en autorité"

    def test_stakes_and_stakeholders_populated(self):
        ev = build_act1_evidence(_political_state())
        assert ev.has_stakes is True
        assert ev.stakeholders[0].role == "locuteur"

    def test_long_stake_truncated(self):
        long_stake = "y" * 500
        state = _state(
            stakes_and_stakeholders={
                "rhetorical_register": "politique",
                "stakes": [{"description": long_stake}],
                "stakeholders": [],
            }
        )
        ev = build_act1_evidence(state)
        assert ev.stakes[0].endswith("[…]")
        assert len(ev.stakes[0]) <= 205

    def test_no_stakes_flag(self):
        ev = build_act1_evidence(_state())
        assert ev.has_stakes is False

    def test_a_known_genre_narrows_the_families_offered(self):
        ev = build_act1_evidence(_political_state())
        assert ev.spectrum_available is True
        assert len(ev.expected_spectrum) < len(_load_families())
        assert any(f.family_id == "authority_popularity" for f in ev.expected_spectrum)


class TestPrivacy:
    @pytest.mark.parametrize(
        "deanonymized,expect_opaque", [(True, False), (False, True)]
    )
    def test_opaque_directive_gated_by_deanonymized(self, deanonymized, expect_opaque):
        # Epic #1258 / Track 1 #1259 — the opaque-ID directive is present only
        # when the working state is NOT deanonymized (False restores it
        # verbatim; True drops it so the readable restitution names the real
        # speaker). The weaving rule + fail-loud instruction are always present.
        state = _political_state()
        state.deanonymized = deanonymized
        ev = build_act1_evidence(state)
        prompt = build_act1_prompt(ev)
        assert ("OPAQUES" in prompt) == expect_opaque  # FB-34 directive
        assert "TISSAGE" in prompt  # §4 weaving rule (always)
        assert "HONNÊTETÉ" in prompt  # fail-loud instruction (always)

    def test_long_metadata_truncated_in_prompt(self):
        state = _state(source_metadata={"genre": "x" * 500})
        ev = build_act1_evidence(state)
        prompt = build_act1_prompt(ev)
        assert "x" * 500 not in prompt


# ============================================================================
# weave_act1_framing — fail-loud
# ============================================================================


class TestWeaveFailLoud:
    def test_llm_error_returns_empty_with_its_cause(self):
        ev = build_act1_evidence(_political_state())
        out = asyncio.get_event_loop().run_until_complete(
            weave_act1_framing(ev, _raising_llm(RuntimeError("boom")))  # type: ignore[arg-type]
        )
        assert out.narrative == ""
        assert "RuntimeError" in out.failure

    def test_llm_empty_returns_empty_as_mute(self):
        ev = build_act1_evidence(_political_state())
        out = asyncio.get_event_loop().run_until_complete(
            weave_act1_framing(ev, _stub_llm(""))  # type: ignore[arg-type]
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
            build_act1_framing(
                _political_state(),
                llm_callable=_raising_llm(TimeoutError("sk-SENTINEL-2345")),  # type: ignore[arg-type]
            )
        )
        mute = run(build_act1_framing(_political_state(), llm_callable=_stub_llm("")))  # type: ignore[arg-type]
        assert raised.status == mute.status == "unavailable"
        assert raised.narrative == mute.narrative == ""
        assert mute.degraded["act1_framing"] == (
            "Cadrage indisponible — le LLM n'a rien produit (fail-loud, #1108)."
        )
        assert "TimeoutError" in raised.degraded["act1_framing"]
        assert "n'a rien produit" not in raised.degraded["act1_framing"]
        assert "sk-SENTINEL-2345" not in raised.degraded["act1_framing"]


# ============================================================================
# build_act1_framing — orchestrator + §4 self-check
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
            build_act1_framing(
                _political_state(),
                llm_callable=_length_llm(""),  # type: ignore[arg-type]
            )
        )
        assert out.status == "unavailable"
        assert out.narrative == ""
        assert "n'a rien produit" not in out.degraded["act1_framing"]
        assert "finish_reason=length" in out.degraded["act1_framing"]
        assert "épuisé avant le premier mot" in out.degraded["act1_framing_cut_length"]

    def test_a_truncated_act_is_marked_cut_and_keeps_its_text(self):
        run = asyncio.get_event_loop().run_until_complete
        out = run(
            build_act1_framing(
                _political_state(),
                llm_callable=_length_llm(_WOVEN_FRAMING),  # type: ignore[arg-type]
            )
        )
        assert "act1_framing_cut_length" in out.degraded
        assert "coupé au milieu du texte" in out.degraded["act1_framing_cut_length"]
        assert out.narrative, "the text written before the cut is kept"
        # Control: the same text without a length stop carries no cut code —
        # the mark is the stop's, not the text's.
        whole = run(
            build_act1_framing(_political_state(), llm_callable=_stub_llm(_WOVEN_FRAMING))  # type: ignore[arg-type]
        )
        assert "act1_framing_cut_length" not in whole.degraded


class TestBuildFraming:
    def test_no_llm_is_fail_loud_unavailable(self):
        result = asyncio.get_event_loop().run_until_complete(
            build_act1_framing(_political_state(), llm_callable=None)
        )
        assert result.status == "unavailable"
        assert result.narrative == ""
        assert "act1_framing" in result.degraded

    def test_woven_framing_passes_gate_self_check(self):
        """DoD: the conducted framing passes our own §4 gate."""
        result = asyncio.get_event_loop().run_until_complete(
            build_act1_framing(
                _political_state(), llm_callable=_stub_llm(_WOVEN_FRAMING)  # type: ignore[arg-type]
            )
        )
        assert result.status == "woven"
        assert result.narrative == _WOVEN_FRAMING
        assert result.gate_verdict is not None
        assert result.gate_verdict.band == "PASS", result.gate_verdict.reasons

    def test_enumeration_is_detected_honestly(self):
        result = asyncio.get_event_loop().run_until_complete(
            build_act1_framing(
                _political_state(), llm_callable=_stub_llm(_ENUMERATION)  # type: ignore[arg-type]
            )
        )
        assert result.status == "woven"
        assert result.gate_verdict is not None
        assert result.gate_verdict.band == "FAIL"
        assert result.degraded

    def test_no_stakes_recorded_as_degraded(self):
        state = _political_state()
        state.stakes_and_stakeholders = {
            "stakes": [],
            "stakeholders": [],
            "rhetorical_register": "",
            "discursive_arena": "",
        }
        result = asyncio.get_event_loop().run_until_complete(
            build_act1_framing(state, llm_callable=_stub_llm(_WOVEN_FRAMING))  # type: ignore[arg-type]
        )
        assert any("enjeux" in v.lower() for v in result.degraded.values())


# ============================================================================
# The woven fixture passes the gate independently (belt + braces)
# ============================================================================


class TestWovenFixtureIsGateCompliant:
    def test_woven_framing_passes_gate_directly(self):
        gate = ReadabilityGate()
        verdict = gate.check_body(_WOVEN_FRAMING)
        assert verdict.passed, verdict.reasons

    def test_enumeration_fails_gate_directly(self):
        gate = ReadabilityGate()
        verdict = gate.check_body(_ENUMERATION)
        assert not verdict.passed


# ============================================================================
# DoD (d): state.act1_framing is consumed by the R6 renderer end-to-end.
# ============================================================================


class TestConsumedByRenderer:
    def test_state_act1_flows_to_renderer(self):
        from argumentation_analysis.reporting.restitution.acts import RestitutionActs
        from argumentation_analysis.reporting.restitution.renderer import (
            render_restitution_report,
        )

        state = SimpleNamespace(act1_framing=_WOVEN_FRAMING)
        acts = RestitutionActs(source_id="doc_A", act1_framing=state.act1_framing)
        report = render_restitution_report(acts)
        assert _WOVEN_FRAMING.splitlines()[0] in report.markdown
        # act2/act3 are missing → reported honestly, not silently dropped.
        assert (
            "indisponible" in report.markdown.lower()
            or "acte" in report.markdown.lower()
        )


# ============================================================================
# R5 volet-2 (#1139) — virtuous mode: Acte I anticipates "what could derail
# but doesn't" (spec §5).
# ============================================================================


def _virtuous_state() -> SimpleNamespace:
    """A virtuous text with framing: political genre + measured virtues, no fallacies.

    #2975 — the fallacy pass's coverage record (#2966) covers both units:
    without it the flag would read clean-by-absence, the defect this change
    closes.
    """
    s = _political_state()
    s.identified_fallacies = {}  # zero localized fallacies
    s.analysis_coverage = {"fallacy_per_argument": {"unit_ids": ["arg_1", "arg_2"]}}
    s.argument_quality_scores = {
        "arg_1": {"overall": 8.0, "scores": {"clarte": 8.0, "coherence": 8.0}},
        "arg_2": {"overall": 7.5, "scores": {"pertinence": 7.5}},
    }
    return s


class TestVirtuousMode:
    def test_virtuous_state_flagged(self):
        ev = build_act1_evidence(_virtuous_state())
        assert ev.virtuous_mode is not None
        assert ev.virtuous_mode.is_virtuous is True

    def test_non_virtuous_state_not_flagged(self):
        # _political_state has no quality scores → not virtuous (empty-run guard)
        ev = build_act1_evidence(_political_state())
        assert ev.virtuous_mode is not None
        assert ev.virtuous_mode.is_virtuous is False

    def test_prompt_shifts_to_anticipated_but_no_derailment(self):
        ev = build_act1_evidence(_virtuous_state())
        prompt = build_act1_prompt(ev)
        assert "MODE VIRTUEUX" in prompt
        assert "dérape pas" in prompt
        assert "l'anticipation ne s'est pas concrétisée" in prompt
        assert "Cadre donc le" not in prompt
        assert "dis ce qui aurait pu déraper" not in prompt
        # non-virtuous: no virtuous shift
        ev2 = build_act1_evidence(_political_state())
        assert "MODE VIRTUEUX" not in build_act1_prompt(ev2)

    def test_virtuous_result_carries_positive_marker(self):
        """The virtue is reported as a virtue — and NOT as a degradation.

        This assertion was ``"act1_virtuous_mode" in result.degraded`` while
        ``degraded`` doubled as a notes bag that nobody read. #1608 promoted it
        to a verdict: the invoker publishes ``bool(degraded)`` and the collector
        strips the capability out of ``capabilities_used``. Filing a virtue
        there made the best-case act report as degraded, so the marker moves to
        its own field — which this test already asserted.
        """
        result = asyncio.get_event_loop().run_until_complete(
            build_act1_framing(
                _virtuous_state(), llm_callable=_stub_llm(_WOVEN_FRAMING)  # type: ignore[arg-type]
            )
        )
        assert result.is_virtuous is True
        assert result.status == "woven"
        assert "act1_virtuous_mode" not in result.degraded
        # The predicate the consumer actually evaluates (#1608): a virtuous act
        # must not raise it. Asserting the published bool, not just the key.
        assert bool(result.degraded) is False
