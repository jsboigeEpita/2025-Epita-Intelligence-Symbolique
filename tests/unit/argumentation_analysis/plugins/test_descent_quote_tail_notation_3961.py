# -*- coding: utf-8 -*-
"""#3961 — the unit's own ``[quote: "…"]`` tail is the extraction's copy of
the document's words, and the three per-unit asks say so.

The state writer stores every extracted unit as ``{text} [quote: "{quote[:100]}"]``
(``orchestration/state_writers.py``): the tail is the pipeline's own copy of
the document's words at that place — the same words the frame already hands
over as « the document's own words where this unit was extracted ». On cycle
25, 21 fallacy records store ``reported`` on a unit whose extraction states
``speaker``: read by eye against their documents, the extractor is right on
20, and on 9 of them the stored justification reads the tail as words quoted
from a third party.

The lever is ONE sentence, and nothing about the author: a bracketed
``[quote: "…"]`` at the end of the unit is the extraction pass's copy of the
document's own words at that place, not a quotation by another party. It
rides the three per-unit asks — the leaf, the navigation, the one-shot — and
only when the stored unit ends on the notation: the document pass and the
anchored units carry none, so their prompts move not at all.

Born red on ``main`` at the assertions, not at collection: the three per-unit
asks are read from the REAL plugin against a scripted transport, and the
sentence is nowhere there. The witnesses that read an ABSENCE are green on
both trees by design — the pre-#3961 prompts never carried the sentence — and
stay here so it cannot reach a prompt it must not.

Privacy: synthetic text and taxonomy, opaque labels, no corpus text.
Deterministic: no JVM, no model call, no network.
"""

import json
from types import SimpleNamespace
from unittest.mock import MagicMock, create_autospec

from semantic_kernel import Kernel
from semantic_kernel.contents import AuthorRole, FunctionCallContent

#: The sentence's own opening — the marker the witnesses read. The prompt
#: also shows the unit's text, which carries the notation itself; the marker
#: is what tells the two apart.
_MARKER = "THE UNIT'S [quote:"

#: The sentence's meaning, half of it: the tail is the extraction's copy.
_CLAIM = (
    "is the extraction pass's copy of the document's own words at that place, "
    "not a quotation by another party"
)

#: An extracted unit, as the state writer stores it: the unit's text, then
#: the pipeline's own truncated copy of the document's words at that place.
UNIT = "la conclusion s'impose d'elle-meme sans qu'aucune preuve nouvelle soit apportee"
TAIL = ' [quote: "les mots du document que l unite reprend, tels que le document les ecrit"]'
STORED = UNIT + TAIL

#: The same unit WITHOUT the notation: an anchored unit, which the extraction
#: never cut, so no tail was written.
ANCHORED = UNIT

#: A bracketed quote in the middle of the text is not the writer's tail.
MIDDLE = 'une phrase qui cite [quote: "des mots"] et continue sa phrase.'

#: A document, as the document pass reads it: no tail anywhere.
DOCUMENT = (
    "Une premiere phrase ouvre le document et pose le sujet. "
    "La phrase suivante developpe le propos sans citer personne. "
    "Une troisieme phrase referme le document sur une remarque."
)

LEAF_PK = "41111"
DEEP_PK = "411"


def _assert_the_notation_is_stated(prompt):
    assert _MARKER in prompt, (
        "the ask does not state the notation of the unit's own tail: the "
        "walk reads it as words quoted from a third party"
    )
    assert _CLAIM in prompt, (
        "the sentence states the notation without saying what it is: the "
        "extraction's copy of the document's words, not a quotation"
    )


def _assert_the_notation_is_absent(prompt):
    assert _MARKER not in prompt, (
        "the sentence reached a prompt it must not: the document pass and the "
        "units without a tail keep their prompts byte for byte"
    )
    assert (
        _CLAIM not in prompt
    ), "the sentence reached a prompt it must not (its meaning rides alone)"


# --- the plugin and its scripted transport ---------------------------------


