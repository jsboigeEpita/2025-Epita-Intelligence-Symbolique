"""#3915 — the selection's band figure describes the units it returns.

The defect
----------
``stratified_position`` counted ``bands_covered`` over ``chosen``, the
units the band round-robin picked, and only then let the priority swap
(``_prefer_priority``, #3395) reassign ``picked``. A band whose only pick
was given away still read covered. The issue's miniature — four units over
two bands, budget 3, one move span over the first three — returns three
units of the first band and said « 2 of 2 bands ».

The reader that matters is the record: the per-argument pass writes the
selector's figure through ``record_analysis_coverage``, and the replay
instruments read the record against it.

The fix
-------
The figure counts the bands of ``picked``, after the swap — what the
docstring of ``_prefer_priority`` already promised. The selection itself
does not move: only what it says about itself.

Deterministic, no LLM, invented ids and text only.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

import pytest

from argumentation_analysis.orchestration.selection import (
    SelectableUnit,
    coverage_figure,
    select_for_budget,
)

_TEXT = 1000  # two bands of 500


def _issue_population() -> List[SelectableUnit]:
    """The issue's miniature: three units under the move's span, in the
    first band; one unit in the second band."""
    return [
        SelectableUnit(unit_id="u0", text="unit at 10", offset=10),
        SelectableUnit(unit_id="u1", text="unit at 20", offset=20),
        SelectableUnit(unit_id="u2", text="unit at 30", offset=30),
        SelectableUnit(unit_id="u3", text="unit at 600", offset=600),
    ]


def _issue_case(
    priority_spans: Optional[Sequence[Tuple[int, int]]],
) -> Any:
    return select_for_budget(
        _issue_population(),
        3,
        band_count=2,
        text_length=_TEXT,
        priority_spans=priority_spans,
    )


class TestTheFigureCountsTheUnitsReturned:
    def test_the_issue_miniature_keeps_one_band_and_says_one(self) -> None:
        """Born red: the swap gives up the second band's only unit for a
        unit under the span, and the figure still said two of two."""
        result = _issue_case([(10, 30)])

        assert [u.unit_id for u in result.selected] == ["u0", "u1", "u2"]
        assert result.priority_taken == 2
        assert (result.bands_covered, result.bands_total) == (1, 2)

    def test_without_a_move_the_figure_does_not_move(self) -> None:
        """The control, green on both sides of the repair: no span, no
        swap — the pass's own two units of the first band and the second
        band's unit, two bands said."""
        result = _issue_case(None)

        assert [u.unit_id for u in result.selected] == ["u1", "u2", "u3"]
        assert result.priority_taken == 0
        assert (result.bands_covered, result.bands_total) == (2, 2)


_POPULATIONS = (
    (5, 15, 25, 105),
    (5, 15, 105, 115, 205),
    (5, 25, 105, 205, 215, 225),
)
_GRID_TEXT = 300  # two or three bands over the same offsets
_SPAN_STARTS = (5, 25, 105, 125, 205, 225)


def _grid() -> List[Tuple[str, int, int, int]]:
    """Population, budget, band count and span start — every combination."""
    return [
        (f"p{p}", n, bands, start)
        for p in range(len(_POPULATIONS))
        for n in range(1, len(_POPULATIONS[p]) + 1)
        for bands in (2, 3)
        for start in _SPAN_STARTS
    ]


def _population(index: int) -> List[SelectableUnit]:
    return [
        SelectableUnit(unit_id=f"u{i}", text="x", offset=o)
        for i, o in enumerate(_POPULATIONS[index])
    ]


def _at(
    population: List[SelectableUnit],
    n: int,
    bands: int,
    span: Optional[Tuple[int, int]],
) -> Any:
    return select_for_budget(
        population,
        n,
        band_count=bands,
        text_length=_GRID_TEXT,
        priority_spans=None if span is None else [span],
    )


class TestTheFigureIsTheOneMeasuredOnTheReturnedUnits:
    @pytest.mark.parametrize("case, n, bands, start", _grid())
    def test_every_case(self, case: str, n: int, bands: int, start: int) -> None:
        """The selector's figure equals what the public reader measures on
        the units the selector returned — bands, span and largest
        uncovered stretch alike."""
        population = _population(int(case[1:]))

        result = _at(population, n, bands, (start, start + 6))

        assert (
            result.bands_covered,
            result.bands_total,
            result.span,
            result.largest_uncovered_stretch,
        ) == coverage_figure(result.selected, _GRID_TEXT, bands)

    def test_the_grid_gives_bands_away(self) -> None:
        """A control on the witness: the grid is not a set of no-swaps. It
        holds cases where the swap changes the selection, and cases where
        that leaves a band uncovered that the pass had picked."""
        swapped = crossed = 0
        for case, n, bands, start in _grid():
            population = _population(int(case[1:]))
            plain = _at(population, n, bands, None)
            got = _at(population, n, bands, (start, start + 6))
            plain_ids = {u.unit_id for u in plain.selected}
            if {u.unit_id for u in got.selected} == plain_ids:
                continue
            swapped += 1
            if _bands_of(plain.selected, bands) - _bands_of(got.selected, bands):
                crossed += 1

        assert swapped >= 1, "the grid must reach the swap"
        assert crossed >= 1, "the grid must hold a band the swap gives away"


