"""#3784 — the abstention is a STATED FIELD, read before the label.

Measured: five recorded records carry an abstention as their label in words
outside the four spellings the reader knew, each with a target argument and a
confidence between 0.2 and 0.6, and each enters the evidence as a detection —
two of them are the only source of an ``hors taxonomie`` movement on one
document. A free label has no readers, so the per-argument contract asks the
question as a field, ``"proposition_test": "present|none"``, and the reader
honours the verdict before it reads the label. The four spellings stay as the
reading of RECORDED replies (their cassettes hold no such field).

The document one-shot is never asked the field and keeps its prompt bytes:
the flag adds exactly the two fragments of ``proposition_test_fragments()``
and nothing else, asserted here byte for byte.

Privacy: invented filler throughout, opaque ids, no corpus text.
Deterministic: no JVM, no network; the LLM is a stub.
"""

import json
from unittest.mock import AsyncMock, MagicMock, create_autospec

import pytest
from semantic_kernel import Kernel

# --- invented filler (the SHAPE of the measured class, never its words) -----

#: A scene line: an event and a place, entirely bracketed.
SCENE_LINE = "[Une rencontre, une ville industrielle.]"

#: The reason given by the invented abstention replies.
REASON = "une didascalie ne porte aucune proposition"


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


def _plugin():
    from argumentation_analysis.plugins.fallacy_workflow_plugin import (
        FallacyWorkflowPlugin,
    )

    return FallacyWorkflowPlugin(
        master_kernel=create_autospec(Kernel, instance=True),
        llm_service=MagicMock(),
        taxonomy_data=_taxonomy(),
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


async def _served_prompt(plugin, *, allow_no_proposition):
    """Run one call and return the prompt the LLM was served."""
    await plugin._run_one_shot(
        SCENE_LINE, None, allow_no_proposition=allow_no_proposition
    )
    history = plugin.llm_service.get_chat_message_content.call_args.kwargs.get(
        "chat_history"
    )
    return "\n".join(str(m.content) for m in history.messages)


# --- the field read, before the label (born red on main) ---------------------


class TestTheStatedFieldDecides:
    """A reply that states ``"proposition_test": "none"`` holds no proposition,
    whatever its ``fallacy_name`` says: the wording is the model's leftover
    from a contract that used to force a name, and it must not become the
    label of a detection."""

    @pytest.mark.asyncio
    async def test_a_stated_none_abstains_on_a_wording_outside_the_four(self):
        """The measured class: a free wording, filed as a detection on main."""
        plugin = _plugin()
        plugin.llm_service.get_chat_message_content = AsyncMock(
            return_value=_reply(
                proposition_test="none",
                fallacy_name="Aucun sophisme avéré",
                confidence=0.4,
            )
        )
        result = json.loads(
            await plugin._run_one_shot(SCENE_LINE, None, allow_no_proposition=True)
        )
        assert result["fallacies"] == [], result
        assert result["exploration_method"] == "one_shot_no_proposition"
        assert result["no_proposition_reason"] == REASON

    @pytest.mark.asyncio
    async def test_a_stated_none_beats_a_leaf_label(self):
        """Even a leaf label does not survive the verdict: the question was
        asked, and the reply answered it before naming anything."""
        plugin = _plugin()
        plugin.llm_service.get_chat_message_content = AsyncMock(
            return_value=_reply(
                proposition_test="none",
                fallacy_name="Argument circulaire",
                taxonomy_pk="411",
                confidence=0.6,
            )
        )
        result = json.loads(
            await plugin._run_one_shot(SCENE_LINE, None, allow_no_proposition=True)
        )
        assert result["fallacies"] == [], result
        assert result["exploration_method"] == "one_shot_no_proposition"

    @pytest.mark.asyncio
    async def test_a_stated_none_with_a_structured_reason_keeps_the_verdict(self):
        """The reason is read like every reply field (#3789): a non-text value
        empties it instead of travelling as a structured value into a field
        documented as text. The verdict stands — the FIELD stated it."""
        plugin = _plugin()
        plugin.llm_service.get_chat_message_content = AsyncMock(
            return_value=_reply(
                proposition_test="none",
                explanation={"pourquoi": "aucune proposition"},
            )
        )
        result = json.loads(
            await plugin._run_one_shot(SCENE_LINE, None, allow_no_proposition=True)
        )
        assert result["exploration_method"] == "one_shot_no_proposition"
        assert result["no_proposition_reason"] == ""

    @pytest.mark.asyncio
    async def test_only_the_two_words_travel(self):
        """The vocabulary is closed, case-folded at the edge only: a fifth
        wording is absence, never an abstention (the list #1019 refuses)."""
        from argumentation_analysis.core.fallacy_attribution import (
            normalize_proposition_test,
        )

        assert normalize_proposition_test("  None ") == "none"
        assert normalize_proposition_test("PRESENT") == "present"
        assert normalize_proposition_test("aucun") == ""
        assert normalize_proposition_test(None) == ""
        assert normalize_proposition_test(1) == ""


class TestTheServedContract:
    """The per-argument call asks the field; the document call never does."""

    @pytest.mark.asyncio
    async def test_the_flag_offers_the_field_in_the_paragraph(self):
        plugin = _plugin()
        plugin.llm_service.get_chat_message_content = AsyncMock(
            return_value=_reply(
                proposition_test="present",
                fallacy_name="Argument circulaire",
                taxonomy_pk="411",
            )
        )
        served = await _served_prompt(plugin, allow_no_proposition=True)
        assert '"proposition_test": "none"' in served
        assert 'the same field reads "present"' in served

    @pytest.mark.asyncio
    async def test_the_flag_adds_the_key_to_the_json_template(self):
        plugin = _plugin()
        plugin.llm_service.get_chat_message_content = AsyncMock(
            return_value=_reply(
                proposition_test="present",
                fallacy_name="Argument circulaire",
                taxonomy_pk="411",
            )
        )
        served = await _served_prompt(plugin, allow_no_proposition=True)
        assert '"proposition_test": "present|none"' in served

    @pytest.mark.asyncio
    async def test_the_flag_adds_exactly_the_two_fragments(self):
        """The byte witness: the per-argument prompt is the document prompt
        plus the two fragments, in that order, and without the two that ask
        the document call for the words it read (#4284) — nothing else."""
        from argumentation_analysis.plugins.fallacy_workflow_plugin import (
            ONE_SHOT_QUOTE_ASK,
            ONE_SHOT_QUOTE_JSON_KEY,
            proposition_test_fragments,
        )

        paragraph, key = proposition_test_fragments()
        assert paragraph and key

        plugin = _plugin()
        plugin.llm_service.get_chat_message_content = AsyncMock(
            return_value=_reply(
                proposition_test="present",
                fallacy_name="Argument circulaire",
                taxonomy_pk="411",
            )
        )
        served_flag = await _served_prompt(plugin, allow_no_proposition=True)
        served_doc = await _served_prompt(plugin, allow_no_proposition=False)

        assert served_flag.count(paragraph) == 1
        assert served_flag.count(key) == 1
        stripped = served_flag.replace(paragraph, "", 1).replace(key, "", 1)
        assert served_doc.count(ONE_SHOT_QUOTE_ASK) == 1
        assert served_doc.count(ONE_SHOT_QUOTE_JSON_KEY) == 1
        assert stripped == served_doc.replace(ONE_SHOT_QUOTE_ASK, "", 1).replace(
            ONE_SHOT_QUOTE_JSON_KEY, "", 1
        )

    @pytest.mark.asyncio
    async def test_the_document_call_never_asks_the_field(self):
        plugin = _plugin()
        plugin.llm_service.get_chat_message_content = AsyncMock(
            return_value=_reply(fallacy_name="Argument circulaire", taxonomy_pk="411")
        )
        served = await _served_prompt(plugin, allow_no_proposition=False)
        assert "proposition_test" not in served


# --- controls: green on main AND on the branch -------------------------------


class TestTheControls:
    """The four spellings keep their meaning for recorded replies, and a
    reply that states the field without abstaining changes nothing."""

    @pytest.mark.asyncio
    async def test_a_recorded_reply_without_the_field_still_abstains(self):
        plugin = _plugin()
        plugin.llm_service.get_chat_message_content = AsyncMock(
            return_value=_reply(fallacy_name="aucune")
        )
        result = json.loads(
            await plugin._run_one_shot(SCENE_LINE, None, allow_no_proposition=True)
        )
        assert result["fallacies"] == []
        assert result["exploration_method"] == "one_shot_no_proposition"

    @pytest.mark.asyncio
    async def test_present_does_not_suppress_the_spelling(self):
        """A reply that contradicts itself (present, yet the label says none)
        still files nothing: the spelling is the guard that keeps a junk
        detection from being named "aucun"."""
        plugin = _plugin()
        plugin.llm_service.get_chat_message_content = AsyncMock(
            return_value=_reply(proposition_test="present", fallacy_name="aucun")
        )
        result = json.loads(
            await plugin._run_one_shot(SCENE_LINE, None, allow_no_proposition=True)
        )
        assert result["fallacies"] == []
        assert result["exploration_method"] == "one_shot_no_proposition"

    @pytest.mark.asyncio
    async def test_a_stated_present_with_a_real_label_files_as_before(self):
        plugin = _plugin()
        plugin.llm_service.get_chat_message_content = AsyncMock(
            return_value=_reply(
                proposition_test="present",
                fallacy_name="Argument circulaire",
                taxonomy_pk="411",
                confidence=0.7,
            )
        )
        result = json.loads(
            await plugin._run_one_shot(SCENE_LINE, None, allow_no_proposition=True)
        )
        assert len(result["fallacies"]) == 1, result
        assert result["fallacies"][0]["fallacy_type"] == "Argument circulaire"

    @pytest.mark.asyncio
    async def test_a_non_text_field_is_absence_not_a_refusal(self):
        """The field is optional, not a contract field: a structured value
        changes nothing, and the detection is filed as before."""
        plugin = _plugin()
        plugin.llm_service.get_chat_message_content = AsyncMock(
            return_value=_reply(
                proposition_test={"peut_etre": "present"},
                fallacy_name="Argument circulaire",
                taxonomy_pk="411",
                confidence=0.7,
            )
        )
        result = json.loads(
            await plugin._run_one_shot(SCENE_LINE, None, allow_no_proposition=True)
        )
        assert len(result["fallacies"]) == 1, result
        assert result["fallacies"][0]["fallacy_type"] == "Argument circulaire"

    @pytest.mark.asyncio
    async def test_the_recorded_envelope_keeps_its_shape(self):
        """The four-spelling route returns the same envelope as before: the
        shared builder must not move a byte of a recorded verdict."""
        plugin = _plugin()
        plugin.llm_service.get_chat_message_content = AsyncMock(
            return_value=_reply(fallacy_name="none")
        )
        result = json.loads(
            await plugin._run_one_shot(SCENE_LINE, None, allow_no_proposition=True)
        )
        assert set(result) == {
            "fallacies",
            "exploration_method",
            "no_proposition_reason",
        }
        assert result == {
            "fallacies": [],
            "exploration_method": "one_shot_no_proposition",
            "no_proposition_reason": REASON,
        }
