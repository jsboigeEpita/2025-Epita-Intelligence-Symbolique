"""Tests for DeepSynthesisAgent — 9-section template-driven synthesis.

Tests use a fixture UnifiedAnalysisState with data covering all 9 sections.
No real LLM calls — pure template logic verification.

Agent instantiation is NOT tested directly (requires real SK kernel).
Section builders are tested via static method calls on the class.
"""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, create_autospec

import pytest
from semantic_kernel import Kernel

from argumentation_analysis.core.shared_state import UnifiedAnalysisState
from argumentation_analysis.agents.core.synthesis.deep_synthesis_agent import (
    DeepSynthesisAgent,
)
from argumentation_analysis.agents.core.synthesis.deep_synthesis_models import (
    DeepSynthesisReport,
    SourceOverview,
    ArgumentMapEntry,
    FallacyDiagnosis,
    FormalFinding,
    DungStructure,
    BeliefRetraction,
    CounterArgumentEntry,
    CrossTextParallel,
)


def _make_fixture_state() -> UnifiedAnalysisState:
    """Build a fixture state with data in every analysis dimension."""
    state = UnifiedAnalysisState(
        "The speaker argues that national sovereignty requires immediate action. "
        "They claim that foreign powers threaten our independence. "
        "However, the evidence shows cooperation yields better outcomes. "
        "We must defend our borders against external interference."
    )

    # Arguments (Section 2)
    state.add_argument("National sovereignty requires immediate action")
    state.add_argument("Foreign powers threaten our independence")
    state.add_argument("Cooperation yields better outcomes")
    state.add_argument("We must defend our borders against external interference")

    # Fallacies (Section 3)
    state.add_fallacy(
        "ad hominem",
        "Attacks foreign powers instead of addressing the argument",
        "arg_1",
    )
    state.add_fallacy(
        "slippery slope",
        "Suggests sovereignty loss without evidence of causal chain",
        "arg_2",
    )

    # Belief sets + query log (Section 4)
    state.add_belief_set("propositional", "p => q\np")
    state.query_log.append(
        {
            "log_id": "log_1",
            "belief_set_id": "bs_1",
            "query": "q",
            "raw_result": "ENTAILMENT: q is entailed",
        }
    )

    # Propositional analysis (Section 4) — #1636: build via the real writer
    # so the test exercises the same key shape the production code reads.
    # ``axioms``/``queries``/``results`` were phantom keys (no producer) and
    # the dict literal masked the bug. The real writer stores ``formulas``
    # + ``satisfiable``; downstream _build_formal_findings maps those into
    # the FormalFinding fields.
    state.add_propositional_analysis_result(
        formulas=["p => q", "p"],
        satisfiable=True,
        model={"p": True, "q": True},
    )

    # Dung framework (Section 5)
    state.add_dung_framework(
        name="main_framework",
        arguments=["arg_1", "arg_2", "arg_3", "arg_4"],
        attacks=[["arg_3", "arg_1"], ["arg_3", "arg_2"]],
        extensions={
            "grounded": ["arg_3", "arg_4"],
            "preferred": [["arg_3", "arg_4"]],
            "stable": [["arg_3", "arg_4"]],
        },
    )

    # JTMS beliefs + retractions (Section 6). #3178 — the chain carries
    # {trigger, retracted, cascaded, reason}; ``belief_name`` was a key the
    # producer never wrote.
    state.add_jtms_belief("sovereignty_threatened", True, ["arg_1 supports"])
    state.jtms_retraction_chain.append(
        {
            "trigger": "Contradicted by cooperation evidence (arg_3)",
            "retracted": ["sovereignty_threatened"],
            "cascaded": [],
            "reason": "directly set to False",
        }
    )

    # Counter-arguments (Section 7)
    state.add_counter_argument(
        original_arg="Foreign powers threaten our independence",
        counter_content="Historical data shows alliances strengthen sovereignty",
        strategy="counter-example",
        score=8.5,
    )

    # Quality scores (for weakest-arg detection in Section 7).
    # Per #1942: overall = sum(per-virtue [0, 1] scores).
    state.add_quality_score("arg_1", {"clarity": 0.20, "relevance": 0.10}, 0.30)
    state.add_quality_score("arg_2", {"clarity": 0.35, "relevance": 0.40}, 0.75)

    return state


def _build_report_from_state(state, meta=None):
    """Build a full report using static method calls (no agent instantiation)."""
    Cls = DeepSynthesisAgent
    meta = meta or {}
    report = DeepSynthesisReport(
        source_overview=Cls._build_source_overview(state, meta),
        argument_map=Cls._build_argument_map(state),
        fallacy_diagnoses=Cls._build_fallacy_diagnoses(state),
        formal_findings=Cls._build_formal_findings(state),
        dung_structure=Cls._build_dung_structure(state),
        belief_retractions=Cls._build_belief_retractions(state),
        counter_arguments=Cls._build_counter_arguments(state),
        cross_text_parallels=Cls._build_cross_text_parallels(state),
    )
    # FB-31 #1108: Section 9 has no LLM in the static-builder path → fail-loud.
    # The count-template fallback (_build_final_synthesis) was removed; the
    # status says "unavailable" and final_synthesis stays empty.
    report.final_synthesis = ""
    report.final_synthesis_status = "unavailable"
    report.total_state_fields = Cls._count_state_fields(state)
    report.sections_populated = Cls._count_populated_sections(report)
    return report


# =========================================================================
# Test: Helpers
# =========================================================================


