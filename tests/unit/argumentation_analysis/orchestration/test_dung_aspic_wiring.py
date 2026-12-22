"""Tests for Dung/ASPIC framework wiring into pipeline and conversational modes (#286).

Validates:
- _invoke_dung_extensions uses extract_arguments, and derives its attacks with the
  id-validated translator (#1698) rather than minting ``fallacy_*`` sources
- _python_dung_fallback raises RuntimeError (fail-loud stub, FP-22 #1249)
- _write_dung_extensions_to_state stores actual attacks and arguments
- _generate_attacks_from_args matches fallacies to arguments by text content
- Standard and full workflows include dung_extensions and aspic_analysis phases
- jtms_dung_loop workflow uses correct dung_extensions capability
- FormalAgent instructions include Dung analysis step
- AGENT_SPECIALITY_MAP includes tweety_logic for formal_logic agents
"""

import asyncio
import pytest
from unittest.mock import AsyncMock, MagicMock, patch


@pytest.fixture(autouse=True)
def _translator_stays_offline():
    """#1698: ``_invoke_dung_extensions`` now derives its attacks from the text.

    This file tests *wiring*, not derivation. Without this fixture every test
    reaching the invoke makes a real LLM call that no assertion reads — measured
    at ~4 s each, 8.2 s -> 40.6 s for the file. The default derives no relation
    (the honest empty graph, which is what these tests' contexts describe);
    tests needing a specific graph patch the same symbol themselves and their
    inner patch wins.
    """

    async def _no_relations(input_text, arguments, relation_kind):
        return {}

    async def _keep_relation(document, units, pairs, keep_label):
        return [keep_label] * len(pairs)

    with patch(
        "argumentation_analysis.orchestration.structured_arg_translator."
        "_llm_extract_relations",
        _no_relations,
    ), patch(
        "argumentation_analysis.orchestration.structured_arg_translator."
        "_check_relation_pairs",
        _keep_relation,
    ):
        yield


# ============================================================
# Test: _invoke_dung_extensions uses helper functions
# ============================================================


