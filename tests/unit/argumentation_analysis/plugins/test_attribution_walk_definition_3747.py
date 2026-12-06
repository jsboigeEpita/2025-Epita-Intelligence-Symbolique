# -*- coding: utf-8 -*-
"""#3747 — the walk asks for the field with the ONE definition (#3429's).

The per-unit fallacy walk writes most of the fallacy records. Its four asks —
the leaf call shape, the navigation call shape, the one-shot template and the
``confirm_fallacy`` parameter — each carried a hand-written sentence that
#3429 had retired: « the text reports or denounces another party's move »,
plus « (e.g. "opponent") » as the label example. The recorded states measured
the cost (c22): 8 records stored ``reported`` over a unit the extractor stated
``speaker``, and 7 of them carry the one-shot's field signature.

The witnesses are LOAD-BEARING (#1097): the real plugin runs against a
scripted transport and the CAPTURED prompt is asserted, never a re-rendered
copy. The census reads the two producer files and refuses the retired wording
and a hand-spelled two-value menu. Born red on ``main``, where the wording is
in place and the clause is nowhere.

Privacy: synthetic text and taxonomy, opaque labels. Deterministic: no JVM,
no LLM, no network.
"""

import json
import os
from pathlib import Path
from types import SimpleNamespace
from typing import get_type_hints
from unittest.mock import MagicMock, create_autospec

from semantic_kernel import Kernel
from semantic_kernel.contents import AuthorRole, FunctionCallContent

from argumentation_analysis.plugins.exploration_plugin import ExplorationPlugin

_ROOT = Path(__file__).resolve().parents[4]
_TAXONOMY = str(
    _ROOT / "argumentation_analysis" / "data" / "argumentum_fallacies_taxonomy.csv"
)

_LABEL = "l'opposant"

#: Sentences only the table's clause carries (#3429's discriminators included:
#: an ascription made to attack is the speaker's move, not a relay).
_DEFINITION_MARKERS = (
    "le locuteur du texte COMMET le geste",
    "l'attribution est son geste, pas une parole rapportée",
    "réellement tenues par un tiers",
    "un personnage de fiction commet le geste",
    "une interjection du public, pas le fait du locuteur",
    "Omettre les deux si le texte ne permet pas de le dire",
)

#: The retired #3180 wording, which told the model an ascription-to-attack was
#: reported speech and offered « "opponent" » as the label example.
_RETIRED = ("reports or denounces", "reports/denounces", '(e.g. "opponent")')

_MENU = "move_author='speaker|reported|character|audience|editorial'"
_SCHEMA = '"move_author": "speaker|reported|character|audience|editorial"'

_PRODUCER_FILES = (
    "argumentation_analysis/plugins/fallacy_workflow_plugin.py",
    "argumentation_analysis/plugins/exploration_plugin.py",
)


def _assert_the_one_definition(prompt):
    for marker in _DEFINITION_MARKERS:
        assert marker in prompt, (
            "the ask does not carry the table's clause (#3747): "
            f"missing {marker!r}"
        )
    for retired in _RETIRED:
        assert retired not in prompt, (
            f"the retired #3180 wording is still asked: {retired!r}"
        )


# ---------------------------------------------------------------------------
# The guided descent: the real plugin against a scripted tool call.
# ---------------------------------------------------------------------------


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


def _plugin():
    from argumentation_analysis.plugins.fallacy_workflow_plugin import (
        FallacyWorkflowPlugin,
    )

    return FallacyWorkflowPlugin(
        master_kernel=create_autospec(Kernel, instance=True),
        llm_service=MagicMock(),
        taxonomy_data=_taxonomy(),
    )


def _slave_kernel_stub():
    class _FakePlugin:
        def __contains__(self, name):
            return True

        def __getitem__(self, name):
            return MagicMock()

    kernel = create_autospec(Kernel, instance=True)
    kernel.plugins = {"Exploration": _FakePlugin()}
    return kernel


def _confirm_call(node_pk, move_author="speaker"):
    args = {
        "node_pk": node_pk,
        "justification": "Le locuteur commet le geste.",
        "confidence": "high",
        "matches": True,
        "move_author": move_author,
    }
    return FunctionCallContent(name="confirm_fallacy", arguments=json.dumps(args))


class _ScriptedService:
    """Answers every call with the scripted tool call; records the prompts."""

    def __init__(self, call):
        self._call = call
        self.prompts = []

    async def get_chat_message_contents(
        self, chat_history=None, settings=None, kernel=None, **kw
    ):
        users = [
            str(m.content)
            for m in (chat_history.messages or [])
            if getattr(m, "role", None) == AuthorRole.USER
        ]
        self.prompts.append("\n".join(users))
        return [SimpleNamespace(items=[self._call])]


async def _descent(call, start_pk):
    plugin = _plugin()
    service = _ScriptedService(call)
    plugin.llm_service = service
    await plugin._explore_single_branch(
        argument_text="X tient parce que Y, et Y tient parce que X.",
        start_pk=start_pk,
        slave_kernel=_slave_kernel_stub(),
        slave_settings=MagicMock(),
    )
    assert service.prompts, "the descent never reached the service"
    return service


