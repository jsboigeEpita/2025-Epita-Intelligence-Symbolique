"""#4040 (item 282) — the neural tier's document may answer « none ».

Measured on the ten recorded documents of c28a: the tier named a fallacy on
EVERY chunk, and two identical draws of the same document agreed on 46 of
100 labels — with the route's own sampling, and with no way to answer "this
passage commits none of the taxonomy's moves".

Two settings are under test, and this file pins the machinery they need:

* the tier pins its OWN sampling (``temperature=0``), where every other
  caller keeps the endpoint's defaults;
* the document one-shot may be OFFERED a fallacy-level abstention, asked as
  a STATED FIELD (``fallacy_test``: committed|none) and read before the free
  label — the twin of #3784's proposition test, and a different question:
  a document chunk always states propositions, so #3584's abstention never
  fires on one.

The abstention is OFF unless a caller offers it, so every other prompt stays
byte-identical to its pre-#4040 bytes.

Privacy: invented filler throughout, opaque ids, no corpus text.
Deterministic: no JVM, no network; the LLM is a stub.
"""

import json
from unittest.mock import AsyncMock, MagicMock, create_autospec

import pytest
from semantic_kernel import Kernel

# --- invented filler (the SHAPE of the measured class, never its words) -----

#: A passage that states a proposition and commits no move of the taxonomy.
NEUTRAL_PASSAGE = "The council met on Tuesday and the budget was read aloud."

#: A passage that states a proposition and commits one.
FALLACY_PASSAGE = "Only my own record proves it, and I have never been wrong."

#: The reason given by the invented abstention replies.
REASON = "the passage states a fact and commits no appeal"


def _taxonomy():
    """Two leaves — enough for the one-shot to name one."""
    rows = [
        (1, "4", "4", "Erreur de raisonnement", "root"),
        (2, "4.1", "41", "Faux raisonnement", "sub"),
        (
            3,
            "4.1.1",
            "411",
            "Argument circulaire",
            "La conclusion revient comme prémisse.",
        ),
        (2, "4.2", "42", "Pertinence", "sub"),
        (3, "4.2.1", "421", "Appel à l'autorité", "Une autorité tient lieu de preuve."),
    ]
    data = []
    for depth, path, pk, text_fr, desc in rows:
        data.append(
            {
                "PK": pk,
                "path": path,
                "depth": str(depth),
                "text_fr": text_fr,
                "text_en": text_fr,
                "desc_fr": desc,
                "desc_en": desc,
                "Famille": "test",
                "Sous-Famille": text_fr,
                "nom_vulgarisé": text_fr,
                "example_fr": "",
                "example_en": "",
            }
        )
    return data


def _plugin(**kwargs):
    from argumentation_analysis.plugins.fallacy_workflow_plugin import (
        FallacyWorkflowPlugin,
    )

    return FallacyWorkflowPlugin(
        master_kernel=create_autospec(Kernel, instance=True),
        llm_service=MagicMock(),
        taxonomy_data=_taxonomy(),
        **kwargs,
    )


def _reply(**fields):
    """An invented reply; the caller states exactly the fields it tests."""
    payload = {
        "fallacy_name": "",
        "taxonomy_pk": "",
        "explanation": REASON,
        "confidence": 0.0,
    }
    payload.update(fields)
    return json.dumps(payload, ensure_ascii=False)


async def _served_prompt(plugin, *, allow_no_fallacy):
    """Run one call and return the prompt the LLM was served."""
    await plugin._run_one_shot(NEUTRAL_PASSAGE, None, allow_no_fallacy=allow_no_fallacy)
    history = plugin.llm_service.get_chat_message_content.call_args.kwargs.get(
        "chat_history"
    )
    return "\n".join(str(m.content) for m in history.messages)


# --- the stated field decides, before the label ------------------------------


