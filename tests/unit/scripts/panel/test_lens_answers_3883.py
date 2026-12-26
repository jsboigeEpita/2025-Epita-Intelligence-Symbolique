"""#3883 — a lens whose line says the same thing on every document is ``fixed``.

Synthetic states with placeholder atoms: no key, no network, no JVM, no corpus.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Dict, List

import pytest

REPO_ROOT = Path(__file__).resolve().parents[4]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.panel import _common as c  # noqa: E402
from scripts.panel import lens_answers as la  # noqa: E402


def _aba(contraries: Dict[str, str]) -> Dict[str, Any]:
    frame = {"name": "f", "formalism_specific": {"derived_contraries": contraries}}
    return {"dung_frameworks": {"f": frame}}


def _aspic(scopes: List[str]) -> Dict[str, Any]:
    return {"aspic_results": [{"attacks": [{"scope": s} for s in scopes]}]}


def test_two_documents_that_differ_only_in_their_words_get_one_answer():
    given = la.answers(
        [
            _aba({"premier atome": "second atome"}),
            _aba({"troisieme": "quatrieme", "cinquieme": "sixieme"}),
        ]
    )
    got = la.counts(given[("aba", "finding")])
    assert got == {"docs": 2, "answers": 1, "largest": 2, "fixed": True}


def test_another_kind_of_attack_is_another_answer():
    given = la.answers(
        [_aspic(["undercut"]), _aspic(["undercut", "undercut"]), _aspic(["rebut"])]
    )
    got = la.counts(given[("aspic", "finding")])
    assert got == {"docs": 3, "answers": 2, "largest": 2, "fixed": False}


def test_one_document_alone_shows_nothing():
    got = la.counts(la.answers([_aba({"a": "b"})])[("aba", "finding")])
    assert got["docs"] == 1 and got["fixed"] is False


def test_the_words_of_a_document_leave_its_skeleton():
    line = (
        "« un « deux » trois » appuie « quatre » (position rapportée), "
        "dans le cas de Untel ; arg_12 vaut 3 (sur 7 requêtes) (+4 autres formules)"
    )
    assert la.skeleton(line) == "q appuie q ; q vaut n"


def test_the_beliefs_a_revision_names_leave_its_skeleton():
    line = (
        "le point de rupture porte sur : une chose | une autre ; la contradiction "
        "ainsi construite est confinée — 2 engagements survivent intacts"
    )
    assert la.clauses(line) == {
        "le point de rupture porte sur",
        "la contradiction ainsi construite est confinée — n engagement survit intact",
    }


def test_each_verdict_of_a_line_is_its_own_clause():
    line = (
        "2 requêtes ressortent garanties (« a », « b ») et 1 requête est renversée "
        "(« c ») ; « d » et 2 autres resteraient indécises — aucun camp ne l'emporte"
    )
    assert la.clauses(line) == {
        "n requête ressort garantie (q)",
        "n requête est renversée (q)",
        "q resterait indécise — aucun camp ne l'emporte",
    }


def test_the_size_of_the_graph_is_not_an_answer():
    whole = "le graphe construit sur les 7 arguments extraits ne fragilise rien"
    part = (
        "le graphe construit sur les 40 arguments retenus pour le graphe, sur 50 "
        "unités argumentatives identifiées ne fragilise rien"
    )
    assert la.clauses(whole) == la.clauses(part)


def test_the_table_names_the_silent_lenses_and_the_uncounted_one():
    lines = la.table({"c1": la.answers([_aba({"a": "b"}), _aba({"c": "d"})])})
    assert "| aba | finding | 2/1/2 | yes |" in lines
    silent = next(line for line in lines if line.startswith("No line"))
    assert "setaf" in silent and "counter_arguments" not in silent
    assert any(line.startswith("Not counted") for line in lines)


def test_the_answers_file_must_be_ignored_by_git(tmp_path: Path):
    with pytest.raises(c.OutputRefused):
        la.main(
            [
                "--states-dir",
                str(tmp_path),
                "--skeletons",
                str(REPO_ROOT / "scripts" / "answers.json"),
            ]
        )
