"""The Act II writer must not promote a unit-level gap to the whole text."""

from types import SimpleNamespace

from argumentation_analysis.agents.core.context import ABSENCE_SCOPE_RULE

from argumentation_analysis.reporting.restitution.act2_narrative_plugin import (
    build_act2_evidence,
    build_act2_prompt,
)
from argumentation_analysis.reporting.restitution.act3_conclusion_plugin import (
    build_act3_evidence,
    build_act3_prompt,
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
    assert prompt.count(ABSENCE_SCOPE_RULE) == 1
    act3_prompt = build_act3_prompt(build_act3_evidence(state))
    original_act3_rule = (
        "- QUESTION — PORTÉE D'UNE ABSENCE : une absence que tu constates ne\n"
        "  porte JAMAIS sur le texte, toujours sur ce que l'analyse en a\n"
        "  porté. Dis ce que les unités analysées n'établissent pas (« les\n"
        "  revendications citées ici n'en portent pas la trace nette »),\n"
        "  jamais que le texte ne le montre ou ne le contient pas. Tu n'as lu\n"
        "  que ces unités : une absence dans l'analyse n'est pas une absence\n"
        "  dans le texte.\n"
    )
    assert ABSENCE_SCOPE_RULE.encode("utf-8") == original_act3_rule.encode("utf-8")
    assert act3_prompt.count(original_act3_rule) == 1
