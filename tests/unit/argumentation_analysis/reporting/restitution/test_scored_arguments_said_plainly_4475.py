"""#4475 — what the reader is told of the scored arguments, and of no other.

The third act closed on « Le discours tient sur faible redondance (8/8 arguments
évalués — barre : 3/4 des arguments évalués, 106 unités) ». The quality pass had
scored 8 arguments of 106: the sentence said of the whole speech what had been
measured on a few of its arguments, and said it in the words of the pipeline.
On a short document it said « exhaustivité (1/1 …) », one argument being long
enough to be measured.

The passage now gives its base first and speaks of the scored arguments alone.
The figures stay, all three: how many hold, out of how many measured, out of how
many found.

Everything is read at the end of the real act: real state, real evidence, real
assembly, a stub in place of the writer. Every sentence is invented.
"""

from __future__ import annotations

import asyncio

import pytest

from argumentation_analysis.agents.core.quality.quality_evaluator import VERTUES
from argumentation_analysis.core.shared_state import UnifiedAnalysisState
from argumentation_analysis.reporting.restitution.act3_conclusion_plugin import (
    build_act3_conclusion,
    build_act3_evidence,
    build_act3_prompt,
)
from argumentation_analysis.reporting.restitution.virtue_labels import (
    VIRTUE_DISPLAY_FR,
    VIRTUE_SAID_OF_ARGUMENTS_FR,
)

HEADING = "**Qualité des arguments notés**"
WOVEN = (
    "### Ce que le texte défend\n\n"
    "Le maire veut reconstruire le pont avant l'hiver.\n\n"
    "### Comment se faire son avis\n\n"
    "Le lecteur demandera le devis et le calendrier des travaux."
)


def _state(found: int, scores: dict) -> UnifiedAnalysisState:
    """``found`` arguments; ``scores[i]`` is what the quality pass gave the i-th."""
    state = UnifiedAnalysisState("Le pont doit être refait. " * 400)
    for i in range(1, found + 1):
        state.add_argument(f"Le pont numéro {i} doit être refait avant l'hiver.")
    state.argument_quality_scores = {
        f"arg_{i}": {"scores": row} for i, row in scores.items()
    }
    return state


def _last_passage(state: UnifiedAnalysisState) -> str:
    """The passage as the reader gets it, or ``""`` when none is printed."""

    async def writer(_prompt: str) -> str:
        return WOVEN

    act = asyncio.run(build_act3_conclusion(state, llm_callable=writer))
    assert "Le lecteur demandera le devis" in act.narrative  # the act was written
    if HEADING not in act.narrative:
        return ""
    return act.narrative.split(HEADING + "\n", 1)[1].split("\n\n", 1)[0]


def test_a_few_scored_arguments_are_not_the_speech():
    """8 of 40: the base first, and the sentence says it stops there."""
    rows = {i: {"clarte": 1.0 if i < 8 else 0.2} for i in range(1, 9)}
    assert _last_passage(_state(40, rows)) == (
        "Seuls 8 des 40 arguments relevés ont été notés, et ce qui suit ne vaut "
        "que pour eux : 7 sur 8 sont clairs."
    )


def test_most_arguments_scored():
    rows = {i: {"clarte": 1.0, "redondance_faible": 1.0} for i in range(1, 7)}
    assert _last_passage(_state(8, rows)) == (
        "6 des 8 arguments relevés ont été notés : 6 sur 6 sont clairs et se "
        "répètent peu."
    )


def test_all_arguments_scored():
    rows = {i: {"pertinence": 1.0} for i in range(1, 4)}
    assert _last_passage(_state(3, rows)) == (
        "Les 3 arguments relevés ont tous été notés : 3 sur 3 restent dans leur "
        "sujet."
    )


def test_a_virtue_measured_on_one_argument_is_not_told():
    """Four scored, one long enough for « exhaustivité »: 1 of 1 is no finding."""
    rows = {i: {"clarte": 0.2} for i in range(1, 5)}
    rows[1]["exhaustivite"] = 1.0
    state = _state(4, rows)
    # Control: the strength exists and passes the bar, the writer is handed it.
    assert "exhaustivité (1/1" in build_act3_prompt(build_act3_evidence(state))
    assert _last_passage(state) == ""


def test_a_virtue_measured_on_a_part_says_which_part():
    """Seven scored, six of them carry the virtue: both figures are given."""
    rows = {i: {"clarte": 0.2} for i in range(1, 8)}
    for i in range(1, 7):
        rows[i]["redondance_faible"] = 1.0 if i < 6 else 0.2
    assert _last_passage(_state(16, rows)) == (
        "Seuls 7 des 16 arguments relevés ont été notés, et ce qui suit ne vaut "
        "que pour eux : 5 sur les 6 où cela se mesure se répètent peu."
    )


def test_nothing_passes_nothing_is_printed():
    rows = {i: {"clarte": 1.0 if i < 3 else 0.2} for i in range(1, 9)}
    assert _last_passage(_state(8, rows)) == ""


@pytest.mark.parametrize("virtue", sorted(VERTUES))
def test_each_virtue_is_said_in_plain_words(virtue):
    """A verb a reader knows: neither the identifier nor the pipeline's words."""
    passage = _last_passage(_state(40, {i: {virtue: 1.0} for i in range(1, 9)}))
    assert passage.endswith(f": 8 sur 8 {VIRTUE_SAID_OF_ARGUMENTS_FR[virtue]}.")
    for word in ("Le discours", "barre", "unités", "évalué", virtue + " "):
        assert word not in passage, passage


def test_both_tables_name_the_same_virtues():
    assert set(VIRTUE_SAID_OF_ARGUMENTS_FR) == set(VIRTUE_DISPLAY_FR) == set(VERTUES)
