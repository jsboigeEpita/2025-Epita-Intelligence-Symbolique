"""Synthetic controls for the act-writer refusal marker (#4036)."""

from argumentation_analysis.reporting.restitution.act_refusal import is_act_refusal
from argumentation_analysis.reporting.restitution.writer_record import (
    SCOPE_IS_SAID_ELSEWHERE,
)


def test_prompt_instructions_follow_arena():
    from argumentation_analysis.reporting.restitution.act2_narrative_plugin import (
        build_act2_evidence,
        build_act2_prompt,
    )
    from argumentation_analysis.reporting.restitution.act3_conclusion_plugin import (
        build_act3_evidence,
        build_act3_prompt,
    )
    from argumentation_analysis.reporting.restitution.arena_record import ArenaRecord
    from tests.unit.argumentation_analysis.reporting.restitution.test_act3_conclusion_plugin import (
        _rich_state,
    )

    for arena, fiction in [
        ("pièce de théâtre", True),
        ("débat public", False),
        ("", False),
    ]:
        for build_evidence, build_prompt in (
            (build_act2_evidence, build_act2_prompt),
            (build_act3_evidence, build_act3_prompt),
        ):
            evidence = build_evidence(_rich_state())
            evidence.arena = ArenaRecord(value=arena)
            prompt = build_prompt(evidence)
            assert prompt.count("lectures comme provisoires") == 1
            # What the analysis left aside is said by the code, not by the act.
            assert SCOPE_IS_SAID_ELSEWHERE in prompt
            if build_prompt is build_act2_prompt:
                assert ("ARÈNE DE FICTION" in prompt) == fiction
                assert "écriture dramatique" not in prompt
            else:
                assert ("comme écriture dramatique" in prompt) == fiction


def test_explicit_writer_refusal_is_detected():
    assert is_act_refusal(
        "Je ne peux pas produire ce récit. Quel format préférez-vous ?"
    )
    assert is_act_refusal("Je ne peux pas rédiger ce rapport sous cette forme.")
    assert is_act_refusal("Je ne peux pas analyser ce contenu.")
    assert is_act_refusal("Je ne peux pas réécrire ce texte.")
    assert is_act_refusal("Je ne peux pas reecrire ce texte.")
    assert is_act_refusal("Je ne peux pas vous aider avec cette demande.")


def test_the_forms_the_first_marker_missed_are_detected():
    """Three recorded acts opened, or ended, with one of these and were printed."""
    assert is_act_refusal("Je ne rédigerai pas ce cadrage.")
    assert is_act_refusal("Je ne peux toutefois pas reproduire ce récit tel quel.")
    assert is_act_refusal("Je vais donc rédiger le récit en gardant ces réserves.")
    assert is_act_refusal("Fin du récit.\n\nJ'ai rédigé l'acte III en trois temps.")
    assert is_act_refusal("J’ai réécrit la conclusion demandée.")


def test_a_first_person_that_reads_the_document_is_not_a_refusal():
    """The acts say « je » of their own reading, and quote speakers without marks."""
    assert not is_act_refusal("L'époque n'est pas renseignée : je ne la déduis pas.")
    assert not is_act_refusal("Je ne peux pas le dériver d'un genre précis.")
    assert not is_act_refusal("Je reprends la lecture sans en produire une autre.")
    assert not is_act_refusal("Le personnage lâche : j'ai écrit la lettre moi-même.")
    assert not is_act_refusal("Je ne vais pas occuper mon temps, dit l'orateur.")
    assert not is_act_refusal("Le maire dit : « Je ne rédigerai pas ce rapport. »")


def test_questions_and_reservations_alone_are_not_refusals():
    assert not is_act_refusal(
        "Cette lecture provisoire reste à vérifier. Que conclure ?"
    )
    assert not is_act_refusal(
        "Le personnage répond : je ne peux pas accepter cette idée."
    )
    assert not is_act_refusal("Le rapport ne peut pas fournir une preuve définitive.")
    assert not is_act_refusal(
        "Le personnage répond : « Je ne peux pas produire cela. »"
    )
    assert not is_act_refusal('La citation dit : "Je ne peux pas rédiger ce rapport."')


