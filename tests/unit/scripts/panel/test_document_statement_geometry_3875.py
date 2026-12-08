# -*- coding: utf-8 -*-
"""#3875 — la géométrie dit ce que le code porte, et le recensement le prouve.

``scripts/panel/document_statement_geometry.py`` est l'instrument que la PR
de #3875 cite (« the code and the geometry agree »). Ces témoins épinglent
les règles de lecture qu'une édition ultérieure ne doit pas déplacer en
silence :

* ``geometry()`` — les cinq classes et leurs bornes (la fenêtre de 400
  caractères, la coïncidence EXACTE qui fait une identité) ;
* ``geometry()`` **est** la règle du producteur : sur une grille de paires,
  « non portée » ou « identité » d'un côté, liste vide de l'autre ;
* ``census_directory()`` — des états synthétiques : ce qui est compté sur le
  chemin ordinaire et sur le chemin des unités d'ancrage, et rien d'autre ;
* ``main()`` — un répertoire qui n'est pas un répertoire d'états n'est pas
  une mesure : sortie 2, jamais un « zéro » (mesuré sur ce siège : un
  répertoire de cycle remis à la place de son ``states/`` lisait les tables
  du cycle, ne trouvait aucune unité positionnée et imprimait des zéros).

Le témoin est rouge sur l'arbre d'avant la réparation de #3875 : la géométrie
y laisse moins de paires que le code n'en porte.

Texte synthétique, identifiants opaques. Déterministe : pas de JVM, pas de
LLM, pas de réseau, pas de corpus.
"""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, Optional, Tuple

import pytest

from argumentation_analysis.agents.core.reading.first_reading import (
    DOCUMENT_STATEMENT_AFTER_UNIT,
    document_statements_for_unit,
)
from scripts.panel.document_statement_geometry import (
    CLASSES,
    EXCLUDED,
    agreement,
    census_directory,
    directory_lines,
    geometry,
    main,
    summary_lines,
)

# --- fixtures (texte inventé) ------------------------------------------------

_SENTENCE_1 = "Le rapport est déposé depuis un mois."
_UNIT_QUOTE = "J'admets que la mesure n'a pas été évaluée sur ce point."
_SENTENCE_3 = "Nous concédons toutefois que le calendrier était trop serré."
_SENTENCE_4 = "La discussion continue sur le financement."
RAW = " ".join((_SENTENCE_1, _UNIT_QUOTE, _SENTENCE_3, _SENTENCE_4))
UNIT_OFFSET = RAW.index(_UNIT_QUOTE)


def _move(quote: str, offset: int, kind: str = "concession") -> Dict[str, Any]:
    return {
        "kind": kind,
        "reading": "le locuteur concède une limite",
        "quote": quote,
        "offset": offset,
    }


def _state(moves: Any, argument: str, provenance: Dict[str, Any]) -> Dict[str, Any]:
    """Un état tel que le recensement le lit : une unité ordinaire
    (`arg_1`), placée par sa provenance, et les moves de la première lecture."""
    return {
        "defining_moves": {"status": "completed", "moves": list(moves)},
        "raw_text": RAW,
        "identified_arguments": {"arg_1": argument},
        "argument_provenance": {"arg_1": provenance},
    }