class TestHelpers:

    def test_fallacy_family(self):
        assert DeepSynthesisAgent._fallacy_family("ad hominem attack") == "relevance"
        assert DeepSynthesisAgent._fallacy_family("hasty generalization") == "inductive"
        assert DeepSynthesisAgent._fallacy_family("slippery slope") == "causal"
        assert DeepSynthesisAgent._fallacy_family("straw man") == "presumption"
        assert DeepSynthesisAgent._fallacy_family("unknown thing") == "other"

    def test_fallacy_family_real_labels_french(self):
        """Labels the per-arg detector actually emits (FR) must not fall to 'other'.

        These are verbatim leaf names observed in dense-corpus reports that the
        old 11-keyword English map dumped into `fallacy/other/...`.
        """
        ff = DeepSynthesisAgent._fallacy_family
        assert ff("Sophisme génétique") == "relevance"
        assert ff("Simplification causale") == "causal"
        assert ff("Causalité insuffisante / post hoc") == "causal"
        assert ff("Théorie du complot") == "causal"
        assert ff("généralisation hâtive") == "inductive"
        assert ff("Suppression des preuves (cherry picking)") == "inductive"
        assert ff("Illusion de regroupement") == "inductive"
        assert ff("Faux dilemme") == "presumption"
        assert ff("Enthymême invalide") == "presumption"
        assert ff("Argument du package") == "presumption"
        assert ff("Appel au peuple (argumentum ad populum)") == "relevance"
        assert ff("Appel à l'émotion") == "relevance"
        assert ff("Mauvaise étiquetage") == "ambiguity"
        assert ff("tromperie implicite") == "ambiguity"

    def test_fallacy_family_real_labels_english(self):
        ff = DeepSynthesisAgent._fallacy_family
        assert ff("Genetic fallacy") == "relevance"
        assert ff("Causal oversimplification") == "causal"
        assert ff("post hoc ergo propter hoc") == "causal"
        assert ff("Appeal to fear / incitement") == "relevance"
        assert ff("Naturalistic fallacy (is→ought)") == "presumption"

    def test_fallacy_family_ordering_disambiguation(self):
        """Generic 'appel'/'appeal' must not shadow more specific families."""
        ff = DeepSynthesisAgent._fallacy_family
        # 'anecdote' (inductive) wins over the bare 'appel' relevance catch-all
        assert ff("appel à l'anecdote") == "inductive"
        # 'conséquences' (presumption) wins over bare 'appel'
        assert ff("Appel aux conséquences") == "presumption"
        # 'temporalité-cause' (causal) wins over bare 'appel'
        assert ff("Appel à la temporalité-cause") == "causal"
        # bare appeal still resolves to relevance as last resort
        assert ff("appel vague non spécifié") == "relevance"
        # genuinely unknown stays 'other'
        assert ff("Type Inconnu") == "other"

    def test_count_populated_sections_empty(self):
        report = DeepSynthesisReport()
        assert DeepSynthesisAgent._count_populated_sections(report) == 0

    def test_count_populated_sections_partial(self):
        report = DeepSynthesisReport()
        report.source_overview = SourceOverview(length_chars=100)
        report.argument_map = [ArgumentMapEntry(arg_id="a1", description="test")]
        assert DeepSynthesisAgent._count_populated_sections(report) == 2

    def test_argument_map_entry_has_no_outgoing_attack_field(self):
        """#2134: ``attacks`` promised arg→arg edges the state never carries.

        Every attacker ever keyed in ``_build_argument_map`` is a synthetic
        node (``fallacy_*`` / ``counter_*``) — the incoming direction
        records that, and no argument→argument edge source exists anywhere
        in the analysis state. The field was serialized as ``attacks: []``
        on 100% of entries, which a dict reader could only misread as
        "no argument attacks another". This guard keeps the direction out
        until a real edge source exists.
        """
        entry = ArgumentMapEntry(arg_id="a1", description="d")
        assert not hasattr(entry, "attacks")
        assert set(vars(entry)) == {"arg_id", "description", "attacked_by"}

    def test_count_state_fields(self):
        state = _make_fixture_state()
        count = DeepSynthesisAgent._count_state_fields(state)
        assert count > 0  # at least args + fallacies + beliefs


# =========================================================================
# Test: Section builders (1–9)
# =========================================================================