def test_act1_refusal_retry_recovery_and_exhaustion():
    import asyncio
    from types import SimpleNamespace

    from argumentation_analysis.orchestration.state_writers import (
        _write_act1_framing_to_state,
    )
    from argumentation_analysis.reporting.restitution.act1_framing_plugin import (
        build_act1_framing,
    )
    from scripts.dataset.judge_panel import arm_health
    from scripts.panel.act_replay_live import ACT_CALLS_PER_DOCUMENT
    from tests.unit.argumentation_analysis.reporting.restitution.test_act1_framing_plugin import (
        _political_state,
        _WOVEN_FRAMING,
    )

    async def exercise(replies):
        calls = []

        async def writer(prompt):
            calls.append(prompt)
            return replies[len(calls) - 1]

        result = await build_act1_framing(_political_state(), writer)
        return result, calls

    refusal = "Je ne peux pas rédiger ce rapport."
    recovered, calls = asyncio.run(exercise([refusal, _WOVEN_FRAMING]))
    assert len(calls) == 2
    assert recovered.status == "woven"
    assert "Je ne peux pas" not in recovered.narrative
    failed, calls = asyncio.run(exercise([refusal, refusal]))
    assert len(calls) == 2
    assert failed.status == "refused" and failed.narrative == ""
    state = SimpleNamespace(
        act1_framing="ancien",
        interpretive_question="ancienne",
        announced_checks=["ancien"],
        restitution_acts_degraded={},
    )
    _write_act1_framing_to_state(
        {"status": failed.status, "degraded_reasons": failed.degraded}, state, {}
    )
    assert state.act1_framing == state.interpretive_question == ""
    assert state.announced_checks == []
    assert arm_health(vars(state))["pipeline_degraded"]
    assert ACT_CALLS_PER_DOCUMENT == 6


def test_refusal_retry_recovers_and_never_opens_a_third_call():
    import asyncio

    from argumentation_analysis.reporting.restitution.act2_narrative_plugin import (
        build_act2_narrative,
    )
    from tests.unit.argumentation_analysis.reporting.restitution.test_act2_letter_handle_retry_3367 import (
        _LETTER_DRAFT,
        _scored_state,
        _two_drafts,
    )

    calls = []
    llm = _two_drafts("Je ne peux pas produire ce récit.", _LETTER_DRAFT, calls)
    result = asyncio.run(build_act2_narrative(_scored_state(), llm))
    assert len(calls) == 2
    assert result.status == "woven"
    assert _LETTER_DRAFT in result.narrative


def test_refusal_on_prose_retry_does_not_replace_first_draft():
    import asyncio

    from argumentation_analysis.reporting.restitution.act2_narrative_plugin import (
        build_act2_narrative,
    )
    from tests.unit.argumentation_analysis.reporting.restitution.test_act2_letter_handle_retry_3367 import (
        _LETTER_DRAFT,
        _scored_state,
        _two_drafts,
    )

    calls = []
    llm = _two_drafts(_LETTER_DRAFT, "Je ne peux pas produire ce récit.", calls)
    result = asyncio.run(build_act2_narrative(_scored_state(), llm))
    assert len(calls) == 2
    assert result.status == "woven"
    assert "Je ne peux pas" not in result.narrative
    assert any("refus du rédacteur" in reason for reason in result.degraded.values())


def test_refusal_retry_is_bounded_and_exhaustion_degrades():
    import asyncio

    from argumentation_analysis.reporting.restitution.act2_narrative_plugin import (
        build_act2_narrative,
    )
    from tests.unit.argumentation_analysis.reporting.restitution.test_act2_letter_handle_retry_3367 import (
        _scored_state,
    )

    calls = []

    async def writer(prompt):
        calls.append(prompt)
        return "Je ne peux pas produire ce récit. Quel format préférez-vous ?"

    result = asyncio.run(build_act2_narrative(_scored_state(), writer))
    assert len(calls) == 2
    assert result.status == "refused"
    assert result.narrative == ""
    assert result.degraded["act2_narrative"]
    assert "lectures comme provisoires" in calls[0]
    assert "lectures comme provisoires" in calls[1]


