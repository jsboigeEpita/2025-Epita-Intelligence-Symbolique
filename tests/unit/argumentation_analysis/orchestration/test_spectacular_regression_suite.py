"""Golden regression suite for spectacular and sherlock_modern workflows (#365).

Validates workflow structure, execution order, and state population
with deterministic mock providers. Catches regressions if phases,
dependencies, or state fields change unexpectedly.
"""

import asyncio
from unittest.mock import AsyncMock, MagicMock

import pytest

from argumentation_analysis.core.shared_state import UnifiedAnalysisState
from argumentation_analysis.orchestration.workflow_dsl import (
    PhaseStatus,
    WorkflowExecutor,
)
from argumentation_analysis.orchestration.workflows import (
    build_spectacular_workflow,
    reset_workflow_catalog,
    get_workflow_catalog,
)
from argumentation_analysis.orchestration.sherlock_modern_orchestrator import (
    build_sherlock_modern_workflow,
)


@pytest.fixture(autouse=True)
def _reset_catalog():
    reset_workflow_catalog()
    yield
    reset_workflow_catalog()


# Deterministic mock outputs for each capability
MOCK_OUTPUTS = {
    "fact_extraction": {
        "extracts": [
            {"id": "e1", "content": "claim_1"},
            {"id": "e2", "content": "claim_2"},
        ],
        "arguments": [{"id": "a1", "description": "arg_1"}],
    },
    "argument_quality": {
        "per_argument_scores": {"a1": {"clarity": 7.0}},
        "note_finale": 6.5,
    },
    "nl_to_logic_translation": {
        "translations": [{"formula": "P(a)", "logic_type": "fol", "is_valid": True}],
    },
    "neural_fallacy_detection": {
        "fallacies": [{"type": "ad_hominem", "confidence": 0.85}],
        "total": 1,
    },
    "hierarchical_fallacy_detection": {
        "fallacies": {"f1": {"type": "hasty_generalization"}},
        "total": 1,
    },
    "propositional_logic": {
        "formulas": ["p => q", "p"],
        "satisfiable": True,
        "model": {"p": True, "q": True},
    },
    "fol_reasoning": {
        "formulas": ["forall X: P(X) => Q(X)"],
        "consistent": True,
        "inferences": ["Q(a)"],
    },
    "modal_logic": {
        "formulas": ["[]P => P"],
        "valid": True,
        "modalities": ["necessity"],
    },
    "dung_extensions": {
        "extensions": {"grounded": ["a1"], "preferred": [["a1", "a2"]]},
    },
    "aspic_plus_reasoning": {
        "extensions": [{"args": ["a1"], "defeated": []}],
        "statistics": {"extension_count": 1},
    },
    "counter_argument_generation": {
        "counter_arguments": [{"content": "counter_1", "strategy": "reductio"}],
        "suggested_strategy": {"strategy_name": "reductio_ad_absurdum"},
    },
    "belief_maintenance": {
        "beliefs": {"b1": {"name": "claim_1", "valid": True}},
        "retraction_chain": [],
    },
    "adversarial_debate": {
        "transcript": [{"proponent": "P arg", "opponent": "O counter"}],
        "winner": "opponent",
    },
    "atms_reasoning": {
        "atms_contexts": [
            {
                "hypothesis_id": "h_trust",
                "coherent": True,
                "assumptions": ["source_reliable"],
            },
            {
                "hypothesis_id": "h_skeptical",
                "coherent": False,
                "assumptions": ["source_unreliable"],
            },
        ],
        "has_contradictions": True,
    },
    "governance_simulation": {
        "method": "borda",
        "winner": "arg_1",
        "scores": {"arg_1": 5.0, "arg_2": 3.0},
    },
    "formal_synthesis": {
        "summary": "Formal analysis complete",
        "phase_results": {"fol": {"consistent": True}},
        "overall_validity": 0.85,
    },
    "narrative_synthesis": {
        "narrative": "Investigation complete with 2 hypotheses tested.",
        "paragraph_count": 3,
    },
}


def _make_mock_registry():
    """Build a mock CapabilityRegistry with providers for all capabilities."""
    registry = MagicMock()

    def find_for_capability(cap):
        output = MOCK_OUTPUTS.get(cap, {})
        provider = MagicMock()
        provider.name = f"mock_{cap}"
        provider.invoke = AsyncMock(return_value=output)
        return [provider]

    registry.find_for_capability = MagicMock(side_effect=find_for_capability)
    return registry


