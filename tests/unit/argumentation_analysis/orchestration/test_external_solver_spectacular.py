"""Tests for external solver routing in spectacular workflow (#504).

Verifies that fol_solver and modal_solver phases exist in spectacular,
are registered as services in the registry, and have state writers.
"""


class TestExternalSolverSpectacular:
    """Verify external solver phases in spectacular workflow."""

    def test_spectacular_has_fol_solver_phase(self):
        from argumentation_analysis.orchestration.workflows import (
            build_spectacular_workflow,
        )

        wf = build_spectacular_workflow()
        phase = {p.name: p for p in wf.phases}
        assert "fol_solver" in phase
        assert phase["fol_solver"].capability == "external_fol_solving"
        assert "fol" in phase["fol_solver"].depends_on
        assert phase["fol_solver"].optional is True

    def test_spectacular_has_no_modal_solver_phase(self):
        """#4301 — the external modal solver leaves the spectacular workflow
        with the modal phase it routed: a phase that no longer runs has
        nothing to route. It is asked for by ``formal_extended``, which
        keeps its own modal phase (the service stays registered)."""
        from argumentation_analysis.orchestration.workflows import (
            build_spectacular_workflow,
        )

        wf = build_spectacular_workflow()
        phase = {p.name: p for p in wf.phases}
        assert "modal_solver" not in phase
        assert "modal" not in phase

    def test_formal_extended_holds_the_modal_solver_phase(self):
        """#4301 (review of #4447) — the workflow that chains every formal
        extension asks for the external modal solver, behind its own modal
        phase, with the form the spectacular workflow gave it."""
        from argumentation_analysis.orchestration.workflows import (
            build_formal_extended_workflow,
        )

        wf = build_formal_extended_workflow()
        phase = {p.name: p for p in wf.phases}
        assert "modal_solver" in phase, "the solver is asked for by nobody"
        assert phase["modal_solver"].capability == "external_modal_solving"
        assert phase["modal_solver"].depends_on == ["modal"]
        assert phase["modal_solver"].optional is True
        assert phase["modal_solver"].timeout_seconds == 180

    def test_spectacular_phase_count_with_solvers(self):
        from argumentation_analysis.orchestration.workflows import (
            build_spectacular_workflow,
        )

        wf = build_spectacular_workflow()
        # Canary: bump this when build_spectacular_workflow gains/loses a phase
        # (catches an accidental dropped/duplicated phase). 40 = 31 (E1b base
        # minus the #1625-retired L9 `synthesis` aggregation phase) + 5 W1
        # reasoners (setaf/aba/delp/dl/dialogue, #1169) incl. the L5
        # external fol_solver + modal_solver phases + narrative_synthesis,
        # + 4 #1178 reasoners (weighted/social/qbf/cl), + 1
        # fallacy_winner_reading (#3326, post-vote winner reading).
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

    def test_external_fol_solver_service_registered(self):
        from argumentation_analysis.orchestration.registry_setup import setup_registry

        registry = setup_registry()
        providers = registry.find_for_capability("external_fol_solving")
        names = [p.name for p in providers]
        assert "external_fol_solver_service" in names
        provider = next(p for p in providers if p.name == "external_fol_solver_service")
        assert provider.invoke is not None

    def test_external_modal_solver_service_registered(self):
        """#4301 — the service keeps its capability declaration: the
        ``modal_solver`` phase of ``formal_extended`` asks for it, behind
        that workflow's own modal phase.
        """
        from argumentation_analysis.orchestration.registry_setup import setup_registry

        registry = setup_registry()
        providers = registry.find_for_capability("external_modal_solving")
        names = [p.name for p in providers]
        assert "external_modal_solver_service" in names
        provider = next(
            p for p in providers if p.name == "external_modal_solver_service"
        )
        assert provider.invoke is not None

    def test_external_fol_solver_state_writer(self):
        # #1635: real state, canonical list entry — the old version pinned a
        # MagicMock + dict-branch write that never fired on a real run.
        from argumentation_analysis.core.shared_state import UnifiedAnalysisState
        from argumentation_analysis.orchestration.state_writers import (
            _write_external_fol_solver_to_state,
        )

        state = UnifiedAnalysisState("texte")
        output = {
            "formulas": ["P(a)", "Q(b)"],
            "consistent": True,
            "solver": "eprover",
            "degraded": False,
        }
        _write_external_fol_solver_to_state(output, state, {})
        assert len(state.fol_analysis_results) == 1
        entry = state.fol_analysis_results[0]
        assert entry["consistent"] is True
        assert entry["formulas"] == ["P(a)", "Q(b)"]
        assert "eprover" in (entry.get("message") or "")

    def test_external_modal_solver_state_writer(self):
        # #1635: real state, canonical list entry (twin of the FOL writer test).
        from argumentation_analysis.core.shared_state import UnifiedAnalysisState
        from argumentation_analysis.orchestration.state_writers import (
            _write_external_modal_solver_to_state,
        )

        state = UnifiedAnalysisState("texte")
        output = {
            "formulas": ["[]p", "<>q"],
            "valid": True,
            "solver": "spass",
            "degraded": False,
        }
        _write_external_modal_solver_to_state(output, state, {})
        assert len(state.modal_analysis_results) == 1
        entry = state.modal_analysis_results[0]
        assert entry["valid"] is True
        assert entry["formulas"] == ["[]p", "<>q"]
        assert "spass" in (entry.get("message") or "")

    def test_invoke_external_fol_solver_fallback(self):
        """When no external solver is available, falls back to TweetyBridge."""
        from argumentation_analysis.orchestration.invoke_callables import (
            _invoke_external_fol_solver,
        )
        import asyncio

        async def _run():
            ctx = {
                "phase_fol_output": {
                    "formulas": ["Asserted(arg1)"],
                    "fol_signature": [],
                }
            }
            result = await _invoke_external_fol_solver("test text", ctx)
            assert "solver" in result
            assert result["logic_type"] == "first_order"

        asyncio.get_event_loop().run_until_complete(_run())

    def test_invoke_external_modal_solver_fallback(self):
        """When SPASS is unavailable, falls back to TweetyBridge."""
        from argumentation_analysis.orchestration.invoke_callables import (
            _invoke_external_modal_solver,
        )
        import asyncio

        async def _run():
            ctx = {
                "phase_modal_output": {
                    "formulas": ["[]p -> <>q"],
                    "modalities": ["necessity"],
                }
            }
            result = await _invoke_external_modal_solver("test text", ctx)
            assert "solver" in result
            assert result["logic_type"] == "modal"

        asyncio.get_event_loop().run_until_complete(_run())
