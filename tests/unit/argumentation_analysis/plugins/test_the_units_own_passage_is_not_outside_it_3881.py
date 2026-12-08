# -*- coding: utf-8 -*-
"""#3881 — le passage de l'unité n'est pas « en dehors de l'unité ».

Défaut mesuré sur les états enregistrés de cinq cycles (0 appel LLM,
``scripts/panel/document_statement_geometry.py``) : 48 paires (unité,
concession) où la concession est **strictement contenue** dans l'étendue de
l'unité, plus 1 paire qui la chevauche en partie ; 44 unités, dans 8 des 10
documents du panneau. ``document_statements_for_unit`` les portait sous
``relation="overlap"``, et le lecteur du bloc — qui ne lit pas ``relation`` —
les rendait sous l'en-tête « THE DOCUMENT ITSELF SAYS, about this claim
(verbatim, from outside the unit above) », en armant l'instruction de
prudence de #3416 sur des mots que la descente lit déjà comme le passage de
l'unité. Le prompt affirmait sur le texte une place que les décalages du
texte démentent (la classe de #3741 et #3748).

**Décision (a), prise sur la mesure et écrite dans le commentaire ``State``
du 08/12/2026** : une concession dont l'étendue est entièrement à l'intérieur
de celle de l'unité n'est jamais une déclaration SUR l'unité. C'est la même
règle que l'identité (#3875), un cran plus large : l'identité est le cas où
les deux étendues coïncident, le containment strict est le cas où l'une
contient l'autre.

Ce que (a) ne change pas, et qui est épinglé ici : la concession
**adjacente** (le cas de #3416), la concession qui **contient** l'unité (la
phrase dont le fragment a été coupé, #3741) et le chevauchement **partiel**
(qui déborde l'unité) gardent leur lecture d'avant.

Ce que (a) ne perd pas : sur les 34 lectures à concession contenue que les
états portent, les mots sont déjà dans le texte de l'unité pour 30, le cadre
(#3428) les donne pour 3 ; **1** lecture les perdrait (une unité paraphrase
sans citation source) — écart de provenance, pas de cette règle.

Le lecteur du signal ne protège de rien (il rend toute citation qu'on lui
tend, et ne lit pas ``relation``, mesuré dans #3875) : l'exclusion vit dans
le producteur ``document_statements_for_unit``.

Témoin né-rouge sur l'arbre d'avant, vert après. Texte synthétique,
identifiants opaques. Déterministe : pas de JVM, pas de LLM, pas de réseau.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any, Dict, List

import pytest

from argumentation_analysis.agents.core.reading.first_reading import (
    document_frame_for_unit,
    document_statements_for_unit,
)
from argumentation_analysis.plugins.fallacy_workflow_plugin import (
    _document_statement_block,
    _document_statement_lines,
)

# --- fixtures (texte inventé) ------------------------------------------------

_LEAD = "Le rapport est déposé depuis un mois."
#: la concession enregistrée par la première lecture, DANS le passage de l'unité
_CONCESSION = "J'admets que la mesure n'a pas été évaluée sur ce point."
_UNIT_PASSAGE = " ".join((_LEAD, _CONCESSION))
#: la concession que le locuteur fait ensuite, hors de l'unité
_AFTER = "Nous concédons toutefois que le calendrier était trop serré."
_TAIL = "La discussion continue sur le financement."
RAW = " ".join((_UNIT_PASSAGE, _AFTER, _TAIL))

UNIT_OFFSET = 0
UNIT_END = len(_UNIT_PASSAGE)
CONCESSION_OFFSET = RAW.index(_CONCESSION)

_QUOTED_ENTRY: Dict[str, Any] = {"offset": UNIT_OFFSET, "source_quote": _UNIT_PASSAGE}
#: la paraphrase que lit la descente : d'autres mots, le même passage
UNIT_TEXT = "le rapport est déposé et le locuteur reconnaît une limite"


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


def _carried(state: Any, entry: Any, unit_text: str = UNIT_TEXT) -> List[Any]:
    return [
        (s["relation"], s["quote"])
        for s in document_statements_for_unit(state, entry, unit_text)
    ]


# --- DoD (a) : la concession contenue dans l'unité n'est pas portée -----------


class TestAConcessionInsideTheUnitIsNotCarried:
    def test_the_contained_concession_is_not_carried(self) -> None:
        """L'étendue de la concession est entièrement dans celle de l'unité :
        ni la phrase, ni son en-tête « from outside the unit above »."""
        state = _state([_move(_CONCESSION, CONCESSION_OFFSET)])
        assert document_statements_for_unit(state, _QUOTED_ENTRY, UNIT_TEXT) == []

    def test_a_quoteless_unit_excludes_it_the_same_way(self) -> None:
        """Sans citation source, le texte EST le passage (``unit_extent``),
        et la règle lit la même géométrie."""
        state = _state([_move(_CONCESSION, CONCESSION_OFFSET)])
        assert _carried(state, {"offset": UNIT_OFFSET}, _UNIT_PASSAGE) == []

    @pytest.mark.parametrize(
        "quote, offset",
        [
            (_UNIT_PASSAGE, UNIT_OFFSET),  # l'identité, exclue par #3875
            (_LEAD, UNIT_OFFSET),  # même début, s'arrête avant la fin
            (_CONCESSION, CONCESSION_OFFSET),  # même fin, commence après
            (" ".join((_LEAD, _CONCESSION[:-1])), UNIT_OFFSET),  # un caractère de moins
        ],
    )
    def test_every_extent_inside_the_units_is_the_units_own(
        self, quote: str, offset: int
    ) -> None:
        """Contrôle des bornes : tout ce qui tient dans le passage de l'unité
        en est un morceau — l'identité, et les containments stricts des deux
        côtés."""
        state = _state([_move(quote, offset)])
        assert _carried(state, _QUOTED_ENTRY) == []

    def test_a_contained_concession_beside_an_adjacent_one_keeps_the_adjacent(
        self,
    ) -> None:
        """La décision ne retire pas la vraie concession qui suit : seule la
        paire contenue disparaît."""
        state = _state(
            [
                _move(_CONCESSION, CONCESSION_OFFSET),
                _move(_AFTER, RAW.index(_AFTER)),
            ]
        )
        assert _carried(state, _QUOTED_ENTRY) == [("adjacent", _AFTER)]


# --- DoD (c) : l'adjacente, la contenante et la partielle gardent leur lecture


class TestTheOtherGeometriesKeepTheirReading:
    def test_a_real_adjacent_concession_is_still_carried(self) -> None:
        """DoD (b) : le cas de #3416, intact."""
        state = _state([_move(_AFTER, RAW.index(_AFTER))])
        assert _carried(state, _QUOTED_ENTRY) == [("adjacent", _AFTER)]

    def test_a_concession_containing_the_unit_is_carried(self) -> None:
        """La phrase dont le fragment a été coupé est le document qui parle —
        #3416, intact."""
        fragment = "la mesure n'a pas été évaluée"
        entry = {"offset": RAW.index(fragment), "source_quote": fragment}
        state = _state([_move(_CONCESSION, CONCESSION_OFFSET)])
        assert _carried(state, entry, "une reformulation du fragment") == [
            ("overlap", _CONCESSION)
        ]

    def test_a_crossing_concession_is_carried(self) -> None:
        """Chevauchement partiel : elle commence dans le passage et le
        dépasse — ni identité ni containment, elle garde sa lecture."""
        raw = (
            "Le rapport est déposé. "
            "J'admets que la mesure n'a pas été évaluée, nous le concédons ici. "
            "La discussion continue."
        )
        passage = "J'admets que la mesure n'a pas été évaluée, nous"
        crossing = "nous le concédons ici."
        entry = {"offset": raw.index(passage), "source_quote": passage}
        state = _state([_move(crossing, raw.index(crossing))], raw_text=raw)
        assert _carried(state, entry) == [("overlap", crossing)]

    @pytest.mark.parametrize(
        "quote, offset",
        [
            (_CONCESSION + " ", CONCESSION_OFFSET),  # déborde d'un caractère
            (_UNIT_PASSAGE + "x", UNIT_OFFSET),  # le passage et un caractère de plus
        ],
    )
    def test_one_character_past_the_units_end_is_not_contained(
        self, quote: str, offset: int
    ) -> None:
        """La règle est la géométrie, pas l'à-peu-près : un move qui déborde
        d'un caractère n'est plus contenu et reste porté."""
        state = _state([_move(quote, offset)])
        assert [relation for relation, _ in _carried(state, _QUOTED_ENTRY)] == [
            "overlap"
        ]