class TestInvokeDungExtensions:
    """Test that _invoke_dung_extensions properly wires helpers."""

    @pytest.mark.asyncio
    async def test_extracts_arguments_from_context(self):
        """Dung function uses _extract_arguments_from_context."""
        from argumentation_analysis.orchestration.unified_pipeline import (
            _invoke_dung_extensions,
        )

        context = {
            "phase_extract_output": {
                "arguments": [
                    {"text": "Les impots doivent augmenter"},
                    {"text": "L'etat est endette"},
                ]
            },
        }

        with patch(
            "argumentation_analysis.agents.core.logic.af_handler.AFHandler"
        ) as mock_af:
            mock_handler = MagicMock()
            mock_handler.analyze_multi_semantics.return_value = {
                "extensions": {"grounded": [["arg_0"]]},
            }
            mock_af.return_value = mock_handler

            with patch(
                "argumentation_analysis.agents.core.logic.tweety_initializer.TweetyInitializer"
            ) as mock_init:
                mock_init.return_value = MagicMock()
                result = await _invoke_dung_extensions("test text", context)

        # Should have called analyze_multi_semantics with extracted arguments.
        # #3008: the frame's nodes are the units' arg_N ids, minted
        # positionally over the extract output (no state object here); the
        # texts travel as labels in the result's argument_labels.
        call_args = mock_handler.analyze_multi_semantics.call_args
        args_passed = call_args[0][0]  # First positional arg = arguments
        assert args_passed == ["arg_1", "arg_2"]
        assert result["argument_labels"] == {
            "arg_1": "Les impots doivent augmenter",
            "arg_2": "L'etat est endette",
        }

    @pytest.mark.asyncio
    async def test_attacks_are_id_validated_never_minted_from_fallacies(self):
        """#1698: the frame receives edges whose BOTH endpoints are nodes.

        This test used to assert the opposite — that a ``fallacy_*`` source
        reached the reasoner — which is exactly the defect #1698 measured on 3
        real corpora: ``BOTH_in = 0``, so no attack constrained anything and
        every acceptance semantics returned the whole inventory. The edge was
        real as an *observation* and inert as an *input*.

        ``_invoke_dung_extensions`` now derives attacks with the id-validated
        translator (the sixth sibling of the bipolar/ABA/ASPIC/SetAF/weighted
        family), so a fallacy detection no longer mints a node that does not
        exist. The fallacy payload is kept in the context on purpose: it is the
        input that used to produce the fabricated edge.
        """
        from argumentation_analysis.orchestration.unified_pipeline import (
            _invoke_dung_extensions,
        )

        arguments = [
            "Ce regime est le meilleur car le professeur le dit",
            "Les etudes montrent le contraire",
        ]
        context = {
            "phase_extract_output": {"arguments": [{"text": a} for a in arguments]},
            "phase_hierarchical_fallacy_output": {
                "fallacies": [
                    {
                        # #1629: the phase emits an ``arg_N`` identifier under
                        # ``target_argument``. The former ``target_text`` here
                        # was a fixture-only key no producer ever wrote, so this
                        # test passed through the index fallback rather than
                        # through the targeting it claims to exercise.
                        "type": "Appel a l'autorite",
                        "target_argument": "arg_1",
                    }
                ]
            },
        }

        async def _fake_llm(input_text, args, relation_kind):
            # arg2 attacks arg1 — both are inventory members.
            return {"attacks": [{"source": "arg2", "target": "arg1"}]}

        with patch(
            "argumentation_analysis.orchestration.structured_arg_translator."
            "_llm_extract_relations",
            _fake_llm,
        ):
            with patch(
                "argumentation_analysis.agents.core.logic.af_handler.AFHandler"
            ) as mock_af:
                mock_handler = MagicMock()
                mock_handler.analyze_multi_semantics.return_value = {
                    "extensions": {},
                }
                mock_af.return_value = mock_handler

                with patch(
                    "argumentation_analysis.agents.core.logic.tweety_initializer.TweetyInitializer"
                ) as mock_init:
                    mock_init.return_value = MagicMock()
                    await _invoke_dung_extensions("test text", context)

        call_args = mock_handler.analyze_multi_semantics.call_args
        args_passed = call_args[0][0]
        attacks_passed = call_args[0][1]  # Second positional arg = attacks
        # #3008: the nodes (and therefore the edges) are unit ids minted
        # positionally over the same extract output; the invariant is
        # unchanged — both endpoints are nodes, no fabricated fallacy_*
        # source, the attacker was not promoted.
        assert attacks_passed == [["arg_2", "arg_1"]]
        assert not [a for a in attacks_passed if "fallacy" in str(a).lower()]
        # The attacker is a node of the frame — it was not promoted into one.
        assert list(args_passed) == ["arg_1", "arg_2"]

    @pytest.mark.asyncio
    async def test_returns_multi_semantics(self):
        """Dung function computes all 11 semantics via analyze_multi_semantics."""
        from argumentation_analysis.orchestration.unified_pipeline import (
            _invoke_dung_extensions,
        )

        # Simulate result with 11 semantics
        all_sems = {
            "grounded": [["arg1"]],
            "preferred": [["arg1"], ["arg2"]],
            "stable": [["arg1", "arg2"]],
            "complete": [["arg1"]],
            "admissible": [["arg1"], ["arg1", "arg2"]],
            "conflict_free": [["arg1"], ["arg2"], ["arg1", "arg2"]],
            "semi_stable": [["arg1", "arg2"]],
            "stage": [["arg1", "arg2"]],
            "cf2": [["arg1", "arg2"]],
            "ideal": [["arg1"]],
            "naive": [["arg1", "arg2"]],
        }

        context = {
            "phase_extract_output": {"arguments": [{"text": "arg1"}, {"text": "arg2"}]}
        }

        with patch(
            "argumentation_analysis.agents.core.logic.af_handler.AFHandler"
        ) as mock_af:
            mock_handler = MagicMock()
            mock_handler.analyze_multi_semantics.return_value = {
                "extensions": all_sems,
                "statistics": {"arguments_count": 2, "attacks_count": 0},
            }
            mock_af.return_value = mock_handler

            with patch(
                "argumentation_analysis.agents.core.logic.tweety_initializer.TweetyInitializer"
            ) as mock_init:
                mock_init.return_value = MagicMock()
                result = await _invoke_dung_extensions("test text", context)

        assert result["semantics"] == "multi"
        assert "all_extensions" in result
        # All 11 semantics should be present
        expected_semantics = [
            "grounded",
            "preferred",
            "stable",
            "complete",
            "admissible",
            "conflict_free",
            "semi_stable",
            "stage",
            "cf2",
            "ideal",
            "naive",
        ]
        for sem in expected_semantics:
            assert sem in result["all_extensions"], f"Missing semantics: {sem}"
        assert "arguments" in result
        assert "attacks" in result

    @pytest.mark.asyncio
    async def test_enriched_extensions_format(self):
        """Dung extensions include count, sizes, and all_members per semantics."""
        from argumentation_analysis.orchestration.unified_pipeline import (
            _invoke_dung_extensions,
        )

        all_sems = {
            "grounded": [["a", "c"]],
            "preferred": [["a", "c"], ["b"]],
            "stable": [["a", "c"]],
        }

        context = {
            "phase_extract_output": {
                "arguments": [{"text": "a"}, {"text": "b"}, {"text": "c"}]
            }
        }

        with patch(
            "argumentation_analysis.agents.core.logic.af_handler.AFHandler"
        ) as mock_af:
            mock_handler = MagicMock()
            mock_handler.analyze_multi_semantics.return_value = {
                "extensions": all_sems,
                "statistics": {"arguments_count": 3, "attacks_count": 1},
            }
            mock_af.return_value = mock_handler

            with patch(
                "argumentation_analysis.agents.core.logic.tweety_initializer.TweetyInitializer"
            ) as mock_init:
                mock_init.return_value = MagicMock()
                result = await _invoke_dung_extensions("test text", context)

        # Check enriched format
        grounded = result["all_extensions"]["grounded"]
        assert grounded["count"] == 1
        assert grounded["sizes"] == [2]
        assert sorted(grounded["all_members"]) == ["a", "c"]

        preferred = result["all_extensions"]["preferred"]
        assert preferred["count"] == 2
        assert sorted(preferred["all_members"]) == ["a", "b", "c"]

        # Statistics should include semantics_computed
        assert result["statistics"]["semantics_computed"] == 3

    @pytest.mark.asyncio
    async def test_semantics_error_handled(self):
        """Semantics that fail computation are reported as errors, not skipped."""
        from argumentation_analysis.orchestration.unified_pipeline import (
            _invoke_dung_extensions,
        )

        all_sems = {
            "grounded": [["a"]],
            "cf2": {"error": "CF2Reasoner not available"},
        }

        context = {"phase_extract_output": {"arguments": [{"text": "a"}]}}

        with patch(
            "argumentation_analysis.agents.core.logic.af_handler.AFHandler"
        ) as mock_af:
            mock_handler = MagicMock()
            mock_handler.analyze_multi_semantics.return_value = {
                "extensions": all_sems,
                "statistics": {"arguments_count": 1, "attacks_count": 0},
            }
            mock_af.return_value = mock_handler

            with patch(
                "argumentation_analysis.agents.core.logic.tweety_initializer.TweetyInitializer"
            ) as mock_init:
                mock_init.return_value = MagicMock()
                result = await _invoke_dung_extensions("test text", context)

        # Error semantics preserved as-is
        assert "error" in result["all_extensions"]["cf2"]
        # Successful semantics enriched
        assert "count" in result["all_extensions"]["grounded"]

    @pytest.mark.asyncio
    async def test_jvm_unavailable_is_honest_absent(self):
        """Dung reports honest-absent (unavailable + degraded) when JVM unavailable.

        FP-22 #1249 reversed the old pure-Python fallback (which fabricated
        extensions without a real Tweety query). On JVM-absent the callable now
        fails loud: semantics="unavailable", degraded=True, no extensions (#1019).
        """
        from argumentation_analysis.orchestration.unified_pipeline import (
            _invoke_dung_extensions,
        )

        context = {
            "phase_extract_output": {"arguments": [{"text": "arg1"}, {"text": "arg2"}]}
        }

        with patch(
            "argumentation_analysis.agents.core.logic.af_handler.AFHandler",
            side_effect=ImportError("No JVM"),
        ):
            with patch(
                "argumentation_analysis.agents.core.logic.tweety_initializer.TweetyInitializer",
                side_effect=ImportError("No JVM"),
            ):
                result = await _invoke_dung_extensions("test text", context)

        assert result["semantics"] == "unavailable"
        assert result["degraded"] is True
        assert result["extensions"] == {}
        # Arguments are still echoed back for traceability
        assert len(result["arguments"]) == 2

    @pytest.mark.asyncio
    async def test_timeout_triggers_unavailable_degraded(self):
        """Dung reports honest-absent (unavailable + degraded) on timeout (#1019).

        When analyze_multi_semantics hangs, asyncio.wait_for raises TimeoutError.
        FP-22 #1249 removed the old pure-Python 4-semantics fallback (it fabricated
        extensions without a real Tweety query). The callable now fails loud:
        semantics="unavailable", degraded=True, no extensions.
        """
        import time

        from argumentation_analysis.orchestration.unified_pipeline import (
            _invoke_dung_extensions,
        )
        import argumentation_analysis.orchestration.invoke_callables as ic_mod

        context = {
            "phase_extract_output": {
                "arguments": [
                    {"text": "arg_a"},
                    {"text": "arg_b"},
                    {"text": "arg_c"},
                ]
            },
        }

        def _hanging_analyze(*args, **kwargs):
            """Simulates a Tweety call that outlives the (0.3s) timeout."""
            time.sleep(5)  # >> the 0.3s timeout, but bounded to avoid teardown hang

        original_timeout = ic_mod._DUNG_TIMEOUT_S
        try:
            # Use a very short timeout so the test runs fast
            ic_mod._DUNG_TIMEOUT_S = 0.3

            with patch(
                "argumentation_analysis.agents.core.logic.af_handler.AFHandler"
            ) as mock_af:
                mock_handler = MagicMock()
                mock_handler.analyze_multi_semantics.side_effect = _hanging_analyze
                mock_af.return_value = mock_handler

                with patch(
                    "argumentation_analysis.agents.core.logic.tweety_initializer.TweetyInitializer"
                ) as mock_init:
                    mock_init.return_value = MagicMock()
                    result = await _invoke_dung_extensions("test text", context)

            # FP-22 #1249: timeout → honest-absent, no fabricated extensions (#1019)
            assert result["semantics"] == "unavailable"
            assert result.get("degraded") is True
            assert result.get("extensions", {}) == {}
        finally:
            ic_mod._DUNG_TIMEOUT_S = original_timeout

    @pytest.mark.asyncio
    async def test_exception_triggers_unavailable_degraded(self):
        """Dung reports honest-absent when AFHandler raises (#1019, FP-22 #1249).

        FP-22 removed the pure-Python 4-semantics fallback; an AFHandler failure
        now yields semantics="unavailable", degraded=True, no extensions.
        """
        from argumentation_analysis.orchestration.unified_pipeline import (
            _invoke_dung_extensions,
        )

        context = {
            "phase_extract_output": {"arguments": [{"text": "arg1"}, {"text": "arg2"}]}
        }

        with patch(
            "argumentation_analysis.agents.core.logic.af_handler.AFHandler",
            side_effect=RuntimeError("JVM crashed"),
        ):
            with patch(
                "argumentation_analysis.agents.core.logic.tweety_initializer.TweetyInitializer"
            ) as mock_init:
                mock_init.return_value = MagicMock()
                result = await _invoke_dung_extensions("test text", context)

        assert result["semantics"] == "unavailable"
        assert result.get("degraded") is True
        assert result.get("extensions", {}) == {}


