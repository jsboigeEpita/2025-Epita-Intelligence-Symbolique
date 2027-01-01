"""Tests for BeliefRevisionPlugin wiring in spectacular (#507)."""


class TestBeliefRevisionSpectacularPhase:
    """Verify belief_revision phase exists in spectacular with correct DAG deps."""

    def test_spectacular_has_belief_revision_phase(self):
        from argumentation_analysis.orchestration.workflows import (
            build_spectacular_workflow,
        )

        wf = build_spectacular_workflow()
        phase = {p.name: p for p in wf.phases}
        assert "belief_revision" in phase
        assert phase["belief_revision"].capability == "belief_revision"
        assert "jtms" in phase["belief_revision"].depends_on
        assert "dung_extensions" in phase["belief_revision"].depends_on
        assert phase["belief_revision"].optional is True

    def test_spectacular_phase_count_with_belief_revision(self):
        from argumentation_analysis.orchestration.workflows import (
            build_spectacular_workflow,
        )

        wf = build_spectacular_workflow()
        # Canary: bump this when build_spectacular_workflow gains/loses a phase
        # (catches an accidental dropped/duplicated phase). 40 = 31 (E1b base
        # minus the #1625-retired L9 `synthesis` aggregation phase) + 5 W1
        # reasoners (setaf/aba/delp/dl/dialogue, #1169) incl. the
        # belief_revision phase wired here, + 4 #1178 reasoners
        # (weighted/social/qbf/cl), + 1 fallacy_winner_reading (#3326, the
        # post-vote reading of the winner the fallacy sample missed).
        # #3377 adds the two personas (historian, strategist). 40 → 42.
        # #3395 (R1142) adds the first_reading root phase: the panel runs
        # THIS workflow, so the producer lives here too. 42 → 43.
        # #3387 rework adds semantic_indexing (the index queried by the
        # reading, whose spans the per-argument selection spends). 43 → 44.
        # #3432 (ask 6b) adds cross_passage_consistency. 44 → 45.
        # #3492 adds coverage_review (whole-document pass). 45 → 46.
        # #2928 adds dung_arbitration (the arbitration stage as a statement
        # on contested detections). 46 → 47.
        # #4138 adds read_first (the passages a reader must be warned about
        # first; off by default). 47 → 48. #4040 removes neural_detect.
        # 48 → 47. #4183 removes aba_reasoning. 47 → 46.
        # #4277 removes weighted_reasoning. 46 → 45.
        # #4301 removes modal and modal_solver. 45 → 43.
        assert len(wf.phases) == 43

    def test_belief_revision_state_writer_exists(self):
        from argumentation_analysis.orchestration.state_writers import (
            CAPABILITY_STATE_WRITERS,
        )

        assert "belief_revision" in CAPABILITY_STATE_WRITERS

    def test_belief_revision_service_in_registry(self):
        from argumentation_analysis.orchestration.registry_setup import setup_registry

        registry = setup_registry()
        providers = registry.find_for_capability("belief_revision")
        names = [p.name for p in providers]
        assert any("belief_revision" in n for n in names)
        provider = next(p for p in providers if "belief_revision" in p.name)
        assert provider.invoke is not None
