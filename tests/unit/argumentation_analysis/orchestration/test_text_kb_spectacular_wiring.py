"""Tests for TextToKB/KBToTweety/TweetyInterpretation wiring in spectacular (#506).

Verifies:
- 3 new phases present in spectacular workflow
- DAG dependencies correct
- Invoke callables importable and callable
- State writers registered in CAPABILITY_STATE_WRITERS
- Services registered in CapabilityRegistry
- Phase capabilities resolve to providers
"""

import json
import pytest
from unittest.mock import MagicMock, AsyncMock, patch


class TestSpectacularWorkflowPhases:
    """Verify the 3 new phases exist in spectacular with correct DAG deps."""

    def test_spectacular_has_text_to_kb_phase(self):
        from argumentation_analysis.orchestration.workflows import (
            build_spectacular_workflow,
        )

        wf = build_spectacular_workflow()
        phase = {p.name: p for p in wf.phases}
        assert "text_to_kb" in phase
        assert phase["text_to_kb"].capability == "nl_extraction"
        assert "extract" in phase["text_to_kb"].depends_on
        assert phase["text_to_kb"].optional is True

    def test_spectacular_has_kb_to_tweety_phase(self):
        from argumentation_analysis.orchestration.workflows import (
            build_spectacular_workflow,
        )

        wf = build_spectacular_workflow()
        phase = {p.name: p for p in wf.phases}
        assert "kb_to_tweety" in phase
        assert phase["kb_to_tweety"].capability == "kb_to_tweety"
        assert "text_to_kb" in phase["kb_to_tweety"].depends_on
        assert phase["kb_to_tweety"].optional is True

    def test_spectacular_has_tweety_interpretation_phase(self):
        from argumentation_analysis.orchestration.workflows import (
            build_spectacular_workflow,
        )

        wf = build_spectacular_workflow()
        phase = {p.name: p for p in wf.phases}
        assert "tweety_interpretation" in phase
        assert (
            phase["tweety_interpretation"].capability == "formal_result_interpretation"
        )
        deps = phase["tweety_interpretation"].depends_on
        assert "fol" in deps
        assert "dung_extensions" in deps
        assert phase["tweety_interpretation"].optional is True

    def test_spectacular_phase_count(self):
        from argumentation_analysis.orchestration.workflows import (
            build_spectacular_workflow,
        )

        wf = build_spectacular_workflow()
        # #1179 (#1178) wired the 4 dormant-reasoner handlers into spectacular,
        # taking the phase count from 23 (the 3 text-to-kb phases of #506 atop
        # the original 20) to 40. Sibling tests (test_spectacular_regression_suite,
        # test_belief_revision_spectacular, test_external_solver_spectacular,
        # test_spectacular_workflow_dag) already assert 40; this one was missed.
        # #1625 (R759): L9 `analysis_synthesis` was retired (zero prod reader,
        # no LLM call). Phase count drops from 40 to 39.
        # #3326: +1 fallacy_winner_reading (post-vote reading of the winner
        # the fallacy sample missed). 39 → 40.
        # #3377: +2 personas (historian, strategist), each consumed by a
        # production phase. 40 → 42.
        # #3395 (R1142): +1 first_reading root phase (the panel's workflow).
        # 42 → 43.
        # #3387 rework: +1 semantic_indexing (the index queried by the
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


