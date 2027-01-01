"""#4414 — a sentence handed to a writer keeps its quotations whole.

Measured on the ten recorded states of c30, without a model: the five Dung
statements of the first rank reached the Act II writer with a broken
quotation, three of them without the second of the « deux passages » they
announce. The conclusion's ranking then cut the same sentences again at 160
characters, and the surplus block copied the heads of 23 structured relations
that the same prompt prints whole one section above.

The passages below are long on purpose: with short ones both caps were
invisible, and the earlier witnesses were green on the defect.

Synthetic text only (privacy HARD): no corpus token, no LLM, no JVM.
"""

from __future__ import annotations

from dataclasses import replace
from types import SimpleNamespace

import pytest

from argumentation_analysis.reporting.restitution import conclusion_salience as cs
from argumentation_analysis.reporting.restitution import specialist_roles as sr
from argumentation_analysis.reporting.restitution.act3_conclusion_plugin import (
    StructuredArgFinding,
    build_act3_evidence,
    build_act3_prompt,
)

#: A sentence end early in the passage: the old cut stopped there, inside the
#: quotation, and dropped everything that followed.
_EARLY_STOP = (
    "Le conseil a voté la mesure avant la fin de la séance du matin. Il a "
    "ensuite refusé de publier le compte rendu que trois membres demandaient, "
    "sans donner la moindre raison à ceux qui attendaient dans le couloir"
)
#: No sentence end at all: the old cut stopped at 240 characters, mid-sentence.
_NO_STOP = (
    "aucun membre du conseil n'a jamais refusé de publier quoi que ce soit et "
    "le registre des séances reste ouvert à toute personne qui en fait la "
    "demande au secrétariat pendant les heures habituelles d'ouverture"
)


def _state(target: str, attacker: str) -> SimpleNamespace:
    return SimpleNamespace(
        identified_arguments={"arg_1": attacker, "arg_9": target},
        raw_text=f"{target}. {attacker}.",
        argument_provenance={
            "arg_1": {"source_quote": attacker},
            "arg_9": {"source_quote": target},
        },
        identified_fallacies={},
        argument_quality_scores={},
        counter_arguments=[],
        jtms_beliefs={},
        dung_frameworks={
            "fw": {
                "name": "verification_grounded",
                "arguments": ["arg_1", "arg_9"],
                "attacks": [["arg_1", "arg_9"]],
                "extensions": {"all_members": ["arg_1"]},
            }
        },
        propositional_analysis_results=[],
        fol_analysis_results=[],
        modal_analysis_results=[],
        workflow_results={},
    )


_PAIRS = [
    pytest.param(_EARLY_STOP, _NO_STOP, id="a sentence end inside the first passage"),
    pytest.param(_NO_STOP, _EARLY_STOP, id="a sentence end inside the second passage"),
    pytest.param(_NO_STOP, _NO_STOP[::-1], id="no sentence end at all"),
]


def _decisive(state: SimpleNamespace) -> str:
    (statement,) = [
        r.statement
        for r in sr.classify_specialist_roles(state)
        if r.role == sr.ROLE_DECISIF
    ]
    return statement


@pytest.mark.parametrize("target, attacker", _PAIRS)
def test_the_two_passages_it_announces_are_both_there(target, attacker):
    statement = _decisive(_state(target, attacker))
    assert "ces deux passages" in statement
    assert statement.count("«") == statement.count("»") == 2
    assert f"« {target[:40]}" in statement
    assert f"« {attacker[:40]}" in statement
    assert statement.endswith("».")
    assert len(statement) <= sr._STATEMENT_CAP


@pytest.mark.parametrize("target, attacker", _PAIRS)
def test_the_ranking_carries_the_sentence_as_it_was_written(target, attacker):
    state = _state(target, attacker)
    salience = cs.assess_conclusion_salience(state)
    assert [i.statement for i in salience.ranked] == [_decisive(state)]
    assert [s.statement for s in salience.surplus.established] == [_decisive(state)]


def test_the_note_on_the_vote_follows_the_whole_sentence():
    """The note used to take its room from the sentence it annotates: on c30
    one first rank read « Graphe de Dung : l'anal […] »."""
    state = _state(_EARLY_STOP, _NO_STOP)
    verdict = SimpleNamespace(
        winner="arg_9", winner_provenance="vote_aggregate", method_provenance=None
    )
    (item,) = cs.assess_conclusion_salience(state, governance_verdict=verdict).ranked
    assert item.statement == _decisive(state) + cs.PREFERENCE_SUFFIX


_LABEL = "les relations de soutien"
_RELATION = (
    "Deux passages reposent sur la même séance du conseil et se soutiennent "
    f"l'un l'autre : « {_EARLY_STOP} » appuie « {_NO_STOP} »"
)


def _prompt(findings) -> str:
    state = _state(_EARLY_STOP, _NO_STOP)
    evidence = build_act3_evidence(state)
    return build_act3_prompt(
        replace(
            evidence,
            structured_findings=list(findings),
            salience=cs.assess_conclusion_salience(state, structured_findings=findings),
        )
    )


def _established(prompt: str) -> list:
    """The lines of the « ÉTABLI » list, as the writer reads them."""
    block = prompt.split("  ÉTABLI (ce qu'une lecture simple ne peut pas produire) :\n")
    assert len(block) == 2
    return block[1].split("  PUREMENT PROCÉDURAL")[0].strip("\n").split("\n")


def test_each_fact_is_told_once_and_whole():
    finding = StructuredArgFinding(
        capability="bipolar_argumentation", label=_LABEL, statement=_RELATION
    )
    prompt = _prompt([finding])
    assert prompt.count(_RELATION) == 1
    assert prompt.count(_decisive(_state(_EARLY_STOP, _NO_STOP))) == 1
    assert prompt.count(_RELATION[:60]) == 1, "no head of the relation is copied"


def test_the_surplus_block_says_which_facts_count_and_where_they_are():
    finding = StructuredArgFinding(
        capability="bipolar_argumentation", label=_LABEL, statement=_RELATION
    )
    prompt = _prompt([finding])
    decisive, relations = _established(prompt)
    assert "HIÉRARCHIE DU VERDICT" in decisive
    assert "CE QUE LES CADRES STRUCTURÉS ÉTABLISSENT" in relations
    assert _LABEL in relations
    # The two blocks it points at are printed, before it.
    surplus = prompt.index("[SURPLUS MULTI-AGENTS")
    assert prompt.index("[HIÉRARCHIE DU VERDICT") < surplus
    assert prompt.index("[CE QUE LES CADRES STRUCTURÉS ÉTABLISSENT]") < surplus
    assert f"  - {_LABEL} : {_RELATION}" in prompt


def test_a_block_without_a_relation_does_not_point_at_one():
    """Counter-test: the line on the structured relations is there because a
    relation is, not because the block exists."""
    (decisive,) = _established(_prompt([]))
    assert "HIÉRARCHIE DU VERDICT" in decisive