class TestSectionBuilders:

    @pytest.fixture
    def state(self):
        return _make_fixture_state()

    def test_s1_source_overview(self, state):
        meta = {
            "opaque_id": "corpus_dense_A",
            "era": "2020-2025",
            "language": "en",
            "discourse_type": "populist",
        }
        so = DeepSynthesisAgent._build_source_overview(state, meta)
        assert so.opaque_id == "corpus_dense_A"
        assert so.language == "en"
        assert so.discourse_type == "populist"
        assert so.length_chars > 0
        assert so.length_words > 0
        assert "corpus_dense_A" in so.contextual_frame

    def test_s2_argument_map(self, state):
        amap = DeepSynthesisAgent._build_argument_map(state)
        assert len(amap) == 4
        for entry in amap:
            assert entry.arg_id.startswith("arg_")
            assert not hasattr(entry, "stance")  # #2346

    def test_s3_fallacy_diagnoses(self, state):
        diags = DeepSynthesisAgent._build_fallacy_diagnoses(state)
        assert len(diags) == 2
        for d in diags:
            assert d.taxonomy_path.startswith("fallacy/")
            assert len(d.impacted_args) > 0

    def test_s3_neural_detections_join_the_diagnoses(self, state):
        """#1626 item 1 — neural_detect's whole-text detections reach the
        conclusion's diagnoses. Same state ± ``neural_fallacy_scores`` ⇒ the
        diagnosis set differs by exactly the neural entry: no span, no
        argument anchor (the Track NN adjudication files that shape as
        "claimed / wide-net"), provenance visible in the commentary."""
        before = DeepSynthesisAgent._build_fallacy_diagnoses(state)
        state.add_neural_fallacy_score(
            text_segment="",
            label="Appel à la pitié",
            confidence=0.87,
            detector="self_hosted_llm",
        )
        after = DeepSynthesisAgent._build_fallacy_diagnoses(state)
        assert len(after) == len(before) + 1
        neural_entries = [d for d in after if d not in before]
        assert len(neural_entries) == 1
        ne = neural_entries[0]
        assert ne.fallacy_id == "nf_1"
        assert ne.taxonomy_path.startswith("fallacy/")
        assert "Appel à la pitié" in ne.taxonomy_path
        assert ne.impacted_args == []
        assert "self_hosted_llm" in ne.commentary

    def test_s3_neural_scores_change_the_rendered_conclusion(self, state):
        """#1626 item 1 — the OUTPUT differs, not just the write: two full
        reports from the same state ± one neural detection render two
        different conclusions (the Section 4 fallacy count moves)."""
        report_without = _build_report_from_state(state)
        state.add_neural_fallacy_score(
            text_segment="",
            label="Appel à la pitié",
            confidence=0.87,
            detector="self_hosted_llm",
        )
        report_with = _build_report_from_state(state)
        assert report_with.fallacy_diagnoses != report_without.fallacy_diagnoses
        md_without = DeepSynthesisAgent.render_markdown(report_without)
        md_with = DeepSynthesisAgent.render_markdown(report_with)
        assert md_with != md_without

    def test_s3_unmeasured_neural_confidence_says_unmeasured(self, state):
        """#3029 (b) — a neural detection whose confidence was never measured
        renders as « non mesurée » in the conclusion, never as a fabricated
        0.50 (the plugin path used to fill 0.5/0.7 the moment the model gave
        none, so the value printed as a measurement)."""
        state.neural_fallacy_scores.append(
            {
                "id": "nf_1",
                "text_segment": "",
                "label": "Appel à la pitié",
                "confidence": None,
                "detector": "self_hosted_llm",
            }
        )
        report = _build_report_from_state(state)
        report.report_timestamp = "2026-01-01T05:37:40.003265"
        md = DeepSynthesisAgent.render_markdown(report)
        diagnosis = md.split("## 3. Fallacy Diagnosis by Family", 1)[1].split(
            "## 4.", 1
        )[0]
        assert "non mesurée" in diagnosis, (
            "#3029: the conclusion must name the unmeasured confidence, "
            "not print a number"
        )
        assert (
            "0.50" not in diagnosis and "0.00" not in diagnosis
        ), "#3029: a fabricated confidence must not appear as a measurement"

    def test_s4_formal_findings(self, state):
        findings = DeepSynthesisAgent._build_formal_findings(state)
        assert len(findings) >= 1
        pl_findings = [f for f in findings if f.logic_type == "PL"]
        assert len(pl_findings) >= 1
        assert len(pl_findings[0].axioms) > 0

    def test_s5_dung_structure(self, state):
        dung = DeepSynthesisAgent._build_dung_structure(state)
        assert len(dung.arguments) == 4
        assert len(dung.attacks) == 2
        assert len(dung.grounded_extension) == 2
        assert "arg_3" in dung.grounded_extension
        assert len(dung.interpretation) > 0

    def test_s6_belief_retractions(self, state):
        retractions = DeepSynthesisAgent._build_belief_retractions(state)
        assert len(retractions) == 1
        assert retractions[0].belief_name == "sovereignty_threatened"

    def test_s7_counter_arguments(self, state):
        cas = DeepSynthesisAgent._build_counter_arguments(state)
        assert len(cas) == 1
        assert cas[0].score == 8.5
        assert cas[0].strategy == "counter-example"

    def test_s8_cross_text_parallels_empty(self, state):
        parallels = DeepSynthesisAgent._build_cross_text_parallels(state)
        assert parallels == []
        # #2344: no phase writes the field, so the real state says "not computed".
        assert DeepSynthesisAgent._cross_text_parallels_status(state) == (
            "not_computed"
        )

    def test_s9_final_synthesis_fail_loud_no_llm(self, state):
        """FB-31 #1108: without an LLM, Section 9 is FAIL-LOUD — final_synthesis
        is empty, status is "unavailable", and the rendered markdown contains
        NO count-prose ("identified **N arguments**…"). The previous count-
        template fallback was a determinization residue (#1109) emitting an
        identical f-string regardless of model; it is deleted, not replaced."""
        report = _build_report_from_state(state)
        # Fail-loud contract: empty synthesis + explicit status
        assert report.final_synthesis == ""
        assert report.final_synthesis_status == "unavailable"
        # Anti-theater: the markdown must NOT dress up counts as synthesis.
        md = DeepSynthesisAgent.render_markdown(report)
        count_marker = "identified **"  # the count-template's signature phrasing
        assert count_marker not in md, (
            "FB-31 NEGATIVE CONTROL FAILED: count-prose found in rendered "
            "markdown despite the no-LLM path — template imposture not removed."
        )
        # Fail-loud surfaces the explicit status in the Section 9 block (mirrors
        # the grounded-synthesis block). "## 1."/"## 6." are legitimate report
        # sections (Source Overview, Belief Revision Trace) — NOT the deleted
        # synthesis template — so they are not the distinguishing marker here.
        assert "## 9. Final Synthesis" in md
        assert "unavailable" in md, (
            "FB-31: Section 9 must surface its fail-loud status explicitly, "
            "not a generic 'not generated' fallback."
        )

    def test_s9_final_synthesis_status_field_serialized(self, state):
        """FB-31 #1108: final_synthesis_status is part of the report's dict
        serialization (mirrors grounded_synthesis_status) so downstream
        consumers can branch on it rather than guessing from prose."""
        report = _build_report_from_state(state)
        d = report.to_dict()
        assert "final_synthesis_status" in d
        assert d["final_synthesis_status"] == "unavailable"


# =========================================================================
# Test: #1636 — _build_formal_findings maps real producer keys
# =========================================================================