def _taxonomy():
    """Depth 1 → 5; the confirm target sits at depth 4 (past MIN_CONFIRM_DEPTH)."""
    data = []
    for depth, path, pk, text_fr in [
        (1, "4", "4", "Erreur de raisonnement"),
        (2, "4.1", "41", "Causalité douteuse"),
        (3, "4.1.1", "411", "Pétition de principe"),
        (4, "4.1.1.1", "4111", "Argument circulaire"),
        (5, "4.1.1.1.1", "41111", "Cercle cartésien"),
    ]:
        data.append(
            {
                "PK": pk,
                "path": path,
                "depth": str(depth),
                "text_fr": text_fr,
                "text_en": text_fr,
                "desc_fr": f"desc {pk}",
                "desc_en": f"desc {pk}",
                "Famille": "test",
                "Sous-Famille": text_fr,
                "nom_vulgarisé": text_fr,
                "example_fr": "",
                "example_en": "",
            }
        )
    return data


def _plugin(service):
    from argumentation_analysis.plugins.fallacy_workflow_plugin import (
        FallacyWorkflowPlugin,
    )

    plugin = FallacyWorkflowPlugin(
        master_kernel=create_autospec(Kernel, instance=True),
        llm_service=service,
        taxonomy_data=_taxonomy(),
    )
    plugin._create_one_shot_kernel = lambda: (MagicMock(), MagicMock())
    plugin._create_slave_kernel = lambda: (_slave_kernel_stub(), MagicMock())
    return plugin


def _slave_kernel_stub():
    class _FakePlugin:
        def __contains__(self, name):
            return True

        def __getitem__(self, name):
            return MagicMock()

    kernel = create_autospec(Kernel, instance=True)
    kernel.plugins = {"Exploration": _FakePlugin()}
    return kernel


def _confirm_call(node_pk):
    args = {
        "node_pk": node_pk,
        "justification": "Le locuteur commet le geste.",
        "confidence": "high",
        "matches": True,
        "move_author": "speaker",
    }
    return FunctionCallContent(name="confirm_fallacy", arguments=json.dumps(args))


class _ScriptedTransport:
    """Answers every call with the scripted reply; records the prompts.

    The wide net and the one-shot share one method, so the transport tells
    them apart by the prompt's own opening — a scripted transport, not a
    spy on the production code.
    """

    def __init__(self, tool_call=None, wide_net_answer="[]"):
        self._tool_call = tool_call
        self._wide_net_answer = wide_net_answer
        self.prompts = []

    def _users(self, chat_history):
        return [
            str(m.content)
            for m in (chat_history.messages or [])
            if getattr(m, "role", None) == AuthorRole.USER
        ]

    async def get_chat_message_contents(
        self, chat_history=None, settings=None, kernel=None, **kw
    ):
        self.prompts.append("\n".join(self._users(chat_history)))
        return [SimpleNamespace(items=[self._tool_call])]

    async def get_chat_message_content(
        self, chat_history=None, settings=None, kernel=None, **kw
    ):
        prompt = "\n".join(self._users(chat_history))
        self.prompts.append(prompt)
        if prompt.startswith("Analyze this text exhaustively"):
            return self._wide_net_answer
        return json.dumps(
            {
                "fallacy_name": "Appel à l'autorité",
                "taxonomy_pk": "4",
                "explanation": "witness",
                "confidence": 0.5,
            }
        )


async def _descent(text, start_pk):
    """The real descent, against a scripted transport: the prompts it sent."""
    service = _ScriptedTransport(tool_call=_confirm_call(LEAF_PK))
    plugin = _plugin(service)
    await plugin._explore_single_branch(
        argument_text=text,
        start_pk=start_pk,
        slave_kernel=_slave_kernel_stub(),
        slave_settings=MagicMock(),
    )
    assert service.prompts, "the descent never reached the transport"
    return service.prompts


