"""The Act II writer must not promote a unit-level gap to the whole text."""

from types import SimpleNamespace

from argumentation_analysis.reporting.restitution.act2_narrative_plugin import (
    build_act2_evidence,
    build_act2_prompt,
)


def test_absence_scope_is_present_once_in_the_rendered_prompt():
    state = SimpleNamespace(
        identified_arguments={"arg_1": "claim A"},
        identified_fallacies={},
        argument_quality_scores={},
        counter_arguments=[],
        jtms_beliefs={},
        dung_frameworks={},
        propositional_analysis_results=[],
        fol_analysis_results=[],
        modal_analysis_results=[],
        workflow_results={},
    )
    prompt = build_act2_prompt(build_act2_evidence(state))
    assert prompt.count(
        "Une absence constatée porte sur les unités analysées, jamais sur le texte entier."
    ) == 1