# ============================================================
# Test: Python Dung fallback — fail-loud (FP-22 #1249)
# ============================================================


class TestPythonDungFallback:
    """FP-22 #1249: _python_dung_fallback is a fail-loud stub — raises RuntimeError."""

    def test_raises_runtime_error(self):
        """Fallback raises RuntimeError — no fabricated extensions (#1019, FP-22 #1249)."""
        from argumentation_analysis.orchestration.invoke_callables import (
            _python_dung_fallback,
        )

        with pytest.raises(RuntimeError, match="JVM/Tweety required"):
            _python_dung_fallback(["a", "b"], [["a", "b"]])

    def test_raises_on_empty_args(self):
        """Fallback raises even on empty args — consistent fail-loud behavior."""
        from argumentation_analysis.orchestration.invoke_callables import (
            _python_dung_fallback,
        )

        with pytest.raises(RuntimeError, match="JVM/Tweety required"):
            _python_dung_fallback([], [])


class TestDungInvokeFallbackSentinel:
    """FP-22 #1249 sentinel: _invoke_dung_extensions degraded when JVM unavailable."""

    def test_returns_degraded_when_afhandler_unavailable(self):
        """When AFHandler import fails, result is degraded=True, extensions={} (#1019)."""
        import sys
        from argumentation_analysis.orchestration.invoke_callables import (
            _invoke_dung_extensions,
        )

        with patch.dict(
            sys.modules,
            {"argumentation_analysis.agents.core.logic.af_handler": None},
        ):
            result = asyncio.get_event_loop().run_until_complete(
                _invoke_dung_extensions(
                    "",
                    {
                        "arguments": ["arg_1", "arg_2"],
                        "attacks": [["arg_1", "arg_2"]],
                    },
                )
            )
        assert result.get("degraded") is True, f"Expected degraded=True, got: {result}"
        assert (
            result.get("extensions") == {}
        ), f"Expected empty extensions, got: {result}"
        assert result.get("semantics") == "unavailable"
        assert "note" in result


