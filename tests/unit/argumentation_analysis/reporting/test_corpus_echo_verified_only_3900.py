"""#3900: Act I says « la même thèse figure déjà dans un autre document » only for a verified match.

Measured on 07/12 (R1269, free, the seat's real embedding route): at the
corpus bar, 7 of the 10 c23a documents get a match, and 5 of those 7 matches
do not make the document's claim (same event from the other side, or generic
sentences). Invented generic political sentences score as high as the true
matches. The score is a recall filter. The echo block renders a ref only
when it carries ``verified: True``, which a precision stage (#3900) will write.

No network, no model call: the block and the prompt are built from planted
refs.
"""

from __future__ import annotations

from typing import Any, Dict

import pytest

from argumentation_analysis.core.shared_state import UnifiedAnalysisState
from argumentation_analysis.reporting.restitution.act1_framing_plugin import (
    _format_corpus_echo_block,
    build_act1_evidence,
    build_act1_prompt,
)

_SENTENCE = "La même thèse figure déjà dans un autre document du corpus"
_SECTION = "ÉCHO DU CORPUS"


def _ref(**extra: Any) -> Dict[str, Any]:
    ref = {"id": "si_1", "document_id": "doc_q", "start": 79, "end": 270}
    ref["score"] = 0.5951
    ref.update(extra)
    return ref


@pytest.mark.parametrize(
    "extra",
    [
        {},
        {"verified": False},
        {"verified": "true"},
        {"verified": 1},
        {"verified": None},
    ],
    ids=["absent", "false", "string", "int", "none"],
)
def test_a_match_that_is_not_verified_renders_nothing(extra) -> None:
    assert _format_corpus_echo_block([_ref(**extra)]) == ""


def test_a_verified_match_renders_the_sentence() -> None:
    block = _format_corpus_echo_block([_ref(verified=True)])
    assert _SENTENCE in block
    assert "doc_q" in block and "79-270" in block


def test_only_the_verified_ref_of_several_renders() -> None:
    block = _format_corpus_echo_block(
        [
            _ref(document_id="doc_r", verified=False),
            _ref(document_id="doc_q", verified=True),
            _ref(document_id="doc_s"),
        ]
    )
    assert block.count(_SENTENCE) == 1
    assert "doc_q" in block
    assert "doc_r" not in block and "doc_s" not in block


def _state_with(**extra: Any) -> UnifiedAnalysisState:
    state = UnifiedAnalysisState(initial_text="Un texte planté pour le témoin.")
    assert state.add_semantic_index_ref(
        document_id="doc_q", start=79, end=270, score=0.5951
    )
    for ref in state.semantic_index_refs:
        ref.update(extra)
    return state


def test_the_act_one_prompt_carries_no_corpus_section_for_candidates() -> None:
    """The reader's candidates stay in the state; the prompt says nothing."""
    state = _state_with()
    evidence = build_act1_evidence(state)
    assert evidence.semantic_index_refs, "the candidates must stay recorded"
    prompt = build_act1_prompt(evidence)
    assert _SECTION not in prompt
    assert _SENTENCE not in prompt


def test_the_act_one_prompt_carries_a_verified_match() -> None:
    prompt = build_act1_prompt(build_act1_evidence(_state_with(verified=True)))
    assert _SECTION in prompt
    assert _SENTENCE in prompt
