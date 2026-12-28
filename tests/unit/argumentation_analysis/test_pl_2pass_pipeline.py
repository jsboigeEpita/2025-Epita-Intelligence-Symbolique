"""Unit tests for PL 2-pass coordinated pipeline (#547).

Tests verify:
- _parse_json_from_llm extracts JSON from LLM noise
- Pass 1: atom inventory extraction and validation
- Pass 2: formula generation with shared atoms
- Backward compat: existing paths still work without LLM
- atomic_propositions stored on UnifiedAnalysisState
- Sanitizer still applied after 2-pass
"""

import asyncio
import json
from unittest.mock import patch, MagicMock, AsyncMock

import pytest

from argumentation_analysis.core.shared_state import UnifiedAnalysisState

# ── Helper fixtures ──────────────────────────────────────────────────────


def _make_context(input_text: str, state: UnifiedAnalysisState = None) -> dict:
    """Build a context dict for _invoke_propositional_logic."""
    if state is None:
        state = UnifiedAnalysisState(input_text)
    return {
        "_state_object": state,
        "source_metadata": {"opaque_id": "test_corpus"},
        "arguments": [
            "National sovereignty requires immediate action",
            "Foreign powers threaten our independence",
        ],
    }


# ── Test _parse_json_from_llm ────────────────────────────────────────────


class TestParseJsonFromLlm:

    def test_clean_json(self):
        from argumentation_analysis.orchestration.invoke_callables import (
            _parse_json_from_llm,
        )

        raw = '{"propositions": ["a", "b"]}'
        result = _parse_json_from_llm(raw)
        assert result == {"propositions": ["a", "b"]}

    def test_json_in_markdown_fence(self):
        from argumentation_analysis.orchestration.invoke_callables import (
            _parse_json_from_llm,
        )

        raw = '```json\n{"propositions": ["x"]}\n```'
        result = _parse_json_from_llm(raw)
        assert result == {"propositions": ["x"]}

    def test_json_with_surrounding_text(self):
        from argumentation_analysis.orchestration.invoke_callables import (
            _parse_json_from_llm,
        )

        raw = 'Here is the result:\n{"formulas": ["p => q"]}\nDone.'
        result = _parse_json_from_llm(raw)
        assert result == {"formulas": ["p => q"]}

    def test_invalid_json_returns_empty(self):
        from argumentation_analysis.orchestration.invoke_callables import (
            _parse_json_from_llm,
        )

        result = _parse_json_from_llm("no json here")
        assert result == {}

    def test_empty_input(self):
        from argumentation_analysis.orchestration.invoke_callables import (
            _parse_json_from_llm,
        )

        result = _parse_json_from_llm("")
        assert result == {}


# ── Test UnifiedAnalysisState.atomic_propositions ────────────────────────


class TestAtomicPropositionsField:

    def test_field_exists(self):
        state = UnifiedAnalysisState("test text")
        assert hasattr(state, "atomic_propositions")
        assert isinstance(state.atomic_propositions, dict)

    def test_field_initially_empty(self):
        state = UnifiedAnalysisState("test text")
        assert state.atomic_propositions == {}

    def test_can_store_atoms(self):
        state = UnifiedAnalysisState("test text")
        state.atomic_propositions["corpus_a"] = ["is_raining", "ground_wet"]
        assert state.atomic_propositions["corpus_a"] == ["is_raining", "ground_wet"]

    def test_multiple_sources(self):
        state = UnifiedAnalysisState("test text")
        state.atomic_propositions["src0"] = ["a", "b"]
        state.atomic_propositions["src1"] = ["c", "d", "e"]
        assert len(state.atomic_propositions) == 2
        assert state.atomic_propositions["src1"] == ["c", "d", "e"]


# ── Test 2-pass pipeline integration ────────────────────────────────────


