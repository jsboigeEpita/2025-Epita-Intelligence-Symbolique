# -*- coding: utf-8 -*-
"""#3748 (file #3533, item 118) — le rédacteur ne nie pas ce que le texte
ne dit pas.

Défaut mesuré le 06/12/2026 sur un état enregistré (cycle c23b, 10 documents,
0 appel LLM) : l'Acte II disait que deux gestes rapportés étaient « attribués
à un tiers que le texte ne nomme pas ». Les deux enregistrements portent
``move_author="reported"`` et AUCUN ``move_author_label`` ; le texte, lui,
nomme un tiers. L'affirmation est donc fausse, et elle est vérifiable contre
l'état seul — sans run payé.

La phrase ne vient pas d'un champ : elle vient du RÉDACTEUR. Le prompt de
l'Acte II (et celui de l'Acte III) écrivent « que le texte ne nomme pas » à
partir d'un champ vide. Or un champ vide dit que l'ANALYSE n'a pas établi
l'attribution — il ne dit pas que le texte ne nomme personne. C'est la
négation que #3461 interdit déjà (« le texte ne dit pas X », et ses
variantes) : elle est ici écrite par une autre main, dans deux prompts que la
règle ne lit pas encore.

La réparation est faite là où l'affirmation est née : les trois sites qui
l'écrivent. Le témoin est rouge sur l'arbre d'avant et vert après.

Changement de prompt : la bande de rejouage rougit, et l'enregistrement payant
appartient au coordinateur.

Les textes sont synthétiques : aucun nom de source, aucun contenu de corpus.
"""

from __future__ import annotations

import re
from types import SimpleNamespace

from argumentation_analysis.reporting.restitution.act2_narrative_plugin import (
    build_act2_evidence,
    build_act2_prompt,
)
from argumentation_analysis.reporting.restitution.act3_conclusion_plugin import (
    build_act3_evidence,
    build_act3_prompt,
)

#: La négation que #3461 interdit, et ses variantes : le texte ne dit pas,
#: ne l'énonce pas, ne nomme pas... Sur l'arbre d'avant, l'Acte II et l'Acte
#: III en écrivent une.
NEGATION_ABOUT_THE_TEXT = re.compile(
    r"le texte ne (?:dit|nomme|énonce|précise|mentionne|porte|contient|recense)"
)

#: Un tiers nommé par le texte, absent des enregistrements : la forme exacte du
#: défaut (le texte nomme, les champs ne le disent pas).
_TEXT_NAMING_A_PARTY = (
    "Le ministre des finances l'a affirmé devant l'assemblée, et c'est "
    "précisément ce que le texte reprend à son compte."
)


def _fallacy_record(**overrides):
    record = {
        "type": "Faux dilemme",
        "family": "Présomption",
        "justification": "Le geste décrit est rapporté par le texte.",
        "target_argument_id": "arg_1",
    }
    record.update(overrides)
    return record


def _state(fallacies=None, raw_text="un texte synthétique quelconque"):
    return SimpleNamespace(
        propositional_analysis_results=None,
        fol_analysis_results=None,
        modal_analysis_results=None,
        raw_text=raw_text,
        identified_arguments={
            "arg_1": {"id": "arg_1", "description": "Une position du texte."},
        },
        identified_fallacies=fallacies or {},
    )


def _block(prompt: str, marker: str) -> str:
    start = prompt.find(marker)
    assert start != -1, f"the prompt carries no {marker!r} block"
    return prompt[start:]


class TestTheWriterDoesNotDenyWhatTheTextSays:
    def test_act2_does_not_deny_the_naming_of_the_text(self) -> None:
        """Un champ d'attribution vide ne vaut pas un tiers absent du texte."""
        record = _fallacy_record(move_author="reported")
        state = _state({"f1": record}, raw_text=_TEXT_NAMING_A_PARTY)
        prompt = build_act2_prompt(build_act2_evidence(state))
        block = _block(prompt, "SOPHISMES RAPPORTÉS")
        assert "ne nomme aucun tiers" not in block
        assert "que le texte ne nomme pas" not in block
        assert "l'attribution n'est pas établie" in block

    def test_act3_does_not_deny_the_naming_of_the_text(self) -> None:
        record = _fallacy_record(move_author="reported")
        state = _state({"f1": record}, raw_text=_TEXT_NAMING_A_PARTY)
        prompt = build_act3_prompt(build_act3_evidence(state))
        block = _block(prompt, "SOPHISMES RAPPORTÉS")
        assert "ne nomme aucun tiers" not in block
        assert "que le texte ne nomme pas" not in block
        assert "l'attribution n'est pas établie" in block

    def test_neither_prompt_writes_a_negation_about_the_text(self) -> None:
        """Le census des deux prompts : plus aucune négation sur le texte."""
        record = _fallacy_record(move_author="reported")
        state = _state({"f1": record}, raw_text=_TEXT_NAMING_A_PARTY)
        for prompt in (
            build_act2_prompt(build_act2_evidence(state)),
            build_act3_prompt(build_act3_evidence(state)),
        ):
            found = NEGATION_ABOUT_THE_TEXT.search(prompt)
            assert (
                found is None
            ), f"the prompt denies what the text says: {found.group(0)!r}"


class TestTheNamedPartyIsStillNamed:
    """Le contrôle : la réparation ne fait pas disparaître le tiers nommé."""

    def test_act2_names_the_party_the_record_carries(self) -> None:
        record = _fallacy_record(move_author="reported", move_author_label="l'opposant")
        prompt = build_act2_prompt(build_act2_evidence(_state({"f1": record})))
        block = _block(prompt, "SOPHISMES RAPPORTÉS")
        assert "« l'opposant »" in block
        assert "l'attribution n'est pas établie" not in block

    def test_act3_names_the_party_the_record_carries(self) -> None:
        record = _fallacy_record(move_author="reported", move_author_label="l'opposant")
        prompt = build_act3_prompt(build_act3_evidence(_state({"f1": record})))
        block = _block(prompt, "SOPHISMES RAPPORTÉS")
        assert "« l'opposant »" in block
        assert "l'attribution n'est pas établie" not in block