def _make_mock_state_writers():
    """Build state writers that populate UnifiedAnalysisState."""
    writers = {}

    def _write_quality(output, state, ctx):
        if isinstance(output, dict) and "per_argument_scores" in output:
            for arg_id, scores in output["per_argument_scores"].items():
                state.add_quality_score(arg_id, scores, output.get("note_finale", 0))

    def _write_counter(output, state, ctx):
        if isinstance(output, dict):
            for ca in output.get("counter_arguments", []):
                state.add_counter_argument(
                    "arg", ca.get("content", ""), ca.get("strategy", "general"), 0.7
                )

    def _write_jtms(output, state, ctx):
        if isinstance(output, dict):
            for bid, bdata in output.get("beliefs", {}).items():
                if isinstance(bdata, dict):
                    state.add_jtms_belief(
                        bdata.get("name", bid), bdata.get("valid"), []
                    )

    def _write_atms(output, state, ctx):
        if isinstance(output, dict):
            for ctx_data in output.get("atms_contexts", []):
                if isinstance(ctx_data, dict):
                    state.atms_contexts.append(ctx_data)

    def _write_debate(output, state, ctx):
        if isinstance(output, dict):
            state.add_debate_transcript(
                "debate", output.get("transcript", []), output.get("winner")
            )

    def _write_governance(output, state, ctx):
        if isinstance(output, dict) and "method" in output:
            state.add_governance_decision(
                output["method"], output.get("winner", ""), output.get("scores", {})
            )

    def _write_fallacy(output, state, ctx):
        if isinstance(output, dict):
            fallacies = output.get("fallacies", {})
            if isinstance(fallacies, dict):
                for fid, fdata in fallacies.items():
                    if isinstance(fdata, dict):
                        state.identified_fallacies[fid] = fdata

    def _write_extract(output, state, ctx):
        if isinstance(output, dict):
            for ext in output.get("extracts", []):
                state.add_extract(ext.get("id", ""), ext.get("content", ""))
            for arg in output.get("arguments", []):
                state.add_argument(arg.get("description", ""))

    def _write_pl(output, state, ctx):
        if isinstance(output, dict) and "formulas" in output:
            state.add_propositional_analysis_result(
                output["formulas"], output.get("satisfiable", True), output.get("model")
            )

    def _write_fol(output, state, ctx):
        if isinstance(output, dict) and "formulas" in output:
            state.add_fol_analysis_result(
                output["formulas"],
                output.get("consistent", True),
                output.get("inferences", []),
            )

    def _write_modal(output, state, ctx):
        if isinstance(output, dict) and "formulas" in output:
            state.add_modal_analysis_result(
                output["formulas"],
                output.get("valid", True),
                output.get("modalities", []),
            )

    def _write_nl_to_logic(output, state, ctx):
        if isinstance(output, dict):
            for tr in output.get("translations", []):
                state.add_nl_to_logic_translation(
                    "text",
                    tr.get("formula", ""),
                    tr.get("logic_type", "fol"),
                    tr.get("is_valid", True),
                )

    def _write_dung(output, state, ctx):
        if isinstance(output, dict) and "extensions" in output:
            state.add_dung_framework("dung", list(output["extensions"].keys()), [])

    def _write_aspic(output, state, ctx):
        if isinstance(output, dict):
            state.add_aspic_result(
                "aspic", output.get("extensions", []), output.get("statistics", {})
            )

    def _write_neural_fallacy(output, state, ctx):
        if isinstance(output, dict):
            for f in output.get("fallacies", []):
                state.add_neural_fallacy_score(
                    "segment", f.get("type", ""), f.get("confidence", 0.5)
                )

    def _write_formal_synthesis(output, state, ctx):
        if isinstance(output, dict) and "summary" in output:
            state.add_formal_synthesis_report(
                output["summary"],
                output.get("phase_results", {}),
                output.get("overall_validity", 0),
            )

    def _write_narrative_synthesis(output, state, ctx):
        if isinstance(output, dict) and "narrative" in output:
            state.narrative_synthesis = output["narrative"]

    writers["argument_quality"] = _write_quality
    writers["counter_argument_generation"] = _write_counter
    writers["belief_maintenance"] = _write_jtms
    writers["atms_reasoning"] = _write_atms
    writers["adversarial_debate"] = _write_debate
    writers["governance_simulation"] = _write_governance
    writers["hierarchical_fallacy_detection"] = _write_fallacy
    writers["fact_extraction"] = _write_extract
    writers["propositional_logic"] = _write_pl
    writers["fol_reasoning"] = _write_fol
    writers["modal_logic"] = _write_modal
    writers["nl_to_logic_translation"] = _write_nl_to_logic
    writers["dung_extensions"] = _write_dung
    writers["aspic_plus_reasoning"] = _write_aspic
    writers["neural_fallacy_detection"] = _write_neural_fallacy
    writers["formal_synthesis"] = _write_formal_synthesis
    writers["narrative_synthesis"] = _write_narrative_synthesis
    # #1708: the "atms_hypothesis_testing" phantom-capability writer is removed —
    # after the rename the phase asks for "atms_reasoning", whose writer is
    # registered just above (l.271). The golden now attests a wiring that
    # production actually supplies, instead of substituting a fixture for a
    # capability nothing provides.
    return writers