# ============================================================
# Test: State writer
# ============================================================


class TestDungStateWriter:
    """Test _write_dung_extensions_to_state."""

    def test_writes_actual_attacks(self):
        """State writer stores actual attacks, not empty list."""
        from argumentation_analysis.orchestration.unified_pipeline import (
            _write_dung_extensions_to_state,
        )

        state = MagicMock()
        output = {
            "semantics": "multi",
            "extensions": {"grounded": ["arg1"]},
            "arguments": ["arg1", "arg2"],
            "attacks": [["arg1", "arg2"]],
        }

        _write_dung_extensions_to_state(output, state, {})

        # Should have called add_dung_framework with actual attacks
        state.add_dung_framework.assert_called()
        call_kwargs = state.add_dung_framework.call_args[1]
        assert call_kwargs["attacks"] == [["arg1", "arg2"]]
        assert call_kwargs["arguments"] == ["arg1", "arg2"]

    def test_writes_multi_semantics(self):
        """State writer stores additional semantics when computed."""
        from argumentation_analysis.orchestration.unified_pipeline import (
            _write_dung_extensions_to_state,
        )

        state = MagicMock()
        output = {
            "semantics": "multi",
            "extensions": {"preferred": ["arg1"]},
            "all_extensions": {
                "grounded": {"set": ["arg1"]},
                "preferred": {"set": ["arg1"]},
                "stable": {"set": ["arg1", "arg2"]},
            },
            "arguments": ["arg1", "arg2"],
            "attacks": [["arg1", "arg2"]],
        }

        _write_dung_extensions_to_state(output, state, {})

        # Should have called add_dung_framework for each semantics
        assert state.add_dung_framework.call_count >= 2

    def test_handles_empty_output(self):
        """State writer handles None/empty output gracefully."""
        from argumentation_analysis.orchestration.unified_pipeline import (
            _write_dung_extensions_to_state,
        )

        state = MagicMock()
        _write_dung_extensions_to_state(None, state, {})
        _write_dung_extensions_to_state({}, state, {})
        state.add_dung_framework.assert_not_called()


