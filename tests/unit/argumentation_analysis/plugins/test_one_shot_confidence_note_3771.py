"""#3771 — the parsed one-shot path names why a confidence is None.

Born-red witness: the reply's confidence is scripted and the reply is a
mocked string — no model call, no recording, synthetic text only. The
detection travels the real one-shot plugin, the hierarchical state writer and
the appendix's reason classes (#3054), so the witness fails wherever the
reason is lost on that wire.

The note bytes are CoursIA's port's (``_confidence_note`` at ``0954560316``):
the two projects keep one reason vocabulary.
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
OMITTED = object()
SUBSECTION = "Confiances des sophismes localisés"
NOTE_ABSENT = "confidence absente de la reponse du modele"

# (label, reply confidence, what the one-shot returns: confidence, note, the
# appendix line; no line for a measured detection — the subsection is absent)
CASES = [
    ("measured", 0.8, 0.8, "", None),
    (
        "unreadable",
        "beaucoup",
        None,
        "confidence illisible dans la reponse du modele : 'beaucoup'",
        "non mesurées : 1 (illisible : 1)",
    ),
    (
        "boolean",
        True,
        None,
        "confidence illisible dans la reponse du modele : True",
        "non mesurées : 1 (illisible : 1)",
    ),
    ("omitted", OMITTED, None, NOTE_ABSENT, "non mesurées : 1 (omise : 1)"),
]


def _plugin(reply_fields):
    plugin = FallacyWorkflowPlugin(
        master_kernel=create_autospec(Kernel, instance=True),
        llm_service=MagicMock(),
        taxonomy_data=[{"PK": "9", "path": "9", "depth": "1", "text_fr": LEAF_NAME}],
    )
    reply = {
        "fallacy_name": LEAF_NAME,
        "explanation": "explication synthetique",
        **reply_fields,
    }
    plugin.llm_service.get_chat_message_content = AsyncMock(
        return_value=json.dumps(reply)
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
@pytest.mark.parametrize(("label", "raw", "confidence", "note", "line"), CASES)
async def test_parsed_one_shot_names_the_reason(label, raw, confidence, note, line):
    fields = {} if raw is OMITTED else {"confidence": raw}
    fallacies, entries, rendered = await _through_the_state([_plugin(fields)])
    (fallacy,) = fallacies
    (entry,) = entries
    # The appendix first: on `main` this line read "raison non fournie : 1".
    if line is None:
        assert SUBSECTION not in rendered
    else:
        assert line in rendered
    assert fallacy["confidence"] == confidence
    assert fallacy["confidence_note"] == note
    if confidence is None:
        assert "confidence" not in entry  # None stays absent, not 0 (#1019)
        assert entry["confidence_note"] == note
    else:
        assert entry["confidence"] == confidence
        assert "confidence_note" not in entry  # a faithful read needs no note


@pytest.mark.asyncio
async def test_the_count_line_moves_from_no_reason_to_the_two_classes():
    """Which appendix counts move on the witness: on `main` the three
    unmeasured detections read ``raison non fournie : 3``."""
    plugins = [
        _plugin({} if raw is OMITTED else {"confidence": raw}) for _, raw, *_ in CASES
    ]
    fallacies, entries, rendered = await _through_the_state(plugins)
    assert len(fallacies) == len(entries) == 4
    assert "mesurées : 1/4" in rendered
    assert "non mesurées : 3 (illisible : 2, omise : 1)" in rendered
    assert "raison non fournie" not in rendered


@pytest.mark.parametrize(
    ("reply", "note", "reason"),
    [
        ({"confidence": 0.8}, "", None),
        ({}, NOTE_ABSENT, "omise"),
        ({"confidence": None}, NOTE_ABSENT, "omise"),
        (
            {"confidence": "beaucoup"},
            "confidence illisible dans la reponse du modele : 'beaucoup'",
            "illisible",
        ),
        (
            {"confidence": True},
            "confidence illisible dans la reponse du modele : True",
            "illisible",
        ),
    ],
)
def test_classifier_reads_the_one_shot_producer(reply, note, reason):
    """The classes pin through the producer itself, not through copied
    literals: a reworded note reddens here instead of being counted
    ``autre`` in the appendix (same guard as #3054 for the descent)."""
    from argumentation_analysis.plugins.fallacy_workflow_plugin import (
        _confidence_note,
    )

    produced = _confidence_note(reply)
    assert produced == note
    if reason is None:
        assert confidence_note_reason(produced) == "raison non fournie"
    else:
        assert confidence_note_reason(produced) == reason