class TestFormalFindingsMapping1636:
    """#1636: deep_synthesis used to read phantom keys (``axioms``,
    ``queries``, ``results``, ``inconsistency_measures``, ``linked_args``)
    that no writer produced for PL/FOL/Modal — every FormalFinding shipped
    as ``axioms=0 results=``. These tests build state via the real
    ``add_*_analysis_result`` writers and assert the formal channel now
    reflects the real verdict and formula count."""

    def test_pl_satisfiable_true_propagates_as_SAT_verdict(self):
        state = UnifiedAnalysisState("test text")
        state.add_propositional_analysis_result(
            formulas=["p => q", "p"],
            satisfiable=True,
            model={"p": True, "q": True},
        )
        findings = DeepSynthesisAgent._build_formal_findings(state)
        pl = [f for f in findings if f.logic_type == "PL"]
        assert len(pl) == 1
        assert pl[0].axioms == ["p => q", "p"]
        assert pl[0].results == ["SAT"]

    def test_pl_satisfiable_false_states_the_translation_limit(self):
        state = UnifiedAnalysisState("test text")
        state.add_propositional_analysis_result(
            formulas=["p AND NOT p"],
            satisfiable=False,
        )
        findings = DeepSynthesisAgent._build_formal_findings(state)
        pl = [f for f in findings if f.logic_type == "PL"]
        assert pl == []  # #4207: our contradictory translation is not a finding.

    def test_pl_unverified_does_not_fabricate_verdict(self):
        """Anti-#1019: satisfiable=None must NOT collapse to a verdict. The
        pre-fix code didn't have this code path; the dict-literal test fixture
        masked the bug by always providing a verdict."""
        state = UnifiedAnalysisState("test text")
        state.add_propositional_analysis_result(
            formulas=["p"],
            satisfiable=None,
        )
        findings = DeepSynthesisAgent._build_formal_findings(state)
        pl = [f for f in findings if f.logic_type == "PL"]
        # No verdict → results stays empty (the honest "I don't know" signal).
        assert pl[0].results == []
        assert pl[0].axioms == ["p"]

    def test_fol_consistent_true_propagates(self):
        state = UnifiedAnalysisState("test text")
        state.add_fol_analysis_result(
            formulas=["forall x. P(x) => P(x)"],
            consistent=True,
            inferences=[],
            confidence=1.0,
        )
        findings = DeepSynthesisAgent._build_formal_findings(state)
        fol = [f for f in findings if f.logic_type == "FOL"]
        assert len(fol) == 1
        assert fol[0].axioms == ["forall x. P(x) => P(x)"]
        assert fol[0].results == ["consistent"]

    def test_fol_unverified_does_not_fabricate(self):
        state = UnifiedAnalysisState("test text")
        state.add_fol_analysis_result(
            formulas=["P(a)"],
            consistent=None,
            inferences=[],
        )
        findings = DeepSynthesisAgent._build_formal_findings(state)
        fol = [f for f in findings if f.logic_type == "FOL"]
        assert fol[0].results == []

    def test_modal_valid_true_propagates(self):
        state = UnifiedAnalysisState("test text")
        state.add_modal_analysis_result(
            formulas=["[]p"],
            valid=True,
            modalities=[],
        )
        findings = DeepSynthesisAgent._build_formal_findings(state)
        modal = [f for f in findings if f.logic_type == "Modal"]
        assert modal[0].results == ["valid"]

    def test_modal_unverified_does_not_fabricate(self):
        state = UnifiedAnalysisState("test text")
        state.add_modal_analysis_result(
            formulas=["<>p"],
            valid=None,
            modalities=[],
        )
        findings = DeepSynthesisAgent._build_formal_findings(state)
        modal = [f for f in findings if f.logic_type == "Modal"]
        assert modal[0].results == []

    def test_phantom_fields_default_to_empty(self):
        """#1636 anti-pendule: queries / inconsistency_measures / linked_args
        have no producer for solver-produced PL/FOL/Modal entries. They are
        set to empty defaults, NOT mapped from ``axiom_count`` or fabricated.
        The belief_sets branch (separate producer) is the only legitimate
        source for those fields; this test scopes to the solver branch."""
        state = UnifiedAnalysisState("test text")
        state.add_propositional_analysis_result(
            formulas=["p"],
            satisfiable=True,
            axiom_count=3,
            query_count=2,
        )
        findings = DeepSynthesisAgent._build_formal_findings(state)
        pl = [f for f in findings if f.logic_type == "PL"]
        assert pl[0].queries == []
        assert pl[0].inconsistency_measures == {}
        assert pl[0].linked_args == []
        # axiom_count / query_count are provenance for the writer, NOT for
        # the FormalFinding (they're counts, not formula/result content).
        assert pl[0].axioms == ["p"]

    def test_artifact_fields_distinguishes_decided_from_absent(self):
        """#1636: ARTIFACT_FIELDS line for PL must NOT emit ``axioms=0
        results=`` (the old silent-failure signature) when the entry
        actually carries a verdict. A "decided" entry must say so."""
        state = UnifiedAnalysisState("test text")
        state.add_propositional_analysis_result(
            formulas=["p => q", "p"],
            satisfiable=True,
        )
        rendered = DeepSynthesisAgent.build_artifact_briefing(state)
        assert "formulas=2" in rendered, rendered
        assert "verdict=SAT" in rendered, rendered
        # Anti-#1019: never the broken "axioms=0 results=" signature.
        assert "axioms=0" not in rendered
        assert "results=" not in rendered

    def test_artifact_fields_marks_absent_verdict_honestly(self):
        """#1636: an entry with satisfiable=None must be visibly distinct
        from a decided entry — the old silent ``0`` would have masked this."""
        state = UnifiedAnalysisState("test text")
        state.add_propositional_analysis_result(
            formulas=["p"],
            satisfiable=None,
        )
        rendered = DeepSynthesisAgent.build_artifact_briefing(state)
        assert "verdict=absent" in rendered, rendered


# =========================================================================
# Test: Markdown rendering
# =========================================================================


