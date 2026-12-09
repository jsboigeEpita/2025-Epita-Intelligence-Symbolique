# -*- coding: utf-8 -*-
"""#3875 — une unité n'est pas une déclaration sur elle-même.

Défaut mesuré le 06/12/2026 sur les états enregistrés de cinq cycles
(50 états, 0 appel LLM) : ``document_statements_for_unit`` n'a aucune
exclusion d'identité. Un move de concession dont l'étendue EST celle de
l'unité lui est rendu comme « le document dit, en dehors de l'unité », en
citant le passage de l'unité elle-même — **12 paires sur 4 documents**
(c21, c23a, c23b ; 10 unités n'avaient que cette déclaration-là). Le bloc
armait en plus l'instruction de prudence de #3416 (« l'attribution est
réfutée ») sur les mots mêmes de l'unité.

Ce que fait cette PR : un move dont l'étendue coïncide avec celle de
l'unité (``unit_extent``) n'est jamais une déclaration SUR l'unité. Rien
n'est perdu : le cadre (#3428) remet déjà ce passage à la descente, sous
sa vraie étiquette (« the unit restates them »).

Les autres géométries sont **décidées explicitement** et épinglées ici,
mesure à l'appui (50 états) :

* concession qui **contient** l'unité (1 paire) : portée — c'est la phrase
  dont le fragment a été coupé, le défaut même de #3416 ;
* concession **contenue** dans l'unité (48 paires) : exclue depuis **#3881**
  (la même règle, un cran plus large — la décision est écrite sur cette
  issue, avec sa mesure) ;
* chevauchement **partiel** (1 paire) : porté, inchangé ;
* concession **adjacente** (72 paires) : portée, c'est le cas de #3416.

Le lecteur du signal ne protège de rien (il rend toute citation qu'on lui
tend, et ne lit pas ``relation``) : l'exclusion vit donc dans le
producteur. Le témoin est rouge sur l'arbre d'avant, vert après.

Confidentialité : texte synthétique, identifiants opaques. Déterministe :
pas de JVM, pas de LLM, pas de réseau.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any, Dict, List

import pytest

from argumentation_analysis.agents.core.reading.first_reading import (
    document_frame_for_unit,
    document_statements_for_unit,
)
from argumentation_analysis.orchestration.selection import (
    anchored_units_for_named_moves,
    merged_population_units,
)
from argumentation_analysis.plugins.fallacy_workflow_plugin import (
    _document_statement_block,
    _document_statement_lines,
)

# --- fixtures (texte inventé) ------------------------------------------------

_SENTENCE_1 = "Le rapport est déposé depuis un mois."
#: le passage de l'unité : une concession enregistrée par la première lecture
_UNIT_QUOTE = "J'admets que la mesure n'a pas été évaluée sur ce point."
_SENTENCE_3 = "Nous concédons toutefois que le calendrier était trop serré."
_SENTENCE_4 = "La discussion continue sur le financement."
RAW = " ".join((_SENTENCE_1, _UNIT_QUOTE, _SENTENCE_3, _SENTENCE_4))
UNIT_OFFSET = RAW.index(_UNIT_QUOTE)
#: la paraphrase que lit la descente : d'autres mots, la même thèse
UNIT_TEXT = "le locuteur reconnaît que l'évaluation fait défaut"

_QUOTED_ENTRY: Dict[str, Any] = {"offset": UNIT_OFFSET, "source_quote": _UNIT_QUOTE}


def _move(quote: str, offset: int, kind: str = "concession") -> Dict[str, Any]:
    return {
        "kind": kind,
        "reading": "le locuteur concède une limite",
        "quote": quote,
        "offset": offset,
        "basis": "first_reading",
    }


def _state(moves: List[Dict[str, Any]], raw_text: str = RAW) -> SimpleNamespace:
    return SimpleNamespace(
        defining_moves={"status": "completed", "moves": list(moves)},
        raw_text=raw_text,
    )


def _carried(state: Any, entry: Any, unit_text: str) -> List[Any]:
    return [
        (s["relation"], s["quote"])
        for s in document_statements_for_unit(state, entry, unit_text)
    ]


# --- DoD (a) : l'identité n'est pas une déclaration sur l'unité ----------------


class TestAUnitIsNotAStatementAboutItself:
    def test_the_units_own_passage_is_not_carried(self) -> None:
        """L'étendue du move EST celle de l'unité : rien n'est porté."""
        state = _state([_move(_UNIT_QUOTE, UNIT_OFFSET)])
        assert (
            document_statements_for_unit(state, _QUOTED_ENTRY, unit_text=UNIT_TEXT)
            == []
        )

    def test_a_quoteless_unit_is_not_a_statement_about_itself_either(self) -> None:
        """Sans citation source, le texte EST le passage : même règle."""
        state = _state([_move(_UNIT_QUOTE, UNIT_OFFSET)])
        entry = {"offset": UNIT_OFFSET}
        assert document_statements_for_unit(state, entry, unit_text=_UNIT_QUOTE) == []

    def test_an_anchored_unit_built_from_a_concession_receives_nothing(self) -> None:
        """Le chemin des unités d'ancrage : l'unité que la première lecture
        fournit depuis un move de concession ne se cite pas elle-même, sous
        la forme d'entrée du lecteur comme sous celle du producteur."""
        far = _SENTENCE_1
        state = SimpleNamespace(
            defining_moves={
                "status": "completed",
                "moves": [_move(_UNIT_QUOTE, UNIT_OFFSET)],
            },
            raw_text=RAW,
            identified_arguments={"arg_1": far},
            argument_provenance={"arg_1": {"offset": 0, "source_quote": far}},
        )
        anchored = anchored_units_for_named_moves(state, merged_population_units(state))
        # le contrôle du fixture : l'unité d'ancrage existe bien, et elle
        # vient du move de concession
        assert [u.unit_id for u in anchored] == ["reading_0"]
        assert anchored[0].offset == UNIT_OFFSET
        assert anchored[0].source_quote == _UNIT_QUOTE
        assert (
            document_statements_for_unit(state, anchored[0], unit_text=anchored[0].text)
            == []
        )
        assert (
            document_statements_for_unit(
                state,
                {
                    "offset": anchored[0].offset,
                    "source_quote": anchored[0].source_quote,
                },
                unit_text=anchored[0].text,
            )
            == []
        )

    def test_the_frame_already_hands_over_that_passage(self) -> None:
        """Contrôle : l'exclusion ne perd rien — le cadre (#3428) remet le
        passage verbatim à la descente, sous sa vraie étiquette."""
        frame = document_frame_for_unit(
            _state([]),
            unit_text=UNIT_TEXT,
            offset=UNIT_OFFSET,
            source_quote=_UNIT_QUOTE,
        )
        assert frame["source_quote"] == _UNIT_QUOTE


