"""The navigation ask of the guided descent gives one instruction, not two.

The user message asks for exactly one function call. The system message used to
ask for the opposite (#259): prefer several children, call ``explore_branch``
several times, abandon a branch only when certain, because "the text likely
contains fallacies in multiple branches". A model that follows both opens the
whole tree: on 25 recorded units, 50 calls per unit against 11 once the lines
were removed, with no gain in the findings that hold.
"""

import json
from types import SimpleNamespace
from unittest.mock import MagicMock, create_autospec

from semantic_kernel import Kernel
from semantic_kernel.contents import FunctionCallContent

from argumentation_analysis.plugins.fallacy_workflow_plugin import (
    FallacyWorkflowPlugin,
)

#: The retired lines, by the words that carried the instruction.
_RETIRED = (
    "MULTI-BRANCH INSTRUCTION",
    "MULTIPLE children",
    "multiple times",
    "likely contains",
    "prematurely",
    "only if you are CERTAIN",
)


def _node(depth, path, pk, name):
    return {
        "PK": pk,
        "path": path,
        "depth": str(depth),
        "text_fr": name,
        "text_en": name,
        "desc_fr": f"desc {pk}",
        "desc_en": f"desc {pk}",
        "Famille": "test",
        "Sous-Famille": name,
        "nom_vulgarisé": name,
        "example_fr": "",
        "example_en": "",
    }


class _Recorder:
    """Records the whole ask, system message included, and stops the walk."""

    def __init__(self):
        self.asks = []

    async def get_chat_message_contents(self, chat_history=None, **_):
        self.asks.append("\n".join(str(m.content) for m in chat_history.messages))
        call = FunctionCallContent(
            name="conclude_no_fallacy", arguments=json.dumps({"reason": "none"})
        )
        return [SimpleNamespace(items=[call])]


async def _navigation_ask():
    plugin = FallacyWorkflowPlugin(
        master_kernel=create_autospec(Kernel, instance=True),
        llm_service=MagicMock(),
        taxonomy_data=[
            _node(1, "4", "4", "Erreur de raisonnement"),
            _node(2, "4.1", "41", "Causalité douteuse"),
            _node(2, "4.2", "42", "Conclusion hâtive"),
        ],
    )
    plugin.llm_service = _Recorder()
    exploration = MagicMock()
    exploration.__contains__.return_value = True
    kernel = create_autospec(Kernel, instance=True)
    kernel.plugins = {"Exploration": exploration}
    await plugin._explore_single_branch(
        argument_text="X tient parce que Y.",
        start_pk="4",
        slave_kernel=kernel,
        slave_settings=MagicMock(),
    )
    assert len(plugin.llm_service.asks) == 1
    return plugin.llm_service.asks[0]


async def test_the_navigation_ask_never_asks_for_several_calls():
    ask = await _navigation_ask()
    assert "You MUST call exactly one function." in ask
    assert [words for words in _RETIRED if words in ask] == []


async def test_the_rules_of_confirmation_are_kept():
    ask = await _navigation_ask()
    assert "you are at a LEAF node" in ask
    assert "every available child is a NARROWER SPECIALIZATION" in ask
    assert "Never pass matches=true to avoid returning nothing." in ask
    assert "Only confirm a fallacy if the reasoning in the text is" in ask