async def _execute_workflow(wf, text="Test discourse for golden regression."):
    registry = _make_mock_registry()
    executor = WorkflowExecutor(registry)
    state = UnifiedAnalysisState(text)
    writers = _make_mock_state_writers()
    results = await executor.execute(wf, text, state=state, state_writers=writers)
    return results, state


# ── Spectacular Workflow Golden Tests ───────────────────────────────────────


class TestSpectacularWorkflowGolden:
    """Golden regression tests for build_spectacular_workflow()."""

    EXPECTED_PHASES = {
        "extract",
        # #3395 (R1142): the panel runs THIS workflow, so the whole-document
        # first reading is a root phase here too — without it the producer
        # never runs and every state prints the no_llm absence note.
        "first_reading",
        # #4138: the passages a reader must be warned about first; off by
        # default, the phase then calls nothing.
        "read_first",
        # #3492: the whole-document coverage pass, after the deep phases and
        # before Act II, which renders what it named.
        "coverage_review",
        # #3432 (ask 6b): the distant-contradiction check over the first
        # reading's slots — the reasoner decides, Act II renders the pair.
        "cross_passage_consistency",
        # #3387 rework: the semantic index queries the reading over the
        # document's own text; the per-argument fallacy selection spends
        # its spans.
        "semantic_indexing",
        "quality",
        "nl_to_logic",
        "hierarchical_fallacy",
        "pl",
        "fol",
        "fol_solver",
        "dung_extensions",
        # #2928: the arbitration stage — a statement on contested
        # detections, never a filter.
        "dung_arbitration",
        "ranking",
        "bipolar",
        "probabilistic",
        "aspic_analysis",
        # W1 #1169: dormant Dung-family / logic reasoners wired into spectacular.
        "setaf_reasoning",
        "delp_reasoning",
        "dl_reasoning",
        "dialogue_reasoning",
        "counter",
        "stakes",
        "jtms",
        "debate",
        "atms",
        "governance",
        # #3326: post-vote reading of the cited winners outside the
        # per-argument fallacy sample.
        "fallacy_winner_reading",
        "formal_synthesis",
        "text_to_kb",
        "kb_to_tweety",
        "tweety_interpretation",
        "belief_revision",
        "deep_synthesis",
        # Restitution acts (Epic #1134): R2 framing + R3 narrative + R4 conclusion.
        "act1_framing",
        "act2_narrative",
        "act3_conclusion",
        # Extended reasoners retained in spectacular (#4277 removes weighted).
        "social_reasoning",
        "qbf_reasoning",
        "cl_reasoning",
        # #3377: the two personas — `historian` feeds nl_to_logic, `strategist`
        # feeds act1_framing. A producer with no consumer is the act1_framing
        # defect again, so their absence here is the guard, not a formality.
        "historian",
        "strategist",
    }

    def test_phase_count(self):
        # Named `test_phase_count_is_31` until #3377: the name had been stale
        # since the count left 31, and a pin whose name lies about its value
        # is read as documentation by the next reader.
        # #1115: narrative_synthesis template phase removed from spectacular
        # (determinization residue #1109 §5); count reflects real phase set PLUS
        # the three restitution acts (R2 act1_framing #1136, R3 act2_narrative
        # #1137, R4 act3_conclusion #1138) wired onto the spectacular DAG.
        # #1625 (R759): the L9 `analysis_synthesis` (#508 terminal aggregation)
        # was retired (zero prod reader). Phase count drops from 40 to 39.
        # #3326: +1 fallacy_winner_reading — the post-vote reading of the
        # winner the per-argument fallacy sample never examined. 39 → 40.
        # #3377: +2 personas — `historian` (historical_context) and
        # `strategist` (strategic_read), each with a production consumer.
        # They write into the state before the analysis, so the DAG gains
        # them, not the report. 40 → 42.
        # #3395 (R1142) adds the first_reading root phase: the panel runs
        # THIS workflow, so the producer lives here too. 42 → 43.
        # #3387 rework: +1 semantic_indexing (the index queried by the
        # reading, whose spans the per-argument selection spends). 43 → 44.
        # #3432 (ask 6b) adds cross_passage_consistency. 44 → 45.
        # #3492 adds coverage_review: after the deep phases, one whole-document
        # pass names the thesis supports no lens examined. 45 → 46.
        # #2928 adds dung_arbitration: the Dung-arbitration stage wired as a
        # STATEMENT on contested detections (every detection stays; Act II
        # renders which units rival families contest). 46 → 47.
        # #4138 adds read_first (the passages a reader must be warned about
        # first; off by default). 47 → 48.
        # #4040 removes neural_detect: its output reached the state but no
        # line of the three acts. 48 → 47.
        # #4183 removes aba_reasoning: its frames record no attack. 47 → 46.
        wf = build_spectacular_workflow()
        # #4277 removes weighted_reasoning. 46 → 45.
        # #4301 removes modal and modal_solver: the modal question had no
        # conflict to decide on the panel texts (the count and its table on
        # the issue). 45 → 43.
        assert len(wf.phases) == 43

    def test_all_expected_phases_present(self):
        wf = build_spectacular_workflow()
        assert {p.name for p in wf.phases} == self.EXPECTED_PHASES

    def test_narrative_template_not_in_spectacular(self):
        """#1115: load-bearing — template narrative_synthesis phase removed from
        spectacular; the LLM-conducted deep_synthesis is the sole narrative path."""
        wf = build_spectacular_workflow()
        assert "narrative_synthesis" not in {p.name for p in wf.phases}

    def test_dag_validates_clean(self):
        wf = build_spectacular_workflow()
        assert wf.validate() == []

    def test_execution_order_has_10_levels(self):
        # #1115: DAG grew via #504/#506/#507/#508/#534 (solvers, KB/tweety,
        # belief_revision, synthesis, deep_synthesis) PLUS the three restitution
        # acts: act1_framing (R2, depends on extract+stakes), act2_narrative
        # (R3, depends on deep_synthesis) and act3_conclusion (R4, depends on
        # act2_narrative — the terminal level).
        # #1625 (R759): L9 `synthesis` aggregation phase was retired. L10
        # `deep_synthesis` now depends on belief_revision + stakes only, which
        # were already satisfied at L4/L2 before L9 existed. The DAG drops
        # from 10 levels to 8.
        # #2890: the merged-population consumers (quality, per-argument
        # fallacy, nl_to_logic) gained depends_on text_to_kb — one level
        # later than the producer, instead of beside it. 8 → 9.
        # #2969: every read now names a declared producer — quality waits
        # for hierarchical_fallacy (the #289 penalty read an empty output,
        # 0/8 units penalized), jtms for fol/pl, debate for jtms, dialogue
        # for counter, and governance aggregates counter/debate/jtms and
        # becomes the terminal L8 beside deep_synthesis. 9 → 10.
        # #3326: fallacy_winner_reading lands after governance (L8), and
        # deep_synthesis now READS it — one level later itself (L9), pushing
        # act2_narrative and act3_conclusion down one each. 10 → 12.
        # #3492: coverage_review depends on first_reading + deep_synthesis and
        # act2_narrative now reads it, so it sits between L10 and the acts
        # instead of beside them. 12 → 13.
        # #3547: jtms declares bipolar — the invoker reads the support pairs
        # the bipolar state writer records, and a same-level producer reads
        # as empty (0 counterfactual entries on the whole c10 panel). jtms
        # leaves bipolar's level, debate/belief_revision follow one down
        # each. 13 → 14.
        wf = build_spectacular_workflow()
        levels = wf.get_execution_order()
        assert len(levels) == 14

    def test_extract_is_sole_entry_point(self):
        wf = build_spectacular_workflow()
        levels = wf.get_execution_order()
        # #3395 (R1142): first_reading joins the entry level — a root phase
        # over the text alone, beside extract (like its standard twin).
        assert set(levels[0]) == {"extract", "first_reading"}

    def test_l1_parallel_phases(self):
        wf = build_spectacular_workflow()
        levels = wf.get_execution_order()
        # L1 = the extract fan-out phases that read NO merged population:
        # text_to_kb (#506, the heuristic whole-text PRODUCER) and
        # dl_reasoning (W1 #1169). #2890 moved quality /
        # hierarchical_fallacy / nl_to_logic one level later — they select
        # from the population text_to_kb writes, and the executor applies
        # state writers only after the level.
        # #3377: `historian` joins them — it dates and situates from the raw
        # text and the metadata, and declaring `stakes` instead would push
        # every downstream `nl_to_logic` reader one level later for an
        # enrichment its prompt treats as best-effort.
        # #3387 rework: `semantic_indexing` joins them too — it reads only
        # the first reading (L0 root) as its query, and the merged population
        # it does NOT read stays below.
        # #3432 (ask 6b): `cross_passage_consistency` joins them — it reads
        # only the first reading's slots (L0), never the merged population.
        # #4138: `read_first` joins them — it reads the raw document.
        assert set(levels[1]) == {
            "read_first",
            "text_to_kb",
            "dl_reasoning",
            "historian",
            "semantic_indexing",
            "cross_passage_consistency",
        }

    def test_l2_includes_formal_logic_and_counter(self):
        wf = build_spectacular_workflow()
        levels = wf.get_execution_order()
        # #2890: L2 is the merged-population consumer level (quality,
        # hierarchical_fallacy, nl_to_logic — ordered after text_to_kb) plus
        # kb_to_tweety (already after its producer). Formal logic and counter
        # follow one level later, after their L2 inputs.
        # #2969: quality moved one level later again — it READS
        # hierarchical_fallacy (the #289 fallacy penalty), and an undeclared
        # producer in the same level reads as an empty output. hf and
        # nl_to_logic stay at L3; quality joins the formal-logic level L4;
        # counter follows quality at L5; jtms waits for fol/pl at L6; debate
        # waits for jtms at L7 and governance aggregates its axes at L8,
        # terminal beside deep_synthesis.
        # #3326: deep_synthesis left L7 — it now reads fallacy_winner_reading
        # (L8, after governance), so it levels at L9 and governance stays
        # alone at L7.
        # #3547: jtms waits for bipolar too (the support pairs its
        # counterfactual pass reads) — it joins dialogue_reasoning's level,
        # and debate (which reads jtms) moves down with belief_revision.
        assert {
            "hierarchical_fallacy",
            "nl_to_logic",
        }.issubset(set(levels[2]))
        assert {"fol", "pl", "quality"}.issubset(set(levels[3]))
        assert "counter" in levels[4]
        assert "jtms" in levels[6]
        assert "dialogue_reasoning" in levels[6]
        assert "debate" in levels[7]
        assert "governance" in levels[8]
        assert "fallacy_winner_reading" in levels[9]
        assert "deep_synthesis" in levels[10]

    def test_counter_depends_on_quality(self):
        wf = build_spectacular_workflow()
        counter = wf.get_phase("counter")
        assert "quality" in counter.depends_on

    def test_each_persona_precedes_its_consumer(self):
        """#3377 — the DAG is the demand, and this pins the direction of it.

        A capability registered without a phase demanding it reddens the #1842
        census, but nothing there says the *ordering* realizes the read: a
        `nl_to_logic` that ran beside `historian` would receive an empty note
        and translate exactly as before, silently. Measured on the level lists,
        not on the declaration.
        """
        wf = build_spectacular_workflow()
        levels = wf.get_execution_order()
        position = {name: i for i, level in enumerate(levels) for name in level}

        assert position["historian"] < position["nl_to_logic"]
        assert position["strategist"] < position["act1_framing"]
        # The declarations say the same thing the levels do: a phase whose
        # producer is in its own level reads the writer's previous value.
        assert "historian" in wf.get_phase("nl_to_logic").depends_on
        assert "strategist" in wf.get_phase("act1_framing").depends_on

    def test_atms_declares_the_inputs_its_producer_reads(self):
        # #1650: this golden used to assert ``"jtms" in atms.depends_on``. The
        # producer ``_invoke_atms`` never reads ``jtms_beliefs`` — it builds the
        # ATMS from extract (arguments/claims), hierarchical_fallacy (detected
        # fallacies) and quality (per-argument scores). The golden pinned a
        # declaration nothing realized, so it defended the lie rather than the
        # behaviour. It now asserts the real inputs AND the absence of the
        # phantom link, so re-introducing the false dependency goes red.
        wf = build_spectacular_workflow()
        atms = wf.get_phase("atms")
        assert "jtms" not in atms.depends_on
        assert {"extract", "hierarchical_fallacy", "quality"}.issubset(
            set(atms.depends_on)
        )
        # The DAG must still order atms strictly after every input it declares.
        levels = wf.get_execution_order()
        atms_level = next(i for i, lv in enumerate(levels) if "atms" in lv)
        for dep in ("extract", "hierarchical_fallacy", "quality"):
            dep_level = next(i for i, lv in enumerate(levels) if dep in lv)
            assert dep_level < atms_level

    def test_formal_synthesis_aggregates_three_logic_families(self):
        # #1115: formal_synthesis is no longer terminal (deep_synthesis is the
        # final spectacular deliverable). Assert its aggregation deps + that it
        # runs in the late formal-aggregation level, not the terminal level.
        wf = build_spectacular_workflow()
        synth = wf.get_phase("formal_synthesis")
        assert "fol" in synth.depends_on
        assert "aspic_analysis" in synth.depends_on
        levels = wf.get_execution_order()
        # formal_synthesis runs in the formal-aggregation level (6 of 0..8
        # after #2890 added the population-consumer level); the terminal
        # level is act3_conclusion (R4 #1138, depends on act2_narrative
        # which depends on deep_synthesis #534).
        assert "formal_synthesis" in levels[6]
        assert levels[-1] == ["act3_conclusion"]

    @pytest.mark.asyncio
    async def test_all_phases_complete_or_optional_skipped(self):
        # #1115: the spectacular workflow has 31 phases (was 16/17); exact-count
        # asserts went stale as the DAG grew. Assert the load-bearing invariant
        # instead: no phase FAILED, and the non-optional phases all COMPLETED.
        wf = build_spectacular_workflow()
        results, state = await _execute_workflow(wf)
        failed = [r for r in results.values() if r.status == PhaseStatus.FAILED]
        assert (
            failed == []
        ), f"Phases failed: {[r for r in results if results[r].status == PhaseStatus.FAILED]}"
        for name, phase in [(p.name, p) for p in wf.phases]:
            result = results.get(name)
            if result is None:
                continue
            if not getattr(phase, "optional", True):
                assert (
                    result.status == PhaseStatus.COMPLETED
                ), f"Non-optional phase {name} did not complete: {result.status}"

    @pytest.mark.asyncio
    async def test_no_failed_phases(self):
        wf = build_spectacular_workflow()
        results, _ = await _execute_workflow(wf)
        failed = [r for r in results.values() if r.status == PhaseStatus.FAILED]
        assert failed == []

    @pytest.mark.asyncio
    async def test_state_populated_extracts(self):
        wf = build_spectacular_workflow()
        _, state = await _execute_workflow(wf)
        assert len(state.extracts) >= 2

    @pytest.mark.asyncio
    async def test_state_populated_arguments(self):
        wf = build_spectacular_workflow()
        _, state = await _execute_workflow(wf)
        assert len(state.identified_arguments) >= 1

    @pytest.mark.asyncio
    async def test_state_populated_fallacies(self):
        wf = build_spectacular_workflow()
        _, state = await _execute_workflow(wf)
        assert len(state.identified_fallacies) >= 1

    @pytest.mark.asyncio
    async def test_state_populated_quality(self):
        wf = build_spectacular_workflow()
        _, state = await _execute_workflow(wf)
        assert len(state.argument_quality_scores) >= 1

    @pytest.mark.asyncio
    async def test_state_populated_counter(self):
        wf = build_spectacular_workflow()
        _, state = await _execute_workflow(wf)
        assert len(state.counter_arguments) >= 1

    @pytest.mark.asyncio
    async def test_state_populated_jtms(self):
        wf = build_spectacular_workflow()
        _, state = await _execute_workflow(wf)
        assert len(state.jtms_beliefs) >= 1

    @pytest.mark.asyncio
    async def test_state_populated_atms(self):
        wf = build_spectacular_workflow()
        _, state = await _execute_workflow(wf)
        assert len(state.atms_contexts) >= 1

    @pytest.mark.asyncio
    async def test_state_populated_debate(self):
        wf = build_spectacular_workflow()
        _, state = await _execute_workflow(wf)
        assert len(state.debate_transcripts) >= 1

    @pytest.mark.asyncio
    async def test_state_populated_governance(self):
        wf = build_spectacular_workflow()
        _, state = await _execute_workflow(wf)
        assert len(state.governance_decisions) >= 1

    @pytest.mark.asyncio
    async def test_state_populated_dung(self):
        wf = build_spectacular_workflow()
        _, state = await _execute_workflow(wf)
        assert len(state.dung_frameworks) >= 1

    @pytest.mark.asyncio
    async def test_state_populated_aspic(self):
        wf = build_spectacular_workflow()
        _, state = await _execute_workflow(wf)
        assert len(state.aspic_results) >= 1

    @pytest.mark.asyncio
    async def test_state_populated_formal_synthesis(self):
        wf = build_spectacular_workflow()
        _, state = await _execute_workflow(wf)
        assert len(state.formal_synthesis_reports) >= 1

    @pytest.mark.asyncio
    async def test_state_populated_pl(self):
        wf = build_spectacular_workflow()
        _, state = await _execute_workflow(wf)
        assert len(state.propositional_analysis_results) >= 1

    @pytest.mark.asyncio
    async def test_state_populated_fol(self):
        wf = build_spectacular_workflow()
        _, state = await _execute_workflow(wf)
        assert len(state.fol_analysis_results) >= 1

    @pytest.mark.asyncio
    async def test_no_modal_result_comes_from_this_workflow(self):
        """#4301 — the modal phase leaves the spectacular workflow.

        The state therefore holds no modal result produced by this workflow:
        the lens that re-checked propositional sentences is gone. The modal
        route that does work — the coverage review's own translation of the
        passages it selected — keeps its verdicts in the coverage review's
        own record, not in ``modal_analysis_results``.
        """
        wf = build_spectacular_workflow()
        _, state = await _execute_workflow(wf)
        assert state.modal_analysis_results == []

    @pytest.mark.asyncio
    async def test_state_populated_nl_to_logic(self):
        wf = build_spectacular_workflow()
        _, state = await _execute_workflow(wf)
        assert len(state.nl_to_logic_translations) >= 1

    @pytest.mark.asyncio
    async def test_no_neural_fallacy_phase_on_spectacular(self):
        """#4040: the mocked neural writer is still registered — the workflow
        asks for no neural phase, so it never runs."""
        wf = build_spectacular_workflow()
        _, state = await _execute_workflow(wf)
        assert state.neural_fallacy_scores == []

    @pytest.mark.asyncio
    async def test_state_field_coverage_minimum_14(self):
        """At least 14 distinct state fields should be populated.

        #4301: the modal phase leaves the workflow, so the state holds one
        field fewer. Measured on the same mock run, 15 → 14, and the field
        that disappears is ``modal_analysis_count`` — the modal phase was
        its only writer here (the coverage review's route writes the
        state's modal results, not this counter).
        """
        wf = build_spectacular_workflow()
        _, state = await _execute_workflow(wf)
        snapshot = state.get_state_snapshot(summarize=True)
        populated = sum(
            1 for k, v in snapshot.items() if isinstance(v, (int, float)) and v > 0
        )
        assert populated >= 14

    @pytest.mark.asyncio
    async def test_workflow_results_stored_in_state(self):
        wf = build_spectacular_workflow()
        _, state = await _execute_workflow(wf)
        assert "spectacular_analysis" in state.workflow_results
        wf_data = state.workflow_results["spectacular_analysis"]
        # #1115: spectacular has 28 phases; assert none failed rather than a stale
        # exact count (the DAG grew via #504/#506/#507/#508/#534).
        assert wf_data["failed"] == 0
        assert wf_data["completed"] == len(wf.phases)