# --- ce que (a) ne retire pas au lecteur --------------------------------------


class TestNothingIsLost:
    def test_the_frame_already_hands_the_passage_over(self) -> None:
        """Le cadre (#3428) remet le passage de l'unité, verbatim, sous sa
        vraie étiquette : la concession contenue y est déjà."""
        frame = document_frame_for_unit(
            _state([]),
            unit_text=UNIT_TEXT,
            offset=UNIT_OFFSET,
            source_quote=_UNIT_PASSAGE,
        )
        assert frame["source_quote"] == _UNIT_PASSAGE
        assert _CONCESSION in frame["source_quote"]

    def test_the_prompt_no_longer_arms_the_caution_on_the_units_own_words(
        self,
    ) -> None:
        """Ce que voit la descente après la règle : ni bloc, ni instruction de
        prudence — le prompt d'avant #3416 pour cette unité."""
        state = _state([_move(_CONCESSION, CONCESSION_OFFSET)])
        statements = document_statements_for_unit(state, _QUOTED_ENTRY, UNIT_TEXT)
        lines = _document_statement_lines(statements)
        assert lines == []
        assert _document_statement_block(lines) == ""

    def test_the_reader_is_unchanged_and_still_reads_no_relation(self) -> None:
        """Contrôle : l'exclusion est dans le producteur. Une citation qu'on
        lui tend encore sort sous l'en-tête d'avant — c'est pourquoi la règle
        ne peut pas vivre dans le lecteur."""
        lines = _document_statement_lines(
            [
                {
                    "source": "first_reading_concession",
                    "relation": "contained",
                    "quote": _CONCESSION,
                }
            ]
        )
        assert lines == [_CONCESSION]
        assert "from outside the unit above" in _document_statement_block(lines)


# --- la géométrie et le producteur lisent une seule règle ---------------------


class TestTheProducerFollowsTheGeometry:
    @pytest.mark.parametrize("length", [10, 21, 40, 55, 120])
    @pytest.mark.parametrize("offset", range(0, 160, 7))
    def test_an_extent_inside_the_units_is_never_carried(
        self, offset: int, length: int
    ) -> None:
        """Sur une grille : toute paire dont l'étendue tient dans celle de
        l'unité ``(UNIT_OFFSET, UNIT_END)`` donne une liste vide ; une paire
        qui la traverse garde ``overlap`` ; une paire qui commence après elle
        garde ``adjacent`` (dans la fenêtre des 400 caractères)."""
        raw = "z" * (UNIT_END + 500)
        entry = {"offset": UNIT_OFFSET, "source_quote": raw[:UNIT_END]}
        state = _state([_move("z" * length, offset)], raw_text=raw)
        relations = [relation for relation, _ in _carried(state, entry, raw[:UNIT_END])]
        if offset + length <= UNIT_END:
            assert relations == []
        elif offset < UNIT_END:
            assert relations == ["overlap"]
        else:
            assert relations == ["adjacent"]