@pytest.mark.jpype
class TestTwoPassPipeline:

    def test_pass1_atoms_stored_in_state(self):
        """When 2-pass pipeline runs, atoms should be stored in state."""
        from argumentation_analysis.orchestration.invoke_callables import (
            _invoke_propositional_logic,
        )

        state = UnifiedAnalysisState(
            "The speaker argues that sovereignty requires action. "
            "Foreign powers threaten independence. "
            "However, cooperation yields better outcomes."
        )
        ctx = _make_context(state.raw_text, state)

        # Mock OpenAI to return atom inventory then formulas
        mock_resp_1 = MagicMock()
        mock_resp_1.choices = [MagicMock()]
        mock_resp_1.choices[0].message.content = json.dumps(
            {
                "propositions": [
                    "sovereignty_requires_action",
                    "foreign_threat",
                    "cooperation_better",
                ]
            }
        )

        mock_resp_2 = MagicMock()
        mock_resp_2.choices = [MagicMock()]
        mock_resp_2.choices[0].message.content = json.dumps(
            {
                "formulas": [
                    "sovereignty_requires_action => foreign_threat",
                    "!cooperation_better",
                ]
            }
        )

        mock_client = AsyncMock()
        mock_client.chat.completions.create = AsyncMock(
            side_effect=[mock_resp_1, mock_resp_2, mock_resp_2]
        )

        with patch("openai.AsyncOpenAI", return_value=mock_client):
            with patch.dict("os.environ", {"OPENAI_API_KEY": "test-key"}):
                result = asyncio.get_event_loop().run_until_complete(
                    _invoke_propositional_logic(state.raw_text, ctx)
                )

        # Check atoms stored in state
        assert "test_corpus" in state.atomic_propositions
        atoms = state.atomic_propositions["test_corpus"]
        assert "sovereignty_requires_action" in atoms
        assert "foreign_threat" in atoms

    def test_pass2_formulas_use_shared_atoms(self):
        """Pass 2 formulas should reference atoms from Pass 1."""
        from argumentation_analysis.orchestration.invoke_callables import (
            _invoke_propositional_logic,
        )

        state = UnifiedAnalysisState("Text with arguments about sovereignty.")
        ctx = _make_context(state.raw_text, state)

        atoms = ["sovereignty_action", "foreign_threat", "cooperation_outcome"]

        mock_resp_1 = MagicMock()
        mock_resp_1.choices = [MagicMock()]
        mock_resp_1.choices[0].message.content = json.dumps({"propositions": atoms})

        formula_resp = MagicMock()
        formula_resp.choices = [MagicMock()]
        formula_resp.choices[0].message.content = json.dumps(
            {"formulas": ["sovereignty_action => !foreign_threat"]}
        )

        mock_client = AsyncMock()
        mock_client.chat.completions.create = AsyncMock(
            side_effect=[mock_resp_1, formula_resp, formula_resp]
        )

        with patch("openai.AsyncOpenAI", return_value=mock_client):
            with patch.dict("os.environ", {"OPENAI_API_KEY": "test-key"}):
                result = asyncio.get_event_loop().run_until_complete(
                    _invoke_propositional_logic(state.raw_text, ctx)
                )

        assert result is not None
        assert "formulas" in result
        assert len(result["formulas"]) > 0

    def test_fallback_when_no_api_key(self):
        """Without API key, should fall back to template or NL-to-logic."""
        from argumentation_analysis.orchestration.invoke_callables import (
            _invoke_propositional_logic,
        )

        state = UnifiedAnalysisState("Test argument.")
        ctx = _make_context(state.raw_text, state)

        # #1591 hermeticity: emptying OPENAI_API_KEY alone does not remove the
        # key — the OpenRouter toggle (OPENROUTER_BASE_URL + OPENROUTER_API_KEY)
        # bypasses it and the fallback-on-no-key premise never holds: the LLM
        # fires (measured: 1 openrouter.ai request). Clearing the toggle makes
        # the tested premise real; no mock needed.
        # #1794: the producer can hold a DIFFERENT os module object than
        # sys.modules["os"] in a full session (measured: divergent id(os.environ)
        # — same mechanism as test_env_checks). A window on the global
        # "os.environ" clears only the sys.modules copy; the producer's copy
        # keeps whatever key it saw (CI: test-written; local repro: ambient) and
        # the POST still fires. The qualified window pins the object the
        # producer actually reads. #2352 moved that producer: nl_to_logic no
        # longer reads the environment itself — the route now resolves in
        # core.llm_service.resolve_chat_endpoint, so the window follows it.
        with patch.dict(
            "argumentation_analysis.core.llm_service.os.environ",
            {
                "OPENAI_API_KEY": "",
                "OPENROUTER_API_KEY": "",
                "OPENROUTER_BASE_URL": "",
            },
            clear=True,
        ), patch.dict(
            "os.environ",
            {
                "OPENAI_API_KEY": "",
                "OPENROUTER_API_KEY": "",
                "OPENROUTER_BASE_URL": "",
            },
            clear=True,
        ):
            result = asyncio.get_event_loop().run_until_complete(
                _invoke_propositional_logic(state.raw_text, ctx)
            )

        assert result is not None
        assert "formulas" in result

    def test_fallback_when_llm_fails(self):
        """When LLM call fails, should gracefully fall back."""
        from argumentation_analysis.orchestration.invoke_callables import (
            _invoke_propositional_logic,
        )

        state = UnifiedAnalysisState("Test argument text for fallback.")
        ctx = _make_context(state.raw_text, state)

        mock_client = AsyncMock()
        mock_client.chat.completions.create = AsyncMock(
            side_effect=Exception("LLM error")
        )

        with patch("openai.AsyncOpenAI", return_value=mock_client):
            with patch.dict("os.environ", {"OPENAI_API_KEY": "test-key"}):
                result = asyncio.get_event_loop().run_until_complete(
                    _invoke_propositional_logic(state.raw_text, ctx)
                )

        # Should still produce a result via template fallback
        assert result is not None
        assert "formulas" in result


