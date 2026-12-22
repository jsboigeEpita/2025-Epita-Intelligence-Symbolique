# -*- coding: utf-8 -*-
"""#3488 (item 113) — one witness per branch, through the production path.

The first witness of #3488 (``test_cross_passage_note_reader_words_3488.py``)
builds its records BY HAND. Production does not write them that way: the
builder's payload reaches the state through ``_write_cross_passage_to_state``,
and that writer once kept eight keys of the eleven the builder writes.

So every witness here runs builder → the capability's state writer → the
note, over made-up moves: an injected translator and an injected lens, no
key, no network, no JVM, no corpus.

#4062 — the contract these witnesses pin has moved with the repair: one
call per document (no batches, no cross-batch count), a passage
unsatisfiable alone is SET ASIDE and counted (never ``inconsistent``), a
missing formula leaves its pairs undecided and keeps the record off
``checked``, and a ``checked`` record renders NOTHING to the Act II writer.
The writer still keeps every key the producer writes, key for key.
"""

from __future__ import annotations

import asyncio
import json
import re
from types import SimpleNamespace
from typing import Any, Dict, List, Optional

import pytest

from argumentation_analysis.agents.core.reading import (
    build_cross_passage_consistency,
    cross_passage_note,
)
from argumentation_analysis.orchestration.state_writers import (
    CAPABILITY_STATE_WRITERS,
    _record_phase_failed_cross_passage,
)

_SID = re.compile(r"\bs\d+\b")
_SNAKE = re.compile(r"[a-z]+(?:_[a-z_]+)+")

# --- made-up passages: synthetic French, no corpus content -------------------

_THESIS = "La thèse soutient que la mesure a fait ses preuves partout."
_MECHANISM = "Le mécanisme invoqué est un mécanisme de marché, sans exception."
_SLOTS = ["thesis", "mechanism"] + ["pillar"] * 5
_QUOTES = [_THESIS, _MECHANISM] + [
    f"Un pilier de la thèse : le compte rendu numéro {index} de l'office."
    for index in range(1, 6)
]

#: The record a fresh state carries — the eight keys the writer always wrote.
_DEFAULT_RECORD = {
    "status": "unreachable",
    "reason": "",
    "checked": 0,
    "dropped_formulas": 0,
    "unquoted_slots": [],
    "pairs_decided": 0,
    "findings": [],
    "basis": "cross_passage_consistency",
}


def _moves(count: int, unpositioned=(), unquoted=()) -> List[Dict[str, Any]]:
    """``count`` slotted moves in document order; by index, some without a
    position, some without a quote."""
    moves = []
    for index, (slot, quote) in enumerate(zip(_SLOTS, _QUOTES)):
        if index >= count:
            break
        moves.append(
            {
                "kind": "claim",
                "slot": slot,
                "quote": "" if index in unquoted else quote,
                "offset": None if index in unpositioned else 400 * (index + 1),
            }
        )
    return moves


def _distinct(count: int) -> Dict[str, List[str]]:
    """One own atom per passage: every batch theory is SAT."""
    return {quote: [f"claim{index}"] for index, quote in enumerate(_QUOTES[:count])}


class _Lens:
    """The injected lens: UNSAT exactly when a claim and its negation are both
    in the theory; ``None`` when told undecided. The decision is the SOLVER's
    — production delegates the same decision to the wired reasoner."""

    def __init__(self, undecided: bool = False) -> None:
        self.undecided = undecided

    def check_consistency(self, belief_set: str, logic_type: str = "propositional"):
        if self.undecided:
            return None, "Degraded"
        atoms = [line.strip() for line in belief_set.splitlines() if line.strip()]
        positive = {a for a in atoms if not a.startswith("!")}
        negated = {a[1:] for a in atoms if a.startswith("!")}
        if positive & negated:
            return False, "UNSAT"
        return True, "SAT"


_PASSAGE = re.compile(r"Passage (s\d+):\n(.*?)(?=\n\nPassage s\d+:|\Z)", re.S)


