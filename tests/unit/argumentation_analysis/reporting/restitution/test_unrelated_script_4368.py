"""Source-aware script checks, with invented text only (#4368)."""

from types import SimpleNamespace

import pytest

from argumentation_analysis.reporting.restitution.act1_framing_plugin import (
    build_act1_framing,
)
from argumentation_analysis.reporting.restitution.act3_conclusion_plugin import (
    build_act3_conclusion,
)
from argumentation_analysis.reporting.restitution.act2_narrative_plugin import (
    build_act2_narrative,
)
from argumentation_analysis.reporting.restitution.unrelated_script import (
    unrelated_script_sentences,
    withdraw_unrelated_script_sentences,
)


def test_flags_unrelated_script_inside_a_french_word():
    body = "Une première phrase. Une idée 稀étrange apparaît. Une fin."
    assert unrelated_script_sentences(body, "Un document écrit en français.") == [
        "Une idée 稀étrange apparaît."
    ]
    cleaned, count = withdraw_unrelated_script_sentences(body, "Un document français.")
    assert count == 1
    assert cleaned == "Une première phrase. Une fin."


@pytest.mark.parametrize("letter", ["稀", "Ж", "א", "ع", "क", "α"])
def test_distinct_unrelated_scripts_are_detected(letter):
    body = f"Un mot {letter} dans la phrase."
    assert unrelated_script_sentences(body, "Document français.") == [body]
    assert unrelated_script_sentences(body, f"Le document contient {letter}.") == []


def test_withdrawal_does_not_leave_a_decimal_sentence_fragment():
    body = "Le score 3.14 est 稀étrange. Une autre phrase."
    assert withdraw_unrelated_script_sentences(body, "Document français.") == (
        "Une autre phrase.",
        1,
    )


@pytest.mark.parametrize("title", ["M.", "Mme.", "Mlle.", "Dr.", "Pr."])
def test_withdrawal_keeps_title_in_the_same_sentence(title):
    body = f"Selon {title} Dupont, cette idée est 稀étrange. Une autre phrase."
    assert withdraw_unrelated_script_sentences(body, "Document français.") == (
        "Une autre phrase.",
        1,
    )


@pytest.mark.parametrize(
    "body",
    [
        "**Le point est 稀 net.** La suite tient.",
        "Voir [le détail 稀](#annexe-a.1). La suite tient.",
        "Selon p. 12 du texte, le point est 稀 net. La suite tient.",
    ],
)
def test_withdrawal_keeps_no_markup_or_abbreviation_fragment(body):
    assert withdraw_unrelated_script_sentences(body, "Document français.") == (
        "La suite tient.",
        1,
    )


def test_withdrawal_preserves_closer_opened_in_previous_sentence():
    body = "« La paix est là. Elle est 稀 fragile. » La suite tient."
    assert withdraw_unrelated_script_sentences(body, "Document français.") == (
        "« La paix est là. » La suite tient.",
        1,
    )


def test_ellipsis_ends_a_sentence():
    body = "Une première idée… Une idée 稀étrange. Une dernière."
    assert withdraw_unrelated_script_sentences(body, "Document français.") == (
        "Une première idée… Une dernière.",
        1,
    )


def test_preserves_script_present_in_document_even_if_different_characters():
    body = "Le texte évoque 漢字 et garde son sens."
    assert unrelated_script_sentences(body, "Le document cite 稀.") == []
    assert withdraw_unrelated_script_sentences(body, "Le document cite 稀.") == (
        body,
        0,
    )


@pytest.mark.parametrize("document", ["", "  \n\t"])
def test_no_document_does_not_assert_script_absence(document):
    assert unrelated_script_sentences("Un mot 稀.", document) == []
    assert withdraw_unrelated_script_sentences("Un mot 稀.", document) == (
        "Un mot 稀.",
        0,
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "builder,code",
    [
        (build_act1_framing, "act1_unrelated_script_withdrawal"),
        (build_act2_narrative, "act2_unrelated_script_withdrawal"),
        (build_act3_conclusion, "act3_unrelated_script_withdrawal"),
    ],
)
@pytest.mark.parametrize(
    "rewrite", ["Une lecture prudente.", "Une lecture 稀prudente."]
)
async def test_acts_retry_then_withdraw_only_if_still_bad(builder, code, rewrite):
    state = SimpleNamespace(
        raw_text="Un document français sur une lecture prudente.",
        identified_arguments={"arg_1": "Une lecture prudente."},
        identified_fallacies={},
        argument_quality_scores={},
        counter_arguments=[],
        dung_frameworks={},
        fol_analysis_results=[],
        propositional_analysis_results=[],
        modal_analysis_results=[],
        narrative_synthesis="",
        governance_decisions=[],
        debate_transcripts=[],
    )
    prompts = []

    async def writer(prompt):
        prompts.append(prompt)
        return "Une lecture 稀prudente." if len(prompts) == 1 else rewrite

    result = await builder(state, writer)
    assert len(prompts) == 2
    assert "Une lecture 稀prudente." in prompts[1]
    assert "稀" not in result.narrative
    assert (code in result.degraded) == ("稀" in rewrite)
    if "稀" in rewrite:
        assert result.status == "unavailable"
        assert result.narrative == ""