class TestInvokeCallables:
    """Verify the 3 invoke callables are importable and produce correct output."""

    @pytest.mark.asyncio
    async def test_invoke_text_to_kb_empty_input(self):
        from argumentation_analysis.orchestration.invoke_callables import (
            _invoke_text_to_kb,
        )

        result = await _invoke_text_to_kb("", {})
        assert "error" in result
        assert result["arguments"] == []

    @pytest.mark.asyncio
    async def test_invoke_text_to_kb_with_text(self):
        from argumentation_analysis.orchestration.invoke_callables import (
            _invoke_text_to_kb,
        )

        mock_plugin = MagicMock()
        mock_plugin.extract_kb = AsyncMock(
            return_value='{"arguments": [{"text": "arg1"}], "belief_candidates": ["b1"], "fol_signature": null, "count": 1}'
        )
        # #2486: the callable imports TextToKBPlugin from its module, so that
        # is where it is replaced. The test set it on invoke_callables, a name
        # that module never reads, and ran the real plugin.
        with patch(
            "argumentation_analysis.plugins.text_to_kb_plugin.TextToKBPlugin",
            return_value=mock_plugin,
        ):
            result = await _invoke_text_to_kb("Some argument text", {})

        mock_plugin.extract_kb.assert_awaited_once_with(
            "Some argument text", target_logic="fol"
        )
        assert result == {
            "arguments": [{"text": "arg1"}],
            "belief_candidates": ["b1"],
            "fol_signature": None,
            "count": 1,
            "source_length": len("Some argument text"),
        }

    @pytest.mark.asyncio
    async def test_invoke_kb_to_tweety_empty_input(self):
        from argumentation_analysis.orchestration.invoke_callables import (
            _invoke_kb_to_tweety,
        )

        result = await _invoke_kb_to_tweety("", {})
        assert "error" in result
        assert result["formulas"] == []

    @pytest.mark.asyncio
    async def test_invoke_kb_to_tweety_missing_kb_reports_input_error(self):
        """#1643 R761 — defect 1: when phase_text_to_kb_output is absent,
        the callable MUST NOT silently parse the raw prose as JSON. It must
        surface the missing input explicitly."""
        from argumentation_analysis.orchestration.invoke_callables import (
            _invoke_kb_to_tweety,
        )

        prose = "Le président a déclaré que la croissance sera de 3% en 2026."
        result = await _invoke_kb_to_tweety(prose, {})  # no ctx
        assert result["status"] == "input_error"
        assert result["error"] == "missing_text_to_kb_output"
        assert result["formulas"] == []
        assert result["formula_count"] == 0
        # Critically: NO error dict is stored under domain-vocabulary keys.
        assert "dung_framework" not in result
        assert "aspic_system" not in result

    @pytest.mark.asyncio
    async def test_invoke_kb_to_tweety_consumes_kb_from_context(self):
        """#1643 R761 — defect 1 (positive case): when context carries
        phase_text_to_kb_output, the callable consumes it. The pre-fix code
        always returned ``{formulas: [], formula_count: 0}`` on any input
        because it parsed input_text (prose) instead of context — so this
        test is the regression sentinel for the bug as observed in the wild.

        We assert on the **trajectory**, not the absolute count: the plugin
        may legitimately reject some beliefs if the FOL signature is missing
        ``constants`` (it raises ``KeyError('constants')``), and the test
        must not couple to that detail. The contracts that matter:
          - status == "ok" (input was consumed, not bypassed)
          - kb_source carries provenance for downstream readers
          - formulas > 0, or each unproduced belief is documented — under an
            error (batch_item_errors) or, since #3135, as not translated
            (not_translated_count: the first-token FOL template is gone, so
            fol beliefs without a translator are recorded, not fabricated)
          - Dung/ASPIC pipelines produced real frameworks (not error dicts)"""
        from argumentation_analysis.orchestration.invoke_callables import (
            _invoke_kb_to_tweety,
        )

        prose = (
            "Un argumentaire construit à partir d'une KB extraite."  # prose not used
        )
        ctx = {
            "phase_text_to_kb_output": {
                "arguments": [
                    {"text": "Argument 1"},
                    {"text": "Argument 2"},
                ],
                "belief_candidates": [
                    "Croissance_3_pct_2026",
                    "Vérifiable",
                ],
                "fol_signature": {
                    "predicates": ["Croissance", "Invérifiable"],
                    "constants": ["c1", "c2"],
                },
            }
        }
        result = await _invoke_kb_to_tweety(prose, ctx)
        assert result["status"] == "ok"
        # Provenance is recorded so Epic #1644 readers can trace the source.
        assert result["kb_source"]["argument_count"] == 2
        assert result["kb_source"]["belief_count"] == 2
        # Either we produced formulas OR we documented why each was rejected
        # or not translated. Anti-#1019 — silent 0 with no reason is theater.
        assert (
            result["formula_count"] >= 1
            or "batch_item_errors" in result
            or result.get("not_translated_count", 0) >= 1
        ), f"No formulas and no error documentation — silent failure: {result}"
        # defect 2 — every formula in the list is a real dict with a `formula`
        # field, never an error dict masquerading as a formula.
        for f in result["formulas"]:
            assert isinstance(f, dict)
            assert "formula" in f
            assert "error" not in f

    @pytest.mark.asyncio
    async def test_invoke_kb_to_tweety_no_error_dict_in_domain_fields(self):
        """#1643 R761 — defect 3 (caller side): when the plugin returns
        an error dict, the callable must NOT store it under
        dung_framework / aspic_system. Either the field is absent (preferred)
        or the error is exposed under a *_error key."""
        from argumentation_analysis.orchestration.invoke_callables import (
            _invoke_kb_to_tweety,
        )
        from argumentation_analysis.plugins import kb_to_tweety_plugin as kbp

        real_translate_dung = kbp.KBToTweetyPlugin.translate_dung

        async def boom(self, input):
            return json.dumps({"error": "plugin_simulated_failure"})

        kbp.KBToTweetyPlugin.translate_dung = boom
        try:
            ctx = {
                "phase_text_to_kb_output": {
                    "arguments": [{"text": "a1"}],
                    "belief_candidates": ["b1"],
                    "fol_signature": {
                        "predicates": ["P"],
                        "constants": ["c1"],
                    },
                }
            }
            result = await _invoke_kb_to_tweety("ignored prose", ctx)
            # Critical defect-3 contract: NO error dict under dung_framework.
            assert "dung_framework" not in result or "error" not in result.get(
                "dung_framework", {}
            ), f"Defect 3 leaked: dung_framework = {result.get('dung_framework')}"
            # The error is surfaced explicitly under a *_error key.
            assert result.get("dung_error") == "plugin_simulated_failure"
        finally:
            kbp.KBToTweetyPlugin.translate_dung = real_translate_dung

    @pytest.mark.asyncio
    async def test_invoke_tweety_interpretation_empty_input(self):
        from argumentation_analysis.orchestration.invoke_callables import (
            _invoke_tweety_interpretation,
        )

        result = await _invoke_tweety_interpretation("", {})
        assert "error" in result
        assert result["interpretation"] == ""


