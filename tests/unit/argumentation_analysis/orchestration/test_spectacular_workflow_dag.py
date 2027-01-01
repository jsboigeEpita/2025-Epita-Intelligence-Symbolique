"""Unit tests for the spectacular workflow DAG structure.

Validates that build_spectacular_workflow() produces a well-formed DAG
with all expected phases, capabilities, and dependency chains (#347).
"""

import pytest

from argumentation_analysis.orchestration.workflows import (
    build_spectacular_workflow,
    reset_workflow_catalog,
)


@pytest.fixture(autouse=True)
def _reset_catalog():
    reset_workflow_catalog()
    yield
    reset_workflow_catalog()


class TestSpectacularWorkflowDAG:
    """Validate the spectacular workflow structure."""

    def test_workflow_builds_without_error(self):
        wf = build_spectacular_workflow()
        assert wf is not None
        assert wf.name == "spectacular_analysis"

    def test_phase_count(self):
        # #1115: the template `narrative_synthesis` phase was REMOVED from the
        # spectacular workflow (determinization residue per #1109 §5). The count
        # reflects the real phase set (#504 solvers, #506 KB/tweety, #507
        # belief_revision, #534 deep_synthesis, ...) PLUS the three
        # restitution acts wired onto the spectacular DAG: act1_framing
        # (R2 #1136), act2_narrative (R3 #1137) and act3_conclusion (R4 #1138)
        # — the 3-act narrative.
        # #1625 (R759): the L9 `analysis_synthesis` (#508 terminal aggregation)
        # was retired (zero prod reader). Phase count drops from 40 to 39.
        # #3326: +1 fallacy_winner_reading — the post-vote reading of the
        # winner the per-argument fallacy sample never examined. 39 → 40.
        wf = build_spectacular_workflow()
        # 40 = 31 (E1b base, was 30 post-#1625) + 5 W1 reasoners (#1169:
        # setaf/aba/delp/dl/dialogue) + 4 #1178 reasoners (weighted/social/
        # qbf/cl). -1 vs pre-#1625 because the L9 `synthesis` phase is gone,
        # +1 fallacy_winner_reading (#3326). #3377 adds the two personas
        # (historian, strategist). 40 → 42.
        # #3395 (R1142) adds the first_reading root phase: the panel runs
        # THIS workflow, so the producer lives here too. 42 → 43.
        # #3387 rework adds semantic_indexing (the index queried by the
        # reading, whose spans the per-argument selection spends). 43 → 44.
        # #3432 (ask 6b) adds cross_passage_consistency: the thesis's own
        # passages, decided by the wired propositional reasoner. 44 → 45.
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
        # #4277 removes weighted_reasoning from this workflow. 46 → 45.
        # #4301 removes modal and modal_solver: the modal question had no
        # conflict to decide on the panel texts (the count and its table on
        # the issue). 45 → 43.
        assert len(wf.phases) == 43

    def test_all_expected_phases_present(self):
        wf = build_spectacular_workflow()
        phase_names = {p.name for p in wf.phases}
        expected = {
            "extract",
            # #3395 (R1142): the panel's workflow carries the first reading.
            "first_reading",
            # #3432 (ask 6b): the distant-contradiction check over the first
            # reading's slots — the reasoner decides, Act II renders.
            "cross_passage_consistency",
            # #3387 rework: the semantic index queries the reading over the
            # document's own text; the per-argument fallacy selection below
            # spends its spans.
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
            # #3492: the coverage review — after the deep phases, one
            # whole-document pass names what no lens examined, and act2
            # renders it.
            "coverage_review",
            # #4138: what a reader must be warned about first.
            "read_first",
            # Restitution acts (Epic #1134): R2 framing + R3 narrative + R4 conclusion.
            "act1_framing",
            "act2_narrative",
            "act3_conclusion",
            # Extended reasoners retained in spectacular (#4277 removes weighted).
            "social_reasoning",
            "qbf_reasoning",
            "cl_reasoning",
            # #3377: the two personas — `historian` feeds nl_to_logic,
            # `strategist` feeds act1_framing.
            "historian",
            "strategist",
        }
        assert expected == phase_names

    def test_narrative_template_removed_from_spectacular(self):
        """#1115: load-bearing — the template narrative_synthesis phase must NOT
        be in the spectacular workflow. Its f-string prose killed richness/variance
        (#1109). Removal is by subtraction; the LLM-conducted deep_synthesis is
        the sole narrative path on spectacular."""
        wf = build_spectacular_workflow()
        phase_names = {p.name for p in wf.phases}
        assert "narrative_synthesis" not in phase_names
        # deep_synthesis no longer depends on the removed template phase
        assert "narrative_synthesis" not in wf.get_phase("deep_synthesis").depends_on

    def test_all_capabilities_unique(self):
        wf = build_spectacular_workflow()
        caps = [p.capability for p in wf.phases]
        assert len(caps) == len(set(caps)), f"Duplicate capabilities: {caps}"

    def test_dag_validates(self):
        wf = build_spectacular_workflow()
        errors = wf.validate()
        assert errors == [], f"DAG validation errors: {errors}"

    def test_execution_order_resolvable(self):
        wf = build_spectacular_workflow()
        levels = wf.get_execution_order()
        assert len(levels) >= 2
        all_phases = {name for level in levels for name in level}
        assert len(all_phases) == len(wf.phases)

    def test_extract_is_first_phase(self):
        wf = build_spectacular_workflow()
        levels = wf.get_execution_order()
        assert "extract" in levels[0]
        # #3395 (R1142): first_reading joins the entry level — a root phase
        # over the text alone, beside extract (like its standard twin).
        assert set(levels[0]) == {"extract", "first_reading"}

    def test_formal_logic_depends_on_nl_to_logic(self):
        wf = build_spectacular_workflow()
        for name in ("pl", "fol"):
            phase = wf.get_phase(name)
            assert "nl_to_logic" in phase.depends_on

    def test_dung_depends_on_fallacy_and_pl(self):
        wf = build_spectacular_workflow()
        phase = wf.get_phase("dung_extensions")
        assert "hierarchical_fallacy" in phase.depends_on
        assert "pl" in phase.depends_on

    def test_atms_depends_on_real_inputs_not_jtms(self):
        """#1650: the ATMS producer (_invoke_atms) reads extract (arguments/
        claims), hierarchical_fallacy (detected fallacies) and quality
        (per-argument scores). It does NOT read jtms_beliefs. The previous
        depends_on=['jtms'] + '(from JTMS beliefs)' comment declared a data
        link the producer never realized. This is the DAG-side honesty fix:
        declare the phases the producer actually consumes, drop the false jtms
        link. The maximal-enumeration contribution is out of scope here
        (does not ship); this only stops the phase declaration from lying."""
        wf = build_spectacular_workflow()
        phase = wf.get_phase("atms")
        # The false link is gone.
        assert "jtms" not in phase.depends_on
        # The real inputs (the context keys _invoke_atms reads) are declared.
        assert "extract" in phase.depends_on
        assert "hierarchical_fallacy" in phase.depends_on
        assert "quality" in phase.depends_on
        # And the producer runs strictly after all its real inputs.
        levels = wf.get_execution_order()
        atms_level = next(i for i, lvl in enumerate(levels) if "atms" in lvl)
        for upstream in ("extract", "hierarchical_fallacy", "quality"):
            up_level = next(i for i, lvl in enumerate(levels) if upstream in lvl)
            assert up_level < atms_level, (
                f"atms (level {atms_level}) must run after '{upstream}' "
                f"(level {up_level})"
            )

    def test_formal_synthesis_aggregates(self):
        wf = build_spectacular_workflow()
        phase = wf.get_phase("formal_synthesis")
        assert "fol" in phase.depends_on
        assert "aspic_analysis" in phase.depends_on

    def test_catalog_includes_spectacular(self):
        from argumentation_analysis.orchestration.workflows import get_workflow_catalog

        catalog = get_workflow_catalog()
        assert "spectacular" in catalog
        assert catalog["spectacular"].name == "spectacular_analysis"

    def test_spectacular_has_more_phases_than_standard(self):
        from argumentation_analysis.orchestration.workflows import (
            build_standard_workflow,
        )

        standard = build_standard_workflow()
        spectacular = build_spectacular_workflow()
        assert len(spectacular.phases) > len(standard.phases)

    def test_spectacular_has_no_modal_phase(self):
        """#4301 — the modal phase leaves this workflow.

        On the panel texts the modal question had no conflict to decide (the
        count of the rule of 29/12 and its table are on the issue), so the
        lens re-checked propositional sentences. The component stays
        registered: ``formal_extended`` keeps its own modal phase and asks
        for the external solver behind it, and the coverage review keeps the
        only modal route that does work.
        """
        wf = build_spectacular_workflow()
        names = {p.name for p in wf.phases}
        assert "modal" not in names
        assert "modal_solver" not in names
        assert "modal_logic" not in wf.get_required_capabilities()

    def test_spectacular_includes_atms(self):
        wf = build_spectacular_workflow()
        caps = wf.get_required_capabilities()
        assert "atms_reasoning" in caps
