"""#3956 — a citation speaks for the document only when the walk handed it.

The three sites that turn a refusal into ``refuted_by_document`` gated on
« a citation is present and statements were carried », never on membership:
a paraphrase, a span of the unit, or a sentence the document does not
contain was recorded as refuted BY the document, with that text as evidence.

The rule here is strict equality on a comparison form (strip, collapse
whitespace, drop quotation marks, case fold) — containment is the looser
rule #3956 leaves to a recorded run, which item 3 of its DoD measures. An
unmatched citation leaves the historical ``refused`` outcome, does not
travel, and is counted so the cost of the strict rule is a figure.

Privacy: invented filler, opaque ids. No JVM, no LLM, no network.
"""

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, create_autospec

import pytest
from semantic_kernel import Kernel
from semantic_kernel.contents import FunctionCallContent

from argumentation_analysis.core.fallacy_attribution import (
    document_statement_key,
    document_statement_matches,
)

#: The unit the descent reads: a claim, no caveat inside it.
UNIT_TEXT = "La mesure est juste et nous la maintenons."

#: What the DOCUMENT says two sentences later — invented filler.
CONCESSION_TEXT = (
    "Nous concédons toutefois que la mesure n'a pas été évaluée sur ce point."
)

#: A sentence the document does not contain, in the same register.
PARAPHRASE_TEXT = "La mesure n'a pas été vérifiée partout, il faut le dire."

_GUARDED_LEAF_PK = "411"
_GUARDED_SUB_PK = "41"


def _taxonomy():
    rows = [
        (1, "4", "4", "Erreur de raisonnement", "root"),
        (2, "4.1", _GUARDED_SUB_PK, "Insuffisance", "sub"),
        (
            3,
            "4.1.1",
            _GUARDED_LEAF_PK,
            "Argument circulaire",
            "La conclusion est réinjectée comme prémisse.",
        ),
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


def _slave_kernel_stub():
    class _FakePlugin:
        def __contains__(self, name):
            return True

        def __getitem__(self, name):
            return MagicMock()

    kernel = create_autospec(Kernel, instance=True)
    kernel.plugins = {"Exploration": _FakePlugin()}
    return kernel


def _msg_with_items(*items):
    return [SimpleNamespace(items=list(items))]


def _confirm_call(node_pk, matches=True, justification="", **extra):
    args = {
        "node_pk": node_pk,
        "justification": justification,
        "confidence": "high",
        "matches": matches,
    }
    args.update(extra)
    return FunctionCallContent(name="confirm_fallacy", arguments=json.dumps(args))


# --- the normaliser ---------------------------------------------------------


class TestTheComparisonFormIsOne:
    """One form for two statements, and it is not the prompt's form."""

    def test_case_and_whitespace_do_not_separate_two_identical_statements(self):
        assert document_statement_key("  La Mesure\ttient. ") == "la mesure tient."

    def test_the_guillemets_the_prompt_prints_do_not_separate_them(self):
        assert document_statement_matches(
            "« " + CONCESSION_TEXT + " »", [CONCESSION_TEXT]
        )

    def test_a_trimmed_statement_still_matches(self):
        assert document_statement_matches(CONCESSION_TEXT.upper(), [CONCESSION_TEXT])

    def test_a_paraphrase_matches_nothing(self):
        assert not document_statement_matches(PARAPHRASE_TEXT, [CONCESSION_TEXT])

    def test_a_part_of_the_statement_matches_nothing(self):
        """Containment is the rule #3956 leaves open — equality does not use it."""
        assert not document_statement_matches(CONCESSION_TEXT[:40], [CONCESSION_TEXT])

    def test_an_absent_citation_matches_nothing(self):
        assert not document_statement_matches("", [CONCESSION_TEXT])
        assert document_statement_key(None) == ""
        assert document_statement_key(12) == ""

    def test_no_statement_handed_matches_nothing(self):
        assert not document_statement_matches(CONCESSION_TEXT, [])


# --- the leaf site ----------------------------------------------------------


class TestTheLeafSite:
    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "cited",
        [
            CONCESSION_TEXT,
            CONCESSION_TEXT.upper(),
            "« " + CONCESSION_TEXT + " »",
            CONCESSION_TEXT.replace(" ", "   "),
        ],
    )
    async def test_a_citation_that_is_a_handed_statement_refutes(self, cited):
        plugin = _plugin()
        plugin.llm_service.get_chat_message_contents = AsyncMock(
            return_value=_msg_with_items(
                _confirm_call(
                    _GUARDED_LEAF_PK,
                    matches=False,
                    justification="le document énonce lui-même cette limite",
                    document_statement=cited,
                )
            )
        )
        outcomes = []
        await plugin._explore_single_branch(
            argument_text=UNIT_TEXT,
            start_pk=_GUARDED_LEAF_PK,
            slave_kernel=_slave_kernel_stub(),
            slave_settings=MagicMock(),
            document_statements=[{"quote": CONCESSION_TEXT}],
            outcomes=outcomes,
        )
        assert outcomes[-1]["action"] == "refuted_by_document"
        assert outcomes[-1]["document_statement"] == cited.strip()

    @pytest.mark.asyncio
    async def test_a_citation_the_walk_did_not_hand_stays_a_refusal(self):
        """The issue's witness: the text does not travel, the outcome is the
        historical refusal, and the mismatch is counted."""
        plugin = _plugin()
        plugin.llm_service.get_chat_message_contents = AsyncMock(
            return_value=_msg_with_items(
                _confirm_call(
                    _GUARDED_LEAF_PK,
                    matches=False,
                    justification="le document le dit",
                    document_statement=PARAPHRASE_TEXT,
                )
            )
        )
        outcomes = []
        result = await plugin._explore_single_branch(
            argument_text=UNIT_TEXT,
            start_pk=_GUARDED_LEAF_PK,
            slave_kernel=_slave_kernel_stub(),
            slave_settings=MagicMock(),
            document_statements=[{"quote": CONCESSION_TEXT}],
            outcomes=outcomes,
        )
        assert result is None
        assert outcomes[-1]["action"] == "refused"
        assert "document_statement" not in outcomes[-1]
        assert outcomes[-1]["citation_unmatched"] is True

    @pytest.mark.asyncio
    async def test_no_citation_is_a_refusal_and_not_a_mismatch(self):
        plugin = _plugin()
        plugin.llm_service.get_chat_message_contents = AsyncMock(
            return_value=_msg_with_items(
                _confirm_call(_GUARDED_LEAF_PK, matches=False, justification="non")
            )
        )
        outcomes = []
        await plugin._explore_single_branch(
            argument_text=UNIT_TEXT,
            start_pk=_GUARDED_LEAF_PK,
            slave_kernel=_slave_kernel_stub(),
            slave_settings=MagicMock(),
            document_statements=[{"quote": CONCESSION_TEXT}],
            outcomes=outcomes,
        )
        assert outcomes[-1]["action"] == "refused"
        assert "citation_unmatched" not in outcomes[-1]