# ── Sherlock Modern Workflow Golden Tests ────────────────────────────────────


class TestSherlockModernWorkflowGolden:
    """Golden regression tests for build_sherlock_modern_workflow()."""

    EXPECTED_PHASES = {
        "extract",
        "hierarchical_fallacy",
        "quality",
        "counter",
        "jtms",
        "atms",
        "narrative_synthesis",
    }

    def test_workflow_builds(self):
        wf = build_sherlock_modern_workflow()
        assert wf is not None
        assert wf.name == "sherlock_modern"

    def test_phase_count_is_7(self):
        wf = build_sherlock_modern_workflow()
        assert len(wf.phases) == 7

    def test_all_expected_phases_present(self):
        wf = build_sherlock_modern_workflow()
        assert {p.name for p in wf.phases} == self.EXPECTED_PHASES

    def test_dag_validates_clean(self):
        wf = build_sherlock_modern_workflow()
        assert wf.validate() == []

    def test_execution_order_5_levels(self):
        # #1708: dropping the false depends_on=["jtms"] and declaring the real
        # inputs (extract/hierarchical_fallacy/quality — the context keys
        # _invoke_atms consumes) collapses the chain from 6 levels to 5.
        # Measured by execution (get_execution_order), not by reading the
        # declaration — the lesson of the #1650 golden: a false declaration can
        # carry a real ordering side-effect, so the new order must be attested.
        #
        # R791: the first pass of this fix read 4 levels, because dropping the
        # false atms→jtms edge ALSO dropped the transitive ordering it supplied
        # to narrative_synthesis (which reads state.jtms_beliefs).  jtms and
        # narrative landed on the same level.  narrative_synthesis now declares
        # jtms directly, so the count is 5 and the order below is the real one.
        wf = build_sherlock_modern_workflow()
        levels = wf.get_execution_order()
        assert len(levels) == 5
        assert levels[0] == ["extract"]
        assert set(levels[1]) == {"hierarchical_fallacy", "quality"}

    def test_narrative_synthesis_runs_strictly_after_jtms(self):
        """#1708 follow-up (R791) — the edge the atms fix nearly cost us.

        ``build_narrative`` reads ``state.jtms_beliefs`` and
        ``state.jtms_retraction_chain``.  Assert the ORDER by execution, not the
        declaration: a same-level pair validates clean and reads empty beliefs.
        """
        wf = build_sherlock_modern_workflow()
        levels = wf.get_execution_order()
        pos = {name: i for i, lv in enumerate(levels) for name in lv}
        assert pos["narrative_synthesis"] > pos["jtms"], (
            "narrative_synthesis consumes jtms_beliefs; it must be on a strictly "
            f"later level than jtms (got {pos}) "
        )
        # atms must NOT have regained the false jtms dependency to achieve this.
        assert "jtms" not in wf.get_phase("atms").depends_on

    def test_dependency_chain(self):
        wf = build_sherlock_modern_workflow()
        assert wf.get_phase("extract").depends_on == []
        assert "extract" in wf.get_phase("hierarchical_fallacy").depends_on
        assert "extract" in wf.get_phase("quality").depends_on
        assert "quality" in wf.get_phase("counter").depends_on
        assert "counter" in wf.get_phase("jtms").depends_on
        # #1708: atms no longer depends on jtms (false — _invoke_atms never reads
        # jtms_beliefs, #1650). It depends on the real inputs it consumes.
        assert "jtms" not in wf.get_phase("atms").depends_on
        assert {"extract", "hierarchical_fallacy", "quality"}.issubset(
            set(wf.get_phase("atms").depends_on)
        )
        # narrative_synthesis still runs strictly after atms (measured: atms at
        # level 2, narrative_synthesis at level 3).
        assert "atms" in wf.get_phase("narrative_synthesis").depends_on

    def test_capabilities_match_phases(self):
        wf = build_sherlock_modern_workflow()
        caps = wf.get_required_capabilities()
        assert "fact_extraction" in caps
        assert "belief_maintenance" in caps
        assert "narrative_synthesis" in caps

    @pytest.mark.asyncio
    async def test_all_7_phases_complete(self):
        wf = build_sherlock_modern_workflow()
        results, state = await _execute_workflow(wf)
        completed = [r for r in results.values() if r.status == PhaseStatus.COMPLETED]
        assert len(completed) == 7

    @pytest.mark.asyncio
    async def test_no_failed_phases(self):
        wf = build_sherlock_modern_workflow()
        results, _ = await _execute_workflow(wf)
        failed = [r for r in results.values() if r.status == PhaseStatus.FAILED]
        assert failed == []

    @pytest.mark.asyncio
    async def test_state_populated_after_execution(self):
        wf = build_sherlock_modern_workflow()
        _, state = await _execute_workflow(wf)
        assert len(state.extracts) >= 1
        assert len(state.identified_arguments) >= 1
        assert len(state.counter_arguments) >= 1
        assert len(state.jtms_beliefs) >= 1
        assert len(state.atms_contexts) >= 1

    @pytest.mark.asyncio
    async def test_workflow_results_stored(self):
        wf = build_sherlock_modern_workflow()
        _, state = await _execute_workflow(wf)
        assert "sherlock_modern" in state.workflow_results


