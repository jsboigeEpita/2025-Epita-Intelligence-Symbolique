"""The closing passages of the report speak to its reader (#4115).

A third of the three acts was text the code prints after the writer, in the
machine's words: a count of what the writer was handed, a sentence about our
stack, eleven lines of reading windows, support findings that listed every
dependent cut at a fixed length. Over 300 judge readings those passages were
credited almost never — the defeasible reasoning and the virtue verdict
excepted, and both stay.

What these witnesses hold: a line stands in the act only when it says
something about the document, in the document's words; what leaves the act is
printed whole in a folded annex; the reading passage says what was read and
how many passages were examined, in sentences.

Every document here is invented.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, Iterator, List, Optional, Tuple

import pytest

import argumentation_analysis.reporting.restitution as restitution
from argumentation_analysis.reporting.restitution.act3_conclusion_plugin import (
    build_act3_evidence,
)
from argumentation_analysis.reporting.restitution.act3_render_contract import (
    annex_findings_of,
    apply_act3_render_contract,
)
from argumentation_analysis.reporting.restitution.appendix import render_appendix
from argumentation_analysis.reporting.restitution.reading_record import (
    build_reading_record,
    format_reader_bounds_passage,
    format_reading_ledger,
)

_PROSE = "Un acte de synthèse."
_WELL = "Le puits du hameau donne assez d'eau pour tous"
_ROAD = "La route du col ferme dès la première neige"


def _bipolar(
    supports: List[List[str]], labels: Dict[str, str], document: str
) -> SimpleNamespace:
    return SimpleNamespace(
        raw_text=document,
        bipolar_results=[{"supports": supports, "argument_labels": labels}],
    )


def _shared(passage: str, document: str) -> SimpleNamespace:
    """Two claims resting on one passage."""
    return _bipolar(
        [["puits", "champ"], ["puits", "four"]],
        {
            "puits": passage,
            "champ": "Le champ sera arrosé.",
            "four": "Le four tournera cet été.",
        },
        document,
    )


def _act(state: SimpleNamespace) -> Tuple[str, List[Any]]:
    """The act the contract leaves, and what the annex prints."""
    evidence = build_act3_evidence(state)
    after, _motif = apply_act3_render_contract(_PROSE, evidence)
    return after, annex_findings_of(_PROSE, evidence)


class TestWhatTheActSaysOfASupport:
    def test_a_shared_passage_is_said_in_one_sentence_and_its_words(self) -> None:
        after, annex = _act(_shared(f"{_WELL}.", f"{_WELL}. Le champ sera arrosé."))
        assert after.endswith(
            f"2 arguments s'appuient sur le passage qui dit « {_WELL} »."
        )
        # The dependents are the full form's: the annex prints them.
        assert "arrosé" not in after
        (item,) = annex
        assert item.klass == "forme complète"
        assert "Le champ sera arrosé." in item.statement

    def test_a_quote_that_stops_inside_a_clause_says_so(self) -> None:
        after, _annex = _act(
            _shared(_WELL, f"{_WELL} et pour les bêtes du col. Le champ sera arrosé.")
        )
        assert f"« {_WELL} […] »." in after

    @pytest.mark.parametrize(
        "passage", ["Le hameau manque de bras et de bêtes", "puits_7"]
    )
    def test_no_usable_quote_no_line(self, passage: str) -> None:
        after, annex = _act(_shared(passage, f"{_WELL}. Le champ sera arrosé."))
        assert after == _PROSE
        assert [item.klass for item in annex] == ["relevé du cadre"]

    def test_a_lone_pair_is_the_annex_s(self) -> None:
        after, annex = _act(
            _bipolar(
                [["puits", "champ"]],
                {"puits": f"{_WELL}.", "champ": "Le champ sera arrosé."},
                f"{_WELL}. Le champ sera arrosé.",
            )
        )
        assert after == _PROSE
        assert [item.klass for item in annex] == ["relevé du cadre"]

    def test_a_circle_quotes_every_passage(self) -> None:
        state = _bipolar(
            [["puits", "route"], ["route", "puits"]],
            {"puits": f"{_WELL}.", "route": f"{_ROAD}."},
            f"{_WELL}. {_ROAD}.",
        )
        state.bipolar_results[0]["support_cycles"] = [["puits", "route"]]
        after, _annex = _act(state)
        assert (
            "Deux passages s'appuient l'un sur l'autre : "
            f"« {_WELL} » et « {_ROAD} »." in after
        )


_DOCUMENT_CHARS = 12_000


def _reading_state(
    windows: Dict[str, Dict[str, Any]], coverage: Optional[Dict[str, Any]] = None
) -> SimpleNamespace:
    return SimpleNamespace(
        raw_text="x" * _DOCUMENT_CHARS,
        reading_window_status=windows,
        analysis_coverage=coverage,
    )


def _window(size: int, **units: int) -> Dict[str, Any]:
    return {"status": "selected", "offset": 0, "window": size, **units}


def _passage(state: SimpleNamespace) -> str:
    return format_reader_bounds_passage(build_reading_record(state))


class TestWhatTheReaderIsToldOfTheReading:
    def test_the_two_searches_and_what_an_unread_passage_means(self) -> None:
        state = _reading_state(
            {"fact_extraction": _window(_DOCUMENT_CHARS)},
            {
                "fallacy_per_argument": {"k": 2, "N": 7, "unit_ids": ["a", "b"]},
                # Two logics over one unit in common: counted once.
                "propositional_logic": {"k": 2, "N": 7, "unit_ids": ["a", "c"]},
                "fol_reasoning": {"k": 2, "N": 7, "unit_ids": ["c", "d"]},
            },
        )
        assert _passage(state) == (
            "**Ce qui a été lu et examiné**\n"
            "Le document a été lu en entier. La recherche de sophismes a examiné "
            "une par une 2 des 7 lignes d'unités retenues, la traduction en logique 3 des 7 "
            "lignes d'unités retenues. Une ligne laissée de côté n'est pas une unité jugée "
            "solide : elle n'a pas été examinée de cette façon."
        )

    def test_nothing_left_aside_no_caveat(self) -> None:
        state = _reading_state(
            {"fact_extraction": _window(_DOCUMENT_CHARS)},
            {"fallacy_per_argument": {"k": 7, "N": 7}},
        )
        passage = _passage(state)
        assert (
            "a examiné une par une chacune des 7 lignes d'unités retenues." in passage
        )
        assert "laissé de côté" not in passage

    def test_a_partial_read_is_not_said_whole(self) -> None:
        passage = _passage(_reading_state({"fact_extraction": _window(3_000)}))
        assert "dans 3000 des 12000 caractères du document" in passage
        assert "en entier" not in passage

    def test_a_count_that_cannot_hold_writes_no_sentence(self) -> None:
        """« 15 units out of 11 » took its total from another population."""
        state = _reading_state(
            {
                "fact_extraction": _window(_DOCUMENT_CHARS),
                "fallacy_per_argument": _window(0, units=15, unit_total=11),
            }
        )
        passage = _passage(state)
        assert "15" not in passage and "11" not in passage
        assert passage.endswith("Le document a été lu en entier.")

    def test_every_recorded_reading_stands_in_the_folded_appendix(self) -> None:
        state = _reading_state(
            {
                "fact_extraction": _window(3_000),
                "fallacy_widenet": _window(8_000),
            }
        )
        ledger = format_reading_ledger(build_reading_record(state))
        assert any("lecture de 8000 des 12000 caractères" in ln for ln in ledger)
        appendix = render_appendix({}, reading_ledger=ledger)
        assert "Lectures du document, étape par étape" in appendix
        for line in ledger:
            assert line in appendix


def _printed_constants() -> Iterator[Tuple[str, int, str]]:
    """Every string constant of the package, docstrings excepted."""
    for path in sorted(Path(restitution.__file__).parent.glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        docstrings = {
            id(node.body[0].value)
            for node in ast.walk(tree)
            if isinstance(
                node,
                (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef),
            )
            and node.body
            and isinstance(node.body[0], ast.Expr)
        }
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Constant)
                and isinstance(node.value, str)
                and id(node) not in docstrings
            ):
                yield path.name, node.lineno, node.value


def test_no_sentence_speaks_of_our_stack() -> None:
    constants = list(_printed_constants())
    assert len(constants) > 1_000, "the census read almost nothing"
    speaking = [
        f"{name}:{line}"
        for name, line, text in constants
        if re.search(r"\bstack\b", text, re.IGNORECASE)
    ]
    assert speaking == []
