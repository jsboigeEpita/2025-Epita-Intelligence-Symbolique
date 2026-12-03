"""#3776 — a confidence the bounds refuse no longer loses the detection.

Born-red witness: the real one-shot plugin with a mocked reply string — no
model call, no recording, synthetic text. The reply states a confidence the
model's bounds refuse (a finite number outside ``[0, 1]``, ``NaN``, an
infinity) or states a number as a string. On ``main`` the constructor refuses
the detection: with the reply ASCII-escaped nothing is filed, with the reply
literal the name fallback files a detection without the model's explanation,
without its PK, and with the reason "omise". Rule (a) of the issue: the parsed
path reads the confidence as the descent does, from one conversion.

Two reply shapes are run: the JSON the model writes with non-ASCII characters
escaped, and the same JSON written literally. They differ only in what the
name fallback can match afterwards.
"""

import json
from unittest.mock import AsyncMock, MagicMock, create_autospec

import pytest
from semantic_kernel import Kernel

from argumentation_analysis.core.shared_state import UnifiedAnalysisState
from argumentation_analysis.orchestration.state_writers import (
    _write_hierarchical_fallacy_to_state,
)
from argumentation_analysis.plugins.fallacy_workflow_plugin import (
    FallacyWorkflowPlugin,
)
from argumentation_analysis.plugins.identification_models import (
    confidence_note_reason,
)
from argumentation_analysis.reporting.restitution.appendix import render_appendix
from argumentation_analysis.reporting.restitution.state_adapter import (
    state_to_appendix_mapping,
)

LEAF_NAME = "Appel à la peur"
LEAF_PK = "9"
EXPLANATION = "explication synthetique"
SUBSECTION = "Confiances des sophismes localisés"

# (label, the confidence the reply states, what rule (a) keeps, the note's
# class — "" for a faithful read — and the appendix line; None when every
# confidence is measured and the subsection is absent)
CASES = [
    ("above_one", 1.5, 1.0, "", None),
    ("below_zero", -0.2, 0.0, "", None),
    ("nan", float("nan"), None, "illisible", "non mesurées : 1 (illisible : 1)"),
    ("infinity", float("inf"), None, "illisible", "non mesurées : 1 (illisible : 1)"),
    ("numeric_string", "0,8", 0.8, "", None),
]


def _plugin(confidence, ensure_ascii):
    plugin = FallacyWorkflowPlugin(
        master_kernel=create_autospec(Kernel, instance=True),
        llm_service=MagicMock(),
        taxonomy_data=[
            {"PK": LEAF_PK, "path": LEAF_PK, "depth": "1", "text_fr": LEAF_NAME}
        ],
    )
    reply = {
        "fallacy_name": LEAF_NAME,
        "taxonomy_pk": LEAF_PK,
        "explanation": EXPLANATION,
        "confidence": confidence,
    }
    plugin.llm_service.get_chat_message_content = AsyncMock(
        return_value=json.dumps(reply, ensure_ascii=ensure_ascii)
    )
    return plugin


async def _through_the_state(plugins):
    """The wire the issue names: one-shot plugin, state writer, appendix."""
    state = UnifiedAnalysisState("texte synthetique")
    fallacies = []
    for plugin in plugins:
        output = json.loads(await plugin._run_one_shot("Une phrase de test."))
        fallacies.extend(output["fallacies"])
        _write_hierarchical_fallacy_to_state(output, state, {})
    rendered = render_appendix(state_to_appendix_mapping(state))
    return fallacies, list(state.identified_fallacies.values()), rendered


@pytest.mark.asyncio
@pytest.mark.parametrize("ensure_ascii", [True, False], ids=["escaped", "literal"])
@pytest.mark.parametrize(("label", "raw", "kept", "reason", "line"), CASES)
async def test_a_refused_confidence_keeps_the_detection(
    ensure_ascii, label, raw, kept, reason, line
):
    fallacies, entries, rendered = await _through_the_state(
        [_plugin(raw, ensure_ascii)]
    )
    # On `main` the escaped reply files nothing at all.
    (fallacy,) = fallacies
    (entry,) = entries
    # The detection is the model's, not the fallback's.
    assert fallacy["explanation"] == EXPLANATION
    assert fallacy["taxonomy_pk"] == LEAF_PK
    assert fallacy["confidence"] == kept
    if not reason:
        assert fallacy["confidence_note"] == ""
        assert entry["confidence"] == kept
        assert "confidence_note" not in entry
        assert SUBSECTION not in rendered
        return
    note = fallacy["confidence_note"]
    assert repr(raw) in note, note  # the note names the value the model stated
    assert confidence_note_reason(note) == reason
    assert entry["confidence_note"] == note
    assert "confidence" not in entry  # None stays absent, not 0 (#1019)
    assert line in rendered


@pytest.mark.asyncio
async def test_the_count_line_counts_what_the_model_stated():
    """Which appendix counts move on the witness: on `main` the escaped
    replies file nothing and the literal ones read ``omise : 5``."""
    plugins = [_plugin(raw, True) for _, raw, *_ in CASES]
    fallacies, entries, rendered = await _through_the_state(plugins)
    assert len(fallacies) == len(entries) == len(CASES)
    assert "mesurées : 3/5" in rendered
    assert "non mesurées : 2 (illisible : 2)" in rendered
    assert "omise" not in rendered