class TestTheStatedFieldDecides:
    """A reply that states ``"fallacy_test": "none"`` commits no fallacy,
    whatever its ``fallacy_name`` says."""

    @pytest.mark.asyncio
    async def test_a_stated_none_files_no_detection(self):
        plugin = _plugin()
        plugin.llm_service.get_chat_message_content = AsyncMock(
            return_value=_reply(
                fallacy_test="none",
                fallacy_name="Appel à l'autorité",
                taxonomy_pk="421",
                confidence=0.7,
            )
        )
        result = json.loads(
            await plugin._run_one_shot(NEUTRAL_PASSAGE, None, allow_no_fallacy=True)
        )
        assert result["fallacies"] == [], result
        assert result["exploration_method"] == "one_shot_no_fallacy"
        assert result["no_fallacy_reason"] == REASON

    @pytest.mark.asyncio
    async def test_a_stated_none_beats_a_leaf_label(self):
        """Even a leaf label does not survive the verdict: the question was
        asked, and the reply answered it before naming anything."""
        plugin = _plugin()
        plugin.llm_service.get_chat_message_content = AsyncMock(
            return_value=_reply(
                fallacy_test="none",
                fallacy_name="Argument circulaire",
                taxonomy_pk="411",
            )
        )
        result = json.loads(
            await plugin._run_one_shot(NEUTRAL_PASSAGE, None, allow_no_fallacy=True)
        )
        assert result["fallacies"] == [], result

    @pytest.mark.asyncio
    async def test_committed_does_not_suppress_the_label(self):
        """The other word of the vocabulary leaves the path exactly as it
        was: the answer is read, and a detection is filed."""
        plugin = _plugin()
        plugin.llm_service.get_chat_message_content = AsyncMock(
            return_value=_reply(
                fallacy_test="committed",
                fallacy_name="Argument circulaire",
                taxonomy_pk="411",
            )
        )
        result = json.loads(
            await plugin._run_one_shot(FALLACY_PASSAGE, None, allow_no_fallacy=True)
        )
        assert [f["fallacy_type"] for f in result["fallacies"]] == [
            "Argument circulaire"
        ], result

    @pytest.mark.asyncio
    async def test_an_unstated_field_leaves_the_path_as_it_was(self):
        """A reply that says nothing about the field files its label."""
        plugin = _plugin()
        plugin.llm_service.get_chat_message_content = AsyncMock(
            return_value=_reply(fallacy_name="Argument circulaire", taxonomy_pk="411")
        )
        result = json.loads(
            await plugin._run_one_shot(FALLACY_PASSAGE, None, allow_no_fallacy=True)
        )
        assert [f["fallacy_type"] for f in result["fallacies"]] == [
            "Argument circulaire"
        ], result

    @pytest.mark.asyncio
    async def test_the_field_is_read_even_when_the_flag_is_off(self):
        """The flag decides whether the prompt ASKS; a reply that volunteers
        the field is still read — the same rule as #3784's."""
        plugin = _plugin()
        plugin.llm_service.get_chat_message_content = AsyncMock(
            return_value=_reply(
                fallacy_test="none",
                fallacy_name="Appel à l'autorité",
                taxonomy_pk="421",
            )
        )
        result = json.loads(await plugin._run_one_shot(NEUTRAL_PASSAGE, None))
        assert result["fallacies"] == [], result
        assert result["exploration_method"] == "one_shot_no_fallacy"


# --- the served contract -----------------------------------------------------


class TestTheServedContract:
    """The flag asks the field; the unflagged call never does."""

    @pytest.mark.asyncio
    async def test_the_flag_offers_the_field_in_the_paragraph(self):
        plugin = _plugin()
        plugin.llm_service.get_chat_message_content = AsyncMock(
            return_value=_reply(
                fallacy_test="committed",
                fallacy_name="Argument circulaire",
                taxonomy_pk="411",
            )
        )
        served = await _served_prompt(plugin, allow_no_fallacy=True)
        assert '"fallacy_test": "none"' in served
        assert 'the same field reads "committed"' in served

    @pytest.mark.asyncio
    async def test_the_flag_adds_the_key_to_the_json_template(self):
        plugin = _plugin()
        plugin.llm_service.get_chat_message_content = AsyncMock(
            return_value=_reply(
                fallacy_test="committed",
                fallacy_name="Argument circulaire",
                taxonomy_pk="411",
            )
        )
        served = await _served_prompt(plugin, allow_no_fallacy=True)
        assert '"fallacy_test": "committed|none"' in served

    @pytest.mark.asyncio
    async def test_the_flag_adds_exactly_the_two_fragments(self):
        """The byte witness: the flagged prompt is the document prompt plus
        the two fragments, in that order and nothing else."""
        from argumentation_analysis.plugins.fallacy_workflow_plugin import (
            fallacy_test_fragments,
        )

        paragraph, key = fallacy_test_fragments()
        assert paragraph and key

        plugin = _plugin()
        plugin.llm_service.get_chat_message_content = AsyncMock(
            return_value=_reply(
                fallacy_test="committed",
                fallacy_name="Argument circulaire",
                taxonomy_pk="411",
            )
        )
        served_flag = await _served_prompt(plugin, allow_no_fallacy=True)
        served_doc = await _served_prompt(plugin, allow_no_fallacy=False)

        assert served_flag.count(paragraph) == 1
        assert served_flag.count(key) == 1
        stripped = served_flag.replace(paragraph, "", 1).replace(key, "", 1)
        assert stripped == served_doc

    @pytest.mark.asyncio
    async def test_the_document_call_never_asks_the_field(self):
        plugin = _plugin()
        plugin.llm_service.get_chat_message_content = AsyncMock(
            return_value=_reply(fallacy_name="Argument circulaire", taxonomy_pk="411")
        )
        served = await _served_prompt(plugin, allow_no_fallacy=False)
        assert "fallacy_test" not in served

    @pytest.mark.asyncio
    async def test_the_two_abstentions_stay_separate(self):
        """#3584's question (does the passage hold a proposition at all?) is
        not this one (does it commit a move of the taxonomy?): the flag adds
        its own field and asks nothing of the other."""
        plugin = _plugin()
        plugin.llm_service.get_chat_message_content = AsyncMock(
            return_value=_reply(
                fallacy_test="committed",
                fallacy_name="Argument circulaire",
                taxonomy_pk="411",
            )
        )
        served = await _served_prompt(plugin, allow_no_fallacy=True)
        assert "proposition_test" not in served
        assert "holds no proposition" not in served