def _translator(formulas: Dict[str, List[str]]):
    """A deterministic translator: each passage of the prompt answers the
    formulas of its quote; a quote the table does not know answers nothing."""

    async def llm(prompt: str) -> str:
        answer: Dict[str, List[str]] = {}
        for entry_id, quote in _PASSAGE.findall(prompt):
            if quote in formulas:
                answer[entry_id] = list(formulas[quote])
        # The rule asks for a "links" key in every answer; the explicit
        # empty list is the good answer this table's scenarios stand on.
        answer["links"] = []
        return json.dumps(answer)

    return llm


class _Exploding:
    """A translator route that raises: the check names the failure, never a verdict."""

    def __init__(self, error: Exception) -> None:
        self._error = error

    async def __call__(self, prompt: str) -> str:
        raise self._error


def _through_production(
    moves: List[Dict[str, Any]],
    formulas: Optional[Dict[str, List[str]]] = None,
    *,
    lens: Optional[_Lens] = None,
    llm: Optional[Any] = "table",
):
    """Builder → the capability's state writer → the note: the only path a
    recorded state ever takes."""
    state = SimpleNamespace(
        defining_moves={"moves": list(moves)},
        cross_passage_consistency=dict(_DEFAULT_RECORD),
    )
    if llm == "table":
        llm = _translator(formulas or {})
    output = asyncio.run(
        build_cross_passage_consistency(state, llm, bridge=lens or _Lens())
    )
    CAPABILITY_STATE_WRITERS["cross_passage_consistency"](output, state, {})
    return SimpleNamespace(
        state=state,
        output=output,
        record=state.cross_passage_consistency,
        note=cross_passage_note(state),
    )


def _assert_reader_words(note: str, label: str) -> None:
    assert note, f"{label}: the note is empty"
    leak = _SID.search(note)
    assert (
        not leak
    ), f"{label}: an internal entry id reaches the writer: {leak.group()!r}"
    token = _SNAKE.search(note)
    assert not token, f"{label}: a raw token reaches the writer: {token.group()!r}"


class TestTheWriterKeepsWhatTheProducerWrites:
    """The measured drop: the state writer rebuilt the record from eight keys."""

    @pytest.mark.parametrize(
        "moves,formulas",
        [
            (_moves(2), {_THESIS: ["p", "!p"], _MECHANISM: ["q"]}),
            (_moves(2), {_THESIS: ["p"], _MECHANISM: ["!p"]}),
            (_moves(2), {_THESIS: ["p"], _MECHANISM: ["q"]}),
            (_moves(7), _distinct(7)),
        ],
        ids=["passage_set_aside", "located_pair", "checked", "seven_passages_one_call"],
    )
    def test_no_key_the_producer_writes_is_lost_on_the_way_to_the_state(
        self, moves, formulas
    ) -> None:
        run = _through_production(moves, formulas)
        lost = sorted(set(run.output) - set(run.record))
        assert lost == [], f"the state writer drops {lost}"
        retired = {
            "single_passage_unsat",
            "cross_batch_pairs_not_decided",
            "batches",
        }
        assert not (retired & set(run.record)), "a retired #4062 field was written"

    def test_a_count_the_producer_never_computed_is_not_written_as_zero(
        self,
    ) -> None:
        """A payload without the counts did not measure them: the state says
        so (``None``), it does not invent a measured zero."""
        state = SimpleNamespace(
            defining_moves={"moves": _moves(2)},
            cross_passage_consistency=dict(_DEFAULT_RECORD),
        )
        CAPABILITY_STATE_WRITERS["cross_passage_consistency"](
            {"status": "checked", "reason": "", "checked": 3, "findings": []},
            state,
            {},
        )
        record = state.cross_passage_consistency
        assert record["candidate_pairs"] is None
        assert record["pairs_not_decided"] is None
        assert record["passages_left_out"] is None
        assert record["links_count"] is None
        assert record["reply_cut"] is None