@pytest.mark.jpype
class TestBackwardCompat:

    def test_existing_translations_path_still_works(self):
        """When upstream NL-to-logic translations exist, use them directly."""
        from argumentation_analysis.orchestration.invoke_callables import (
            _invoke_propositional_logic,
        )

        state = UnifiedAnalysisState("Test text.")
        ctx = _make_context(state.raw_text, state)
        ctx["phase_nl_to_logic_output"] = {
            "translations": [
                {
                    "logic_type": "propositional",
                    "is_valid": True,
                    "formula": "p => q",
                    "original_text": "If it rains the ground is wet",
                }
            ]
        }

        result = asyncio.get_event_loop().run_until_complete(
            _invoke_propositional_logic(state.raw_text, ctx)
        )

        assert result is not None
        assert "p => q" in result["formulas"]

    def test_explicit_formulas_context_still_works(self):
        """When context already has formulas, use them (sanitized for Tweety)."""
        from argumentation_analysis.orchestration.invoke_callables import (
            _invoke_propositional_logic,
        )

        state = UnifiedAnalysisState("Test text.")
        ctx = _make_context(state.raw_text, state)
        ctx["formulas"] = ["a & b", "a => c"]

        result = asyncio.get_event_loop().run_until_complete(
            _invoke_propositional_logic(state.raw_text, ctx)
        )

        assert result is not None
        # PLFormulaSanitizer (#537) normalizes formulas for Tweety: the PL AND
        # operator is "&&" (not "&"), so "a & b" -> "a && b". Already-valid
        # operators like "=>" are preserved (so "a => c" survives as-is). The
        # sibling test_existing_translations_path_still_works passes because
        # "p => q" has no operator needing normalization.
        assert "a && b" in result["formulas"]  # sanitized "&" -> "&&" (#537)
        assert "a => c" in result["formulas"]  # valid operator, preserved

    def test_no_state_object_graceful(self):
        """Should work even without _state_object in context."""
        from argumentation_analysis.orchestration.invoke_callables import (
            _invoke_propositional_logic,
        )

        ctx = {
            "source_metadata": {"opaque_id": "test"},
            "arguments": ["test argument"],
        }

        # Same #1591 premise fix as TestTwoPassPipeline::test_fallback_when_no_api_key.
        # #1794: clear=True — without it the ambient key (CI secret or the nested
        # .env leaked by multi_model_benchmark) survives the window and the
        # no-key premise never holds (measured: real POSTs out of the test).
        # #1794 (round 3): qualified window on the producer's os binding — the
        # global window alone does not reach the producer's os.environ copy in a
        # full session (see test_fallback_when_no_api_key above). #2352 moved the
        # producer to core.llm_service.resolve_chat_endpoint — the window follows.
        with patch.dict(
            "argumentation_analysis.core.llm_service.os.environ",
            {
                "OPENAI_API_KEY": "",
                "OPENROUTER_API_KEY": "",
                "OPENROUTER_BASE_URL": "",
            },
            clear=True,
        ), patch.dict(
            "os.environ",
            {
                "OPENAI_API_KEY": "",
                "OPENROUTER_API_KEY": "",
                "OPENROUTER_BASE_URL": "",
            },
            clear=True,
        ):
            result = asyncio.get_event_loop().run_until_complete(
                _invoke_propositional_logic("test text", ctx)
            )

        assert result is not None


