"""#3789 — a reply field that is not text no longer loses the detection.

Born-red witness: the real one-shot plugin with a mocked reply string — no
model call, no recording, synthetic text. The reply states a field in a type
the contract does not ask for. On ``main`` the constructor refuses the
detection and the ``except`` swallows it: with the reply ASCII-escaped
nothing is filed at all, and with the reply literal the name fallback files a
detection carrying the fallback's explanation, an empty PK and the note
"confidence absente…" — a detection the model never stated.

The decision of the issue's State (03/12) — the same rule as #3776, one value
at a time:

- ``explanation`` not text: the detection is kept, the explanation reads
  empty, and the note names the type received. No ``str()`` of the value:
  that would invent prose.
- ``taxonomy_pk`` given as an integer: its decimal string, which is faithful.
  Any other type: empty, plus the note.
- ``fallacy_type`` not text: there is no label, so nothing is filed — not
  even through the name fallback — and the refusal is counted and named in
  the phase status instead of being swallowed.

The refusal leaves no verdict behind either. The per-unit conclusion record
(#3558) prints ``0`` as « examinée, aucun procédé retenu » — a recorded
judgment — and the winner reading (#3326) concludes the same on every id of
``examined_ids``: a reply that stated no label made neither judgment, so the
unit stays out of both, and the status says why.

The wire is the one #3776's witness uses (the real plugin, the real state
writer, the real appendix), plus the two phase-status seams the refusal has
to reach: the per-argument pass and the document pass. Every case runs with
the reply escaped and literal: the two differ only in what the name fallback
can match afterwards, which is exactly how the defect reads on ``main``.

Free witness: no prompt, no cassette key, no paid run.
"""

import json
from unittest.mock import AsyncMock, MagicMock, patch, create_autospec

import pytest
from semantic_kernel import Kernel

from argumentation_analysis.core.shared_state import UnifiedAnalysisState
from argumentation_analysis.orchestration.state_writers import (
    _write_hierarchical_fallacy_to_state,
)
from argumentation_analysis.plugins.fallacy_workflow_plugin import (
    FallacyWorkflowPlugin,
)
from argumentation_analysis.plugins.identification_models import IdentifiedFallacy
from argumentation_analysis.reporting.restitution.appendix import render_appendix
from argumentation_analysis.reporting.restitution.state_adapter import (
    state_to_appendix_mapping,
)

LEAF_NAME = "Appel à la peur"
LEAF_PK = "9"
EXPLANATION = "explication synthetique"
#: The folded block this issue adds — its header, and the one #3054 owns.
UNREADABLE_SUBSECTION = "Champs de réponse non textuels"
CONFIDENCE_SUBSECTION = "Confiances des sophismes localisés"

# (label, the value the reply states, the type name the note must carry)
EXPLANATIONS = [
    ("object", {"a": 1}, "objet"),
    ("integer", 42, "entier"),
    ("null", None, "null"),
]
LABELS = [
    ("object", {"a": 1}, "objet"),
    ("integer", 42, "entier"),
    ("null", None, "null"),
]
# (label, the taxonomy_pk the reply states, the text kept, the note — "" for
# a faithful read)
TAXONOMY_PKS = [
    ("integer", 9, "9", ""),
    ("decimal", 9.0, "", "nombre"),
    ("boolean", True, "", "booléen"),
    ("object", {"a": 1}, "", "objet"),
    ("null", None, "", "null"),
]


def _reply(**overrides):
    reply = {
        "fallacy_name": LEAF_NAME,
        "taxonomy_pk": LEAF_PK,
        "explanation": EXPLANATION,
        "confidence": 0.8,
    }
    reply.update(overrides)
    return reply


def _plugin(reply, ensure_ascii):
    plugin = FallacyWorkflowPlugin(
        master_kernel=create_autospec(Kernel, instance=True),
        llm_service=MagicMock(),
        taxonomy_data=[
            {"PK": LEAF_PK, "path": LEAF_PK, "depth": "1", "text_fr": LEAF_NAME}
        ],
    )
    plugin.llm_service.get_chat_message_content = AsyncMock(
        return_value=json.dumps(reply, ensure_ascii=ensure_ascii)
    )
    return plugin