class TestMarkdownRendering:

    def test_render_full_report(self):
        state = _make_fixture_state()
        meta = {
            "opaque_id": "test_corpus",
            "era": "2020s",
            "language": "en",
            "discourse_type": "populist",
        }
        report = _build_report_from_state(state, meta)

        md = DeepSynthesisAgent.render_markdown(report)

        assert "## 1. Source Overview" in md
        assert "## 2. Argument Map" in md
        assert "## 3. Fallacy Diagnosis" in md
        assert "## 4. Formal-Method Findings" in md
        assert "## 5. Dialectical Structure" in md
        assert "## 6. Belief Revision Trace" in md
        assert "## 7. Counter-Arguments" in md
        assert "## 8. Cross-Text Rhetorical Parallels" in md

    def test_render_minimum_length(self):
        state = _make_fixture_state()
        meta = {
            "opaque_id": "test_corpus",
            "era": "2020s",
            "language": "en",
            "discourse_type": "populist",
        }
        report = _build_report_from_state(state, meta)
        md = DeepSynthesisAgent.render_markdown(report)
        assert len(md) >= 1500

    def test_render_empty_state(self):
        state = UnifiedAnalysisState("Short text.")
        report = DeepSynthesisReport(
            source_overview=DeepSynthesisAgent._build_source_overview(state, {}),
        )
        md = DeepSynthesisAgent.render_markdown(report)
        assert "No arguments identified" in md
        assert "No fallacies detected" in md


# =========================================================================
# Test: Invoke callable
# =========================================================================


class TestInvokeCallable:

    def test_invoke_no_state(self):
        from argumentation_analysis.orchestration.invoke_callables import (
            _invoke_deep_synthesis,
        )

        result = asyncio.get_event_loop().run_until_complete(
            _invoke_deep_synthesis("", {})
        )
        assert "error" in result

    def test_invoke_with_state(self):
        from argumentation_analysis.orchestration.invoke_callables import (
            _invoke_deep_synthesis,
        )

        state = _make_fixture_state()
        context = {
            "_state_object": state,
            "source_metadata": {
                "opaque_id": "test",
                "era": "2020s",
                "language": "en",
                "discourse_type": "populist",
            },
        }
        result = asyncio.get_event_loop().run_until_complete(
            _invoke_deep_synthesis("", context)
        )
        assert "report" in result
        assert "markdown" in result
        assert result["sections_populated"] >= 4
        assert "## 1. Source Overview" in result["markdown"]


# =========================================================================
# Test: Convergence wiring (Track DD #637)
# =========================================================================


def _convergent_state() -> UnifiedAnalysisState:
    """State where arg_2 is flagged by 3 independent methods.

    arg_3 (added under #1942) spans the weak bar so the non-vacuity gate
    opens and 'qualite faible' fires on arg_2.
    """
    state = UnifiedAnalysisState("Discourse with a multiply-flawed argument.")
    state.add_argument("clean argument")  # arg_1 — no signals
    state.add_argument("multiply flawed argument")  # arg_2
    state.add_argument("balanced reference argument")  # arg_3 — opens non-vacuity gate
    state.add_fallacy("false_dilemma", "either/or framing", "arg_2")
    # Per #1942: overall = sum(per-virtue [0, 1]); fraction = 0.10 for arg_2.
    state.add_quality_score("arg_2", {"coherence": 0.10}, 0.10)
    state.add_quality_score("arg_3", {"coherence": 0.70}, 0.70)  # spans weak
    state.add_counter_argument(
        "multiply flawed argument",
        "reductio counter",
        "reductio",
        0.9,
        target_arg_id="arg_2",
    )
    # #3145: the counter counts as the third independent method only when the
    # recorded sample shows the axis discriminates — arg_3, sampled, got no
    # counter. Without this record the counter is cited and arg_2 scores 2.
    state.analysis_coverage = {
        "counter": {
            "k": 2,
            "N": 3,
            "bands_covered": 3,
            "bands_total": 3,
            "unit_ids": ["arg_2", "arg_3"],
        }
    }
    return state


class TestConvergenceWiring:
    """DeepSynthesisAgent surfaces cross-method convergent verdicts (#637)."""

    def test_build_convergent_verdicts_flags_multi_method_arg(self):
        verdicts, conclusion = DeepSynthesisAgent._build_convergent_verdicts(
            _convergent_state()
        )
        assert any(v.arg_id == "arg_2" for v in verdicts)
        top = verdicts[0]
        assert top.arg_id == "arg_2"
        assert top.score >= 3
        assert conclusion  # non-empty conclusion line

    def test_clean_arg_not_flagged(self):
        verdicts, _ = DeepSynthesisAgent._build_convergent_verdicts(_convergent_state())
        assert all(v.arg_id != "arg_1" for v in verdicts)

    def test_no_signals_returns_empty(self):
        state = UnifiedAnalysisState("solid discourse")
        state.add_argument("robust argument")
        state.add_quality_score("arg_1", {"clarity": 0.95}, 0.95)
        verdicts, conclusion = DeepSynthesisAgent._build_convergent_verdicts(state)
        assert verdicts == []
        assert "robuste" in conclusion or "robust" in conclusion.lower()

    def test_render_markdown_includes_convergent_section(self):
        state = _convergent_state()
        report = _build_report_from_state(state)
        report.convergent_verdicts, report.convergence_conclusion = (
            DeepSynthesisAgent._build_convergent_verdicts(state)
        )
        md = DeepSynthesisAgent.render_markdown(report)
        assert "## Convergent Verdicts (cross-method agreement)" in md
        # _convergent_state() flags arg_2 by 3 methods (sophisme + qualite faible
        # + contre-argument), so build_convergent_synthesis emits the substantive
        # variant ("Insight convergent sur ...") rather than the short variant
        # ("Verdict convergent sur ...") used for score == 2.
        assert "Insight convergent sur arg_2" in md

    def test_render_markdown_no_convergence_message(self):
        report = DeepSynthesisReport()
        md = DeepSynthesisAgent.render_markdown(report)
        assert "## Convergent Verdicts (cross-method agreement)" in md
        assert "resists cross-method scrutiny" in md

    def test_to_dict_includes_convergent_verdicts(self):
        state = _convergent_state()
        report = DeepSynthesisReport()
        report.convergent_verdicts, report.convergence_conclusion = (
            DeepSynthesisAgent._build_convergent_verdicts(state)
        )
        d = report.to_dict()
        assert "convergent_verdicts" in d
        assert "convergence_conclusion" in d
        assert d["convergent_verdicts"][0]["arg_id"] == "arg_2"

    def test_invoke_deep_synthesis_surfaces_convergence(self):
        from argumentation_analysis.orchestration.invoke_callables import (
            _invoke_deep_synthesis,
        )

        state = _convergent_state()
        result = asyncio.get_event_loop().run_until_complete(
            _invoke_deep_synthesis("", {"_state_object": state})
        )
        md = result["markdown"]
        # Structural contract (FB-32 #1112): the convergence section is present
        # and rendered — either via the LLM-conducted prose (now that
        # ``_invoke_deep_synthesis`` wires ``service_id="default"``) or the
        # template fallback. The exact prose string is LLM-dependent (variance
        # is the feature) so we assert structure, not frozen content.
        assert "Convergent Verdicts" in md
        report = result["report"]
        assert report[
            "convergent_verdicts"
        ], "convergent_verdicts must be populated for the cross-method fixture"
        # Fail-loud Section 9 is always surfaced (FB-31).
        assert "## 9. Final Synthesis" in md