async def _one_shot(text):
    """The real one-shot, against a scripted transport: the prompt it sent."""
    service = _ScriptedTransport()
    plugin = _plugin(service)
    await plugin._run_one_shot(text)
    assert service.prompts, "the one-shot never reached the transport"
    return service.prompts


# --- the three per-unit asks ------------------------------------------------


class TestTheThreePerUnitAsksCarryTheNotation:
    async def test_the_leaf_ask_states_the_notation(self):
        """Born red on ``main``: the leaf ask says nothing of the tail, so
        the walk reads the unit's own words as a third party's."""
        prompts = await _descent(STORED, LEAF_PK)
        assert (
            "You reached a LEAF node" in prompts[0]
        ), "the witness did not capture the leaf ask"
        _assert_the_notation_is_stated(prompts[0])

    async def test_the_navigation_ask_states_the_notation(self):
        """Born red on ``main``: the navigation ask says nothing of the tail."""
        prompts = await _descent(STORED, "4")
        assert (
            "You are navigating the fallacy taxonomy" in prompts[0]
        ), "the witness did not capture the navigation ask"
        _assert_the_notation_is_stated(prompts[0])

    async def test_the_one_shot_ask_states_the_notation(self):
        """Born red on ``main``: the one-shot says nothing of the tail either
        — and the one-shot writes a third of the records."""
        prompts = await _one_shot(STORED)
        _assert_the_notation_is_stated(prompts[0])


# --- what the notation does not reach ---------------------------------------


class TestWhatTheNotationDoesNotReach:
    async def test_a_unit_without_the_notation_keeps_the_asks_as_they_were(self):
        """Control, green on both trees: an anchored unit carries no tail,
        so none of the three asks moves."""
        for prompts in (
            await _descent(ANCHORED, LEAF_PK),
            await _descent(ANCHORED, "4"),
            await _one_shot(ANCHORED),
        ):
            _assert_the_notation_is_absent(prompts[0])

    async def test_a_notation_in_the_middle_is_not_the_tail(self):
        """Control, green on both trees: the writer's tail ends the stored
        unit; a bracketed quote in the middle is something else."""
        prompts = await _descent(MIDDLE, LEAF_PK)
        _assert_the_notation_is_absent(prompts[0])

    async def test_the_document_pass_carries_none_of_it(self):
        """Control, green on both trees: the document pass reads the
        document, which carries no tail — none of its prompts moves.

        Two runs: the descent's own path (the wide net names a candidate)
        and the one-shot's (it names none)."""
        service = _ScriptedTransport(
            tool_call=_confirm_call(LEAF_PK),
            wide_net_answer=json.dumps(
                [
                    {
                        "fallacy_name": "Pétition de principe",
                        "root_category": "Erreur de raisonnement",
                        "confidence": 0.9,
                        "quote": "",
                    }
                ]
            ),
        )
        plugin = _plugin(service)
        await plugin.run_guided_analysis(argument_text=DOCUMENT)
        assert service.prompts, "the document pass never reached the transport"
        for prompt in service.prompts:
            _assert_the_notation_is_absent(prompt)

        service = _ScriptedTransport(tool_call=_confirm_call(LEAF_PK))
        plugin = _plugin(service)
        await plugin.run_guided_analysis(argument_text=DOCUMENT, use_one_shot=True)
        assert service.prompts, "the document one-shot never reached the transport"
        for prompt in service.prompts:
            _assert_the_notation_is_absent(prompt)

    async def test_the_wide_net_is_not_told_even_by_a_stored_unit(self):
        """Control, green on both trees: the wide net selects candidate nodes
        over the text — it attributes nothing, so it is not told."""
        service = _ScriptedTransport()
        plugin = _plugin(service)
        await plugin._wide_net_candidates(STORED)
        assert service.prompts, "the wide net never reached the transport"
        assert (
            "Analyze this text exhaustively" in service.prompts[0]
        ), "the witness did not capture the wide-net ask"
        _assert_the_notation_is_absent(service.prompts[0])