async def _through_the_state(reply, ensure_ascii, state=None):
    """The wire the issue names: one-shot plugin, state writer, appendix."""
    state = state or UnifiedAnalysisState("texte synthetique")
    plugin = _plugin(reply, ensure_ascii)
    output = json.loads(await plugin._run_one_shot("Une phrase de test."))
    _write_hierarchical_fallacy_to_state(output, state, {})
    rendered = render_appendix(state_to_appendix_mapping(state))
    return output, list(state.identified_fallacies.values()), rendered


async def _single_call(reply, ensure_ascii):
    """The one-shot call's own result, before the run pools it.

    The run then attaches the node the label names (#3773 (b)), which
    supplies the taxonomy's PK whatever the reply stated — so a reading of
    the PK is measured here, where the issue puts it.
    """
    plugin = _plugin(reply, ensure_ascii)
    return await plugin._one_shot_single_call(
        "Une phrase de test.",
        statement_block="",
        caveat="",
        document_json_key="",
        compact_taxonomy="",
        kernel=create_autospec(Kernel, instance=True),
        settings=MagicMock(),
        statements=[],
    )


@pytest.mark.parametrize(
    ("raw", "integer_is_text", "expected"),
    [
        ("Appel à la peur", False, ("Appel à la peur", "")),
        ("", False, ("", "")),
        (None, False, ("", "null")),
        (9, False, ("", "entier")),
        (9, True, ("9", "")),
        (9.0, True, ("", "nombre")),
        # A boolean is an int in Python, and never a number here (#3015).
        (True, True, ("", "booléen")),
        (False, True, ("", "booléen")),
        ({"a": 1}, False, ("", "objet")),
        ([1], False, ("", "liste")),
    ],
)
def test_the_reading_of_a_reply_field(raw, integer_is_text, expected):
    """One reading: text is faithful, an admitted integer its decimal
    string, everything else empty with the name of its type. The name is a
    word of ours — the value never enters it."""
    from argumentation_analysis.plugins.identification_models import (
        read_reply_text,
    )

    assert read_reply_text(raw, integer_is_text=integer_is_text) == expected
    if expected[1]:
        assert str(raw) not in expected[1]


def test_the_model_dumps_the_note_only_when_there_is_one():
    """A reply that was all text serialises as before the field existed."""
    clean = IdentifiedFallacy(
        fallacy_type=LEAF_NAME, taxonomy_pk=LEAF_PK, explanation=EXPLANATION
    )
    assert "unreadable_fields" not in clean.model_dump()
    assert "unreadable_fields" not in clean.model_dump_json()
    assert (
        "unreadable_fields"
        not in IdentifiedFallacy.model_validate(clean.model_dump()).model_dump()
    )
    noted = IdentifiedFallacy(
        fallacy_type=LEAF_NAME,
        taxonomy_pk=LEAF_PK,
        explanation="",
        unreadable_fields={"explanation": "objet"},
    )
    assert noted.model_dump()["unreadable_fields"] == {"explanation": "objet"}
    assert json.loads(noted.model_dump_json())["unreadable_fields"] == {
        "explanation": "objet"
    }
    # The validation does not coerce a value into a name.
    with pytest.raises(Exception):
        IdentifiedFallacy(
            fallacy_type=LEAF_NAME,
            taxonomy_pk=LEAF_PK,
            explanation="",
            unreadable_fields={"explanation": {"a": 1}},
        )