# ============================================================
# Test: Cross-KB fallacy → attack generation
# ============================================================


class TestCrossKBFallacyAttacks:
    """Test _generate_attacks_from_args target resolution (#1629).

    These tests used to exercise a word-overlap match keyed on ``target_text``.
    No producer writes that key: the fixtures supplied it themselves, so the
    tests were green while the mechanism was inert on every real payload, and
    the code silently paired fallacies to arguments by enumeration index. The
    lexical strategy is removed by subtraction; resolution is by identifier.
    """

    def test_matches_by_target_identifier(self):
        """Fallacies target the argument their identifier names, not their rank."""
        from argumentation_analysis.orchestration.unified_pipeline import (
            _generate_attacks_from_args,
        )

        arguments = [
            "Le professeur Dupont affirme que ce regime est le meilleur",
            "Les etudes scientifiques montrent le contraire",
        ]
        context = {
            "phase_hierarchical_fallacy_output": {
                "fallacies": [
                    {"type": "Appel a l'autorite", "target_argument": "arg_2"}
                ]
            }
        }

        attacks = _generate_attacks_from_args(arguments, context)

        # arg_2 -> the SECOND argument. Under the index pairing this lone
        # fallacy (enumeration index 0) attacked the first one, so the choice
        # of arg_2 is what makes the assertion able to fail.
        assert len(attacks) == 1
        assert attacks[0][1] == arguments[1]

    def test_fallacy_label_in_attack(self):
        """Attack labels include fallacy type."""
        from argumentation_analysis.orchestration.unified_pipeline import (
            _generate_attacks_from_args,
        )

        arguments = ["Argument avec appel a l'autorite", "Argument valide"]
        context = {
            "phase_hierarchical_fallacy_output": {
                "fallacies": [
                    {"type": "Appel a l'autorite", "target_argument": "arg_1"}
                ]
            }
        }

        attacks = _generate_attacks_from_args(arguments, context)
        assert len(attacks) > 0
        assert any(
            "appel" in str(a[0]).lower() or "autorite" in str(a[0]).lower()
            for a in attacks
        )

    def test_counter_argument_attacks(self):
        """Counter-arguments generate attack relations."""
        from argumentation_analysis.orchestration.unified_pipeline import (
            _generate_attacks_from_args,
        )

        arguments = ["Les impots doivent augmenter", "L'economie va bien"]
        context = {
            "phase_counter_output": {
                "llm_counter_arguments": [
                    {
                        "target_argument": "Les impots doivent augmenter",
                        "counter_argument": "Les impots sont deja trop eleves",
                    }
                ]
            }
        }

        attacks = _generate_attacks_from_args(arguments, context)
        assert len(attacks) > 0
        assert any("CA" in a[0] for a in attacks)

    def test_no_upstream_data_fabricates_no_graph(self):
        """#1629: the sparse ``(i + j) % 3`` heuristic is removed, not replaced.

        It invented an attack graph over the argument list whenever nothing
        else fired, and the Dung family then reported extensions over that
        shape as if it came from the corpus. With no derivable relation the
        graph is empty — every argument stands, because none was shown to be
        attacked. This assertion is the inverse of the one it replaces.
        """
        from argumentation_analysis.orchestration.unified_pipeline import (
            _generate_attacks_from_args,
        )

        arguments = ["arg1", "arg2", "arg3"]
        assert _generate_attacks_from_args(arguments, None) == []