#: l'unité ordinaire EST la concession enregistrée (identité), et une vraie
#: concession la suit — celle-ci fournit une unité d'ancrage ; le move
#: d'identité, lui, est recouvert par l'unité et n'en fournit pas.
_STATE_IDENTITY = _state(
    [_move(_UNIT_QUOTE, UNIT_OFFSET), _move(_SENTENCE_3, RAW.index(_SENTENCE_3))],
    _UNIT_QUOTE,
    {"offset": UNIT_OFFSET, "source_quote": _UNIT_QUOTE, "producer": "llm_extract"},
)
#: l'unité ordinaire est la première phrase ; la concession enregistrée, qu'aucune
#: unité ne recouvre, fournit une unité d'ancrage construite depuis elle.
_STATE_ANCHORED = _state(
    [_move(_UNIT_QUOTE, UNIT_OFFSET)],
    _SENTENCE_1,
    {"offset": 0, "source_quote": _SENTENCE_1, "producer": "llm_extract"},
)
#: l'unité ordinaire est le passage qui CONTIENT la concession enregistrée :
#: la paire est contenue, et rien ne l'ancre (l'unité la recouvre).
_CONTAINED_PASSAGE = " ".join((_SENTENCE_1, _UNIT_QUOTE))
_STATE_CONTAINED = _state(
    [_move(_UNIT_QUOTE, RAW.index(_UNIT_QUOTE))],
    _CONTAINED_PASSAGE,
    {"offset": 0, "source_quote": _CONTAINED_PASSAGE, "producer": "llm_extract"},
)
#: ni move, ni argument : un état sans rien à mesurer.
_STATE_EMPTY: Dict[str, Any] = {"raw_text": "Le rapport est déposé."}


# --- la géométrie, énoncée à part ---------------------------------------------


class TestGeometryNamesTheFiveClasses:
    @pytest.mark.parametrize(
        "move, expected",
        [
            ((10, 30), "identity"),
            ((5, 45), "containing"),
            ((10, 31), "containing"),  # même début, déborde
            ((15, 25), "contained"),
            ((11, 30), "contained"),  # même fin, commence après
            ((10, 29), "contained"),  # même début, s'arrête avant
            ((20, 45), "partial"),
            ((5, 20), "partial"),
            ((30, 60), "adjacent"),
            ((0, 10), None),
            ((0, 9), None),
        ],
    )
    def test_the_class_of_one_pair(
        self, move: Tuple[int, int], expected: Optional[str]
    ) -> None:
        """L'unité occupe (10, 30). Seule la coïncidence EXACTE des deux
        étendues est une identité ; un move qui touche l'unité sans la
        chevaucher n'est pas porté."""
        assert geometry(10, 30, move[0], move[1]) == expected

    def test_the_window_is_the_producers_own_constant(self) -> None:
        """La borne des 400 caractères n'est pas recopiée : elle se lit sur
        le producteur, et la paire qui commence un caractère plus loin
        n'est plus portée."""
        bound = 30 + DOCUMENT_STATEMENT_AFTER_UNIT
        assert geometry(10, 30, bound, bound + 30) == "adjacent"
        assert geometry(10, 30, bound + 1, bound + 31) is None

    def test_the_classes_are_the_five_the_report_prints(self) -> None:
        assert CLASSES == ("adjacent", "identity", "containing", "contained", "partial")


class TestGeometryIsTheProducersRule:
    @pytest.mark.parametrize("length", [11, 15, 21])
    @pytest.mark.parametrize("offset", range(0, 436, 5))
    def test_what_the_geometry_leaves_out_the_producer_does_not_carry(
        self, offset: int, length: int
    ) -> None:
        """Sur toute la grille des décalages : « non portée » ou l'une des
        géométries que le producteur exclut (identité #3875, contenue #3881)
        pour la géométrie ⇒ liste vide pour ``document_statements_for_unit`` ;
        sinon la relation est celle de la classe."""
        quote = "x" * length
        move = _move(quote, offset)
        state = SimpleNamespace(
            defining_moves={"status": "completed", "moves": [move]}, raw_text="x" * 1000
        )
        entry = {"offset": 20, "source_quote": "y" * 15}
        kind = geometry(20, 35, offset, offset + length)
        carried = document_statements_for_unit(state, entry, unit_text="y" * 15)
        if kind in (None, *EXCLUDED):
            assert carried == []
        else:
            assert [(s["relation"], s["quote"]) for s in carried] == [
                ("adjacent" if kind == "adjacent" else "overlap", quote)
            ]

    def test_the_grid_reaches_every_class(self) -> None:
        """Contrôle de la grille elle-même : elle passe bien par chaque
        classe — un witness qui ne les rencontre pas ne prouve rien. L'unité
        fait 15 caractères : un move plus court est contenu ou la traverse,
        un de même longueur est elle ou contenu, un plus long la contient."""
        seen = {
            geometry(20, 35, offset, offset + length)
            for length in (11, 15, 21)
            for offset in range(0, 436, 5)
        }
        assert seen == {None, *CLASSES}
        by_length = {
            length: {
                geometry(20, 35, offset, offset + length) for offset in range(0, 436, 5)
            }
            for length in (11, 15, 21)
        }
        assert "identity" in by_length[15]
        assert "contained" in by_length[11]
        assert "containing" in by_length[21]