# ── Catalog Registration Golden Tests ────────────────────────────────────────


class TestWorkflowCatalogGolden:
    """Golden tests ensuring workflows register in catalog."""

    def test_catalog_includes_spectacular(self):
        catalog = get_workflow_catalog()
        assert "spectacular" in catalog
        assert catalog["spectacular"].name == "spectacular_analysis"
        # #1115: spectacular grew to 31 phases (narrative_synthesis template
        # removed; DAG grew via #504/#506/#507/#508/#534 + 3 restitution
        # acts R2/R3/R4). #1625 (R759) retired L9 `analysis_synthesis`,
        # dropping the count from 40 to 39. #3326 added the post-vote
        # fallacy_winner_reading phase. 39 → 40. #3377 added the two
        # personas (historian, strategist). 40 → 42.
        # #3395 (R1142): +1 first_reading root phase (the panel's workflow).
        # 42 → 43.
        # #3387 rework: +1 semantic_indexing (index queried by the reading).
        # 43 → 44. #3432 (ask 6b): +1 cross_passage_consistency. 44 → 45.
        # #3492: +1 coverage_review (the whole-document pass). 45 → 46.
        # #2928: +1 dung_arbitration (the statement on contested detections).
        # 46 → 47.
        # #4138 adds read_first (the passages a reader must be warned about
        # first; off by default). 47 → 48. #4040 removes neural_detect.
        # 48 → 47. #4183 removes aba_reasoning. 47 → 46.
        # #4277 removes weighted_reasoning. 46 → 45.
        # #4301 removes modal and modal_solver (the modal question had no
        # conflict to decide on the panel texts). 45 → 43.
        assert len(catalog["spectacular"].phases) == 43

    def test_catalog_includes_sherlock_modern(self):
        catalog = get_workflow_catalog()
        assert "sherlock_modern" in catalog
        assert catalog["sherlock_modern"].name == "sherlock_modern"
        assert len(catalog["sherlock_modern"].phases) == 7

    def test_spectacular_is_among_largest(self):
        catalog = get_workflow_catalog()
        spectacular_count = len(catalog["spectacular"].phases)
        assert spectacular_count >= 16
        largest = max(len(wf.phases) for wf in catalog.values())
        assert spectacular_count >= largest - 2

    def test_catalog_workflow_names_unique(self):
        catalog = get_workflow_catalog()
        names = [wf.name for wf in catalog.values()]
        assert len(names) == len(set(names)), f"Duplicate workflow names: {names}"