@pytest.mark.asyncio
@pytest.mark.parametrize("ensure_ascii", [True, False], ids=["escaped", "literal"])
@pytest.mark.parametrize(("label", "raw", "received"), EXPLANATIONS)
async def test_a_non_text_explanation_keeps_the_detection(
    ensure_ascii, label, raw, received
):
    output, entries, rendered = await _through_the_state(
        _reply(explanation=raw), ensure_ascii
    )
    # On `main` the escaped reply files nothing; the literal one files the
    # name fallback's detection instead of the model's.
    (fallacy,) = output["fallacies"]
    (entry,) = entries
    # The detection is the model's: label, PK and measured confidence kept.
    assert fallacy["fallacy_type"] == LEAF_NAME
    assert fallacy["taxonomy_pk"] == LEAF_PK
    assert fallacy["confidence"] == 0.8
    # The explanation reads empty — never a str() of the value (#1019).
    assert fallacy["explanation"] == ""
    assert fallacy["unreadable_fields"] == {"explanation": received}
    # The note reaches the state beside the measured confidence.
    assert entry["unreadable_fields"] == {"explanation": received}
    assert entry["confidence"] == 0.8
    assert "confidence_note" not in entry
    # The reader's surface counts it, and the confidence block stays absent:
    # a non-text explanation is not an unmeasured confidence.
    assert UNREADABLE_SUBSECTION in rendered
    assert f"explanation : 1 ({received} : 1)" in rendered
    assert CONFIDENCE_SUBSECTION not in rendered


@pytest.mark.asyncio
@pytest.mark.parametrize("ensure_ascii", [True, False], ids=["escaped", "literal"])
async def test_the_reader_counts_by_type_never_the_value(ensure_ascii):
    state = UnifiedAnalysisState("texte synthetique")
    for reply in (
        _reply(explanation={"a": 1}),
        _reply(explanation=42),
        _reply(),  # text: no note
    ):
        plugin = _plugin(reply, ensure_ascii)
        output = json.loads(await plugin._run_one_shot("Une phrase de test."))
        _write_hierarchical_fallacy_to_state(output, state, {})
    rendered = render_appendix(state_to_appendix_mapping(state))
    assert "explanation : 2 (entier : 1, objet : 1)" in rendered
    # The type names are ours; the values — model output — never print.
    assert '"a"' not in rendered
    assert "42" not in rendered


@pytest.mark.asyncio
@pytest.mark.parametrize("ensure_ascii", [True, False], ids=["escaped", "literal"])
async def test_an_absent_or_text_explanation_carries_no_note(ensure_ascii):
    """The guards: today's behaviour, green before and after."""
    text_reply = _reply()
    empty_reply = _reply() | {"explanation": ""}
    # A key the reply omits is not a refused value: absent stays absent.
    absent_reply = _reply()
    del absent_reply["explanation"]
    for reply, kept in (
        (text_reply, EXPLANATION),
        (empty_reply, ""),
        (absent_reply, ""),
    ):
        output, entries, rendered = await _through_the_state(reply, ensure_ascii)
        (fallacy,) = output["fallacies"]
        (entry,) = entries
        assert fallacy["fallacy_type"] == LEAF_NAME
        assert fallacy["explanation"] == kept
        # A faithful read has no note: the key is left out of the dump, and
        # out of the state.
        assert "unreadable_fields" not in fallacy
        assert "unreadable_fields" not in entry
        assert UNREADABLE_SUBSECTION not in rendered


@pytest.mark.asyncio
@pytest.mark.parametrize("ensure_ascii", [True, False], ids=["escaped", "literal"])
@pytest.mark.parametrize(("label", "raw", "kept", "note"), TAXONOMY_PKS)
async def test_a_taxonomy_pk_reads_its_decimal_string_or_empties(
    ensure_ascii, label, raw, kept, note
):
    out = await _single_call(_reply(taxonomy_pk=raw), ensure_ascii)
    assert out["kind"] == "fallacy"
    fallacy = out["fallacy"]
    # The detection survives every type; only the PK field degrades.
    assert fallacy.fallacy_type == LEAF_NAME
    assert fallacy.taxonomy_pk == kept
    assert fallacy.confidence == 0.8
    assert fallacy.unreadable_fields == ({"taxonomy_pk": note} if note else {})
    # Through the run, the note reaches the state and the reader's surface.
    output, entries, rendered = await _through_the_state(
        _reply(taxonomy_pk=raw), ensure_ascii
    )
    (entry,) = entries
    assert len(output["fallacies"]) == 1
    if not note:
        assert "unreadable_fields" not in entry
        assert UNREADABLE_SUBSECTION not in rendered
        return
    assert entry["unreadable_fields"] == {"taxonomy_pk": note}
    assert f"taxonomy_pk : 1 ({note} : 1)" in rendered