# --- le recensement, sur des états synthétiques --------------------------------


class TestCensusDirectoryReadsWhatItSaysItReads:
    def test_the_ordinary_path_counts_what_the_code_carries(self) -> None:
        totals, per_document = census_directory([_STATE_IDENTITY])
        assert totals["positioned ordinary units"] == 1
        assert totals["identity"] == 1
        assert totals["adjacent"] == 1
        assert totals["pairs the code carries"] == 1
        assert totals["pairs after an identity exclusion"] == 1
        assert totals["units with an identity pair"] == 1
        assert totals["units whose only statement is themselves"] == 0
        assert per_document == {"s0": 1}
        # le contrôle du fixture : la seconde concession, qu'aucune unité
        # ordinaire ne recouvre, fournit une unité d'ancrage
        assert totals["anchored units"] == 1
        assert totals["anchored units built from a concession"] == 1
        assert totals["anchored pairs the producer would carry"] == 0
        assert agreement(totals) == (1, 1)

    def test_the_anchored_path_says_what_the_producer_would_carry(self) -> None:
        """L'unité d'ancrage EST son move : une paire d'identité, rien à
        porter ; et aucune entrée de provenance — le lecteur de la descente
        lit la provenance seule."""
        totals, _ = census_directory([_STATE_ANCHORED])
        assert totals["anchored units"] == 1
        assert totals["anchored units built from a concession"] == 1
        assert totals["anchored identity"] == 1
        assert totals["anchored units with a provenance entry"] == 0
        assert totals["anchored pairs the producer would carry"] == 0
        assert totals["anchored pairs the geometry leaves"] == 0
        # le contrôle du fixture : l'unité ordinaire, elle, porte une paire
        assert totals["positioned ordinary units"] == 1
        assert totals["adjacent"] == 1
        assert totals["identity"] == 0
        assert agreement(totals) == (1, 1)

    def test_an_anchored_unit_would_carry_a_real_neighbour(self) -> None:
        """Une unité d'ancrage suivie d'une autre concession recevrait
        celle-ci, et jamais son propre passage."""
        state = _state(
            [
                _move(_UNIT_QUOTE, UNIT_OFFSET),
                _move(_SENTENCE_3, RAW.index(_SENTENCE_3)),
            ],
            _SENTENCE_1,
            {"offset": 0, "source_quote": _SENTENCE_1, "producer": "llm_extract"},
        )
        totals, _ = census_directory([state])
        # deux concessions qu'aucune unité ordinaire ne recouvre : deux
        # unités d'ancrage, chacune EST son move
        assert totals["anchored units"] == 2
        assert totals["anchored units built from a concession"] == 2
        assert totals["anchored identity"] == 2
        # la première est suivie de l'autre concession : elle la recevrait
        assert totals["anchored adjacent"] == 1
        assert totals["anchored pairs the producer would carry"] == 1
        assert agreement(totals) == (3, 3)

    def test_a_contained_pair_is_not_what_the_code_leaves(self) -> None:
        """#3881 — la paire contenue n'est portée ni par le code ni par la
        géométrie : l'accord tient sur zéro, et la ligne imprime encore le
        chiffre de l'identité seule, à côté de celui de la règle."""
        totals, _ = census_directory([_STATE_CONTAINED])
        assert totals["contained"] == 1
        assert totals["pairs the code carries"] == 0
        assert totals["pairs after the exclusions"] == 0
        assert totals["pairs after an identity exclusion"] == 1
        assert totals["units with a statement after the exclusions"] == 0
        assert totals["units with a statement after an identity exclusion"] == 1
        assert agreement(totals) == (0, 0)
        lines = directory_lines(totals, {})
        assert "the geometry leaves: 0 (identity alone: 1)" in lines[2]

    def test_the_label_is_the_position_in_the_directory(self) -> None:
        _, per_document = census_directory(
            [_STATE_EMPTY, _STATE_IDENTITY, _STATE_EMPTY]
        )
        assert per_document == {"s1": 1}

    def test_a_state_with_nothing_to_measure_counts_no_unit(self) -> None:
        totals, per_document = census_directory([_STATE_EMPTY])
        assert totals["positioned ordinary units"] == 0
        assert totals["anchored units"] == 0
        assert per_document == {}

    def test_the_report_lines_carry_the_measures_and_the_agreement(self) -> None:
        totals, per_document = census_directory([_STATE_IDENTITY, _STATE_ANCHORED])
        lines = directory_lines(totals, per_document)
        assert lines[0] == "  positioned ordinary units: 2"
        assert "identity=1" in lines[1]
        assert lines[2].endswith("(identity alone: 2)")
        assert "the geometry leaves: 2" in lines[2]
        assert "s0=1" in lines[4]
        assert lines[6].startswith(
            "  anchored units: 2 (built from a concession: 2, with a provenance entry: 0)"
        )
        summary = summary_lines(totals)
        assert summary[-1].startswith(
            "--- all directories: the code and the geometry agree"
        )

    def test_a_drift_between_the_code_and_the_geometry_is_said(self) -> None:
        """Le sens de la dernière ligne : un écart se nomme, il ne se
        moyenne pas."""
        drifted = Counter({"pairs the code carries": 3, "positioned ordinary units": 5})
        assert agreement(drifted) == (3, 0)
        assert "DISAGREE" in summary_lines(drifted)[-1]