class TestConvergenceProse:
    """Track GG #644 — wire CC's LLM prose into the convergence section.

    The section must render LLM prose when a kernel produces it, and fall back
    to the template verdict statements otherwise. ``_llm_convergence_prose`` is
    exercised against a stub bearing ``_llm_service_id`` + ``kernel`` so no real
    SK kernel is needed (consistent with this module's no-instantiation policy).
    """

    @staticmethod
    def _run(coro):
        return asyncio.get_event_loop().run_until_complete(coro)

    def test_prose_returned_when_kernel_present(self):
        kernel = create_autospec(Kernel, instance=True)
        kernel.get_prompt_execution_settings_from_service_id = MagicMock(
            return_value=MagicMock()
        )
        kernel.invoke_prompt = AsyncMock(
            return_value="POLISHED CONVERGENCE PROSE citing arg_2 across methods."
        )
        stub = SimpleNamespace(_llm_service_id="default", kernel=kernel)
        prose = self._run(
            DeepSynthesisAgent._llm_convergence_prose(stub, _convergent_state())
        )
        assert prose == "POLISHED CONVERGENCE PROSE citing arg_2 across methods."
        kernel.invoke_prompt.assert_awaited_once()

    def test_empty_when_no_llm_service(self):
        stub = SimpleNamespace(
            _llm_service_id=None, kernel=create_autospec(Kernel, instance=True)
        )
        prose = self._run(
            DeepSynthesisAgent._llm_convergence_prose(stub, _convergent_state())
        )
        assert prose == ""

    def test_empty_when_no_convergent_verdicts(self):
        # Clean state → build_convergent_synthesis yields no verdicts → no LLM call.
        state = UnifiedAnalysisState("solid discourse")
        state.add_argument("robust argument")
        state.add_quality_score("arg_1", {"clarity": 0.95}, 0.95)
        kernel = create_autospec(Kernel, instance=True)
        kernel.invoke_prompt = AsyncMock()
        stub = SimpleNamespace(_llm_service_id="default", kernel=kernel)
        prose = self._run(DeepSynthesisAgent._llm_convergence_prose(stub, state))
        assert prose == ""
        kernel.invoke_prompt.assert_not_awaited()

    def test_empty_on_llm_exception(self):
        kernel = create_autospec(Kernel, instance=True)
        kernel.get_prompt_execution_settings_from_service_id = MagicMock(
            return_value=MagicMock()
        )
        kernel.invoke_prompt = AsyncMock(side_effect=RuntimeError("LLM down"))
        stub = SimpleNamespace(_llm_service_id="default", kernel=kernel)
        prose = self._run(
            DeepSynthesisAgent._llm_convergence_prose(stub, _convergent_state())
        )
        assert prose == ""

    def test_render_uses_prose_when_present(self):
        state = _convergent_state()
        report = _build_report_from_state(state)
        report.convergent_verdicts, report.convergence_conclusion = (
            DeepSynthesisAgent._build_convergent_verdicts(state)
        )
        report.convergence_prose = (
            "LLM PROSE: arg_2 is undermined by three independent methods."
        )
        md = DeepSynthesisAgent.render_markdown(report)
        assert "LLM PROSE: arg_2 is undermined" in md
        # The template verdict statement is replaced by the prose, not duplicated.
        # _convergent_state() yields score == 3 → substantive "Insight" variant.
        assert "Insight convergent sur arg_2" not in md

    def test_render_falls_back_to_statements_without_prose(self):
        state = _convergent_state()
        report = _build_report_from_state(state)
        report.convergent_verdicts, report.convergence_conclusion = (
            DeepSynthesisAgent._build_convergent_verdicts(state)
        )
        assert report.convergence_prose == ""  # default
        md = DeepSynthesisAgent.render_markdown(report)
        # _convergent_state() yields score == 3 → substantive "Insight" variant.
        assert "Insight convergent sur arg_2" in md

    def test_to_dict_includes_convergence_prose(self):
        report = DeepSynthesisReport()
        report.convergence_prose = "some prose"
        d = report.to_dict()
        assert d["convergence_prose"] == "some prose"