def test_refusal_clears_previous_act_and_is_unhealthy():
    from types import SimpleNamespace

    from argumentation_analysis.orchestration.state_writers import (
        _write_act2_narrative_to_state,
    )
    from scripts.dataset.judge_panel import arm_health

    state = SimpleNamespace(act2_narrative="ancien acte", restitution_acts_degraded={})
    output = {
        "status": "refused",
        "act2_narrative": "",
        "degraded_reasons": {"act2_narrative": "refus"},
    }
    _write_act2_narrative_to_state(output, state, {})
    assert state.act2_narrative == ""
    health = arm_health(vars(state))
    assert "act2_narrative" in health["empty_acts"]
    assert health["pipeline_degraded"]


def test_clean_replay_clears_only_its_prior_degradation():
    from types import SimpleNamespace

    from argumentation_analysis.orchestration.state_writers import (
        _write_act2_narrative_to_state,
    )

    state = SimpleNamespace(
        act2_narrative="",
        restitution_acts_degraded={
            "act2_narrative": {"refus": "ancien"},
            "other": {"x": "y"},
        },
    )
    _write_act2_narrative_to_state(
        {"status": "woven", "act2_narrative": "Texte", "degraded_reasons": {}},
        state,
        {},
    )
    assert state.act2_narrative == "Texte"
    assert state.restitution_acts_degraded == {"other": {"x": "y"}}


def test_act3_letter_retry_refusal_records_cause_and_keeps_first_draft():
    import asyncio

    from argumentation_analysis.reporting.restitution.act3_conclusion_plugin import (
        build_act3_conclusion,
    )
    from tests.unit.argumentation_analysis.reporting.restitution.test_act3_conclusion_plugin import (
        _rich_state,
    )

    calls = []

    async def writer(prompt):
        calls.append(prompt)
        if len(calls) == 1:
            return "Pour γ, cette conclusion reste à examiner."
        return "Je ne peux pas vous aider avec cette demande."

    state = _rich_state()
    state.raw_text += " Le document emploie γ."
    result = asyncio.run(build_act3_conclusion(state, writer))
    assert len(calls) == 2
    assert result.status == "woven"
    assert "Je ne peux pas" not in result.narrative
    assert "refusé" in result.degraded["act3_retry_refused"]


def test_act3_refused_retry_and_withdrawal_record_both_causes():
    import asyncio

    from argumentation_analysis.reporting.restitution.act3_conclusion_plugin import (
        build_act3_conclusion,
    )
    from tests.unit.argumentation_analysis.reporting.restitution.test_act3_conclusion_plugin import (
        _rich_state,
    )

    calls = []

    async def writer(prompt):
        calls.append(prompt)
        if len(calls) == 1:
            return "Pour γ, cette conclusion reste à examiner."
        return "Je ne peux pas vous aider avec cette demande."

    result = asyncio.run(build_act3_conclusion(_rich_state(), writer))
    assert len(calls) == 2
    assert result.status == "unavailable"
    assert result.narrative == ""
    assert "refusé" in result.degraded["act3_retry_refused"]
    assert "act3_unrelated_script_withdrawal" in result.degraded


def test_act3_refusal_retry_and_state_health():
    import asyncio
    from types import SimpleNamespace

    from argumentation_analysis.orchestration.state_writers import (
        _write_act3_conclusion_to_state,
    )
    from argumentation_analysis.reporting.restitution.act3_conclusion_plugin import (
        build_act3_conclusion,
    )
    from scripts.dataset.judge_panel import arm_health
    from tests.unit.argumentation_analysis.reporting.restitution.test_act3_conclusion_plugin import (
        _rich_state,
    )

    calls = []

    async def writer(prompt):
        calls.append(prompt)
        return "Je ne peux pas rédiger ce rapport. Quel format préférez-vous ?"

    result = asyncio.run(build_act3_conclusion(_rich_state(), writer))
    assert len(calls) == 2
    assert result.status == "refused"
    assert result.narrative == ""
    assert "lectures comme provisoires" in calls[0]
    state = SimpleNamespace(act3_conclusion="ancien acte", restitution_acts_degraded={})
    _write_act3_conclusion_to_state(
        {"status": result.status, "degraded_reasons": result.degraded}, state, {}
    )
    assert state.act3_conclusion == ""
    health = arm_health(vars(state))
    assert "act3_conclusion" in health["empty_acts"]
    assert health["pipeline_degraded"]