# --- DoD (b) + les géométries décidées ----------------------------------------


class TestTheOtherGeometriesKeepTheirStatement:
    def test_a_real_adjacent_concession_is_still_carried(self) -> None:
        """DoD (b) : la concession que le locuteur fait ensuite reste rendue,
        seule."""
        state = _state(
            [
                _move(_UNIT_QUOTE, UNIT_OFFSET),
                _move(_SENTENCE_3, RAW.index(_SENTENCE_3)),
            ]
        )
        assert _carried(state, _QUOTED_ENTRY, UNIT_TEXT) == [("adjacent", _SENTENCE_3)]

    def test_a_concession_containing_the_unit_is_carried(self) -> None:
        """Décision : la phrase dont le fragment a été coupé est le document
        qui parle — le défaut même de #3416."""
        fragment = "la mesure n'a pas été évaluée"
        entry = {"offset": RAW.index(fragment), "source_quote": fragment}
        state = _state([_move(_UNIT_QUOTE, UNIT_OFFSET)])
        assert _carried(state, entry, unit_text="une reformulation du fragment") == [
            ("overlap", _UNIT_QUOTE)
        ]

    def test_a_concession_inside_the_unit_is_not_carried_3881(self) -> None:
        """Décision de #3881 (a), prise sur la mesure du 08/12 : une
        concession contenue dans le passage de l'unité n'est pas une
        déclaration SUR l'unité — elle en est un morceau. Ce témoin épinglait
        l'inverse jusqu'à cette décision ; le renversement est le fait de
        #3881, pas un effet de bord."""
        passage = " ".join((_UNIT_QUOTE, _SENTENCE_3))
        entry = {"offset": UNIT_OFFSET, "source_quote": passage}
        state = _state([_move(_SENTENCE_3, RAW.index(_SENTENCE_3))])
        assert _carried(state, entry, unit_text=UNIT_TEXT) == []

    def test_a_crossing_concession_is_carried(self) -> None:
        """Chevauchement partiel : la concession commence dans le passage de
        l'unité et le dépasse — ni containment ni identité."""
        raw = (
            "Le rapport est déposé. "
            "J'admets que la mesure n'a pas été évaluée, nous le concédons ici. "
            "La discussion continue."
        )
        passage = "J'admets que la mesure n'a pas été évaluée, nous"
        crossing = "nous le concédons ici."
        entry = {"offset": raw.index(passage), "source_quote": passage}
        state = _state([_move(crossing, raw.index(crossing))], raw_text=raw)
        assert _carried(state, entry, UNIT_TEXT) == [("overlap", crossing)]

    @pytest.mark.parametrize("shift", ["one_char_longer", "one_char_earlier"])
    def test_near_identity_from_outside_is_not_identity(self, shift: str) -> None:
        """La règle est la coïncidence EXACTE : un move qui déborde d'un
        caractère n'est pas l'unité, et il reste porté — il *traverse* alors
        le passage au lieu d'y tenir (le containment est #3881)."""
        if shift == "one_char_longer":
            quote, offset = _UNIT_QUOTE + " ", UNIT_OFFSET
        else:
            quote, offset = " " + _UNIT_QUOTE, UNIT_OFFSET - 1
        state = _state([_move(quote, offset)])
        assert [
            relation for relation, _ in _carried(state, _QUOTED_ENTRY, UNIT_TEXT)
        ] == ["overlap"]

    def test_a_near_identity_from_inside_is_excluded_by_containment(self) -> None:
        """Un caractère de moins, décalé d'un : ce n'est plus l'identité, mais
        c'est encore contenu dans le passage de l'unité — exclu depuis #3881,
        pour la raison de #3881."""
        state = _state([_move(_UNIT_QUOTE[1:], UNIT_OFFSET + 1)])
        assert _carried(state, _QUOTED_ENTRY, UNIT_TEXT) == []


# --- le lecteur du signal, mesuré ---------------------------------------------


class TestTheReaderIsNoGuard:
    @pytest.mark.parametrize("relation", ["overlap", "adjacent", "same_extent", ""])
    def test_the_reader_renders_any_quote_it_is_handed(self, relation: str) -> None:
        """Le lecteur ne lit pas ``relation`` : ré-étiqueter le move
        (« same_extent ») le rendrait toujours « from outside the unit ».
        L'exclusion vit donc dans le producteur, pas dans l'étiquette."""
        lines = _document_statement_lines(
            [
                {
                    "source": "first_reading_concession",
                    "relation": relation,
                    "quote": _UNIT_QUOTE,
                }
            ]
        )
        assert lines == [_UNIT_QUOTE]
        assert "from outside the unit above" in _document_statement_block(lines)

    def test_the_reader_carries_nothing_from_an_empty_list(self) -> None:
        """Ce que voient les 10 unités qui n'avaient qu'elles-mêmes : ni
        bloc, ni instruction de prudence — le prompt d'avant #3416."""
        assert _document_statement_lines([]) == []
        assert _document_statement_block([]) == ""
