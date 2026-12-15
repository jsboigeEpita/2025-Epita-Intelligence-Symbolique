# -*- coding: utf-8 -*-
"""#3741 (item 197) — the walk reads the unit WITHOUT the stored
``[quote: "…"]`` tail.

The state writer stores every extracted unit as ``{text} [quote: "{quote[:100]}"]``
(``orchestration/state_writers.py``): the tail is the pipeline's own copy of
the document's words at that place — the same words the frame already hands
over as « the document's own words where this unit was extracted ». On cycle
25, 21 fallacy records store ``reported`` on a unit whose extraction states
``speaker``; read by eye against their documents, the extractor is right on
20, and on 9 of them the stored justification reads the tail as words quoted
from a third party. #3978 answered that with ONE sentence on the three
per-unit asks: the tail is the extraction's copy, not another party's
quotation.

On cycle 26 the sentence was in the prompts (its merge is an ancestor of the
cycle's head) and the residue was measured the same way: on d4
``fallacy_13`` the justification still reads the SAME tail as the support the
speaker offered. The sentence denied a third party's quotation and said
nothing about the evidential role, so the suppression replaces it: the walk
reads the unit with the notation stripped, and the sentence loses its object
and is removed with its gate (anti-pendulum: a workaround does not outlive
its repair). Text without the notation is returned unchanged, so the
document pass and the anchored units keep their prompts byte for byte
(#3416/#3428/#3557/#3747 rule).

Born red on ``main`` at the assertions, not at collection: the prompts are
read from the REAL plugin against a scripted transport, and on ``main`` every
prompt of a stored unit carries the tail (the wide net, the descent and the
one-shot alike). The controls that read an ABSENCE of the notation stay green
on both trees by design.

Privacy: synthetic text and taxonomy, opaque labels, no corpus text.
Deterministic: no JVM, no model call, no network.
"""

import json
from types import SimpleNamespace
from unittest.mock import MagicMock, create_autospec

from semantic_kernel import Kernel
from semantic_kernel.contents import AuthorRole, FunctionCallContent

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

#: The wide net's answer that sends the descent to the root of the tree; the
#: scripted confirm then ends the branch at the leaf.
ROOT_ANSWER = json.dumps(
    [
        {
            "fallacy_name": "Pétition de principe",
            "root_category": "Erreur de raisonnement",
            "confidence": 0.9,
            "quote": "",
        }
    ]
)


def _assert_the_stored_tail_is_gone(prompt):
    assert TAIL.strip() not in prompt, (
        "the walk still hands the model the extraction's [quote: …] copy: "
        "the justification read it as evidence"
    )


def _assert_the_unit_is_read(prompt):
    assert UNIT in prompt, "the witness did not capture the unit's text"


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


async def _through_entry(text, one_shot=False):
    """The real entry, against a scripted transport: every prompt it sent."""
    service = _ScriptedTransport(
        tool_call=_confirm_call(LEAF_PK), wide_net_answer=ROOT_ANSWER
    )
    plugin = _plugin(service)
    await plugin.run_guided_analysis(argument_text=text, use_one_shot=one_shot)
    assert service.prompts, "the entry never reached the transport"
    return service.prompts


# --- the suppression, at the entry ------------------------------------------


class TestTheWalkReadsTheUnitWithoutTheStoredTail:
    async def test_no_descent_prompt_carries_the_stored_tail(self):
        """Born red on ``main``: the wide net and the descent asks hand the
        model the stored unit, tail included."""
        prompts = await _through_entry(STORED)
        assert any(
            "Analyze this text exhaustively" in prompt for prompt in prompts
        ), "the witness did not capture the wide-net ask"
        for prompt in prompts:
            _assert_the_stored_tail_is_gone(prompt)

    async def test_the_descent_reads_the_unit_itself(self):
        """Control, green on both trees: the strip removes the notation, not
        the unit."""
        prompts = await _through_entry(STORED)
        assert any(
            UNIT in prompt for prompt in prompts
        ), "the unit's own text did not reach the asks"

    async def test_no_one_shot_prompt_carries_the_stored_tail(self):
        """Born red on ``main``: the one-shot writes a third of the records
        and handed the model the same tail."""
        prompts = await _through_entry(STORED, one_shot=True)
        _assert_the_stored_tail_is_gone(prompts[0])
        _assert_the_unit_is_read(prompts[0])


# --- what the suppression does not move -------------------------------------


class TestWhatTheSuppressionDoesNotMove:
    def test_the_stored_tail_is_stripped_to_the_unit(self):
        from argumentation_analysis.plugins.fallacy_workflow_plugin import (
            strip_quote_tail,
        )

        assert strip_quote_tail(STORED) == UNIT

    def test_text_without_the_notation_is_returned_unchanged(self):
        from argumentation_analysis.plugins.fallacy_workflow_plugin import (
            strip_quote_tail,
        )

        assert strip_quote_tail(ANCHORED) == ANCHORED
        assert strip_quote_tail(MIDDLE) == MIDDLE
        assert strip_quote_tail("") == ""
        assert strip_quote_tail(None) == ""

    def test_trailing_whitespace_after_the_tail_goes_with_it(self):
        from argumentation_analysis.plugins.fallacy_workflow_plugin import (
            strip_quote_tail,
        )

        assert strip_quote_tail(STORED + "  \n") == UNIT

    async def test_the_document_pass_reads_the_same_document(self):
        """Control, green on both trees: the document carries no notation, so
        its prompts carry the whole document."""
        prompts = await _through_entry(DOCUMENT)
        assert any(
            "Analyze this text exhaustively" in prompt for prompt in prompts
        ), "the witness did not capture the wide-net ask"
        assert any(
            DOCUMENT[:40] in prompt for prompt in prompts
        ), "the document's own text did not reach the asks"