class TestStateWriters:
    """Verify the 3 new state writers are registered and functional."""

    def test_state_writers_registered(self):
        from argumentation_analysis.orchestration.state_writers import (
            CAPABILITY_STATE_WRITERS,
        )

        assert "nl_extraction" in CAPABILITY_STATE_WRITERS
        assert "kb_to_tweety" in CAPABILITY_STATE_WRITERS
        assert "formal_result_interpretation" in CAPABILITY_STATE_WRITERS

    def test_write_text_to_kb_to_state(self):
        from argumentation_analysis.orchestration.state_writers import (
            _write_text_to_kb_to_state,
        )

        state = MagicMock()
        output = {
            "arguments": [{"text": "arg1"}, {"text": "arg2"}],
            "belief_candidates": ["belief A"],
            "fol_signature": {"predicates": ["P"]},
        }
        _write_text_to_kb_to_state(output, state, {})
        assert state.add_argument.call_count == 2
        assert state.add_belief_set.call_count == 1
        # #2970: belief_candidates are natural-language sentences — stored
        # "nl", never "fol" (a non-formal sentence is not a fol belief set;
        # _build_formal_findings excludes "nl" from the formal count).
        assert state.add_belief_set.call_args_list[0].args == ("nl", "belief A")

    def test_write_kb_to_tweety_to_state(self):
        from argumentation_analysis.orchestration.state_writers import (
            _write_kb_to_tweety_to_state,
        )

        state = MagicMock()
        output = {
            "formulas": [
                {"formula": "P(a)", "logic_type": "fol"},
                {"formula": "Q(b)", "logic_type": "propositional"},
                # #2970: a parse failure (#1777, is_valid=False) is not a
                # formal result — it must not reach belief_sets.
                {"formula": "%%unparsable%%", "logic_type": "fol", "is_valid": False},
            ],
            "formula_count": 3,
            "status": "ok",
        }
        _write_kb_to_tweety_to_state(output, state, {})
        assert state.add_belief_set.call_count == 2
        written = [c.args[0] for c in state.add_belief_set.call_args_list]
        assert "%%unparsable%%" not in written

    def test_write_kb_to_tweety_to_state_refuses_error_dicts(self):
        """#1643 R761 history / #2970: the error-dict payload surface
        (``tweety_formulas_from_kb`` with dung/aspic + *_error keys) was
        removed — dead from birth (state class never declared the field,
        MagicMock-only surface). What stays measured: error dicts in the
        output are inert for the live surface, the belief-set population."""
        from argumentation_analysis.orchestration.state_writers import (
            _write_kb_to_tweety_to_state,
        )

        state = MagicMock()
        output = {
            "formulas": [],
            "formula_count": 0,
            "dung_framework": {"error": "Invalid JSON input"},  # plugin's error dict
            "aspic_system": {"error": "Invalid JSON input"},
        }
        _write_kb_to_tweety_to_state(output, state, {})
        # No belief set is written from an error-shaped output, and the
        # writer never reads the error dicts on the live path.
        assert state.add_belief_set.call_count == 0

    def test_write_kb_to_tweety_to_state_input_error_status(self):
        """#1643 R761 history / #2970: on input_error status the writer
        writes only what the formulas list earns — no fallback defaults on
        the live belief-set surface."""
        from argumentation_analysis.orchestration.state_writers import (
            _write_kb_to_tweety_to_state,
        )

        state = MagicMock()
        output = {
            "formulas": [],
            "formula_count": 0,
            "status": "input_error",
            "dung_error": "missing_arguments",
            "aspic_error": "missing_arguments",
        }
        _write_kb_to_tweety_to_state(output, state, {})
        assert state.add_belief_set.call_count == 0

    def test_write_tweety_interpretation_to_state(self):
        from argumentation_analysis.orchestration.state_writers import (
            _write_tweety_interpretation_to_state,
        )

        state = MagicMock()
        output = {"interpretation": "Les arguments sont valides."}
        _write_tweety_interpretation_to_state(output, state, {})
        state.add_extract.assert_called_once_with(
            "formal_interpretation", "Les arguments sont valides."
        )