class TestTheRecordCountsItsCandidates:
    """Item 113, second ask, kept through #4062: the record says how many
    pairs the check had in front of it and how many it decided."""

    @pytest.mark.parametrize("slots,expected", [(2, 1), (3, 3), (7, 21)])
    def test_a_checked_record_says_how_many_pairs_it_decided(
        self, slots: int, expected: int
    ) -> None:
        run = _through_production(_moves(slots), _distinct(slots))
        assert run.output["status"] == "checked"
        assert run.output["candidate_pairs"] == expected
        assert run.output["pairs_decided"] == expected
        assert run.output["pairs_not_decided"] == 0
        assert run.record["candidate_pairs"] == expected
        # #4062 point 5 — checked says nothing to the writer.
        assert run.note == ""

    @pytest.mark.parametrize(
        "moves,formulas",
        [
            (_moves(1), {_THESIS: ["p"]}),
            (_moves(2, unpositioned=(1,)), {_THESIS: ["p"], _MECHANISM: ["q"]}),
        ],
        ids=["one_quoted_slot", "one_slot_without_a_position"],
    )
    def test_checked_with_no_pair_to_oppose_says_nothing_either(
        self, moves, formulas
    ) -> None:
        run = _through_production(moves, formulas)
        assert run.output["status"] == "checked"
        assert run.record["candidate_pairs"] == 0
        assert run.note == ""

    @pytest.mark.parametrize(
        "moves,reason,expected",
        [
            (_moves(0), "no_first_reading_slots", 0),
            (_moves(2), "no_llm_translation_route", 1),
            (_moves(2, unpositioned=(0, 1)), "no_llm_translation_route", 0),
        ],
        ids=["no_slot", "two_slots", "two_slots_without_position"],
    )
    def test_the_count_is_written_before_the_check_runs(
        self, moves, reason: str, expected: int
    ) -> None:
        """The pairs are known before any call: a check that never ran still
        says what it had in front of it."""
        run = _through_production(moves, None, llm=None)
        assert run.output["status"] == "unreachable"
        assert run.output["reason"] == reason
        assert run.output["candidate_pairs"] == expected
        assert run.record["candidate_pairs"] == expected

    def test_an_old_checked_record_renders_nothing_either(self) -> None:
        """A state recorded before the change (no count, old sentence)
        replays under the #4062 rule: a checked record tells the writer
        nothing."""
        record = dict(_DEFAULT_RECORD, status="checked", checked=9)
        note = cross_passage_note(
            SimpleNamespace(
                cross_passage_consistency=record, defining_moves={"moves": []}
            )
        )
        assert note == ""


