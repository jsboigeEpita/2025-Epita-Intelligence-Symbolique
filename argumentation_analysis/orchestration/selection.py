"""#2850 slice A — ONE selector for every budget-bounded population.

The father defect, one sentence: a head window, or the first N items in
insertion order, stands for the document. This module is the ONE selection
gesture the coverage repair applies wherever a population meets a budget.

A unit is any addressable item carrying an offset in the source text — an
extracted argument (either producer) or a text segment. Selection is
stratified over the offset range: at least one unit per position band, then
fill. Within a band the picks sit at evenly spaced interior POSITION
targets (R1053): a target lands where the text needs reading and takes the
nearest unit to it — rank quantiles were measured following unit DENSITY
instead (a tier dense in its first 5 % spent every pick there, and the
central thesis passage was never taken at any budget).

The budget is real and unchanged: ``select_for_budget`` picks N units where
the call site used to take the first N — it never raises the cap
(anti-pendulum: a bigger head is still a head).

Units whose offset is a named absence claim no position: they never seed a
band and only fill leftover budget after positioned units, in stable order.
"""

from __future__ import annotations

import os
import re
from collections import Counter
from dataclasses import dataclass, replace
from typing import (
    Any,
    Collection,
    Dict,
    FrozenSet,
    List,
    Optional,
    Sequence,
    Set,
    Tuple,
)

from argumentation_analysis.core.shared_state import unit_extent

__all__ = [
    "SelectableUnit",
    "SelectionResult",
    "TargetSelection",
    "select_for_budget",
    "select_across_targets",
    "coverage_figure",
    "stratified_position",
    "merged_population_units",
    "rests_on_unit_ids",
    "speaker_target_unit_ids",
    "central_claim_records",
    "central_claim_seats",
    "central_claim_priority_ids",
    "unit_states_claim",
    "budgeted_selection",
    "budget_priority_armed",
    "budget_priority_record",
    "budget_priority_from_env",
    "budget_priority_state_value",
    "parse_budget_priority_value",
    "budget_priority_pick_label",
    "BUDGET_PRIORITY_PICK_LABEL",
    "BUDGET_PRIORITY_ARM_KEY",
    "BUDGET_PRIORITY_SEATS_KEY",
    "BUDGET_PRIORITY_NO_READING_KEY",
    "BUDGET_PRIORITY_ENV_VAR",
    "BUDGET_PRIORITY_OFF",
    "BUDGET_PRIORITY_CENTRAL_CLAIMS",
    "BUDGET_PRIORITY_ARMS",
    "first_reading_absence",
    "formal_lens_selection",
    "formal_pillar_record",
    "pillar_record_for_selection",
    "FORMAL_PRIORITY_ARMS",
    "FORMAL_PRIORITY_OFF",
    "FORMAL_PRIORITY_HALF_SEATS",
    "FORMAL_PRIORITY_EVERY_TARGET",
    "FORMAL_PRIORITY_PILLARS",
    "named_move_residue",
    "per_argument_selection",
    "named_moves_with_retained_finding",
    "state_text_length",
]

#: #3511 — a blank line ends a paragraph (newline, optional spaces/tabs,
#: newline). The raw separator spans this definition and nothing else.
_RE_BLANK_LINE = re.compile(r"\n[ \t]*\n")

#: #3511 — what makes a unit "carry" evidence: a quotation mark or a figure.
#: The coordinator's candidate (b), measured better than (a) on the judged
#: occurrences (see ``rests_on_unit_ids``). Apostrophes are deliberately NOT
#: carriers: measured on c13–c15 they let 74–76 % of positioned units through
#: (59–61 % without), while the judged justification is identical with or
#: without them (7/9 rows, 2/14 false positives) — French elision (`l'assemblée`,
#: `d'une`) is everywhere and is not evidence.
_RE_QUOTE_OR_FIGURE = re.compile(r"[«»“”\"‘]|\d")


@dataclass(frozen=True)
class SelectableUnit:
    """One addressable population item, at its text position when known."""

    unit_id: str
    text: str
    producer: str = ""
    offset: Optional[int] = None
    source_quote: str = ""


@dataclass(frozen=True)
class SelectionResult:
    """The selection plus the coverage figure the state renders once.

    ``bands_covered`` counts the bands holding at least one SELECTED unit;
    ``bands_total`` is the band count the strategy used. Units without an
    offset count in ``k``/``n_total`` but never in ``bands_covered`` — the
    rendered sentence lends them no position.

    ``span`` is the (start, end) FRACTION of the source text covered by the
    selected positioned units — the end being the last unit's END
    (``offset + len(text)``, #3393), never its start. ``None`` when the
    strategy has no text length (population bands) or no selected unit
    carries an offset. It is what makes a head-bound selection SAY
    head-bound: bands over text positions can saturate on a thin spread,
    the span cannot (review of #2887: a population anchored in the first
    3,000 characters of a 56k text rendered « 8/8 bandes » — bands built
    over the population itself recompute the checked field from what it
    checks).

    ``largest_uncovered_stretch`` (#2896 a) is the largest FRACTION of the
    source text no selected unit covers — measured on the units' coverage
    intervals, merged (#3393), the text's start and end included. It is the
    number that can FAIL: « 3/3 bands » stayed true on the paid run while a
    0.41 stretch (0.01 → 0.42) held 15 located units nobody read. ``None``
    under the same conditions as ``span``.
    """

    selected: Tuple[SelectableUnit, ...]
    k: int
    n_total: int
    bands_covered: int
    bands_total: int
    span: Optional[Tuple[float, float]] = None
    largest_uncovered_stretch: Optional[float] = None
    #: #3395 — how many of the selected units OVERLAP a first-reading move
    #: (``select_for_budget(..., priority_spans=...)``, the rule of
    #: ``_unit_overlaps_spans``, R1142). Zero on every call that passes no
    #: spans, so a caller can print "N des M unités examinées recouvrent un
    #: geste de la lecture première" — and print nothing when there was no
    #: reading to prefer.
    priority_taken: int = 0