# --- l'absence de mesure n'est pas un zéro -------------------------------------


class TestADirectoryWithoutStatesIsNoMeasure:
    def test_a_path_that_is_not_a_directory_exits_2(
        self, tmp_path: Path, capsys: Any
    ) -> None:
        assert main([str(tmp_path / "no-such-dir")]) == 2
        assert "not a directory" in capsys.readouterr().out

    def test_an_empty_directory_exits_2(self, tmp_path: Path, capsys: Any) -> None:
        assert main([str(tmp_path)]) == 2
        out = capsys.readouterr().out
        assert out.startswith("provenance:")
        assert "no state file loaded: this is no measure at all" in out

    def test_a_cycle_directory_read_in_place_of_its_states_exits_2(
        self, tmp_path: Path, capsys: Any
    ) -> None:
        """Le piège mesuré sur ce siège : les tables du cycle ne sont pas
        des états ; un JSON qui est un dictionnaire sans état d'analyse non
        plus. Les zéros peuvent s'imprimer, la sortie dit qu'ils ne sont
        pas une mesure."""
        for name in ("META.json", "TABLE.json", "STABILITY.json"):
            (tmp_path / name).write_text("{}", encoding="utf-8")
        assert main([str(tmp_path)]) == 2
        assert "no state file loaded" in capsys.readouterr().out
        (tmp_path / "summary.json").write_text('{"rows": []}', encoding="utf-8")
        assert main([str(tmp_path)]) == 2
        out = capsys.readouterr().out
        assert "WARNING: no positioned unit read" in out
        assert (
            "no positioned unit read in any directory: this is no measure at all" in out
        )

    def test_a_states_directory_exits_0_and_says_the_agreement(
        self, tmp_path: Path, capsys: Any
    ) -> None:
        (tmp_path / "state_full_doc_A.json").write_text(
            json.dumps(_STATE_IDENTITY, ensure_ascii=False), encoding="utf-8"
        )
        assert main([str(tmp_path)]) == 0
        out = capsys.readouterr().out
        first = out.splitlines()[0]
        assert first.startswith("provenance:")
        assert "model calls: 0" in first
        assert "state files loaded=1" in first
        assert out.rstrip().endswith("the geometry leaves 1")
        assert "the code and the geometry agree" in out