# ============================================================
# Test: Workflow definitions
# ============================================================


class TestWorkflowDungPhases:
    """Validate workflows include Dung/ASPIC phases."""

    def test_standard_workflow_has_dung(self):
        """Standard workflow includes dung_extensions phase."""
        from argumentation_analysis.orchestration.unified_pipeline import (
            build_standard_workflow,
        )

        wf = build_standard_workflow()
        phase_names = [p.name for p in wf.phases]
        assert "dung_extensions" in phase_names

    def test_standard_workflow_has_aspic(self):
        """Standard workflow includes aspic_analysis phase."""
        from argumentation_analysis.orchestration.unified_pipeline import (
            build_standard_workflow,
        )

        wf = build_standard_workflow()
        phase_names = [p.name for p in wf.phases]
        assert "aspic_analysis" in phase_names

    def test_full_workflow_has_dung(self):
        """Full workflow includes dung_extensions phase."""
        from argumentation_analysis.orchestration.unified_pipeline import (
            build_full_workflow,
        )

        wf = build_full_workflow()
        phase_names = [p.name for p in wf.phases]
        assert "dung_extensions" in phase_names

    def test_full_workflow_has_aspic(self):
        """Full workflow includes aspic_analysis phase."""
        from argumentation_analysis.orchestration.unified_pipeline import (
            build_full_workflow,
        )

        wf = build_full_workflow()
        phase_names = [p.name for p in wf.phases]
        assert "aspic_analysis" in phase_names

    def test_dung_depends_on_fallacy_and_pl(self):
        """Dung phase depends on both fallacy detection and PL."""
        from argumentation_analysis.orchestration.unified_pipeline import (
            build_standard_workflow,
        )

        wf = build_standard_workflow()
        dung_phase = next(p for p in wf.phases if p.name == "dung_extensions")
        assert "hierarchical_fallacy" in dung_phase.depends_on
        assert "pl" in dung_phase.depends_on

    def test_aspic_depends_on_dung(self):
        """ASPIC phase depends on Dung phase."""
        from argumentation_analysis.orchestration.unified_pipeline import (
            build_standard_workflow,
        )

        wf = build_standard_workflow()
        aspic_phase = next(p for p in wf.phases if p.name == "aspic_analysis")
        assert "dung_extensions" in aspic_phase.depends_on

    def test_jtms_dung_loop_uses_correct_capability(self):
        """jtms_dung_loop workflow uses dung_extensions capability (not ranking)."""
        from argumentation_analysis.orchestration.unified_pipeline import (
            build_jtms_dung_loop_workflow,
        )

        wf = build_jtms_dung_loop_workflow()
        dung_phase = next((p for p in wf.phases if p.name == "dung_extensions"), None)
        assert dung_phase is not None
        assert dung_phase.capability == "dung_extensions"

    def test_jtms_dung_loop_has_aspic(self):
        """jtms_dung_loop workflow includes ASPIC phase."""
        from argumentation_analysis.orchestration.unified_pipeline import (
            build_jtms_dung_loop_workflow,
        )

        wf = build_jtms_dung_loop_workflow()
        phase_names = [p.name for p in wf.phases]
        assert "aspic_analysis" in phase_names