class TestSystemPromptIntelligenceBriefing:
    """Track WW (#725): system prompt uses 6-section political-rhetorical structure."""

    def test_system_prompt_contains_intelligence_briefing(self):
        prompt = DeepSynthesisAgent.SYSTEM_PROMPT
        assert "intelligence" in prompt.lower()
        assert "briefing" in prompt.lower()

    def test_system_prompt_has_six_numbered_sections(self):
        prompt = DeepSynthesisAgent.SYSTEM_PROMPT
        assert "## 1." in prompt
        assert "## 2." in prompt
        assert "## 3." in prompt
        assert "## 4." in prompt
        assert "## 5." in prompt
        assert "## 6." in prompt

    def test_system_prompt_section_titles(self):
        prompt = DeepSynthesisAgent.SYSTEM_PROMPT
        assert "Contexte" in prompt
        assert "Enjeux" in prompt
        assert "Parties" in prompt
        assert "Ressorts" in prompt
        assert "spécialistes" in prompt  # 'spécialistes'
        assert "Lecture politique" in prompt

    def test_system_prompt_mentions_stakes_data(self):
        prompt = DeepSynthesisAgent.SYSTEM_PROMPT
        assert "stakes" in prompt.lower()
        assert "stakeholders" in prompt.lower() or "stakeholder" in prompt.lower()

    def test_system_prompt_anti_count_listing(self):
        assert "Do NOT list counts" in DeepSynthesisAgent.SYSTEM_PROMPT

    def test_system_prompt_opaque_ids_only(self):
        assert "opaque IDs only" in DeepSynthesisAgent.SYSTEM_PROMPT

    def test_system_prompt_eight_to_twelve_paragraphs(self):
        assert "8-12 paragraphs" in DeepSynthesisAgent.SYSTEM_PROMPT


# =========================================================================
# Test: WW #725 — 6-section political-rhetorical briefing
# =========================================================================


def _ww_fixture_state():
    """State with stakes, stakeholders, and convergence data for WW tests."""
    state = _make_fixture_state()
    state.stakes_and_stakeholders = {
        "stakes": [
            {
                "stake_type": "security",
                "description": "National sovereignty and border protection",
                "evidence_indices": [0],
            },
            {
                "stake_type": "political",
                "description": "Legitimacy of foreign policy stance",
                "evidence_indices": [1],
            },
        ],
        "stakeholders": [
            {"name": "Speaker_A", "role": "speaker", "stance": "for"},
            {"name": "Public_Z", "role": "audience", "stance": "against"},
        ],
        "rhetorical_register": "mobilization",
        "discursive_arena": "parliamentary debate",
    }
    return state


def _ww_build_report(state=None, meta=None):
    """Build a WW-era report with stakes and 6-section final synthesis."""
    state = state or _ww_fixture_state()
    meta = meta or {
        "opaque_id": "corpus_ww_A",
        "era": "2020s",
        "language": "en",
        "discourse_type": "political",
        "speaker": "Speaker_A",
        "venue": "parliamentary debate",
        "topic": "national sovereignty",
    }
    report = _build_report_from_state(state, meta)
    # Attach stakes data (normally done in synthesize())
    stakes_data = getattr(state, "stakes_and_stakeholders", {})
    if stakes_data and any(
        stakes_data.get(k) for k in ("stakes", "stakeholders", "rhetorical_register")
    ):
        report._raw_stakes = stakes_data
    else:
        report._raw_stakes = {}
    # FB-31 #1108: the count-template (_build_final_synthesis) was removed;
    # Section 9 is now LLM-conducted. In this no-LLM unit helper we leave the
    # synthesis empty and mark the status explicitly (fail-loud — NOT a
    # template masquerade). The stakes data attached above is still consumed
    # by the LLM prompt tests (TestLLMSynthesisPromptSixSections).
    report.final_synthesis = ""
    report.final_synthesis_status = "unavailable"
    return report


class TestSixSectionFailLoudNoLLM:
    """FB-31 #1108: with no LLM, Section 9 is fail-loud.

    Replaces the WW #725 template-fallback tests (``TestSixSectionBriefing`` /
    ``TestSixSectionEmptyState``). The count-template that dressed up empty
    state as six numbered ``## 1.``..``## 6.`` sections was the determinization
    residue (#1109/#1019) and has been removed. A spectacular synthesis is now
    LLM-conducted or absent — never a template masquerade.

    With no LLM available (the case for the static-builder path exercised here),
    ``final_synthesis`` is empty, ``final_synthesis_status`` says so explicitly,
    and the count-template block does not resurface.
    """

    def test_minimal_state_empty_synthesis_unavailable(self):
        """Minimal state + no LLM → empty synthesis, explicit 'unavailable'."""
        state = UnifiedAnalysisState("A short discourse about something.")
        report = _build_report_from_state(state)
        assert report.final_synthesis == ""
        assert report.final_synthesis_status == "unavailable"

    def test_no_count_template_residue(self):
        """The deleted count-template block must not resurface as synthesis."""
        state = UnifiedAnalysisState("A short discourse.")
        report = _build_report_from_state(state)
        # The signature count-template markers ("## 1. Context", "## 6. Lecture")
        # must not appear in the synthesis — that would mean the template was
        # reinstated (the very determinization residue this change removes).
        assert "## 1. Context" not in report.final_synthesis
        assert "## 6. Lecture" not in report.final_synthesis
        assert report.final_synthesis == ""

    def test_status_field_serialized_to_dict(self):
        """The fail-loud status is visible downstream via to_dict()."""
        state = UnifiedAnalysisState("A short discourse.")
        report = _build_report_from_state(state)
        d = report.to_dict()
        assert "final_synthesis_status" in d
        assert d["final_synthesis_status"] == "unavailable"
        assert d["final_synthesis"] == ""


