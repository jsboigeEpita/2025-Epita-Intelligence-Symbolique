"""#3767: unmeasured confidence stays unmeasured through fallback and descent."""

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, create_autospec

import pytest
from semantic_kernel import Kernel
from semantic_kernel.contents import FunctionCallContent
from semantic_kernel.connectors.ai.open_ai import OpenAIChatCompletion

from argumentation_analysis.core.shared_state import UnifiedAnalysisState
from argumentation_analysis.orchestration.state_writers import (
    _write_hierarchical_fallacy_to_state,
)
from argumentation_analysis.plugins.fallacy_workflow_plugin import FallacyWorkflowPlugin

LEAF_NAME = "Appel à la peur"


def _node(pk, path, depth, name):
    return {"PK": pk, "path": path, "depth": str(depth), "text_fr": name}


@pytest.mark.asyncio
async def test_taxonomy_name_fallback_stays_unmeasured_in_state():
    plugin = FallacyWorkflowPlugin(
        master_kernel=create_autospec(Kernel, instance=True),
        llm_service=MagicMock(),
        taxonomy_data=[_node("9", "9", 1, LEAF_NAME)],
    )
    plugin.llm_service.get_chat_message_content = AsyncMock(
        return_value="Le sophisme est : Appel à la peur, sans objet JSON."
    )
    result = json.loads(await plugin._run_one_shot("Une phrase de test."))
    (fallacy,) = result["fallacies"]
    assert fallacy["fallacy_type"] == LEAF_NAME
    assert fallacy["confidence"] is None
    assert fallacy["confidence_note"].startswith("confidence absente")
    assert "taxonomie" in fallacy["confidence_note"]

    state = UnifiedAnalysisState("test text")
    _write_hierarchical_fallacy_to_state(result, state, {})
    (entry,) = state.identified_fallacies.values()
    assert "confidence" not in entry
    assert entry["confidence_note"] == fallacy["confidence_note"]


@pytest.mark.asyncio
@pytest.mark.parametrize("site", ["leaf", "navigation"])
@pytest.mark.parametrize(
    ("raw", "expected"),
    [("unreadable", None), (True, None), (None, None), ("high", 0.9)],
)
async def test_tracker_receives_tool_measurement(site, raw, expected):
    taxonomy = [
        _node("0", "0", 0, "Root"),
        _node("10", "0.10", 1, "Branch"),
        _node("20", "0.10.20", 2, "Fallacy"),
        _node("30", "0.10.20.30", 3, "Leaf"),
    ]
    service = MagicMock(spec=OpenAIChatCompletion)
    service.service_id = "test-service"
    plugin = FallacyWorkflowPlugin(
        master_kernel=Kernel(), llm_service=service, taxonomy_data=taxonomy
    )
    pk = "30" if site == "leaf" else "20"
    args = {"node_pk": pk, "justification": "test"}
    if raw is not None:
        args["confidence"] = raw
    call = FunctionCallContent(
        name="confirm_fallacy", arguments=json.dumps(args), id="1"
    )
    service.get_chat_message_contents = AsyncMock(
        return_value=[SimpleNamespace(items=[call])]
    )
    kernel, settings = plugin._create_slave_kernel()
    tracker = plugin._BranchSupersessionTracker(plugin.taxonomy_navigator)
    result = await plugin._explore_single_branch(
        "Une phrase de test.", pk, kernel, settings, supersession_tracker=tracker
    )
    assert result is not None
    assert result.taxonomy_pk == pk
    assert len(tracker._confirmed) == 1
    assert tracker._confirmed[0][0] == pk
    assert tracker._confirmed[0][3] == expected
    assert result.confidence == expected
