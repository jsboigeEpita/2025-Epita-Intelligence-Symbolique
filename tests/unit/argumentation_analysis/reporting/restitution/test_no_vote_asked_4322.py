"""#4322 — a writer that receives no vote is not asked to tell one.

The vote left the evidence of Acts II and III for the appendix, and the two
prompts kept asking for it: a heading « le verdict de gouvernance … peut
appuyer un paragraphe », the examples « l'argument arrivé en tête » and « la
méthode de vote employée », a fourth order of judgement on the voting method.
On the ten recorded states of c30 every one of the twenty prompts did.

Same rule for the coverage review: the finding and who made it, not the history
of our phases.

Synthetic text only (privacy HARD): no corpus token, no LLM, no JVM.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from argumentation_analysis.agents.core.reading.coverage_review import (
    COVERAGE_PROCEDE_LEAD,
    coverage_review_note,
)
from argumentation_analysis.reporting.restitution.act2_narrative_plugin import (
    build_act2_evidence,
    build_act2_prompt,
)
from argumentation_analysis.reporting.restitution.act3_conclusion_plugin import (
    build_act3_evidence,
    build_act3_prompt,
)

_VOTE = {
    "method": "copeland",
    "winner": "arg_1",
    "scores": {"arg_1": 0.9, "arg_2": 0.1},
    "winner_provenance": "vote_aggregate",
}
#: A decision that is no vote: a model recommended a strategy to our agents.
_STRATEGY = {
    "method": "mediation",
    "winner": "compromise",
    "scores": {},
    "winner_provenance": "llm_assessment",
}
_DEBATE = [{"exchanges": [{"point": "Le port est sûr.", "rebuttal": "Non prouvé."}]}]

_ASKED = (
    "DÉLIBÉRATION COLLECTIVE",
    "verdict de gouvernance",
    "governance",
    "arrivé en tête",
    "méthode de vote",
)


def _state(**over) -> SimpleNamespace:
    base = dict(
        identified_arguments={
            "arg_1": "Le maire promet de rouvrir la salle.",
            "arg_2": "Le port reste ouvert.",
        },
        identified_fallacies={},
        argument_quality_scores={},
        counter_arguments=[],
        dung_frameworks={},
        fol_analysis_results=[],
        propositional_analysis_results=[],
        modal_analysis_results=[],
        governance_decisions=[],
        debate_transcripts=[],
        jtms_beliefs={},
        workflow_results={},
        raw_text="Le maire promet de rouvrir la salle. Le port reste ouvert.",
    )
    base.update(over)
    return SimpleNamespace(**base)


def _act2(state) -> str:
    return build_act2_prompt(build_act2_evidence(state))


def _act3(state) -> str:
    return build_act3_prompt(build_act3_evidence(state))


_ACTS = [pytest.param(_act2, id="Act II"), pytest.param(_act3, id="Act III")]


@pytest.mark.parametrize("prompt_of", _ACTS)
@pytest.mark.parametrize(
    "decisions",
    [[], [_VOTE], [_STRATEGY]],
    ids=["no decision", "a vote", "a strategy"],
)
@pytest.mark.parametrize("debate", [[], _DEBATE], ids=["no debate", "a debate"])
def test_no_prompt_asks_for_a_vote_the_writer_does_not_have(
    prompt_of, decisions, debate
):
    prompt = prompt_of(
        _state(governance_decisions=decisions, debate_transcripts=debate)
    )
    for asked in _ASKED:
        assert asked not in prompt, asked


@pytest.mark.parametrize("prompt_of", _ACTS)
def test_the_debate_has_its_own_heading_and_leaves_with_its_last_line(prompt_of):
    told = prompt_of(_state(debate_transcripts=_DEBATE))
    assert "OBJECTIONS ET RÉPLIQUES" in told
    assert "Le port est sûr." in told and "Non prouvé." in told
    assert "OBJECTIONS ET RÉPLIQUES" not in prompt_of(_state())


@pytest.mark.parametrize("prompt_of", _ACTS)
def test_a_strategy_for_our_agents_is_not_told_and_the_debate_stays(prompt_of):
    prompt = prompt_of(
        _state(governance_decisions=[_STRATEGY], debate_transcripts=_DEBATE)
    )
    assert "compromise" not in prompt
    assert "Non prouvé." in prompt


def test_the_coverage_review_is_named_without_the_story_of_our_phases():
    item = {
        "quote": "Le port reste ouvert.",
        "offset": 37,
        "anchor": "verbatim",
        "kind": "inferential",
        "reason": "il porte la promesse",
    }
    note = coverage_review_note(
        SimpleNamespace(coverage_review={"status": "ok", "items": [item]})
    )
    assert "revue de couverture]" in note
    for said in (note, COVERAGE_PROCEDE_LEAD):
        assert "phases profondes" not in said
        assert "document entier" not in said
    assert "revue de couverture" in COVERAGE_PROCEDE_LEAD