@pytest.mark.jpype
class TestBatchedPass2:
    """Tests for batched Pass 2 (Track XX #729).

    Batch_size=3 reduces LLM calls from 10 to 4 for the per-argument pass,
    preventing timeout on corpus_B-scale inputs (many args, long text).
    """

    def test_batched_pass2_many_arguments(self):
        """With 10 arguments, batching should produce formulas via 4 LLM calls."""
        from argumentation_analysis.orchestration.invoke_callables import (
            _invoke_propositional_logic,
        )

        long_text = " ".join(f"Argument {i}: sovereignty matters." for i in range(50))
        state = UnifiedAnalysisState(long_text)
        args = [f"Claim {i}: national interest requires vigilance" for i in range(10)]
        ctx = {
            "_state_object": state,
            "source_metadata": {"opaque_id": "corpus_b_profile"},
            "phase_extract_output": {"arguments": [{"text": a} for a in args]},
        }

        atoms = ["sovereignty", "vigilance", "national_interest", "cooperation"]

        mock_pass1 = MagicMock()
        mock_pass1.choices = [MagicMock()]
        mock_pass1.choices[0].message.content = json.dumps({"propositions": atoms})

        formula_resp = MagicMock()
        formula_resp.choices = [MagicMock()]
        formula_resp.choices[0].message.content = json.dumps(
            {
                "formulas": [
                    "sovereignty => vigilance",
                    "national_interest && !cooperation",
                ]
            }
        )

        mock_client = AsyncMock()
        # Pass 1 + 4 batches (ceil(10/3)) + whole-text = 6 calls
        mock_client.chat.completions.create = AsyncMock(
            side_effect=[mock_pass1] + [formula_resp] * 5
        )

        with patch("openai.AsyncOpenAI", return_value=mock_client):
            with patch.dict("os.environ", {"OPENAI_API_KEY": "test-key"}):
                result = asyncio.get_event_loop().run_until_complete(
                    _invoke_propositional_logic(long_text, ctx)
                )

        assert result is not None
        assert "formulas" in result
        assert len(result["formulas"]) > 0

    def test_batched_pass2_few_arguments_single_batch(self):
        """With 2 arguments, single batch = same behavior as before."""
        from argumentation_analysis.orchestration.invoke_callables import (
            _invoke_propositional_logic,
        )

        state = UnifiedAnalysisState("Text with two arguments about policy.")
        ctx = _make_context(state.raw_text, state)

        atoms = ["policy_a", "policy_b"]

        mock_pass1 = MagicMock()
        mock_pass1.choices = [MagicMock()]
        mock_pass1.choices[0].message.content = json.dumps({"propositions": atoms})

        formula_resp = MagicMock()
        formula_resp.choices = [MagicMock()]
        formula_resp.choices[0].message.content = json.dumps(
            {"formulas": ["policy_a => policy_b"]}
        )

        mock_client = AsyncMock()
        # Pass 1 + 1 batch (2 args fit in one) + whole-text = 3 calls
        mock_client.chat.completions.create = AsyncMock(
            side_effect=[mock_pass1, formula_resp, formula_resp]
        )

        with patch("openai.AsyncOpenAI", return_value=mock_client):
            with patch.dict("os.environ", {"OPENAI_API_KEY": "test-key"}):
                result = asyncio.get_event_loop().run_until_complete(
                    _invoke_propositional_logic(state.raw_text, ctx)
                )

        assert result is not None
        assert "formulas" in result
        assert len(result["formulas"]) >= 1

    def test_batched_partial_failure_continues(self):
        """If one batch fails, other batches should still produce formulas."""
        from argumentation_analysis.orchestration.invoke_callables import (
            _invoke_propositional_logic,
        )

        long_text = " ".join(f"Argument {i}." for i in range(20))
        state = UnifiedAnalysisState(long_text)
        args = [f"Claim {i}" for i in range(10)]
        ctx = {
            "_state_object": state,
            "source_metadata": {"opaque_id": "corpus_b_partial"},
            "phase_extract_output": {"arguments": [{"text": a} for a in args]},
        }

        atoms = ["claim_a", "claim_b"]

        mock_pass1 = MagicMock()
        mock_pass1.choices = [MagicMock()]
        mock_pass1.choices[0].message.content = json.dumps({"propositions": atoms})

        good_resp = MagicMock()
        good_resp.choices = [MagicMock()]
        good_resp.choices[0].message.content = json.dumps(
            {"formulas": ["claim_a => claim_b"]}
        )

        mock_client = AsyncMock()
        # Pass 1 + batch0(fail) + batch1(good) + batch2(good) + batch3(good) + wt
        mock_client.chat.completions.create = AsyncMock(
            side_effect=[
                mock_pass1,
                Exception("timeout"),
                good_resp,
                good_resp,
                good_resp,
                good_resp,
            ]
        )

        with patch("openai.AsyncOpenAI", return_value=mock_client):
            with patch.dict("os.environ", {"OPENAI_API_KEY": "test-key"}):
                result = asyncio.get_event_loop().run_until_complete(
                    _invoke_propositional_logic(long_text, ctx)
                )

        assert result is not None
        assert "formulas" in result
        assert len(result["formulas"]) >= 1