def _bands_of(units: Sequence[SelectableUnit], band_count: int) -> Set[int]:
    """The bands over ``_GRID_TEXT`` the units sit in — read on the units
    themselves, as the residue of a selection would be."""
    width = _GRID_TEXT / band_count
    return {
        min(int((u.offset or 0) // width), band_count - 1)
        for u in units
        if u.offset is not None
    }


_DOC = ("A neutral filler sentence, with no quotation mark and no figure. " * 60)[:3000]
_HEAD_OFFSETS = (100, 200, 300, 400, 500, 600, 700, 800)
_TAIL_OFFSETS = (2100, 2500)
_MIDDLE_OFFSET = 1500


class _State:
    """Duck-typed state: the text, the population, the reading and the
    coverage book — the ``record_analysis_coverage`` contract the real
    state carries."""

    def __init__(self, raw_text: str) -> None:
        self.raw_text = raw_text
        self.identified_arguments: Dict[str, str] = {}
        self.argument_provenance: Dict[str, Dict[str, Any]] = {}
        self.defining_moves: Dict[str, Any] = {"moves": [], "status": "ok"}
        self.analysis_coverage: Dict[str, Any] = {}

    def record_analysis_coverage(
        self,
        phase: Any,
        k: Any,
        n_total: Any,
        bands_covered: Any,
        bands_total: Any,
        span: Any = None,
        largest_uncovered_stretch: Any = None,
        unit_ids: Any = None,
        extra_fields: Any = None,
    ) -> None:
        entry: Dict[str, Any] = {
            "k": int(k),
            "N": int(n_total),
            "bands_covered": int(bands_covered),
            "bands_total": int(bands_total),
            "span": span,
            "largest_uncovered_stretch": largest_uncovered_stretch,
            "unit_ids": list(unit_ids or []),
        }
        entry.update(extra_fields or {})
        self.analysis_coverage[str(phase)] = entry

    def add_trace_entry(self, *args: Any, **kwargs: Any) -> None:
        return None


def _seam_state() -> _State:
    """Eleven units over three bands: eight in the first third, one in the
    middle, two in the last. The reading names two moves — one over the
    first third's units, one over the last third's. At the budget of a
    text this length (10) the pass picks seven of the eight head units and
    the swap gives up the middle unit — the only pick that is nobody's
    move — for the eighth."""
    state = _State(_DOC)
    offsets = _HEAD_OFFSETS + (_MIDDLE_OFFSET,) + _TAIL_OFFSETS
    for i, offset in enumerate(offsets):
        unit_id = f"arg_{i + 1}"
        quote = _DOC[offset : offset + 60]
        state.identified_arguments[unit_id] = f"Test unit number {i + 1}. {quote}"
        state.argument_provenance[unit_id] = {
            "producer": "llm_extract",
            "offset": offset,
            "source_quote": quote,
        }
    state.defining_moves["moves"] = [
        {"kind": "claim", "reading": "r0", "quote": _DOC[100:860], "offset": 100},
        {"kind": "pillar", "reading": "r1", "quote": _DOC[2100:2560], "offset": 2100},
    ]
    return state


def test_the_record_describes_the_units_it_lists() -> None:
    """Born red at the production seam: the record said « 3 of 3 bands »
    above a list of units sitting in two bands."""
    from argumentation_analysis.orchestration.invoke_callables import (
        _extract_arguments_for_parallel,
    )

    state = _seam_state()

    pairs = _extract_arguments_for_parallel(_DOC, {"_state_object": state})

    ids = [unit_id for unit_id, _ in pairs]
    assert len(ids) == 10
    assert "arg_9" not in ids, "the middle unit is the one the swap gives up"
    record = state.analysis_coverage["fallacy_per_argument"]
    assert record["unit_ids"] == ids
    offsets = [
        state.argument_provenance[unit_id]["offset"] for unit_id in record["unit_ids"]
    ]
    held = {offset // 1000 for offset in offsets}
    assert held == {0, 2}
    assert (record["bands_covered"], record["bands_total"]) == (len(held), 3)