class TestRegistryServices:
    """Verify the 3 new services are registered in CapabilityRegistry."""

    def test_text_to_kb_service_registered(self):
        from argumentation_analysis.orchestration.registry_setup import setup_registry

        registry = setup_registry()
        providers = registry.find_for_capability("nl_extraction")
        names = [p.name for p in providers]
        assert "text_to_kb_service" in names
        provider = next(p for p in providers if p.name == "text_to_kb_service")
        assert provider.invoke is not None

    def test_kb_to_tweety_service_registered(self):
        from argumentation_analysis.orchestration.registry_setup import setup_registry

        registry = setup_registry()
        providers = registry.find_for_capability("kb_to_tweety")
        names = [p.name for p in providers]
        assert "kb_to_tweety_service" in names
        provider = next(p for p in providers if p.name == "kb_to_tweety_service")
        assert provider.invoke is not None

    def test_tweety_interpretation_service_registered(self):
        from argumentation_analysis.orchestration.registry_setup import setup_registry

        registry = setup_registry()
        providers = registry.find_for_capability("formal_result_interpretation")
        names = [p.name for p in providers]
        assert "tweety_interpretation_service" in names
        provider = next(
            p for p in providers if p.name == "tweety_interpretation_service"
        )
        assert provider.invoke is not None