# --- the navigation site ----------------------------------------------------


class TestTheNavigationSite:
    @pytest.mark.asyncio
    async def test_a_citation_the_walk_did_not_hand_stays_a_refusal(self):
        plugin = _plugin()
        plugin.llm_service.get_chat_message_contents = AsyncMock(
            return_value=_msg_with_items(
                _confirm_call(
                    _GUARDED_LEAF_PK,
                    matches=False,
                    justification="le document le dit",
                    document_statement=PARAPHRASE_TEXT,
                )
            )
        )
        outcomes = []
        await plugin._explore_single_branch(
            argument_text=UNIT_TEXT,
            start_pk=_GUARDED_SUB_PK,
            slave_kernel=_slave_kernel_stub(),
            slave_settings=MagicMock(),
            document_statements=[{"quote": CONCESSION_TEXT}],
            outcomes=outcomes,
        )
        assert outcomes[-1]["action"] == "refused"
        assert "document_statement" not in outcomes[-1]
        assert outcomes[-1]["citation_unmatched"] is True

    @pytest.mark.asyncio
    async def test_a_handed_statement_still_refutes(self):
        plugin = _plugin()
        plugin.llm_service.get_chat_message_contents = AsyncMock(
            return_value=_msg_with_items(
                _confirm_call(
                    _GUARDED_LEAF_PK,
                    matches=False,
                    justification="le document énonce cette limite",
                    document_statement=CONCESSION_TEXT,
                )
            )
        )
        outcomes = []
        await plugin._explore_single_branch(
            argument_text=UNIT_TEXT,
            start_pk=_GUARDED_SUB_PK,
            slave_kernel=_slave_kernel_stub(),
            slave_settings=MagicMock(),
            document_statements=[{"quote": CONCESSION_TEXT}],
            outcomes=outcomes,
        )
        assert outcomes[-1]["action"] == "refuted_by_document"
        assert outcomes[-1]["document_statement"] == CONCESSION_TEXT


# --- the one-shot fallback --------------------------------------------------


class TestTheOneShotFallback:
    def _reply(self, **fields):
        payload = {
            "fallacy_name": "Argument circulaire",
            "taxonomy_pk": _GUARDED_LEAF_PK,
            "explanation": "la conclusion revient comme prémisse",
            "confidence": 0.6,
        }
        payload.update(fields)
        return json.dumps(payload, ensure_ascii=False)

    @pytest.mark.asyncio
    async def test_a_citation_outside_the_handed_statements_refuses(self):
        plugin = _plugin()
        plugin.llm_service.get_chat_message_content = AsyncMock(
            return_value=self._reply(
                document_statement=PARAPHRASE_TEXT,
                explanation="le document énonce lui-même la limite",
            )
        )
        result = json.loads(
            await plugin._run_one_shot(UNIT_TEXT, [{"quote": CONCESSION_TEXT}])
        )
        assert result["fallacies"] == []
        assert result["exploration_method"] == "one_shot_refused"
        assert result["citation_unmatched"] is True
        assert "document_statement" not in result

    @pytest.mark.asyncio
    async def test_a_handed_statement_still_refutes(self):
        plugin = _plugin()
        plugin.llm_service.get_chat_message_content = AsyncMock(
            return_value=self._reply(
                document_statement=CONCESSION_TEXT.upper(),
                explanation="le document énonce lui-même la limite",
            )
        )
        result = json.loads(
            await plugin._run_one_shot(UNIT_TEXT, [{"quote": CONCESSION_TEXT}])
        )
        assert result["exploration_method"] == "one_shot_refuted_by_document"
        assert result["document_statement"] == CONCESSION_TEXT.upper()

    @pytest.mark.asyncio
    async def test_no_statement_carried_keeps_pre_3416_behaviour(self):
        """With no statement the prompt did not ask for a citation: a
        volunteered one settles nothing, and the detection stands."""
        plugin = _plugin()
        plugin.llm_service.get_chat_message_content = AsyncMock(
            return_value=self._reply(document_statement=PARAPHRASE_TEXT)
        )
        result = json.loads(await plugin._run_one_shot(UNIT_TEXT, []))
        assert len(result["fallacies"]) == 1
        assert "citation_unmatched" not in result