@pytest.mark.asyncio
async def test_act3_kept_retry_resolves_letters_against_its_full_prompt(monkeypatch):
    from argumentation_analysis.reporting.restitution import act3_conclusion_plugin

    state = SimpleNamespace(
        raw_text="Un document français sur une lecture prudente.",
        identified_arguments={"arg_1": "Une lecture prudente."},
        identified_fallacies={},
        argument_quality_scores={},
        counter_arguments=[],
        dung_frameworks={},
        fol_analysis_results=[],
        propositional_analysis_results=[],
        modal_analysis_results=[],
        narrative_synthesis="",
        governance_decisions=[],
        debate_transcripts=[],
    )
    prompts = []
    named_prompts = []
    original = act3_conclusion_plugin.name_printed_letters

    async def writer(prompt):
        prompts.append(prompt)
        return (
            "Une lecture 稀prudente." if len(prompts) == 1 else "Une lecture prudente."
        )

    def record_prompt(narrative, prompt, state, label):
        named_prompts.append(prompt)
        return original(narrative, prompt, state, label)

    monkeypatch.setattr(act3_conclusion_plugin, "name_printed_letters", record_prompt)
    await build_act3_conclusion(state, writer)
    assert len(prompts) == 2
    assert "Une lecture 稀prudente." in named_prompts[0]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "builder",
    [build_act1_framing, build_act2_narrative, build_act3_conclusion],
)
async def test_acts_keep_script_present_in_source(builder):
    state = SimpleNamespace(
        raw_text="Le document cite 稀 dans une lecture prudente.",
        identified_arguments={"arg_1": "Une lecture prudente."},
        identified_fallacies={},
        argument_quality_scores={},
        counter_arguments=[],
        dung_frameworks={},
        fol_analysis_results=[],
        propositional_analysis_results=[],
        modal_analysis_results=[],
        narrative_synthesis="",
        governance_decisions=[],
        debate_transcripts=[],
    )
    prompts = []

    async def writer(prompt):
        prompts.append(prompt)
        return "Une lecture 漢 prudente."

    result = await builder(state, writer)
    assert len(prompts) == 1
    assert "漢" in result.narrative


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "rewrite", ["Une lecture prudente.", "Une lecture 稀prudente."]
)
async def test_grounded_synthesis_retry_and_withdrawal(monkeypatch, rewrite):
    from semantic_kernel import Kernel
    from semantic_kernel.connectors.ai.open_ai import OpenAIChatCompletion
    from argumentation_analysis.agents.core.synthesis.deep_synthesis_agent import (
        DeepSynthesisAgent,
    )
    from argumentation_analysis.core.shared_state import UnifiedAnalysisState

    kernel = Kernel()
    kernel.add_service(
        OpenAIChatCompletion(service_id="default", ai_model_id="m", api_key="dummy")
    )
    agent = DeepSynthesisAgent(kernel, service_id="default")
    state = UnifiedAnalysisState("Un document français sur une lecture prudente.")
    state.add_argument("Une lecture prudente.")
    prompts = []

    async def writer(self, *args, **kwargs):
        prompts.append(kwargs["prompt"])
        return "Une lecture 稀prudente." if len(prompts) == 1 else rewrite

    monkeypatch.setattr(Kernel, "invoke_prompt", writer)
    result = await agent.grounded_transversal_synthesis(state, None)
    assert len(prompts) == 2
    assert "Une lecture 稀prudente." in prompts[1]
    assert "稀" not in result
    assert ("synthesis_unrelated_script_withdrawal" in state.workflow_results) == (
        "稀" in rewrite
    )


@pytest.mark.asyncio
async def test_grounded_synthesis_withdraws_when_retry_fails(monkeypatch):
    from semantic_kernel import Kernel
    from semantic_kernel.connectors.ai.open_ai import OpenAIChatCompletion
    from argumentation_analysis.agents.core.synthesis.deep_synthesis_agent import (
        DeepSynthesisAgent,
    )
    from argumentation_analysis.core.shared_state import UnifiedAnalysisState

    kernel = Kernel()
    kernel.add_service(
        OpenAIChatCompletion(service_id="default", ai_model_id="m", api_key="dummy")
    )
    agent = DeepSynthesisAgent(kernel, service_id="default")
    state = UnifiedAnalysisState("Un document français sur une lecture prudente.")
    state.add_argument("Une lecture prudente.")
    calls = []

    async def writer(self, *args, **kwargs):
        calls.append(kwargs["prompt"])
        if len(calls) == 1:
            return "Une lecture 稀prudente. Une autre phrase."
        raise RuntimeError("synthetic failure")

    monkeypatch.setattr(Kernel, "invoke_prompt", writer)
    result = await agent.grounded_transversal_synthesis(state, None)
    assert len(calls) == 2
    assert result == "Une autre phrase."
    assert state.workflow_results["synthesis_unrelated_script_withdrawal"] == 1


def test_withdrawal_notes_are_archived_by_both_readers():
    from argumentation_analysis.reporting.restitution import appendix, pipeline_adapter

    for act in ("act1", "act2", "act3"):
        key = f"{act}_unrelated_script_withdrawal"
        assert key in appendix._FABRICATION_NOTE_KEYS
        assert key in pipeline_adapter._FABRICATION_NOTE_KEYS


def test_withdrawal_keeps_source_script_and_other_sentences():
    body = "Une citation 漢字 figure ici. Une autre phrase."
    assert withdraw_unrelated_script_sentences(body, "Le texte cite 稀.") == (body, 0)