class TestTheGuidedShapesCarryTheOneDefinition:
    async def test_the_leaf_prompt_carries_the_clause_and_the_closed_values(self):
        service = await _descent(_confirm_call("41111"), start_pk="41111")
        prompt = service.prompts[0]
        _assert_the_one_definition(prompt)
        assert _MENU in prompt

    async def test_the_navigation_prompt_carries_the_clause_and_the_closed_values(self):
        service = await _descent(_confirm_call("4111"), start_pk="4")
        prompt = service.prompts[0]
        _assert_the_one_definition(prompt)
        assert _MENU in prompt


# ---------------------------------------------------------------------------
# The one-shot template: the real ``_run_one_shot`` against a recording service.
# ---------------------------------------------------------------------------


class _RecordingService:
    """Records the one-shot prompt; answers a minimal valid detection."""

    def __init__(self):
        self.prompts = []

    async def get_chat_message_content(
        self, chat_history=None, settings=None, kernel=None, **kw
    ):
        users = [
            str(m.content)
            for m in (chat_history.messages or [])
            if getattr(m, "role", None) == AuthorRole.USER
        ]
        self.prompts.append("\n<<MSG>>\n".join(users))
        return json.dumps(
            {
                "fallacy_name": "Appel à l'autorité",
                "taxonomy_pk": "1",
                "explanation": "witness",
                "confidence": 0.5,
            }
        )


class TestTheOneShotTemplateCarriesTheOneDefinition:
    async def test_the_one_shot_prompt_carries_the_clause_and_the_closed_values(self):
        from argumentation_analysis.plugins.fallacy_workflow_plugin import (
            FallacyWorkflowPlugin,
        )

        service = _RecordingService()
        plugin = FallacyWorkflowPlugin(
            master_kernel=None, llm_service=service, taxonomy_file_path=_TAXONOMY
        )
        plugin._create_one_shot_kernel = lambda: (MagicMock(), MagicMock())
        text = (
            "Selon le rapport, il est clair que, malgré les efforts, la décision "
            "reste, en réalité, contestable: le débat continue. "
        ) * 4
        await plugin._run_one_shot(text)
        assert service.prompts, "the one-shot call never reached the service"
        prompt = service.prompts[0]
        _assert_the_one_definition(prompt)
        assert _SCHEMA in prompt


# ---------------------------------------------------------------------------
# The verdict parameter: the description the model reads on the tool itself.
# ---------------------------------------------------------------------------


class TestTheVerdictParameterCarriesTheOneDefinition:
    def test_the_confirm_fallacy_parameter_is_described_by_the_clause(self):
        annotation = get_type_hints(
            ExplorationPlugin.confirm_fallacy, include_extras=True
        )["move_author"]
        description = annotation.__metadata__[0]
        assert isinstance(description, str) and description, (
            "move_author must stay an Annotated[str, <description>]"
        )
        _assert_the_one_definition(description)
        for value in ("speaker", "reported", "character", "audience"):
            assert f"'{value}' si " in description, (
                f"the parameter does not name the closed value {value!r}"
            )


# ---------------------------------------------------------------------------
# One table, one sentence — the tool sentence is literally the clause.
# ---------------------------------------------------------------------------


class TestTheToolSentenceIsTheClause:
    def test_the_guidance_is_the_clause_behind_its_opening_words(self):
        from argumentation_analysis.core.fallacy_attribution import (
            MOVE_AUTHORS,
            MOVE_AUTHOR_DEFINITIONS_FR,
            move_author_definitions_fr,
            move_author_guidance_fr,
            move_author_values,
        )

        clause = move_author_definitions_fr()
        assert (
            move_author_guidance_fr()
            == "Ajoute un sophisme identifié à l'état. " + clause
        ), "the tool sentence must BE the clause, not a parallel copy (#3429)"
        assert move_author_values() == "|".join(MOVE_AUTHORS)
        assert move_author_values() == ("speaker|reported|character|audience|editorial")
        for value, definition in MOVE_AUTHOR_DEFINITIONS_FR.items():
            assert f"'{value}' si {definition}" in clause


# ---------------------------------------------------------------------------
# The census: no producer keeps a hand copy that can drift back.
# ---------------------------------------------------------------------------


class TestNoProducerKeepsAHandCopy:
    def test_the_producer_files_carry_no_retired_wording_and_no_hand_menu(self):
        sources = {}
        for relative in _PRODUCER_FILES:
            path = _ROOT / relative
            assert path.is_file(), f"the census lost its subject: {relative}"
            sources[relative] = path.read_text(encoding="utf-8")
        # Positive control: a scan that read nothing would prove nothing.
        for relative, source in sources.items():
            assert len(source) > 1_000, f"the census read nothing from {relative}"

        offenders = {}
        for relative, source in sources.items():
            found = [retired for retired in _RETIRED if retired in source]
            found += [
                menu
                for menu in ('"speaker|reported"', "'speaker|reported'")
                if menu in source
            ]
            if found:
                offenders[relative] = found
        assert offenders == {}, (
            "a producer spells the retired definition or the two-value menu by "
            "hand (#3747): read move_author_definitions_fr() / "
            f"move_author_values() instead — {offenders}"
        )