# ============================================================
# Test: FormalAgent instructions
# ============================================================


class TestFormalAgentInstructions:
    """Test FormalAgent instructions include Dung analysis."""

    def test_formal_agent_mentions_dung(self):
        """FormalAgent instructions mention Dung analysis."""
        from argumentation_analysis.orchestration.conversational_orchestrator import (
            AGENT_CONFIG,
        )

        instructions = AGENT_CONFIG["FormalAgent"]["instructions"]
        assert "Dung" in instructions or "dung" in instructions.lower()

    def test_formal_agent_has_analyze_dung_workflow(self):
        """FormalAgent instructions include analyze_dung_framework call."""
        from argumentation_analysis.orchestration.conversational_orchestrator import (
            AGENT_CONFIG,
        )

        instructions = AGENT_CONFIG["FormalAgent"]["instructions"]
        assert "analyze_dung_framework" in instructions

    def test_formal_agent_has_4_steps(self):
        """FormalAgent workflow now has 4 steps (was 3)."""
        from argumentation_analysis.orchestration.conversational_orchestrator import (
            AGENT_CONFIG,
        )

        instructions = AGENT_CONFIG["FormalAgent"]["instructions"]
        assert "ETAPE 4" in instructions

    def test_formal_agent_speciality_has_tweety(self):
        """FormalAgent's speciality includes tweety_logic plugin."""
        from argumentation_analysis.agents.factory import AGENT_SPECIALITY_MAP

        plugins = AGENT_SPECIALITY_MAP.get("formal_logic", [])
        assert "tweety_logic" in plugins


# ============================================================
# Test: Formal verification workflow integration
# ============================================================


class TestFormalVerificationWorkflow:
    """Test formal_verification workflow includes Dung/ASPIC."""

    def test_formal_verification_has_dung(self):
        """Formal verification workflow includes dung_analysis phase."""
        from argumentation_analysis.workflows.formal_verification import (
            build_formal_verification_workflow,
        )

        wf = build_formal_verification_workflow()
        phase_names = [p.name for p in wf.phases]
        assert "dung_analysis" in phase_names

    def test_formal_verification_has_aspic(self):
        """Formal verification workflow includes aspic_analysis phase."""
        from argumentation_analysis.workflows.formal_verification import (
            build_formal_verification_workflow,
        )

        wf = build_formal_verification_workflow()
        phase_names = [p.name for p in wf.phases]
        assert "aspic_analysis" in phase_names

    def test_aspic_depends_on_dung_in_formal(self):
        """In formal verification, ASPIC depends on Dung."""
        from argumentation_analysis.workflows.formal_verification import (
            build_formal_verification_workflow,
        )

        wf = build_formal_verification_workflow()
        aspic = next(p for p in wf.phases if p.name == "aspic_analysis")
        assert "dung_analysis" in aspic.depends_on
