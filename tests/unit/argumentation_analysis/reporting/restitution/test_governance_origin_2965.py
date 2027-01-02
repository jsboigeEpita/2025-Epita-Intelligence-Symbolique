"""#2965 (R1077 corrected slice) — the verdict is framed on its ORIGIN.

The narrative used to frame the governance verdict on ``extraction_method``
(Track E #1281): ``== "llm"`` was read as "the verdict is a model
assessment". The R1077 paid pass on ``doc_A`` falsified the premise — the
record was ``llm`` + ``vote_aggregate``, i.e. an LLM assessment **ran** but a
**vote** decided.

The origin is ``winner_provenance`` (#2969), and what the record holds depends
on it (measured on the real writer, R1078):

* ``vote_aggregate`` → ``winner`` is a ranked unit id;
* ``llm_resolution`` → the model's recommended strategy: this origin left
  with the phase's model call (#4482), and a state recorded before reads as
  an origin nobody records any more — never as a vote;
* ``conflict_resolution`` → ``winner`` is the mediation's ``resolution_type``
  (``collaborative``), a mediation outcome, not a unit;
* unrecorded → the origin is unknown, and nobody guesses it (#1019).

Since #4322 no act tells any of the four: a deliberation between our own agents
says nothing about the document. The folded appendix tells a recorded VOTE and
nothing else, so the three other origins are called a vote nowhere.

The fallback-origin witnesses are PRODUCER-driven: the real
``_write_governance_to_state`` writes the decision, the real prompt builders and
the real appendix read it back — no hand-built record shape in between.

Privacy: invented filler, opaque ids, no corpus sentence. Deterministic: no
JVM, no LLM.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from argumentation_analysis.core.shared_state import UnifiedAnalysisState
from argumentation_analysis.orchestration.state_writers import (
    _write_governance_to_state,
)
from argumentation_analysis.reporting.restitution.act2_narrative_plugin import (
    build_act2_evidence,
    build_act2_prompt,
)
from argumentation_analysis.reporting.restitution.act3_conclusion_plugin import (
    build_act3_evidence,
    build_act3_prompt,
)
from argumentation_analysis.reporting.restitution.appendix import render_appendix
from argumentation_analysis.reporting.restitution.state_adapter import (
    state_to_appendix_mapping,
)

_MEDIATION = {
    "conflicts": [{"agents": ["a", "b"], "description": "d"}],
    "resolutions": [
        {
            "resolution_type": "collaborative",
            "success_probability": None,
            "agents": ["a", "b"],
            "details": "Agents seek common ground.",
        }
    ],
}

# #4482 — the model's recommended strategy left with the phase's model call:
# the writer never stored it, so a payload that carries it writes no
# decision at all (the witness below pins that).


def _gov_state(**decision: object) -> SimpleNamespace:
    """One extracted unit (the winner) + one governance decision."""
    return SimpleNamespace(
        identified_arguments={
            "arg_1": "La thèse retenue affirme une clause opératoire."
        },
        identified_fallacies={},
        argument_quality_scores={},
        counter_arguments=[],
        dung_frameworks={},
        fol_analysis_results=[],
        propositional_analysis_results=[],
        debate_transcripts=[],
        governance_decisions=[{"method": "copeland", "winner": "arg_1", **decision}],
    )


def _written_state(output: dict) -> UnifiedAnalysisState:
    """The REAL writer on the REAL state class — the producer boundary.

    ``_write_governance_to_state`` decides the record's shape (winner value,
    provenance fields); hand-building the decision here would re-certify
    whatever shape the test imagines (the R1078 finding).
    """
    state = UnifiedAnalysisState(
        initial_text="filler text for the witness, no corpus content."
    )
    _write_governance_to_state(output, state, {})
    return state


def _prompts(state: Any) -> tuple[str, str]:
    return (
        build_act2_prompt(build_act2_evidence(state)),
        build_act3_prompt(build_act3_evidence(state)),
    )


def _appendix(state: Any) -> str:
    return render_appendix(state_to_appendix_mapping(state))


@pytest.mark.parametrize(
    "output, winner, origin",
    [
        (_MEDIATION, "collaborative", "conflict_resolution"),
    ],
    ids=["a mediation"],
)
def test_what_no_vote_decided_is_recorded_as_such_and_called_a_vote_nowhere(
    output: dict, winner: str, origin: str
) -> None:
    state = _written_state(output)
    decision = state.governance_decisions[-1]
    assert decision["winner"] == winner
    assert decision["winner_provenance"] == origin
    for prompt in _prompts(state):
        assert winner not in prompt
        assert "vote" not in prompt.lower()
    assert "Vote de la délibération" not in _appendix(state)


def test_a_model_assessment_writes_no_decision() -> None:
    """#4482 — the call that produced the model's assessment is gone: a
    payload that carries one writes no decision, and nothing is called a
    vote."""
    state = _written_state(
        {
            "llm_governance_assessment": {
                "recommended_method": "copeland",
                "recommended_resolution": "compromise",
                "stakeholder_analysis": [
                    {"agent": "elector_a", "position": "x", "influence": 0.5}
                ],
            }
        }
    )
    assert state.governance_decisions == []
    for prompt in _prompts(state):
        assert "vote" not in prompt.lower()
    assert "Vote de la délibération" not in _appendix(state)


def test_a_record_without_an_origin_is_not_guessed() -> None:
    """A pre-#2969 record has no ``winner_provenance``: nobody calls it a vote."""
    state = _gov_state()
    assert all("vote" not in prompt.lower() for prompt in _prompts(state))
    assert "Vote de la délibération" not in _appendix(state)


def test_a_vote_an_assessment_preceded_is_told_as_a_vote() -> None:
    """The R1077 measured shape: the winner came from the vote (the record's
    provenance says so), and the appendix says so, with the unit's text
    (#2989), and no act does."""
    state = _gov_state(winner_provenance="vote_aggregate")
    appendix = _appendix(state)
    assert "Vote de la délibération" in appendix
    assert "clause opératoire" in appendix
    assert all("vote" not in prompt.lower() for prompt in _prompts(state))