def _text_band(offset: int, text_length: int, band_count: int) -> int:
    """The fixed-width text band of ``offset`` — clamped, never out of range."""
    width = text_length / band_count
    return min(int(offset // width), band_count - 1) if width else 0


def _nested_target_fractions(q: int) -> List[float]:
    """#3523 — interior targets in NESTED-INSERTION order: ``1/2``, ``1/4``,
    ``3/4``, ``1/8``, ``3/8``, ``5/8``, ``7/8``, ``1/16``, ...

    Each level bisects every gap of the previous one, left to right, so
    the first ``q`` fractions are a PREFIX of the first ``q + 1``: raising
    the budget ADDS a target instead of re-spacing the grid. That is the
    #3523 defect this replaces: the former grid ``j/(q+1)`` moved every
    target whenever ``q`` grew, and a unit taken at ``q`` could lose its
    target at ``q + 1`` (measured on the recorded c6 states: one document
    kept 2 of 5 judge passages at budget 45 and 1 of 5 at 60).

    At the dyadic levels (``q = 2**m - 1``: 1, 3, 7, 15, 31) the target
    SET equals the old even grid ``{j/(q+1)}`` — every budget the panel
    probes (3 per text band, 15 at budget 45) keeps the old targets. What
    moves is the ASSIGNMENT order: insertion-first, so the ``q``-run's
    choices are replayed verbatim and only the new target picks.
    """
    fractions: List[float] = []
    denominator = 2
    while len(fractions) < q:
        for numerator in range(1, denominator, 2):
            fractions.append(numerator / denominator)
            if len(fractions) >= q:
                break
        denominator *= 2
    return fractions


def _spread_indices(m: int, q: int) -> List[int]:
    """The RANK variant of the interior spread: ``q`` target positions over
    a band's ``m`` offset-sorted units, in the NESTED order
    (``_nested_target_fractions``) so a raise never drops an index.

    Kept as the fallback for a degenerate band extent (co-located units,
    where no target geometry exists) — and as the measured lesson: rank
    quantiles follow unit DENSITY (the paid run's tier 1, dense in its
    first 5 %, spent every pick there; the thesis at offset fraction
    0.107 was never taken), which is why the recorded path reads
    POSITION targets instead (``_pick_by_targets``).
    """
    if q <= 0 or m <= 0:
        return []
    if q >= m:
        return list(range(m))
    seen: Dict[int, None] = {}  # dict-as-ordered-set
    for fraction in _nested_target_fractions(q):
        seen[min(round(fraction * m), m - 1)] = None
    return list(seen)


def _pick_by_targets(
    positioned: Sequence[Tuple[SelectableUnit, int]],
    band: Sequence[int],
    q: int,
    start: float,
    end: float,
) -> List[int]:
    """#2896 (b) retouch (R1053) — ``q`` interior POSITION targets over
    the band's ``[start, end]`` extent, in their NESTED-INSERTION order
    (``_nested_target_fractions``: 1/2, 1/4, 3/4, 1/8, ...); each target
    takes the not-yet-taken unit closest to it, ties to the lower offset.

    #3523 — the targets are consumed in insertion order, never re-spaced
    by ``q``. The ``q``-run's sequence is therefore replayed verbatim when
    one more grant arrives: the earlier targets see the same pools and
    make the same choices, and only the NEW target picks a unit. So
    ``selection(k + 1) ⊇ selection(k)`` by construction — a budget raise
    can never drop a unit the pass already examined. The former ascending
    order over ``j/(q+1)`` re-placed every target whenever ``q`` moved.

    Position, not rank: a target lands where the TEXT needs reading and
    grabs the nearest unit, so a band dense at its head still sends its
    later targets across its extent. ``band`` is offset-ascending
    (``positioned`` is offset-sorted and band lists preserve that order),
    so the strict ``<`` below breaks distance ties toward the lower
    offset by construction.
    """
    picked: List[int] = []
    taken: Dict[int, bool] = {}
    for fraction in _nested_target_fractions(q):
        target = start + fraction * (end - start)
        best = -1
        best_d = -1.0
        for idx in band:
            if idx in taken:
                continue
            d = abs(float(positioned[idx][0].offset or 0) - target)
            if best < 0 or d < best_d:
                best, best_d = idx, d
        if best >= 0:
            taken[best] = True
            picked.append(best)
    return picked


def _band_extent(
    b: int,
    band_lists: Sequence[Sequence[int]],
    positioned: Sequence[Tuple[SelectableUnit, int]],
    text_length: Optional[int],
    band_count: int,
) -> Tuple[float, float]:
    """The band's OFFSET extent the position targets live in.

    Text bands (``text_length`` given): the fixed-width slice
    ``[b·width, (b+1)·width]`` — the same geometry ``_text_band`` assigns
    units by. Equal-count bands (the stateless fallback): from the band's
    first unit's offset to the next band's first unit's offset (its own
    last unit for the final band) — a boundary at real data, never an
    invented one.
    """
    if text_length:
        width = text_length / band_count
        return (b * width, (b + 1) * width)
    start = float(positioned[band_lists[b][0]][0].offset or 0)
    if b + 1 < len(band_lists) and band_lists[b + 1]:
        end = float(positioned[band_lists[b + 1][0]][0].offset or 0)
    else:
        end = float(positioned[band_lists[b][-1]][0].offset or 0)
    return (start, end)


def _positioned_spans(
    positioned: Sequence[SelectableUnit], text_length: Optional[int]
) -> List[Tuple[int, int]]:
    """#3393 — each positioned unit COVERS the extent ``unit_extent`` reads.

    A unit is not a point, and since #3502 its extent is its PASSAGE — the
    source quote when the unit carries one, the text otherwise — under the
    one rule of ``shared_state.unit_extent``: the paraphrase ``text`` runs
    ×2.6 past the located passage in the median (the coordinator's panel
    measure), and counting the overrun overstated the coverage figure. The
    old span took the last unit's START for the extent's end, so the
    coverage side said 0.00–0.73 where the reading record's own site lines
    said 0.00–1.00 for the same units: two producers, two truths, one
    wrong. Empty list without a text length (the caller's span/uncovered
    then render ``None``, the same honesty rule as before).
    """
    if not text_length:
        return []
    spans: List[Tuple[int, int]] = []
    for u in positioned:
        extent = unit_extent(u, str(u.text or ""))
        if extent is None:
            continue
        spans.append((int(extent[0]), min(int(extent[1]), text_length)))
    return spans


def _span_fraction(
    spans: Sequence[Tuple[int, int]], text_length: Optional[int]
) -> Optional[Tuple[float, float]]:
    """The (start, end) fraction of the covered intervals — ``None`` when
    nothing is positioned (no invented fraction, the #2887 rule)."""
    if not text_length or not spans:
        return None
    return (
        min(s for s, _ in spans) / text_length,
        max(e for _, e in spans) / text_length,
    )


def _largest_uncovered_stretch(
    selected_spans: Sequence[Tuple[int, int]], text_length: Optional[int]
) -> Optional[float]:
    """#2896 (a) — the largest text fraction no selected unit covers.

    Measured on COVERAGE intervals (#3393): the spans are merged first, then
    the edges count — the gap from the text's start to the first covered
    character, the gaps between merged runs, and the gap from the last
    covered character to the text's end. A tail unit running to the end
    leaves no uncovered tail, which the point-based read overreported by
    that unit's whole length. ``None`` without a text length or without a
    positioned pick (the same honesty conditions as ``span`` — an invented
    fraction would defeat the metric that exists to fail).
    """
    if not text_length or not selected_spans:
        return None
    ordered = sorted(selected_spans)
    gaps: List[int] = []
    first_s = ordered[0][0]
    cur_e = ordered[0][1]
    for s, e in ordered[1:]:
        if s > cur_e:
            gaps.append(s - cur_e)
        cur_e = max(cur_e, e)
    edges = [first_s] + gaps + [text_length - cur_e]
    return max(edges) / text_length


def _offset_in_spans(offset: int, spans: Optional[Sequence[Tuple[int, int]]]) -> bool:
    """#3395 — is this text position inside a first-reading move's span?"""
    if not spans:
        return False
    return any(int(a) <= offset < int(b) for a, b in spans)


def _population_starts(positioned: Sequence[Tuple[SelectableUnit, int]]) -> List[int]:
    """#3395 (R1142) — the distinct unit starts, ascending.

    The geometry the nearest-before rule of ``_unit_overlaps_spans`` reads:
    which unit start is the nearest one at or before a quote's start.
    """
    return sorted({unit.offset or 0 for unit, _ in positioned})


def _unit_overlaps_spans(
    unit: SelectableUnit,
    spans: Sequence[Tuple[int, int]],
    starts: Sequence[int],
) -> bool:
    """#3395 (R1142) — does this unit's evidence overlap a first-reading move?

    Two named rules, one per extent case. The old test — "the unit's start
    falls inside the quote" — never preferred a unit that starts BEFORE the
    quote and contains it, and measured on the cycle-0 states only 18-40 % of
    quotes contain a unit start, so consumer A stayed inert on four moves out
    of five on the long documents:

    - **extent known** (``source_quote`` carries the unit's passage): plain
      interval intersection — ``[u, u + len(source_quote))`` against every
      move span ``[a, b)``. Contains, contained, partial — all overlap.
    - **extent unknown** (the median ``source_quote`` length is 0 on half the
      panel documents): the unit's evidence is its start POINT. It overlaps a
      span when that point lies in it, or when the start is the NEAREST unit
      start at or before the span's start — the passage the quote lies in. A
      unit that merely starts earlier does not qualify: the nearest unit owns
      the passage.
    """
    u = unit.offset or 0
    if unit.source_quote:
        end = u + len(unit.source_quote)
        return any(u < int(b) and end > int(a) for a, b in spans)
    if _offset_in_spans(u, spans):
        return True
    return any(
        u <= int(a) and not any(u < s <= int(a) for s in starts) for a, _ in spans
    )


def _prefer_priority(
    positioned: Sequence[Tuple[SelectableUnit, int]],
    picked: List[int],
    n: int,
    priority_spans: Optional[Sequence[Tuple[int, int]]],
    priority_unit_ids: Optional[Collection[str]] = None,
) -> Tuple[List[int], int]:
    """#3395 — make room for the units that overlap a first-reading move.

    ``picked`` holds indices into ``positioned`` and was established by the
    band round-robin. A unit whose evidence overlaps a defining move's quote
    (``_unit_overlaps_spans``, R1142: interval intersection when the extent
    is known, nearest-start-before otherwise) is a unit the report has
    ALREADY named, so the descent must examine it instead of one the
    stratified pass happened to prefer. Each missing priority unit takes the
    place of a picked NON-priority unit — the one farthest (by offset) from
    every priority span, so the pass gives up what relates least to the moves
    first, ties broken by position. The budget, the population and the
    returned text order are untouched; the coverage figure is recomputed
    downstream from ``picked``, so it stays the truth about what was actually
    read.

    #3511 — ``priority_unit_ids`` names units that earn a seat the same way
    WITHOUT overlapping a move: the evidence a named claim rests on sits
    beside the move, not under it (the coordinator's class measure: a move
    sits on an evidence passage 1 time in 23, on a claim passage 8 in 28).
    The ids are a property of the population, decided by a rule outside this
    function (``rests_on_unit_ids``, model-free); the union with the span
    rule keeps one victim order and one budget.

    Returns ``(picked, priority_taken)``. With no spans and no ids this is
    the identity — the byte-identical path every other caller keeps.

    #3523 — this swap preserves the nesting contract. The victim sequence
    is STATIC: the key (distance to the nearest span, then index) is a
    property of the unit, so "farthest of the remaining" consumed one at a
    time is exactly the non-priority units of ``picked`` in descending
    key order; and the missing priority units are visited in text order.
    With ``picked(k) ⊆ picked(k + 1)``, a unit the swap left in place at
    ``k`` can only lose its place to a victim consumed EARLIER in the
    static order, which a larger ``picked`` never pushes forward — every
    unit ``k`` kept (picked or swapped in) is kept at ``k + 1``. The #3511
    union changes none of this: the id-named priority set is as k-independent
    as the span-named one, and the victim key reads spans only.
    """
    if not picked:
        return picked, 0
    spans = [(int(a), int(b)) for a, b in (priority_spans or ()) if int(b) > int(a)]
    if not spans and not priority_unit_ids:
        return picked, 0
    starts = _population_starts(positioned)

    priority_all = {
        i
        for i, (unit, _) in enumerate(positioned)
        if (spans and _unit_overlaps_spans(unit, spans, starts))
        or (priority_unit_ids and unit.unit_id in priority_unit_ids)
    }
    if not priority_all:
        return picked, 0
    taken = [i for i in picked if i in priority_all]
    selected = list(picked)

    def _distance_from_spans(i: int) -> float:
        """#3511 — a victim's distance to every span; with no span to read
        (ids-only priority) every victim is equidistant and the index tie
        decides, so the choice stays deterministic instead of crashing."""
        if not spans:
            return 0.0
        return min(
            abs((positioned[i][0].offset or 0) - (start + end) / 2)
            for start, end in spans
        )

    # Missing priority units, in text order (``positioned`` is offset-sorted).
    for candidate in sorted(priority_all):
        if candidate in selected:
            continue
        # Give up the picked non-priority unit farthest from every span.
        victims = [i for i in selected if i not in priority_all]
        if not victims:
            break
        farthest = max(
            victims,
            key=lambda i: (_distance_from_spans(i), -i),
        )
        selected[selected.index(farthest)] = candidate
    return selected, len([i for i in selected if i in priority_all])


def stratified_position(
    units: Sequence[SelectableUnit],
    n: int,
    band_count: Optional[int] = None,
    text_length: Optional[int] = None,
    priority_spans: Optional[Sequence[Tuple[int, int]]] = None,
    priority_unit_ids: Optional[Collection[str]] = None,
) -> SelectionResult:
    """≥1 unit per position band, then fill; returned in text order, stated.

    Two band geometries, one round-robin:

    * ``text_length`` given (the recorded path, #2887 review): bands are
      fixed-width bands of ``[0, text_length]`` — thirds by default — so
      ``bands_covered < bands_total`` is REACHABLE: a head-only population
      covers one third whatever its size, and ``span`` carries the exact
      (start, end) fraction of the text the selected units occupy.
    * ``text_length`` None (stateless fallbacks): bands are equal-count over
      the offset-sorted positioned population, as in slice A — a band denotes
      a position range of this document. No span: without the text length a
      fraction of it would be invented.

    Within a band the picks sit at interior POSITION targets (#2896 b,
    R1053 retouch): the round-robin's grant allocation runs first (counts
    only), then each band's ``q`` grants go to its nested targets
    ``start_b + f·width_b`` for ``f`` in ``_nested_target_fractions``
    (1/2, 1/4, 3/4, ...) — each target takes the nearest not-yet-taken
    unit (``_pick_by_targets``). The measured reason: rank quantiles
    follow unit DENSITY — on the paid-run population a tier dense in its
    first 5 % spent every pick there and the thesis passage (offset
    fraction 0.107) was never taken, while position targets took it; the
    largest uncovered stretch measured 0.342/0.288/0.285 (rank) vs
    0.224/0.193/0.174 (position) at k=6/8/10. ``k``, the grant allocation
    and the bands are unchanged; only the inner rule moved.

    #3523 — NESTED: ``stratified_position(k + Δ)`` keeps every unit
    ``stratified_position(k)`` picked, so a budget raise adds units and
    never drops an examined one. In the TEXT-band path (``text_length``
    given — every state-backed caller) the band count is fixed
    (``band_count`` or 3), the round-robin grants are monotone in ``n``,
    the within-band targets are consumed in insertion order
    (``_nested_target_fractions``), the absent fill takes the first
    ``n - picked`` in insertion order, and ``_prefer_priority`` consumes
    its victims in a static farthest-first sequence — each piece only
    ever ADDS picks. The equal-count fallback (no ``text_length``) is the
    stated exception: its band count IS ``min(n, len(positioned))`` (the
    slice-A rule, one band per pick — pinned by
    ``test_no_text_length_keeps_population_bands_and_no_span``), so its
    geometry moves with ``n``. Every caller of that path passes a FIXED
    ``n`` (they never compare ``k`` against ``k + Δ``), and the one
    ramped caller — the no-state per-argument fallback — has no offsets:
    its population is all-absent, and the insertion-order fill is itself
    nested. Absent-offset units fill what remains, last, in insertion
    order. The returned selection is ALWAYS in TEXT order (offset
    ascending, absent last), whatever the interleaving picked —
    downstream phases read the document's order, not the extraction
    clock's.
    """
    if n <= 0:
        return SelectionResult((), 0, len(units), 0, 0)
    if not units:
        return SelectionResult((), 0, 0, 0, 0)

    indexed = list(enumerate(units))
    positioned = sorted(
        ((u, i) for i, u in indexed if u.offset is not None),
        key=lambda pair: (pair[0].offset or 0, pair[1]),
    )
    absent = [(u, i) for i, u in indexed if u.offset is None]

    if text_length is not None and text_length > 0:
        bands = band_count if band_count is not None else 3
        band_of = {
            i: _text_band(p[0].offset or 0, text_length, bands)
            for i, p in enumerate(positioned)
        }
        band_lists: List[List[int]] = [[] for _ in range(bands)]
        for i in range(len(positioned)):
            band_lists[band_of[i]].append(i)
    else:
        bands = band_count if band_count is not None else min(n, len(positioned))
        # Equal-count split, remainder to the earliest bands.
        base, extra = divmod(len(positioned), bands) if bands else (0, 0)
        band_lists = []
        cursor = 0
        for b in range(bands):
            size = base + (1 if b < extra else 0)
            band_lists.append(list(range(cursor, cursor + size)))
            cursor += size

    if n >= len(units):
        # The budget holds the whole population: selection is the identity,
        # still in text order, and every populated band is covered by
        # construction.
        all_ordered = tuple(u for u, _ in positioned) + tuple(u for u, _ in absent)
        covered = len({b for b, bl in enumerate(band_lists) if bl}) if bands else 0
        sel_spans = _positioned_spans([u for u, _ in positioned], text_length)
        span = _span_fraction(sel_spans, text_length)
        whole_spans = [
            (int(a), int(b)) for a, b in (priority_spans or ()) if int(b) > int(a)
        ]
        whole_starts = _population_starts(positioned)
        return SelectionResult(
            all_ordered,
            len(units),
            len(units),
            covered,
            bands,
            span,
            _largest_uncovered_stretch(sel_spans, text_length),
            # The budget holds the whole population, so every priority unit is
            # in the selection by construction — counted, not claimed, under
            # the same overlap rule the bounded path applies (R1142) and the
            # same #3511 id union.
            sum(
                1
                for unit, _ in positioned
                if (
                    whole_spans
                    and _unit_overlaps_spans(unit, whole_spans, whole_starts)
                )
                or (priority_unit_ids and unit.unit_id in priority_unit_ids)
            ),
        )

    # #2896 (b, R1053 retouch) — pass 1: the round-robin's grant
    # allocation, counts only (identical walk to the pre-spread picker, so
    # each band's share and the absent-fill budget are unchanged); pass 2:
    # each band's grants go to its interior POSITION targets — the nearest
    # unit to each target — instead of its rank quantiles.
    grants: List[int] = [0] * len(band_lists)
    remaining = n
    round_idx = 0
    while remaining > 0 and round_idx < max((len(bl) for bl in band_lists), default=0):
        for b, bl in enumerate(band_lists):
            if remaining <= 0:
                break
            if round_idx < len(bl):
                grants[b] += 1
                remaining -= 1
        round_idx += 1
    picked: List[int] = []  # indices into `positioned`
    for b, bl in enumerate(band_lists):
        q = grants[b]
        if q <= 0 or not bl:
            continue
        if q >= len(bl):
            picked.extend(bl)
            continue
        start, end = _band_extent(b, band_lists, positioned, text_length, bands)
        if end > start:
            picks = _pick_by_targets(positioned, bl, q, start, end)
        else:
            # Degenerate extent (co-located units): no target geometry
            # exists — the rank spread is the stated fallback.
            picks = [bl[j] for j in _spread_indices(len(bl), q)]
        picked.extend(picks)
    # Leftover budget → absent-offset units, stable insertion order.
    absent_picked = 0
    while len(picked) + absent_picked < n and absent_picked < len(absent):
        absent_picked += 1

    # #3395 — the first reading's moves get the seats they earn: a unit the
    # report has already named is examined instead of one the stratified pass
    # preferred. The coverage below is read on THIS list, the units returned.
    picked, priority_taken = _prefer_priority(
        positioned, picked, n, priority_spans, priority_unit_ids
    )

    selected_positioned = [positioned[i][0] for i in picked if i < len(positioned)]
    selected_absent = [absent[j][0] for j in range(absent_picked)]
    # The bands of the units RETURNED — read after the swap (#3915). A second
    # book of the round-robin's own picks read a band as covered whose only
    # pick the swap had just given away.
    returned = set(picked)
    covered = len(
        {b for b, bl in enumerate(band_lists) if any(i in returned for i in bl)}
    )
    # Text order ALWAYS (review nit): the round-robin interleaves bands,
    # the document does not.
    selected_positioned.sort(key=lambda u: u.offset or 0)
    ordered = tuple(selected_positioned) + tuple(selected_absent)
    sel_spans = _positioned_spans(selected_positioned, text_length)
    span = _span_fraction(sel_spans, text_length)
    return SelectionResult(
        ordered,
        len(ordered),
        len(units),
        covered,
        bands,
        span,
        _largest_uncovered_stretch(sel_spans, text_length),
        priority_taken,
    )


def select_for_budget(
    units: Sequence[SelectableUnit],
    n: int,
    strategy: str = "stratified_position",
    band_count: Optional[int] = None,
    text_length: Optional[int] = None,
    priority_spans: Optional[Sequence[Tuple[int, int]]] = None,
    priority_unit_ids: Optional[Collection[str]] = None,
) -> SelectionResult:
    """The dispatch point every budget-bounded population goes through.

    One strategy today (``stratified_position``). An unknown name is a loud
    error, not a silent fallback to the head (#1019). ``text_length`` routes
    the strategy to fixed text bands and yields the coverage span — pass it
    wherever the source text length is known (every state-backed call site).

    ``priority_spans`` (#3395) names the text ranges the report has ALREADY
    identified — the first reading's defining moves. Units inside them are
    examined first: the pass gives up the picked unit farthest from every
    span, never a priority unit, and keeps its budget. Absent (the default),
    the selection is byte-identical to the pre-#3395 behaviour.

    ``priority_unit_ids`` (#3511) adds units that earn that seat WITHOUT
    overlapping a span — the evidence a named claim rests on, decided by a
    model-free rule outside this module (``rests_on_unit_ids``). Same victim
    order, same budget; absent (the default — every production call site
    today), the selection is byte-identical.

    #3523 — the selection is NESTED: for every ``k``, every unit
    ``select_for_budget(population, k, ...)`` returns is also returned at
    ``k + Δ`` (same strategy, bands and spans; the exception, stated in
    ``stratified_position``, is the offset-less count-band fallback whose
    band count follows ``n``). A budget raise — the #3523 ceiling move —
    therefore adds examined units and never withdraws one. Witnessed in
    ``test_nested_selection_3523.py`` and held by construction, not by a
    post-hoc repair.
    """
    if strategy != "stratified_position":
        raise ValueError(
            f"select_for_budget: unknown strategy {strategy!r} — the only "
            "implemented strategy is 'stratified_position'"
        )
    return stratified_position(
        units,
        n,
        band_count=band_count,
        text_length=text_length,
        priority_spans=priority_spans,
        priority_unit_ids=priority_unit_ids,
    )


def select_with_seats(
    units: Sequence[SelectableUnit],
    n: int,
    seat_ids: Collection[str],
    *,
    text_length: Optional[int] = None,
    priority_spans: Optional[Sequence[Tuple[int, int]]] = None,
    priority_unit_ids: Optional[Collection[str]] = None,
) -> SelectionResult:
    """#4138 — :func:`select_for_budget`, with ``seat_ids`` seated first.

    The priority hints only swap units inside a pick and can run out of seats;
    these units are seated before the pick, which then fills what the budget
    leaves. With no seat id the selection is ``select_for_budget``'s own.
    """
    wanted = set(seat_ids)
    seated = [u for u in units if u.unit_id in wanted][: max(n, 0)]
    if not seated:
        return select_for_budget(
            units,
            n,
            text_length=text_length,
            priority_spans=priority_spans,
            priority_unit_ids=priority_unit_ids,
        )
    held = {u.unit_id for u in seated}
    rest = select_for_budget(
        [u for u in units if u.unit_id not in held],
        n - len(seated),
        text_length=text_length,
        priority_spans=priority_spans,
        priority_unit_ids=priority_unit_ids,
    )
    selected = _selection_in_text_order(seated + list(rest.selected), units)
    result = SelectionResult(tuple(selected), len(selected), len(units), 0, 0)
    if text_length is not None:
        bands_covered, bands_total, span, stretch = coverage_figure(
            selected, text_length
        )
        result = replace(
            result,
            bands_covered=bands_covered,
            bands_total=bands_total,
            span=span,
            largest_uncovered_stretch=stretch,
        )
    return replace(result, priority_taken=rest.priority_taken)


@dataclass(frozen=True)
class TargetSelection:
    """One selected entry, with what its TARGET contributes to the reading.

    ``rank`` is the entry's position in the producer's order within its target
    (1-based) and ``population`` the number the RECORD holds for that target —
    not the number shown. ``cut`` is true only when the target's population is
    not fully briefed, so a population that fits the budget renders exactly as
    before (#3373 control).
    """

    entry: Any
    target: str = ""
    rank: int = 0
    population: int = 0
    cut: bool = False


def select_across_targets(
    entries: Sequence[Any],
    n: int,
    target_key: str = "target_arg_id",
) -> List[TargetSelection]:
    """#3373 — take one entry per TARGET before any target takes a second.

    The counter-argument phase writes its output target by target, so the
    briefing's ``[:n]`` held the first targets' entries and nothing beyond
    them: on the R1137a record, 15 counters over 4 units out of 43 over 10,
    and the writer counted its briefing (« Cinq » for a unit carrying six).

    Every target is served in rounds — the first entry of each target, then
    the second of each, and so on — so no target is invisible while another
    is doubled, as long as the targets fit the budget. Within a target the
    producer's order holds. Entries that name no target are served after the
    targeted ones: they carry no population to state (a real rebuttal, merely
    unanchored — #3201), and they never crowd out a countered unit.

    The rounds decide WHAT is briefed; the producer's order decides WHERE it
    prints (R1140 rework). The round-robin interleaves targets; the returned
    list re-sorts the targeted picks by each entry's original index in
    ``entries``, and the unanchored follow in producer order. A population
    that fits therefore renders block for block as before, and under a cut
    each target's lines stay contiguous — the writer counts a run of lines,
    not a scatter.

    The budget is real and unchanged: never more than ``n``.
    """
    if n <= 0:
        return []
    groups: Dict[str, List[Tuple[int, Any]]] = {}
    unanchored: List[Tuple[int, Any]] = []
    for index, entry in enumerate(entries):
        target = ""
        if isinstance(entry, dict):
            value = entry.get(target_key)
            if isinstance(value, str):
                target = value.strip()
        else:
            value = getattr(entry, target_key, None)
            if isinstance(value, str):
                target = value.strip()
        if target:
            groups.setdefault(target, []).append((index, entry))
        else:
            unanchored.append((index, entry))

    populations = {target: len(items) for target, items in groups.items()}
    targeted: List[Tuple[int, TargetSelection]] = []
    round_index = 0
    while len(targeted) < n:
        progressed = False
        for target, items in groups.items():
            if round_index < len(items):
                progressed = True
                rank = round_index + 1
                origin, entry = items[round_index]
                targeted.append(
                    (
                        origin,
                        TargetSelection(
                            entry=entry,
                            target=target,
                            rank=rank,
                            population=populations[target],
                        ),
                    )
                )
                if len(targeted) >= n:
                    break
        if not progressed:
            break
        round_index += 1

    unanchored_picks = [
        TargetSelection(entry=entry, target="", rank=0, population=0)
        for _, entry in unanchored[: max(0, n - len(targeted))]
    ]

    # R1140 — the producer's order decides WHERE: the round-robin's picks
    # re-sorted by their original index in ``entries`` (stable for entries a
    # target serves in order, since ``items`` itself is index-ascending), the
    # unanchored already in producer order.
    selected: List[TargetSelection] = [
        item for _, item in sorted(targeted, key=lambda pair: pair[0])
    ] + unanchored_picks

    # #3373 rework (R1139) — ``cut`` is decided on WHAT IS SHOWN, never on the
    # rank. Comparing the rank against the population marked every line of a
    # target but its last, even when the target was briefed whole: 12 counters
    # over 5 targets under a cap of 15 produced 7 lines flagged onto a cut that
    # never happened. A target is cut exactly when the briefing shows fewer of
    # its entries than the record holds.
    shown = Counter(item.target for item in selected if item.target)
    selected = [
        replace(item, cut=shown[item.target] < item.population) if item.target else item
        for item in selected
    ]

    return selected


def coverage_figure(
    units: Sequence[SelectableUnit],
    text_length: Optional[int] = None,
    band_count: Optional[int] = None,
) -> Tuple[int, int, Optional[Tuple[float, float]], Optional[float]]:
    """The coverage figure of a GIVEN population — not of a selection.

    ``select_for_budget`` measures what a budget KEPT; this measures what a
    population ALREADY IS. A phase that does not select but CONSUMES (the
    governance vote: its options are the units the quality phase scored, not
    a fresh pick) still has a coverage — it must be measurable on the very
    units it consumed, or the record names another set.

    Same geometry, same honesty rules as the recorded path: fixed text bands
    when the text length is known (the span then says HOW THIN the covered
    fraction is), no bands and no span without it (a fraction of an unknown
    text would be invented), and a unit without an offset claims no position.

    Returns ``(bands_covered, bands_total, span, largest_uncovered_stretch)``.
    """
    positioned = [u for u in units if isinstance(u.offset, int)]
    offsets = [int(u.offset or 0) for u in positioned]
    bands_total = 0
    bands_covered = 0
    spans = _positioned_spans(positioned, text_length)
    span = _span_fraction(spans, text_length)
    if text_length and positioned:
        bands = band_count if band_count is not None else 3
        bands_total = bands
        bands_covered = len({_text_band(o, text_length, bands) for o in offsets})
    return (
        bands_covered,
        bands_total,
        span,
        _largest_uncovered_stretch(spans, text_length),
    )


def state_text_length(state: Any) -> Optional[int]:
    """``len(state.raw_text)`` when the state carries the source text, else
    ``None`` — the ONE way call sites hand the text length to the selector,
    so recorded coverage is always in text terms (#2887 review)."""
    raw = getattr(state, "raw_text", None)
    return len(raw) if isinstance(raw, str) and raw else None


def merged_population_units(
    state: Any, fallback_args: Optional[Sequence[Any]] = None
) -> List[SelectableUnit]:
    """The ONE population: every unit in ``identified_arguments``, either
    producer, with its provenance offset where one was recorded.

    #2850's two-producers-under-one-key defect meant downstream phases read
    whichever producer their context happened to carry — the extract output
    (llm_extract alone) on the quality/JTMS/PL-FOL paths. This builder reads
    the merged state population. ``fallback_args`` (the extract phase's own
    output) only serves a context with no state object: there the units mint
    positional ids, as before, and carry no offsets — the named absence.
    """
    identified = getattr(state, "identified_arguments", None)
    if isinstance(identified, dict) and identified:
        provenance = getattr(state, "argument_provenance", {}) or {}
        if not isinstance(provenance, dict):
            # A side-table that is not a mapping is a named absence for every
            # unit — never a crash in the selector, never a fabricated
            # position (measured: a MagicMock state reached this line and
            # sorted MagicMocks).
            provenance = {}
        units: List[SelectableUnit] = []
        for arg_id, text in identified.items():
            prov = provenance.get(arg_id, {})
            if not isinstance(prov, dict):
                prov = {}
            units.append(
                SelectableUnit(
                    unit_id=str(arg_id),
                    text=str(text),
                    producer=str(prov.get("producer", "")),
                    offset=prov.get("offset"),
                    source_quote=str(prov.get("source_quote", "")),
                )
            )
        return units
    if fallback_args:
        return [
            SelectableUnit(
                unit_id=f"arg_{i + 1}",
                text=str(a.get("text", a) if isinstance(a, dict) else a),
                producer="llm_extract" if isinstance(a, dict) else "",
                source_quote=(
                    str(a.get("source_quote", "")) if isinstance(a, dict) else ""
                ),
            )
            for i, a in enumerate(fallback_args)
        ]
    return []


# ---------------------------------------------------------------------------
# #3903 — the formal lenses' shared priority set
# ---------------------------------------------------------------------------

#: #3903 — the arms of the formal lenses' shared priority set: a closed
#: vocabulary. ``FORMAL_PRIORITY_OFF`` is today's selection.
FORMAL_PRIORITY_OFF = "off"
FORMAL_PRIORITY_HALF_SEATS = "half_seats"
FORMAL_PRIORITY_EVERY_TARGET = "every_target"
FORMAL_PRIORITY_PILLARS = "pillars"
FORMAL_PRIORITY_ARMS = (
    FORMAL_PRIORITY_OFF,
    FORMAL_PRIORITY_HALF_SEATS,
    FORMAL_PRIORITY_EVERY_TARGET,
    FORMAL_PRIORITY_PILLARS,
)


def speaker_target_unit_ids(
    state: Any, population: Sequence[SelectableUnit]
) -> FrozenSet[str]:
    """#3903 — the units the speaker's OWN sophismes target: the priority set
    the formal lenses share. One producer, no model call.

    The measured fact this answers (the coordinator, cycle 24): the fallacy
    lens flags 60 targeted units over the panel, and the JTMS population —
    stratified by position — holds 17 of them. A convergence is named when
    THREE lenses tell the same passage (``MIN_NAMED_LENSES``); on no unit did
    more than three lenses meet. What the convergence lacked was not credit
    but a third lens on the passage the fallacy lens already flags.

    A detection names the unit it contests (``target_argument_id``) and whose
    move it is (``is_speaker_move``, #3180's one predicate — the rule
    ``lens_signals`` reads the fallacy lens with). The set keeps the targets
    that are units of ``population``: a detection whose target is not an
    identified unit names nothing a formal lens could examine. A reported,
    character, audience or editorial move is not the speaker's, and the
    convergence reader does not count it on the fallacy lens: its target
    earns no seat here either.

    Deterministic from the state: the production seam and the panel replay
    re-derive the same set.
    """
    from argumentation_analysis.core.fallacy_attribution import is_speaker_move

    fallacies = getattr(state, "identified_fallacies", None)
    if not isinstance(fallacies, dict) or not fallacies:
        return frozenset()
    known = {str(u.unit_id) for u in population}
    targets: Set[str] = set()
    for record in fallacies.values():
        if not isinstance(record, dict) or not is_speaker_move(record):
            continue
        target = record.get("target_argument_id")
        if isinstance(target, str) and target in known:
            targets.add(target)
    return frozenset(str(t) for t in targets)


def central_claim_records(
    state: Any,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """#4079 — the speaker's central claims, ranked once for every reader.

    The rank is WITHIN the role, over ``speaker_moves`` in document order. An
    unlocated claim keeps its rank and is returned apart: the second reader
    (#4079's fallacy join) must never shift a claim because another one has
    no offset. ``reading`` is the first reading's own words, kept for the
    writers and never re-worded here.
    """
    from argumentation_analysis.agents.core.reading import speaker_moves

    records: List[Dict[str, Any]] = []
    unlocated: List[Dict[str, Any]] = []
    counts: Dict[str, int] = {}
    for move in speaker_moves(state):
        role = str(move.get("slot") or "")
        if role not in ("thesis", "mechanism", "pillar"):
            continue
        claim = {
            "role": role,
            "index": counts.get(role, 0),
            "reading": str(move.get("reading") or ""),
        }
        counts[role] = counts.get(role, 0) + 1
        offset = move.get("offset")
        quote = str(move.get("quote") or "")
        if (
            not isinstance(offset, int)
            or isinstance(offset, bool)
            or offset < 0
            or not quote
        ):
            claim["extent"] = None
            unlocated.append({"role": role, "index": claim["index"]})
        else:
            claim["extent"] = (offset, offset + len(quote))
        records.append(claim)
    return records, unlocated


def central_claim_seats(
    state: Any, population: Sequence[SelectableUnit]
) -> Tuple[Dict[str, List[Dict[str, Any]]], List[Dict[str, Any]], int]:
    """#4064 — one best-overlapping unit per located central claim.

    The paid prototype chose the unit with the largest overlap divided by the
    union's extent. Production reads the already-recorded extents through
    ``unit_extent`` (the prototype re-located unit quotes instead): no text
    search, no model, no neighbour substituted for a claim without a unit.
    Several claims may share a unit; it still consumes one seat. An editorial
    move is excluded through the reading's own predicate (#4067 on main):
    ``speaker_moves`` keeps the speaker default on old states and on a future
    writer that drops the editorial moves entirely, so the arm behaves the
    same with and without that field. The index is the claim's rank WITHIN
    ITS ROLE, counted over every speaker move of that role in the reading's
    document order — a claim without a located passage still consumes its
    rank, so a seated pillar's index never shifts because another one was
    unlocated or lost to a seat shortage.

    Returns ``(unit_id -> claim roles, claims without a unit, named count)``.
    Only opaque ids and roles cross this seam; a quote or a document passage
    never enters the record.
    """
    records, _unlocated = central_claim_records(state)
    missing: List[Dict[str, Any]] = []
    seats: Dict[str, List[Dict[str, Any]]] = {}
    extents = {
        str(unit.unit_id): extent
        for unit in population
        if (extent := unit_extent(unit, str(unit.text or ""))) is not None
    }
    for claim in records:
        opaque = {"role": claim["role"], "index": claim["index"]}
        claim_span = claim["extent"]
        if claim_span is None:
            missing.append(opaque)
            continue
        best: Optional[Tuple[float, str]] = None
        for unit_id, extent in extents.items():
            overlap = min(extent[1], claim_span[1]) - max(extent[0], claim_span[0])
            if overlap <= 0:
                continue
            union = max(extent[1], claim_span[1]) - min(extent[0], claim_span[0])
            candidate = (overlap / union, unit_id)
            if best is None or candidate > best:
                best = candidate
        if best is None:
            missing.append(opaque)
        else:
            seats.setdefault(best[1], []).append(opaque)
    return seats, missing, len(records)


# ---------------------------------------------------------------------------
# #4081 — every budgeted site, central claims first (off by default)
# ---------------------------------------------------------------------------

#: #4081 — name of the environment variable that arms the budgeted sites'
#: shared priority set in production selection (:func:`budgeted_selection`):
#: the passage that states each central claim. Same shape as
#: ``ARGUMENTATION_FORMAL_PRIORITY``: a RUN-TIME option with a closed
#: vocabulary. Unset or blank keeps today's selection byte-identical.
BUDGET_PRIORITY_ENV_VAR = "ARGUMENTATION_BUDGET_PRIORITY"

#: The arms, a closed vocabulary. ``BUDGET_PRIORITY_OFF`` is today's selection.
BUDGET_PRIORITY_OFF = "off"
BUDGET_PRIORITY_CENTRAL_CLAIMS = "central_claims"
BUDGET_PRIORITY_ARMS = (BUDGET_PRIORITY_OFF, BUDGET_PRIORITY_CENTRAL_CLAIMS)

#: The values that keep the selection unarmed, lowercased; a blank value too.
_BUDGET_PRIORITY_UNARMED = frozenset({"0", "false", "no", "off"})

#: The fields an ARMED site's coverage record adds. Nothing under ``off``:
#: the unarmed record keeps every byte it had before the arm existed.
BUDGET_PRIORITY_ARM_KEY = "budget_priority_arm"
BUDGET_PRIORITY_SEATS_KEY = "budget_priority_seats_taken"
BUDGET_PRIORITY_NO_READING_KEY = "budget_priority_no_reading"


def parse_budget_priority_value(
    raw: str, env_var: str = BUDGET_PRIORITY_ENV_VAR
) -> str:
    """Parse ONE candidate value of the budget-priority switch (#4081).

    Pure parser — no environment read. The pipeline resolves it once per
    run, at setup. Absent, blank and the explicit no values are ``off``, so
    the default arm is today's selection. ``central_claims`` is the only
    arm, by one spelling: a bare ``yes`` names no arm and is refused like
    every other unknown value — guessing one would run an arm nobody asked
    for.
    """
    value = (raw or "").strip().lower()
    if not value or value in _BUDGET_PRIORITY_UNARMED:
        return BUDGET_PRIORITY_OFF
    if value == BUDGET_PRIORITY_CENTRAL_CLAIMS:
        return BUDGET_PRIORITY_CENTRAL_CLAIMS
    raise ValueError(
        f"{env_var}={value!r} is not a recognised arm "
        f"(arms: {sorted(BUDGET_PRIORITY_ARMS)}, no: "
        f"{sorted(_BUDGET_PRIORITY_UNARMED)}) — refusing to run an "
        "ambiguous arm of the paired draw"
    )


def budget_priority_from_env(env_var: str = BUDGET_PRIORITY_ENV_VAR) -> str:
    """Read the switch from the environment (#4081) — the parser's
    environment half.

    Called ONCE per run, at pipeline setup. The selection seam does NOT call
    this: it reads the resolved arm from the state, never the environment
    mid-phase (a mid-phase raise would only kill one site while the run
    still spent its cycle).
    """
    return parse_budget_priority_value(os.environ.get(env_var, ""), env_var=env_var)


def budget_priority_state_value(arm: str) -> str:
    """The arm as the state names it: ``""`` is the control.

    Same rule as the #4079 occurrence arm: a control run's summary keeps
    every byte it had before the arm existed, so the field is empty, never
    ``off`` (two CI guards count a non-empty default as content).
    """
    return "" if arm == BUDGET_PRIORITY_OFF else arm


def budget_priority_armed(state: Any) -> bool:
    """#4081 — did the SETUP arm the central-claims priority on this state?

    Reads ``budget_priority_armed`` and nothing else: a state that does not
    carry the field (a bare context, a recorded state of an earlier cycle, a
    stateless fallback) is unarmed. The field is ``""`` for the control.
    """
    return getattr(state, "budget_priority_armed", "") == BUDGET_PRIORITY_CENTRAL_CLAIMS


#: What a prompt or a trace line calls a budgeted pick when the arm is on.
#: Unarmed, each site keeps its own words (:func:`budget_priority_pick_label`
#: returns the caller's), so no prompt moves under ``off``.
BUDGET_PRIORITY_PICK_LABEL = (
    "revendications centrales d'abord, puis sélection stratifiée"
)


def budget_priority_pick_label(state: Any, unarmed: str) -> str:
    """#4081 — the words that name a budgeted site's pick, truthfully.

    A prompt header or a trace summary that says ``unarmed`` about an armed
    selection would tell the model, and the reader, that the units were
    spread over the text when the central claims took their seats first.
    """
    if budget_priority_armed(state):
        return BUDGET_PRIORITY_PICK_LABEL
    return unarmed


def unit_states_claim(unit_span: Tuple[int, int], claim_span: Tuple[int, int]) -> bool:
    """#4079's rule, ONE spelling: does a passage state a claim?

    Yes when the overlap of the two extents covers at least half of the
    SHORTER of the two — a passage that merely clips a claim's edge does not
    state it. Shared by the act reader (``carrying_fallacies``) and by the
    #4081 replay, which counts a claim as examined by this rule and no
    other. Both spans are ``(start, end)`` character offsets.
    """
    overlap = min(unit_span[1], claim_span[1]) - max(unit_span[0], claim_span[0])
    return overlap > 0 and overlap * 2 >= min(
        unit_span[1] - unit_span[0], claim_span[1] - claim_span[0]
    )


def central_claim_priority_ids(
    state: Any, population: Sequence[SelectableUnit]
) -> FrozenSet[str]:
    """#4081 — the ONE producer of the priority set: one unit per central claim.

    It IS :func:`central_claim_seats` — the unit of each located claim under
    the best-overlap rule #4064 seats the pillars frame with — read here and
    never re-derived: two producers of "which passage states this claim"
    would drift apart. Several claims on one unit share its seat; a claim
    without a located unit contributes no id.
    """
    seats, _missing, _named = central_claim_seats(state, population)
    return frozenset(seats)


def budgeted_selection(
    state: Any, units: Sequence[SelectableUnit], n: int
) -> SelectionResult:
    """#4081 — the selection a budgeted site makes at its budget ``n``.

    The one seam of every site #4081 lists. Unarmed (the default), this is
    the literal call each site made before: same ids, same order, same
    coverage figure. Armed, the unit of each located central claim goes
    through the selector's existing ``priority_unit_ids`` seam — a missing
    claim unit takes the place of a picked non-claim unit — so the budget
    never moves, the result stays in text order, and the bands, the span and
    the largest unseen stretch are the selector's own, measured on the units
    it finally holds (#3915). ``priority_taken`` is the number of seats the
    claims got.

    An armed state with no reading to seat (a workflow without the
    ``first_reading`` phase, a reading that produced no move) names no claim
    unit, so the selection is today's; :func:`budget_priority_record` then
    says why instead of letting a zero read as the arm's effect.
    """
    text_length = state_text_length(state)
    if not budget_priority_armed(state):
        return select_for_budget(units, n, text_length=text_length)
    return select_for_budget(
        units,
        n,
        text_length=text_length,
        priority_unit_ids=central_claim_priority_ids(state, units),
    )


def budget_priority_record(state: Any, seats_taken: int) -> Optional[Dict[str, Any]]:
    """#4081 — the fields an ARMED site's coverage record adds; ``None`` unarmed.

    ``seats_taken`` is the count the caller measured on the units it really
    holds (the selector's ``priority_taken``, or the vote's own count over
    the units it consumed). Under ``off`` the return is ``None``, so the
    site's record keeps every byte it had. The arm is named, and so is a
    reading that gave it nothing to seat — the reading's own status, never
    one invented here. Opaque values only: no passage crosses this seam.
    """
    if not budget_priority_armed(state):
        return None
    record: Dict[str, Any] = {
        BUDGET_PRIORITY_ARM_KEY: BUDGET_PRIORITY_CENTRAL_CLAIMS,
        BUDGET_PRIORITY_SEATS_KEY: int(seats_taken),
    }
    absent = first_reading_absence(state)
    if absent is not None:
        record[BUDGET_PRIORITY_NO_READING_KEY] = absent
    return record


def first_reading_record(state: Any) -> Optional[Dict[str, Any]]:
    """The state's first-reading record, one accessor for the dict or the object.

    ``None`` means the state never carried the producer's record at all — a
    workflow without the ``first_reading`` phase, or a bare context.
    """
    record = getattr(state, "defining_moves", None)
    if isinstance(state, dict):
        record = state.get("defining_moves")
    return record if isinstance(record, dict) else None


#: #4064 — the sentence the record carries when the pillars arm found no
#: reading to seat. One spelling, the one the issue asks for.
PILLARS_FALLBACK = "no first reading available"


def first_reading_absence(state: Any) -> Optional[str]:
    """#4064 — why the pillars arm has no first reading to seat, or ``None``.

    The producer discriminates ``status`` on purpose (#3096): a reading that
    ran and failed must never read as "completed, nothing found". The reason
    returned here is therefore the record's own, never one invented here:

    * ``None`` — a reading is available: it kept at least one move, or it ran
      to ``ok`` and found none (an available reading that names no central
      claim is the record's ``claims_named: 0``, not a fallback);
    * ``"absent"`` — the state carries no reading record (a workflow without
      the ``first_reading`` phase, a bare context);
    * a status — the reading did not produce one: the untouched ``no_llm``
      default (phase skipped, ablated, no provider), or a run that stopped
      (``timeout``, ``llm_error``, ``parse_error``, ``phase_failed`` …);
    * ``"malformed"`` — a record whose ``moves`` is not a list cannot be read
      as a reading.

    A reading with moves is available whatever its status: a reply cut at its
    cap keeps the objects written before the cut, and those are the speaker's.
    """
    record = first_reading_record(state)
    if record is None:
        return "absent"
    status = str(record.get("status") or "").strip() or "no_llm"
    moves = record.get("moves")
    if not isinstance(moves, list):
        return "malformed"
    if moves or status == "ok":
        return None
    return status


def formal_pillar_record(state: Any, units: Sequence[SelectableUnit]) -> Dict[str, Any]:
    """#4064 — the frame's opaque claim-seat record, or its visible fallback.

    The fallback is a fact about the READING, not a silent switch: the arm is
    named as asked, ``formal_priority_fallback`` says the absence in one
    spelling, ``formal_priority_fallback_reason`` carries the reading's own
    status, and ``formal_priority_fallback_arm`` names the selection that
    ran. No document text: unit ids, roles and ranks only.
    """
    reason = first_reading_absence(state)
    if reason is not None:
        return {
            "formal_priority_arm": FORMAL_PRIORITY_PILLARS,
            "formal_priority_fallback": PILLARS_FALLBACK,
            "formal_priority_fallback_reason": reason,
            "formal_priority_fallback_arm": FORMAL_PRIORITY_OFF,
            "formal_priority_seats": [],
            "formal_priority_claims_named": 0,
            "formal_priority_claims_without_unit": [],
        }
    seats, missing, named = central_claim_seats(state, units)
    rank = {str(unit.unit_id): index for index, unit in enumerate(units)}
    return {
        "formal_priority_arm": FORMAL_PRIORITY_PILLARS,
        "formal_priority_seats": [
            {"unit_id": unit_id, "claims": claims}
            for unit_id, claims in sorted(seats.items(), key=lambda item: rank[item[0]])
        ],
        "formal_priority_claims_named": named,
        "formal_priority_claims_without_unit": missing,
    }


def pillar_record_for_selection(
    record: Dict[str, Any], selected: Sequence[SelectableUnit]
) -> Dict[str, Any]:
    """#4064 — the record restricted to the seats this ONE selection holds.

    The record is written beside the units the frame ACTUALLY submitted: a
    claim whose unit lost its seat to the budget (more claim units than
    seats) is not named as seated. Only the SEAT list is cut — the claim
    stays counted in ``formal_priority_claims_named``.
    """
    kept = {str(unit.unit_id) for unit in selected}
    return dict(
        record,
        formal_priority_seats=[
            seat
            for seat in record.get("formal_priority_seats") or []
            if seat.get("unit_id") in kept
        ],
    )


def pillar_seat_selection(
    state: Any, units: Sequence[SelectableUnit], n: int
) -> Tuple[SelectionResult, Optional[Dict[str, Any]]]:
    """#4064 — the frame selection under the resolved arm, and its claim record.

    One call for the AF frame: the arm is read from the state (never the
    environment), a missing first reading runs the ``off`` frame through the
    SAME predicate the record reports, and the record is cut to the units the
    selection actually kept. ``record`` is ``None`` under every other arm, so
    an unarmed site writes exactly what it wrote before.
    """
    if getattr(state, "formal_priority_armed", "") != FORMAL_PRIORITY_PILLARS:
        return (
            formal_lens_selection(
                state, units, n, getattr(state, "formal_priority_armed", "") or ""
            ),
            None,
        )
    record = formal_pillar_record(state, units)
    arm = (
        FORMAL_PRIORITY_OFF
        if record.get("formal_priority_fallback")
        else FORMAL_PRIORITY_PILLARS
    )
    result = formal_lens_selection(state, units, n, arm)
    return result, pillar_record_for_selection(record, result.selected)


def _selection_in_text_order(
    selected: Sequence[SelectableUnit], units: Sequence[SelectableUnit]
) -> List[SelectableUnit]:
    """The selector's own return order over a union: positioned units by
    offset, ties by the population's order, offset-less units last."""
    rank = {str(u.unit_id): i for i, u in enumerate(units)}

    def _key(unit: SelectableUnit) -> Tuple[int, int, int]:
        if unit.offset is None:
            return (1, 0, rank[str(unit.unit_id)])
        return (0, int(unit.offset or 0), rank[str(unit.unit_id)])

    return sorted(selected, key=_key)


def _pillar_frame_selection(
    state: Any,
    units: Sequence[SelectableUnit],
    n: int,
    text_length: Optional[int],
    targets: FrozenSet[str],
) -> SelectionResult:
    """The measured #4064 frame: ``off`` plus one unit per central claim.

    The paid prototype kept the recorded 40-unit frame and made room by
    dropping non-claim units at even intervals, preferring units no detected
    speaker's fallacy targets. This is deliberately NOT the generic
    ``priority_unit_ids`` swap, whose victim order is text-distance based:
    the arm shipped here is the arm that was measured. The baseline remains
    the exact unarmed selection, and no non-claim unit is added.
    """
    baseline = select_for_budget(units, n, text_length=text_length)
    if n <= 0 or not targets:
        return baseline
    selected = list(baseline.selected)
    selected_ids = {str(unit.unit_id) for unit in selected}
    # A claim unit carries an offset (it has an extent to overlap with), so
    # whenever one is missing from the baseline the baseline is full of
    # positioned units: the offset-less tail never holds a seat here.
    additions = [
        unit
        for unit in _selection_in_text_order(units, units)
        if str(unit.unit_id) in targets and str(unit.unit_id) not in selected_ids
    ]
    if not additions:
        return replace(baseline, priority_taken=len(selected_ids & targets))
    protected = speaker_target_unit_ids(state, units)
    victims = [
        unit
        for unit in selected
        if str(unit.unit_id) not in targets and str(unit.unit_id) not in protected
    ]
    drop = min(len(additions), max(0, len(selected) + len(additions) - n))
    if len(victims) < drop:
        victims += [
            unit
            for unit in selected
            if str(unit.unit_id) not in targets
            and str(unit.unit_id) in protected
            and unit not in victims
        ]
    drop = min(drop, len(victims))
    dropped = (
        {str(victims[int(j * len(victims) / drop)].unit_id) for j in range(drop)}
        if drop
        else set()
    )
    # More claims than seats is a real budget boundary: the claim units enter
    # in text order and the record only names those actually kept.
    room = max(0, n - (len(selected) - len(dropped)))
    additions = additions[:room]
    selected = [unit for unit in selected if str(unit.unit_id) not in dropped]
    selected = _selection_in_text_order(selected + additions, units)
    result = SelectionResult(tuple(selected), len(selected), len(units), 0, 0)
    if text_length is not None:
        bands_covered, bands_total, span, stretch = coverage_figure(
            selected, text_length
        )
        result = replace(
            result,
            bands_covered=bands_covered,
            bands_total=bands_total,
            span=span,
            largest_uncovered_stretch=stretch,
        )
    return replace(
        result,
        priority_taken=sum(1 for unit in selected if str(unit.unit_id) in targets),
    )


def formal_lens_selection(
    state: Any,
    units: Sequence[SelectableUnit],
    n: int,
    arm: str = FORMAL_PRIORITY_OFF,
) -> SelectionResult:
    """#3903 — the selection a formal lens makes at budget ``n``, under ``arm``.

    The one seam of the JTMS, the ASPIC+ rule and the AF-frame selections.
    The budget never moves: every arm returns at most ``n`` units.

    - Unarmed (``""`` or ``FORMAL_PRIORITY_OFF`` — the default): the exact
      call the three sites made before, so the selection, its order and its
      coverage record are byte-identical to today's.
    - ``every_target``: the speaker's targets go through the selector's
      existing ``priority_unit_ids`` seam — each target the stratified pass
      left out takes the seat of the picked non-target that comes FIRST in
      the text (the seam's victim order when no span is given).
    - ``half_seats``: at most half the seats go to the targets, themselves
      stratified over the text; the rest go to the other units, stratified
      too. A seat one family cannot fill returns to the other.

    With no target among the units, every arm is today's selection.

    Both armed results report the coverage of the units they FINALLY hold:
    ``every_target`` returns the selector's own figure — it counts the bands
    of the picks after the swap (#3915) — and ``half_seats`` is measured with
    ``coverage_figure`` on the union of its two selections. ``pillars`` keeps
    the unarmed frame and makes room at even intervals, as the paid prototype
    did. The unarmed result is returned untouched — its figure is the recorded
    one.
    """
    text_length = state_text_length(state)
    if not arm or arm == FORMAL_PRIORITY_OFF:
        return select_for_budget(units, n, text_length=text_length)
    if arm not in (
        FORMAL_PRIORITY_HALF_SEATS,
        FORMAL_PRIORITY_EVERY_TARGET,
        FORMAL_PRIORITY_PILLARS,
    ):
        raise ValueError(
            f"formal_lens_selection: unknown arm {arm!r} — the arms are "
            f"{list(FORMAL_PRIORITY_ARMS)}"
        )
    if arm == FORMAL_PRIORITY_PILLARS:
        seats, _missing, _named = central_claim_seats(state, units)
        targets = frozenset(seats)
    else:
        targets = speaker_target_unit_ids(state, units)
    if not targets:
        return select_for_budget(units, n, text_length=text_length)
    if arm == FORMAL_PRIORITY_PILLARS:
        return _pillar_frame_selection(state, units, n, text_length, targets)
    if arm == FORMAL_PRIORITY_EVERY_TARGET:
        result = select_for_budget(
            units, n, text_length=text_length, priority_unit_ids=targets
        )
        selected = list(result.selected)
    else:
        targeted = [u for u in units if u.unit_id in targets]
        other = [u for u in units if u.unit_id not in targets]
        seat_targets = min(len(targeted), n // 2)
        seat_other = min(len(other), n - seat_targets)
        seat_targets = min(
            len(targeted), seat_targets + (n - seat_targets - seat_other)
        )
        first = select_for_budget(targeted, seat_targets, text_length=text_length)
        second = select_for_budget(other, n - seat_targets, text_length=text_length)
        selected = _selection_in_text_order(
            list(first.selected) + list(second.selected), units
        )
        result = SelectionResult(tuple(selected), len(selected), len(units), 0, 0)
        if text_length is not None:
            bands_covered, bands_total, span, stretch = coverage_figure(
                selected, text_length
            )
            result = replace(
                result,
                bands_covered=bands_covered,
                bands_total=bands_total,
                span=span,
                largest_uncovered_stretch=stretch,
            )
    return replace(
        result,
        priority_taken=sum(1 for u in selected if u.unit_id in targets),
    )


#: #3518 — the anchored units' id namespace, minted by the ONE producer below.
#: Cannot collide with the extraction's ``arg_N``/``paragraph_N`` namespaces;
#: ``reading_{index}`` names a move by its index in ``defining_moves`` order.
ANCHORED_UNIT_ID_PREFIX = "reading_"
#: #4138 — the same producer supplies the passages « À lire d'abord » names;
#: ``warned_{index}`` names one by its place in the section's items.
WARNED_UNIT_ID_PREFIX = "warned_"
SUPPLIED_UNIT_ID_PREFIXES = (ANCHORED_UNIT_ID_PREFIX, WARNED_UNIT_ID_PREFIX)


def _positioned(units: Sequence[SelectableUnit]) -> List[SelectableUnit]:
    """The units that claim a position — the only ones "overlap" can read."""
    return [
        u for u in units if isinstance(u.offset, int) and not isinstance(u.offset, bool)
    ]


def _read_first_passages(state: Any) -> List[Tuple[int, int, str]]:
    """``(index, offset, words)`` of each passage the section names.

    The record keeps each quote with its spaces collapsed, so the words are
    taken back from the document at the recorded offset.
    """
    from argumentation_analysis.agents.core.reading.read_first import locate_quote

    if isinstance(state, dict):
        record, raw = state.get("read_first"), state.get("raw_text")
    else:
        record = getattr(state, "read_first", None)
        raw = getattr(state, "raw_text", None)
    if not isinstance(record, dict):
        return []
    raw = str(raw or "")
    passages: List[Tuple[int, int, str]] = []
    for index, item in enumerate(record.get("items") or []):
        if not isinstance(item, dict):
            continue
        offset = item.get("offset")
        quote = str(item.get("quote") or "")
        if not isinstance(offset, int) or isinstance(offset, bool) or not quote:
            continue
        found = locate_quote(raw[offset:], quote)
        if found is None:
            continue
        start, end = offset + found[0], offset + found[1]
        passages.append((index, start, raw[start:end]))
    return passages


def _is_the_passage(unit: SelectableUnit, start: int, end: int) -> bool:
    """A unit stands for a passage when what they share covers at least half of
    the longer of the two. A long unit that only holds the passage does not:
    the lens reads what it is handed."""
    if not isinstance(unit.offset, int) or not unit.source_quote:
        return False
    unit_end = unit.offset + len(unit.source_quote)
    shared = min(unit_end, end) - max(unit.offset, start)
    return shared > 0 and shared * 2 >= max(unit_end - unit.offset, end - start)


def read_first_seats(
    state: Any, population: Sequence[SelectableUnit]
) -> Tuple[List[str], List[SelectableUnit]]:
    """#4138 — the units that seat the section's passages: ``(ids, new units)``.

    A passage takes the unit of ``population`` that is it, and otherwise
    becomes a unit of its own. ``([], [])`` when the section did not run or
    named nothing.
    """
    ids: List[str] = []
    added: List[SelectableUnit] = []
    for index, start, words in _read_first_passages(state):
        end = start + len(words)
        unit = next(
            (u for u in [*population, *added] if _is_the_passage(u, start, end)), None
        )
        if unit is None:
            unit = SelectableUnit(
                unit_id=f"{WARNED_UNIT_ID_PREFIX}{index}",
                text=words,
                producer="read_first",
                offset=start,
                source_quote=words,
            )
            added.append(unit)
        if unit.unit_id not in ids:
            ids.append(unit.unit_id)
    return ids, added


def anchored_units_for_named_moves(
    state: Any, population: Sequence[SelectableUnit]
) -> List[SelectableUnit]:
    """The units supplied where the extraction cut none: the first reading's
    anchors (#3518), then the passages of « À lire d'abord » (#4138,
    :func:`read_first_seats`). Deterministic from the state, and ``[]`` when
    neither supplies one.

    The section's units are built first: one of them shortens the extent of an
    earlier unit that has no source quote, and the anchors have to see the
    move that unit no longer covers.
    """
    warned = read_first_seats(state, population)[1]
    return _move_anchored_units(state, [*population, *warned]) + warned


def per_argument_selection(
    state: Any,
    population: Sequence[SelectableUnit],
    *,
    budget: Optional[int] = None,
    doc_length: Optional[int] = None,
    priority_spans: Optional[Sequence[Tuple[int, int]]] = None,
    priority_unit_ids: Optional[Collection[str]] = None,
) -> SelectionResult:
    """The per-argument pass's selection, the one production and the panel
    replay both call.

    The passages of « À lire d'abord » are seated first (#4138), and the
    budget grows by the number of seats so they take no named move's place
    (``examined_unit_budget``). ``budget`` overrides it (a replay at another
    size); ``doc_length`` sizes it when the state carries no text.
    """
    from argumentation_analysis.agents.core.reading import examined_unit_budget
    from argumentation_analysis.core.reading_window import per_argument_unit_budget

    seat_ids = read_first_seats(state, population)[0]
    text_length = state_text_length(state)
    if budget is None:
        budget = examined_unit_budget(state, seats=len(seat_ids))
    if budget is None:
        budget = per_argument_unit_budget(text_length or doc_length or 0)
    return select_with_seats(
        population,
        budget,
        seat_ids,
        text_length=text_length,
        priority_spans=priority_spans,
        priority_unit_ids=priority_unit_ids,
    )


def _move_anchored_units(
    state: Any, population: Sequence[SelectableUnit]
) -> List[SelectableUnit]:
    """#3518 — the units the first reading's anchors supply where the
    extraction cut none.

    A named, positioned move whose span no population unit overlaps (the
    selector's own predicate — ``_unit_overlaps_spans`` over
    ``_population_starts``, the same geometry the residue reads) could never
    be examined, whatever the budget: there was nothing to examine. The
    anchor is verbatim and located (#3516), so the move SUPPLIES the unit:
    ``text`` and ``source_quote`` are the anchor (the descent window, #3376,
    centres on it), ``offset`` is the move's, ``producer`` names the first
    reading. One unit per passage: a later move over an already-anchored
    passage adds nothing. The id is the move's index in ``defining_moves``
    order — the same index the residue records — so every reader joins on it
    without a second mapping, and it cannot collide with the extraction's
    ``arg_N``/``paragraph_N`` namespaces.

    ONE producer, deterministic from the state: every consumer that must
    resolve these ids (the per-argument population, the coverage review's
    rows, the tier-2 binding, the fallacy target guard, the winner writer)
    re-derives the same list through this function. ``[]`` when the reading
    named nothing or every named move already overlaps a unit — the
    population stays byte-identical (the #3518 control).
    """
    from argumentation_analysis.agents.core.reading import (
        FIRST_READING_BASIS,
        defining_moves,
        is_editorial_move,
    )

    moves = defining_moves(state)
    if not moves:
        return []
    positioned = _positioned(list(population))
    starts = _population_starts([(u, u.offset or 0) for u in positioned])
    anchored: List[SelectableUnit] = []
    for index, move in enumerate(moves):
        # #4037 — an editor's or translator's note is context about the
        # document, never an argument to examine: it supplies no unit. The
        # index stays the move's own in ``defining_moves`` order, which the
        # ``reading_{index}`` ids are minted on.
        if is_editorial_move(move):
            continue
        offset = move.get("offset")
        quote = str(move.get("quote") or "")
        if not isinstance(offset, int) or isinstance(offset, bool) or not quote:
            continue
        span = (offset, offset + len(quote))
        if any(_unit_overlaps_spans(u, [span], starts) for u in positioned):
            continue
        if any(
            (u.offset or 0) < span[1]
            and (u.offset or 0) + len(u.source_quote or "") > span[0]
            for u in anchored
        ):
            continue
        anchored.append(
            SelectableUnit(
                unit_id=f"{ANCHORED_UNIT_ID_PREFIX}{index}",
                text=quote,
                producer=FIRST_READING_BASIS,
                offset=offset,
                source_quote=quote,
            )
        )
    return anchored


def anchored_unit_ids(state: Any) -> frozenset[str]:
    """The anchored units' ids, derived on the merged population — the ONE
    membership rule for writers that resolve a unit id (#3518: the fallacy
    target guard). Re-deriving is safe: the producer is deterministic from
    the state."""
    merged = merged_population_units(state)
    return frozenset(u.unit_id for u in anchored_units_for_named_moves(state, merged))


def anchored_unit_record(state: Any, unit_id: str) -> Optional[Dict[str, Any]]:
    """#3741 — the position record of ONE anchored unit, ``None`` for any other id.

    An anchored unit (#3518) carries its position in the unit the producer
    builds — ``offset`` and ``source_quote`` — and nowhere else: the state's
    ``argument_provenance`` holds the extraction's units only. A reader that
    resolves a unit's position through provenance alone therefore finds
    nothing for ``reading_N`` and reads the unit as UNPLACED. Measured on the
    panel: the per-argument walk's document frame was empty for every
    anchored unit, so #3742's editorial instruction never reached the two
    units that were then filed as the speaker's own move (c23a, doc_D), and
    #3428's premise frame and #3557's speaker frame were empty there too.

    This hands back the provenance-shaped entry a position reader expects
    (``offset``, ``source_quote``, ``producer``), re-derived through the ONE
    producer — deterministic from the state, so every reader joins on the
    same id and the same position. The namespace prefix is checked first: an
    id outside it is not anchored and costs no derivation. A caller with a
    provenance entry of its own reads THAT first; this is the fallback for
    the ids provenance does not carry.
    """
    if not str(unit_id or "").startswith(SUPPLIED_UNIT_ID_PREFIXES):
        return None
    merged = merged_population_units(state)
    for unit in anchored_units_for_named_moves(state, merged):
        if unit.unit_id == unit_id:
            return {
                "producer": unit.producer,
                "offset": unit.offset,
                "source_quote": unit.source_quote,
            }
    return None


def _paragraph_spans(raw: str) -> List[Tuple[int, int]]:
    """#3511 — the blank-line paragraph spans of a raw text.

    A paragraph runs from its first non-space character to the newline run
    that ends it (``\\n\\s*\\n`` separators). A text without a blank line is
    ONE paragraph — measured, not assumed: on the #3375 panel one long
    document carries no newline at all, so a "same paragraph" rule must
    degenerate gracefully there rather than crash.
    """
    spans: List[Tuple[int, int]] = []
    start = 0
    for match in _RE_BLANK_LINE.finditer(raw):
        end = match.start()
        if raw[start:end].strip():
            spans.append((start, end))
        start = match.end()
    if raw[start:].strip():
        spans.append((start, len(raw)))
    return spans


def _carries_quote_or_figure(unit: SelectableUnit) -> bool:
    """#3511 — a unit "carries evidence" when its text shows a quotation mark
    or a figure (the coordinator's candidate (b)). The test is a floor, not a
    discriminator: it passes 59–61 % of the positioned units on c13–c15."""
    return bool(_RE_QUOTE_OR_FIGURE.search((unit.source_quote or "") + "|" + unit.text))


def rests_on_unit_ids(
    state: Any, population: Sequence[SelectableUnit]
) -> frozenset[str]:
    """#3511 — the units a named claim RESTS ON, one rule, no model call.

    The measured fact this answers (the coordinator's class split, c11–c14):
    a move sits on an EVIDENCE passage 1 time in 23, on a claim passage 8 in
    28 — the evidence a claim draws from lies BESIDE the move, and on doc_B
    the reading anchors the claim "on the sentence just after" the evidence.
    The priority rule of #3395 therefore never reaches it: a unit only earns
    a seat by overlapping a move's span.

    The rule (candidate (b), "the unit that carries a quotation mark or a
    figure", the coordinator's State of 15/11, picked from the judged
    occurrences): for each positioned move, the nearest positioned unit that
    starts BEFORE the move in the SAME blank-line paragraph
    (``_paragraph_spans``), carries a quotation mark or a figure in its text,
    and does not already overlap a move — that one is already priority by
    #3395 and needs no second seat. One unit per move; a unit chosen by
    several moves counts once. A move first in its paragraph, or one whose
    paragraph holds no earlier carrier, contributes nothing.

    Why (b) and not (a), measured on the coordinator's ``occurrences.jsonl``
    (23 judged occurrences, 9 resting / 14 not): (a) "the unit just before
    the move" names a unit whose extent intersects the judged passage's unit
    5 times in 9, (b) 7 in 9, both with the same 2 in 14 false positives
    among the non-resting rows. Strict containment (the named unit starting
    exactly on the passage) is 0/9 and 1/9 — too strict a bar, since units
    overlap each other and the passage's text is often examined by a unit
    starting just inside it. The carrier filter buys the two extra rows.
    Apostrophes are not carriers: with them the filter passes 74–76 % of the
    positioned units on c13–c15 (59–61 % without), while the judged outcome
    is the same 7/9 and 2/14 with or without — French elision is not evidence.

    A move whose start falls outside every paragraph span falls back to the
    LAST paragraph (``paragraphs[-1]``), so the rule stays defined at the
    text's edge.

    Deterministic from the state, like every helper here: the selector's
    ``priority_unit_ids`` consumers re-derive the same set. The population
    passed is the selector's own (merged + anchors, #3518): no model call —
    the carrier test is a regular expression, so "rests on" stays decisive
    without one.
    """
    from argumentation_analysis.agents.core.reading import speaker_moves

    # #4037 — the SPEAKER's moves only: an editor's note is not a claim the
    # document rests on, and its span must not pull a unit into priority.
    moves = speaker_moves(state)
    if not moves:
        return frozenset()
    positioned = _positioned(list(population))
    if not positioned:
        return frozenset()
    starts = _population_starts([(u, u.offset or 0) for u in positioned])
    move_spans = [
        (int(offset), int(offset) + len(str(quote)))
        for offset, quote in ((m.get("offset"), m.get("quote") or "") for m in moves)
        if isinstance(offset, int) and not isinstance(offset, bool) and quote
    ]
    if not move_spans:
        return frozenset()
    already_priority = {
        u.unit_id
        for u in positioned
        if any(_unit_overlaps_spans(u, [span], starts) for span in move_spans)
    }
    raw = getattr(state, "raw_text", None)
    # No text to read paragraphs from: the whole text is one paragraph (the
    # degenerate-but-defined case; a state without raw_text still gets a
    # deterministic rule instead of an empty one).
    paragraphs = (
        _paragraph_spans(raw) if isinstance(raw, str) and raw else [(0, 1 << 60)]
    )
    chosen: List[str] = []
    for span in move_spans:
        paragraph = next(
            ((a, b) for a, b in paragraphs if a <= span[0] < b), paragraphs[-1]
        )
        candidates = [
            u
            for u in positioned
            if u.unit_id not in already_priority
            and paragraph[0] <= (u.offset or 0) < paragraph[1]
            and (u.offset or 0) < span[0]
            and _carries_quote_or_figure(u)
        ]
        if not candidates:
            continue
        nearest = max(candidates, key=lambda u: u.offset or 0)
        chosen.append(nearest.unit_id)
    return frozenset(chosen)


def named_move_residue(
    state: Any,
    selected_units: Sequence[SelectableUnit],
    population_units: Sequence[SelectableUnit],
) -> Dict[str, Any]:
    """#3511 (R1164 review §1+§2) — which named moves the examined set
    reached, and why the others did not: « nommé, non examiné » WITH its
    reason, never a silent truncation.

    The ONE producer, beside the geometry it reads: both writers call it —
    the per-argument selection (``invoke_callables``) and the winner reading
    (``_write_fallacy_winner_reading_to_state``, #3326), the latter on the
    MERGED selection, because ``record_analysis_coverage`` rebuilds the
    entry from scratch and a second write with ``added_by`` alone would
    erase this record (the measured defect: the keys gone on 5 of the 6
    long documents in c5).

    "Examined" is the selector's OWN word — ``_unit_overlaps_spans`` over
    ``_population_starts``, the same predicate ``_prefer_priority`` uses —
    never a paraphrase extent (the R1164 review §2: the paraphrase runs
    ~2.6× past the passage in the median, and counted 5 moves examined the
    selector's rule does not reach). Over ``defining_moves(state)`` (the
    same list, the same sort, the note reads indices against), a move is
    EXAMINED when at least one selected unit overlaps its span; the
    residue's reason is closed:

    * ``unpositioned`` — the move carries no located quote: no span, no
      overlap, nothing to examine against;
    * ``budget`` — the population holds an overlapping unit but the
      selection did not buy it;
    * ``no_overlapping_unit`` — the extraction never produced a unit there:
      the move is named, the pass had nothing to examine.

    #4037 — a move the first reading filed ``editorial`` (the document's
    bracketed note) is not a named move to examine: it is neither examined
    nor « non examiné », and it does not count in ``named_moves_total``. The
    indices of the remaining moves stay those of ``defining_moves`` order, the
    list the note reads them against; a state whose only moves are editorial
    keeps the pre-#3395 empty record.

    Opaque by construction (kind, slot, index, reason — never a quote): the
    record joins the coverage entry, which renders to the reader. ``{}``
    when no move was named (a state the reading never ran on keeps its
    byte-identical record).
    """
    from argumentation_analysis.agents.core.reading import (
        defining_moves,
        is_editorial_move,
    )

    moves = defining_moves(state)
    if not moves:
        return {}
    population = _positioned(population_units)
    # ``_population_starts`` reads the (unit, offset) pairs the selector's
    # own paths carry; the pair's int is the same offset the unit holds.
    starts = _population_starts([(u, u.offset or 0) for u in population])
    selected = _positioned(selected_units)

    examined: List[int] = []
    unexamined: List[Dict[str, Any]] = []
    for index, move in enumerate(moves):
        if is_editorial_move(move):
            continue
        offset = move.get("offset")
        quote = str(move.get("quote") or "")
        if not isinstance(offset, int) or isinstance(offset, bool) or not quote:
            unexamined.append(
                {
                    "index": index,
                    "kind": str(move.get("kind") or ""),
                    "slot": str(move.get("slot") or ""),
                    "reason": "unpositioned",
                }
            )
            continue
        span = (offset, offset + len(quote))
        if any(_unit_overlaps_spans(u, [span], starts) for u in selected):
            examined.append(index)
        elif any(_unit_overlaps_spans(u, [span], starts) for u in population):
            unexamined.append(
                {
                    "index": index,
                    "kind": str(move.get("kind") or ""),
                    "slot": str(move.get("slot") or ""),
                    "reason": "budget",
                }
            )
        else:
            unexamined.append(
                {
                    "index": index,
                    "kind": str(move.get("kind") or ""),
                    "slot": str(move.get("slot") or ""),
                    "reason": "no_overlapping_unit",
                }
            )
    if not (examined or unexamined):
        # #4037 — every named move was the editor's note: no speaker move to
        # account for, so the record stays the pre-#3395 empty one.
        return {}
    return {
        "named_moves_total": len(examined) + len(unexamined),
        "named_moves_examined": examined,
        "named_unexamined": unexamined,
    }


def named_moves_with_retained_finding(state: Any) -> FrozenSet[int]:
    """#3511 (R1164 review §3) — the named moves a lens retained a finding on.

    The #3510 predicate, REUSED not copied: ``coverage_family_by_unit``
    reads the coverage review's retained fallacies per unit; this binds
    them to the named moves by the selector's own overlap rule
    (``_unit_overlaps_spans`` over ``_population_starts`` — the same
    geometry ``named_move_residue`` reads, so "examined" and "carries a
    finding" name the same spans). Returns indices into
    ``defining_moves(state)`` order; empty is a measured « no lens
    retained anything on a named move » (no review record, or none bound).
    """
    from argumentation_analysis.agents.core.reading import (
        coverage_family_by_unit,
        defining_moves,
        is_editorial_move,
    )

    finding_units = coverage_family_by_unit(state)
    if not finding_units:
        return frozenset()
    moves = defining_moves(state)
    if not moves:
        return frozenset()
    # #3518 — the population the tier-2 binds through carries the anchored
    # units: a finding retained on one (``reading_N``, #3510's keying) must
    # reach its move, or the examination this PR buys would carry no finding.
    merged = merged_population_units(state)
    population = _positioned(
        list(merged) + anchored_units_for_named_moves(state, merged)
    )
    starts = _population_starts([(u, u.offset or 0) for u in population])
    carried = set()
    for index, move in enumerate(moves):
        # #4037 — a note's move is context about the document, never the
        # speaker's: a finding retained over its span does not mark it as
        # one of the speaker's examined moves.
        if is_editorial_move(move):
            continue
        offset = move.get("offset")
        quote = str(move.get("quote") or "")
        if not isinstance(offset, int) or isinstance(offset, bool) or not quote:
            continue
        span = (offset, offset + len(quote))
        if any(
            u.unit_id in finding_units and _unit_overlaps_spans(u, [span], starts)
            for u in population
        ):
            carried.add(index)
    return frozenset(carried)