# --- the verdict has a reader -----------------------------------------------


class TestTheVerdictHasAReader:
    """A verdict about the text with no reader is a silence: #3784's rule,
    applied to the new envelope."""

    def test_the_one_shot_verdict_is_folded_into_an_outcome(self):
        from argumentation_analysis.orchestration.walk_outcomes import WalkRecord

        record = WalkRecord()
        counted = record.fold(
            "unit_1",
            "per_argument",
            {
                "exploration_method": "one_shot_no_fallacy",
                "no_fallacy_reason": REASON,
                "fallacies": [],
            },
        )
        assert counted == 1
        assert record.counts() == {
            "unit_1": {"per_argument": {"no_fallacy_committed": 1}}
        }, record.counts()


# --- the tier pins its own sampling ------------------------------------------


class TestTheTierPinsItsSampling:
    """Two identical draws of the same document agreed on 46 of 100 labels
    with the route's own sampling: the tier now asks for greedy decoding,
    and every other caller keeps the endpoint's defaults."""

    def test_the_plugin_carries_the_sampling_on_its_settings(self):
        plugin = _plugin(sampling_params={"temperature": 0.0})
        settings = plugin._pinned_settings(
            __import__(
                "semantic_kernel.connectors.ai.open_ai", fromlist=["settings"]
            ).OpenAIChatPromptExecutionSettings()
        )
        assert settings.temperature == 0.0

    def test_a_plugin_without_sampling_sends_none(self):
        plugin = _plugin()
        settings = plugin._pinned_settings(
            __import__(
                "semantic_kernel.connectors.ai.open_ai", fromlist=["settings"]
            ).OpenAIChatPromptExecutionSettings()
        )
        assert settings.temperature is None

    @pytest.mark.asyncio
    async def test_the_neural_tier_asks_for_greedy_decoding(self):
        """The tier builds its own plugin: it is the one that pins the
        sampling, and it is the one that offers the abstention."""
        from argumentation_analysis.orchestration import invoke_callables as ic

        captured = {}

        class _StubPlugin:
            def __init__(self, **kwargs):
                captured["init"] = kwargs

            async def run_guided_analysis(self, **kwargs):
                captured["call"] = kwargs
                return json.dumps({"fallacies": [], "exploration_method": "one_shot"})

        monkey = pytest.MonkeyPatch()
        import argumentation_analysis.plugins.fallacy_workflow_plugin as plugin_module

        monkey.setattr(plugin_module, "FallacyWorkflowPlugin", _StubPlugin)
        monkey.setenv("SELF_HOSTED_LLM_ENDPOINT", "https://example.invalid/v1")
        monkey.setenv("SELF_HOSTED_LLM_MODEL", "a-model")
        try:
            await ic._invoke_camembert_fallacy("a passage", {})
        finally:
            monkey.undo()

        assert captured["init"]["sampling_params"] == {"temperature": 0.0}
        assert captured["call"]["allow_no_fallacy"] is True