@pytest.mark.asyncio
@pytest.mark.parametrize("ensure_ascii", [True, False], ids=["escaped", "literal"])
@pytest.mark.parametrize(("label", "raw", "received"), LABELS)
async def test_a_non_text_label_files_nothing_and_names_the_refusal(
    ensure_ascii, label, raw, received
):
    output, entries, rendered = await _through_the_state(
        _reply(fallacy_name=raw), ensure_ascii
    )
    # No label, nothing filed — not even the name fallback's detection.
    assert output["fallacies"] == []
    assert entries == []
    # The refusal is counted and named, never swallowed.
    assert output["unreadable_label_refusals"] == {received: 1}
    assert UNREADABLE_SUBSECTION not in rendered


@pytest.mark.asyncio
@pytest.mark.parametrize("ensure_ascii", [True, False], ids=["escaped", "literal"])
async def test_the_count_survives_the_plugin_public_answer(ensure_ascii):
    """Through ``run_guided_analysis``: the regime marker passes, and so
    does the count. An answer without a refusal carries no count at all."""
    answer = json.loads(
        await _plugin(_reply(fallacy_name=42), ensure_ascii).run_guided_analysis(
            "Une phrase de test.", use_one_shot=True
        )
    )
    assert answer["analysis_regime"] == "one_shot"
    assert answer["fallacies"] == []
    assert answer["unreadable_label_refusals"] == {"entier": 1}
    clean = json.loads(
        await _plugin(_reply(), ensure_ascii).run_guided_analysis(
            "Une phrase de test.", use_one_shot=True
        )
    )
    assert len(clean["fallacies"]) == 1
    assert "unreadable_label_refusals" not in clean
    assert "unreadable_fields" not in clean["fallacies"][0]


SOURCE_TEXT = (
    "Une première unité synthétique assez longue pour être analysée par la "
    "passe par argument, avec un propos tenable. "
    "Une deuxième unité synthétique assez longue pour être analysée par la "
    "passe par argument, elle aussi avec un propos tenable."
)


def _synthetic_state() -> UnifiedAnalysisState:
    state = UnifiedAnalysisState(SOURCE_TEXT)
    state.add_argument(
        "Unité synthétique numéro un portant un propos analysable.",
        producer="llm_extract",
        offset=0,
    )
    state.add_argument(
        "Unité synthétique numéro deux portant un propos analysable.",
        producer="llm_extract",
        offset=300,
    )
    return state


@pytest.fixture
def dummy_service_key(monkeypatch):
    """The phases build a service before calling the stubbed walk (#4209)."""
    monkeypatch.setenv("OPENAI_API_KEY", "sk-dummy-not-a-key")