class TestOneWitnessPerBranch:
    """Every branch of the note, on the record production writes."""

    def test_a_located_pair_names_both_passages(self) -> None:
        run = _through_production(_moves(2), {_THESIS: ["p"], _MECHANISM: ["!p"]})
        assert run.record["status"] == "inconsistent"
        assert len(run.record["findings"]) == 1
        _assert_reader_words(run.note, "located pair")
        assert f"« {_THESIS} » (position 400)" in run.note
        assert f"« {_MECHANISM} » (position 800)" in run.note
        assert "la thèse" in run.note
        assert "le mécanisme" in run.note

    def test_a_set_aside_passage_is_counted_and_never_a_contradiction(self) -> None:
        """#4062 point 3, on a record production writes: a passage
        unsatisfiable alone is set aside and counted — not ``inconsistent``,
        and named the way a pair is, never by its id."""
        run = _through_production(_moves(2), {_THESIS: ["p", "!p"], _MECHANISM: ["q"]})
        assert run.output["solo_unsat"] == ["s1"]
        assert run.record["solo_unsat"] == ["s1"]
        assert run.record["status"] == "undecided"
        assert run.record["findings"] == []
        assert run.record["pairs_not_decided"] == 1
        _assert_reader_words(run.note, "passage set aside")
        assert "1 passage mis de côté" in run.note
        assert f"« {_THESIS} » (position 400)" in run.note
        assert "la thèse" in run.note
        assert "interne à un seul passage" not in run.note

    def test_a_pair_nobody_can_locate_is_not_a_finding_and_adds_nothing(self) -> None:
        """Only positioned pairs are decided (#4062 point 4): a passage
        without a position opposes nobody, so the pair is no candidate at
        all and a ``checked`` record says nothing to the writer."""
        run = _through_production(
            _moves(2, unpositioned=(0,)), {_THESIS: ["p"], _MECHANISM: ["!p"]}
        )
        assert run.output["status"] == "checked"
        assert run.output["candidate_pairs"] == 0
        assert run.output["findings"] == []
        assert run.note == ""

    def test_a_checked_theory_states_its_status_and_its_pairs_in_the_record(
        self,
    ) -> None:
        run = _through_production(_moves(2), {_THESIS: ["p"], _MECHANISM: ["q"]})
        assert run.record["status"] == "checked"
        assert run.record["candidate_pairs"] == 1
        assert run.record["pairs_decided"] == 1
        assert run.note == ""

    def test_an_undecided_reasoner_is_an_absence_never_a_false(self) -> None:
        run = _through_production(
            _moves(2), {_THESIS: ["p"], _MECHANISM: ["!p"]}, lens=_Lens(undecided=True)
        )
        assert run.record["status"] == "undecided"
        _assert_reader_words(run.note, "undecided")
        assert "non tranché" in run.note
        assert "le raisonneur n'a pas tranché toutes les paires de passages" in run.note

    @pytest.mark.parametrize(
        "moves,reason,kwargs",
        [
            (_moves(0), "no_first_reading_slots", {"formulas": {}}),
            (
                _moves(2, unquoted=(0, 1)),
                "no_verbatim_quote_on_any_slot",
                {"formulas": {}},
            ),
            (_moves(2), "no_llm_translation_route", {"llm": None}),
            (
                _moves(2),
                "translation_failed",
                {"llm": _Exploding(RuntimeError("route down"))},
            ),
            (_moves(2), "translation_produced_no_formula", {"formulas": {}}),
        ],
    )
    def test_an_unreachable_check_names_its_reason_in_reader_words(
        self, moves, reason: str, kwargs: dict
    ) -> None:
        run = _through_production(moves, lens=_Lens(), **kwargs)
        assert run.record["status"] == "unreachable"
        assert run.record["reason"].split(":", 1)[0] == reason
        _assert_reader_words(run.note, reason)
        assert "non atteint" in run.note
        assert reason not in run.note

    def test_a_missing_passage_keeps_the_record_off_checked(self) -> None:
        """#4062 — a passage the reply never translated is counted, its
        pairs are undecided, and a gap never reads as ``checked``."""
        run = _through_production(
            _moves(3), {_THESIS: ["p"], _MECHANISM: ["q"]}  # pillar s3 missing
        )
        assert run.output["dropped_formulas"] == 1
        assert run.output["status"] == "undecided"
        assert run.output["reason"] == "some_pairs_not_opposed"
        assert run.output["pairs_decided"] == 1
        assert run.output["pairs_not_decided"] == 2
        _assert_reader_words(run.note, "missing passage")
        assert "non tranché" in run.note
        assert "2 paires de passages n'ont pas pu être décidées" in run.note
        assert "1 passage(s) sans traduction exploitable" in run.note

    @pytest.mark.parametrize(
        "error_kind,clause",
        [
            ("timeout", "la phase a dépassé son budget de temps"),
            ("", "la phase a échoué avant de produire un contrôle"),
        ],
        ids=["budget_cut", "phase_failed"],
    )
    def test_a_cut_check_names_the_cut_and_fabricates_no_count(
        self, error_kind: str, clause: str
    ) -> None:
        """The executor's failure sink runs IN PLACE of the capability's
        writer, on the state's default record — the check never counted its
        pairs, and the note says the cut (#3683) without turning that
        absence into a measured zero."""
        state = SimpleNamespace(
            defining_moves={"moves": _moves(2)},
            cross_passage_consistency=dict(_DEFAULT_RECORD),
        )
        _record_phase_failed_cross_passage(state, error_kind)
        record = state.cross_passage_consistency
        note = cross_passage_note(state)
        assert record["status"] == "unreachable"
        assert set(record) == set(_DEFAULT_RECORD)
        assert "candidate_pairs" not in record
        _assert_reader_words(note, error_kind or "phase_failed")
        assert "non atteint" in note
        assert clause in note