class TestLLMSynthesisPromptSixSections:
    """WW #725: _llm_synthesis prompt feeds data for all 6 sections."""

    @staticmethod
    def _run(coro):
        return asyncio.get_event_loop().run_until_complete(coro)

    def test_prompt_contains_section_data_markers(self):
        """Verify the LLM prompt includes all 6 section data blocks."""
        from unittest.mock import AsyncMock, MagicMock

        kernel = create_autospec(Kernel, instance=True)
        kernel.get_prompt_execution_settings_from_service_id = MagicMock(
            return_value=MagicMock()
        )
        invoke_capture = AsyncMock(return_value="## 1. Context\n## 6. Lecture")
        kernel.invoke_prompt = invoke_capture

        stub = SimpleNamespace(_llm_service_id="default", kernel=kernel)
        report = _ww_build_report()
        self._run(DeepSynthesisAgent._llm_synthesis(stub, report))

        # Get the prompt that was passed to invoke_prompt
        call_kwargs = invoke_capture.call_args
        prompt = call_kwargs[1]["prompt"] if call_kwargs[1] else ""
        assert "[SECTION 1 DATA" in prompt
        assert "[SECTION 2 DATA" in prompt
        assert "[SECTION 3 DATA" in prompt
        assert "[SECTION 4 DATA" in prompt
        assert "[SECTION 5 DATA" in prompt
        assert "[SECTION 6 DATA" in prompt

    def test_prompt_includes_stakes_for_section_2(self):
        from unittest.mock import AsyncMock, MagicMock

        kernel = create_autospec(Kernel, instance=True)
        kernel.get_prompt_execution_settings_from_service_id = MagicMock(
            return_value=MagicMock()
        )
        invoke_capture = AsyncMock(return_value="## 1. C\n## 6. L")
        kernel.invoke_prompt = invoke_capture

        stub = SimpleNamespace(_llm_service_id="default", kernel=kernel)
        report = _ww_build_report()
        self._run(DeepSynthesisAgent._llm_synthesis(stub, report))

        call_kwargs = invoke_capture.call_args
        prompt = call_kwargs[1]["prompt"] if call_kwargs[1] else ""
        assert "security" in prompt
        assert "Speaker_A" in prompt


class TestArgumentativeSequenceRendering2295:
    """#2295 — Section 5 consumes the SEQUENCE: anchored trace entries
    ordered by their position in the SOURCE TEXT (not the execution clock),
    rendered for the LLM briefing with the Walton-Krabbe move in prose form.
    Unanchored moves are counted out loud (tri-état), legacy entries render
    exactly as before.
    """

    @staticmethod
    def _run(coro):
        return asyncio.get_event_loop().run_until_complete(coro)

    @staticmethod
    def _prompt_for(report):
        kernel = create_autospec(Kernel, instance=True)
        kernel.get_prompt_execution_settings_from_service_id = MagicMock(
            return_value=MagicMock()
        )
        invoke_capture = AsyncMock(return_value="## 1. C\n## 6. L")
        kernel.invoke_prompt = invoke_capture
        stub = SimpleNamespace(_llm_service_id="default", kernel=kernel)
        TestArgumentativeSequenceRendering2295._run(
            DeepSynthesisAgent._llm_synthesis(stub, report)
        )
        call_kwargs = invoke_capture.call_args
        return call_kwargs[1]["prompt"] if call_kwargs[1] else ""

    @staticmethod
    def _trace_fixture():
        return [
            # Listed first by extraction (execution clock) but LATE in the text.
            {
                "phase": "extract",
                "agent": "FactExtraction",
                "reacts_to": ["arg_1"],
                "summary": "assert arg_1 — ancre offset 80, longueur 9.",
                "timestamp": "2026-09-19T00:00:01Z",
                "anchor": {"offset": 80, "length": 9},
                "move": "assert",
            },
            # Listed second but EARLY in the text — sequence must invert.
            {
                "phase": "extract",
                "agent": "FactExtraction",
                "reacts_to": ["arg_2"],
                "summary": "assert arg_2 — ancre offset 20, longueur 9.",
                "timestamp": "2026-09-19T00:00:02Z",
                "anchor": {"offset": 20, "length": 9},
                "move": "assert",
            },
            # Instrumented but unanchorable — counted, never offset-0.
            {
                "phase": "extract",
                "agent": "FactExtraction",
                "reacts_to": ["arg_3"],
                "summary": "assert arg_3 — sans ancre (quote non fournie).",
                "timestamp": "2026-09-19T00:00:03Z",
                "move": "assert",
            },
            # Legacy aggregate entry — rendered as before, not in the sequence.
            {
                "phase": "quality",
                "agent": "QualityScorer",
                "reacts_to": ["extract"],
                "summary": "Évaluation qualité complétée.",
                "timestamp": "2026-09-19T00:00:04Z",
            },
        ]

    def test_section5_renders_sequence_in_text_order(self):
        report = _ww_build_report()
        report._raw_analysis_trace = self._trace_fixture()
        prompt = self._prompt_for(report)
        assert "SÉQUENCE ARGUMENTATIVE" in prompt
        # Text order: arg_2 (offset 20) BEFORE arg_1 (offset 80) — the
        # inversion of the execution-clock order in the fixture.
        i_arg2 = prompt.index("le texte asserte arg_2")
        i_arg1 = prompt.index("le texte asserte arg_1")
        assert i_arg2 < i_arg1
        # The unanchored move is counted out loud, not silently dropped.
        assert "1 coup(s) non ancré(s)" in prompt
        # Anchors are ints, never source text (privacy by construction).
        assert "@+20" in prompt and "@+80" in prompt

    def test_section5_without_anchored_entries_has_no_sequence_block(self):
        report = _ww_build_report()
        report._raw_analysis_trace = [
            {
                "phase": "quality",
                "agent": "QualityScorer",
                "reacts_to": ["extract"],
                "summary": "Évaluation qualité complétée.",
                "timestamp": "2026-09-19T00:00:04Z",
            }
        ]
        prompt = self._prompt_for(report)
        assert "SÉQUENCE ARGUMENTATIVE" not in prompt
        # Legacy per-entry rendering still present.
        assert "QualityScorer" in prompt