@pytest.mark.asyncio
async def test_the_per_argument_pass_names_the_refusal_in_its_status(
    monkeypatch, dummy_service_key
):
    """The phase status is the canonical ``degraded``/``last_error`` pair."""
    import argumentation_analysis.orchestration.invoke_callables as ic

    async def _walk(
        arg_text,
        arg_id,
        llm_service,
        taxonomy_path,
        document_statements=None,
        document_frame=None,
        stated_author=None,
    ):
        if arg_id == "arg_2":
            # The one-shot answered; its label was not text, so nothing was
            # filed — an answer with no finding, never a failed walk.
            return {
                "fallacies": [],
                "exploration_method": "one_shot_unreadable_label",
                "source_arg_id": arg_id,
                "unreadable_label_refusals": {"objet": 1},
            }
        return {
            "fallacies": [
                {
                    "type": "appel_a_la_peur",
                    "fallacy_type": LEAF_NAME,
                    "taxonomy_pk": LEAF_PK,
                    "explanation": "justification synthetique du temoin",
                    "target_argument": arg_id,
                    "confidence": 0.9,
                }
            ],
            "extraction_method": "guided",
            "source_arg_id": arg_id,
        }

    monkeypatch.setattr(
        "argumentation_analysis.orchestration.invoke_callables._walk_single_fallacy_unit",
        _walk,
    )
    output = await ic._invoke_hierarchical_fallacy_per_argument(
        SOURCE_TEXT, {"_state_object": _synthetic_state()}
    )
    assert output["degraded"] is True
    assert "refused" in output["last_error"]
    assert "objet : 1" in output["last_error"]
    assert output["unreadable_label_refusals"] == {"objet": 1}
    # The walk answered: it is not a failed run.
    assert not output.get("failed_runs")
    # But it concluded nothing: `0` in the per-unit record is a judgment
    # ("examinée, aucun procédé retenu", #3558) the model did not make. The
    # unit stays without a verdict; the unit that answered does conclude.
    assert output["per_unit_outcomes"] == {"arg_1": 1}
    assert len(output["fallacies"]) == 1


@pytest.mark.asyncio
async def test_the_document_pass_names_its_own_refusal_in_the_status(monkeypatch):
    mock_result = json.dumps(
        {
            "fallacies": [
                {
                    "fallacy_type": LEAF_NAME,
                    "taxonomy_pk": LEAF_PK,
                    "explanation": EXPLANATION,
                    "confidence": 0.8,
                }
            ],
            "exploration_method": "one_shot",
            "unreadable_label_refusals": {"entier": 1},
        }
    )
    mock_plugin = MagicMock()
    mock_plugin.run_guided_analysis = AsyncMock(return_value=mock_result)

    import argumentation_analysis.orchestration.invoke_callables as ic

    with patch(
        "argumentation_analysis.plugins.fallacy_workflow_plugin.FallacyWorkflowPlugin",
        return_value=mock_plugin,
    ), patch(
        "argumentation_analysis.core.llm_service.create_llm_service",
        return_value=MagicMock(),
    ), patch(
        "semantic_kernel.kernel.Kernel",
        return_value=MagicMock(),
    ), patch(
        "argumentation_analysis.orchestration.invoke_callables._invoke_hierarchical_fallacy_per_argument",
        side_effect=ImportError("no enrichment"),
    ):
        result = await ic._invoke_hierarchical_fallacy(
            "Texte synthetique.", {"_state_object": _synthetic_state()}
        )
    assert result["degraded"] is True
    assert "refused" in result["last_error"]
    assert "entier : 1" in result["last_error"]


@pytest.mark.asyncio
async def test_a_winner_walk_names_its_refusal_in_the_status(
    monkeypatch, dummy_service_key
):
    import argumentation_analysis.orchestration.invoke_callables as ic

    state = _synthetic_state()
    state.governance_decisions.append(
        {"method": "social_choice", "winner": "arg_1", "winners": []}
    )

    async def _walk(
        arg_text,
        arg_id,
        llm_service,
        taxonomy_path,
        document_statements=None,
        document_frame=None,
        stated_author=None,
    ):
        return {
            "fallacies": [],
            "exploration_method": "one_shot_unreadable_label",
            "source_arg_id": arg_id,
            "unreadable_label_refusals": {"null": 1},
        }

    monkeypatch.setattr(
        "argumentation_analysis.orchestration.invoke_callables._walk_single_fallacy_unit",
        _walk,
    )
    output = await ic._invoke_fallacy_winner_reading(
        SOURCE_TEXT, {"_state_object": state}
    )
    assert output["degraded"] is True
    assert "refused" in output["last_error"]
    assert "null : 1" in output["last_error"]
    # Not a walk without an answer (it answered) — and not an examined unit
    # either: every `examined_ids` entry concludes "examined, no finding"
    # (#3326), and this reply concluded nothing.
    assert output["examined_ids"] == []
    assert not output.get("failed_walks")
