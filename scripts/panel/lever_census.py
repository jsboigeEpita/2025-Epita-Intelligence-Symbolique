#!/usr/bin/env python3
"""#170 (dispatch R1279) — the census of the panel levers, one table each,
before and after.

A panel cycle's reading is closed by levers, each of which is a small defect
class the passes carry (a quotation read as a third party's words, an
``editorial`` author on a frame that names no note, a DeLP finding that
survives a filter it should not, a walk that answered another author than
its unit states, a frame whose ``before`` stops short of the ground). Each
lever has its own instrument; each instrument is a separate command, and each
one prints its own format. Reading a cycle therefore means reading five
different commands, and a lever that cannot run on a cycle is a line buried
in one of them — indistinguishable from a lever that reads zero.

This instrument runs the levers over one cycle and prints **one table per
lever**, before and after, in counts only. A lever that cannot run is
**named**, with the reason, in the place of its table: it is never skipped,
and never reported as a zero.

The levers
----------

============================  ============================================
lever                        read by
============================  ============================================
#3961 quote tail             ``scripts/panel/census_quote_tail_3961.py``
#3919 editorial author       ``scripts/panel/editorial_author_census.py``
#3922 DeLP strict verdicts   ``scripts/panel/delp_strict_verdicts_replay.py``
#3747 author disagreements    ``walk_outcomes.walk_outcome_census`` (production)
#3741 frame window           ``first_reading.document_frame_for_unit`` (production)
============================  ============================================

The first three are read through **their own** instrument, imported — not
re-implemented: a second copy of a rule is a second answer to the same
question. The last two have no instrument of their own; their counts are
read here, through the production code that decides them
(``walk_outcome_census`` and ``document_frame_for_unit``), so this file
holds no rule of its own.

Absence is not zero
-------------------

Two of the five levers can be **absent** on a cycle, and the difference
matters:

* a state on which the walk left no record — no
  ``analysis_coverage.fallacy_per_argument`` entry, or one from which the
  production's ``WalkRecord`` reads nothing ⇒ **no walk left a record**,
  never « no walk disagreed » (the production census says so itself). The
  lever is named, with the count of such states. The record is read through
  the production's own reader, never by one key's name (#3995): the record
  writes ``author_disagreements`` only when a walk disagreed, so a state
  whose walks were counted and disagreed zero carries ``branch_outcomes``
  and not that key — a **measured zero**, not an absent record. On an entry
  that holds neither, the state cannot tell « no walk » from « a walk that
  named nothing »: it stays without the record;
* a state with no ``raw_text``, no offset, or no provenance ⇒ the frame
  cannot be built: the unit is **unmeasured**, not « a frame without a
  ``before`` ».

Privacy
-------

Counts only. No argument text, no justification, no corpus word, no document
name, no document id — the tables carry no label at all, so a cycle's
reading is a set of numbers that maps to no document outside this seat. The
paths of the cycles are printed (they are paths, not documents).

Usage::

    python scripts/panel/lever_census.py <cycle>/states [--before <cycle>/states]
    python scripts/panel/lever_census.py <cycle>/states --before <other>/states

``--before`` takes the same kind of argument as the positional one: a
directory of recorded states. A bare cycle name (``c25``) is resolved
against the panel cycles of this seat.

Exit codes: ``0`` every lever was read (a lever that cannot run is named and
still exits ``0`` — the naming IS the result); ``2`` no state file was
loaded, or a states directory does not exist (no measure at all).
"""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.panel import _common as c  # noqa: E402
from scripts.panel import census_quote_tail_3961 as quote_tail  # noqa: E402
from scripts.panel import delp_strict_verdicts_replay as delp  # noqa: E402
from scripts.panel import editorial_author_census as editorial  # noqa: E402

from argumentation_analysis.agents.core.reading import first_reading  # noqa: E402
from argumentation_analysis.orchestration.walk_outcomes import (  # noqa: E402
    AUTHOR_DISAGREEMENTS_KEY,
    BRANCH_OUTCOMES_KEY,
    WalkRecord,
    walk_outcome_census,
)

#: Where a bare cycle name is looked up on this seat.
CYCLE_ROOTS = (
    ROOT / "argumentation_analysis" / "evaluation" / "results" / "panel_cycles",
    ROOT
    / "argumentation_analysis"
    / "evaluation"
    / "results"
    / "r1173_states"
    / "panel_cycles",
)

#: The cap the frame's ``before`` obeys — read from production, never copied.
FRAME_CAP = first_reading.FRAME_CONTEXT_MAX_CHARS

#: A lever that cannot run on a cycle says so **in the place of its table**.
#: Each entry is the counter that tells the lever was measured, and the
#: reason to print when it was not.
ABSENCE_RULES = {
    "#3747 author disagreements": (
        "states_with_the_record",
        "no state carries the walk record (analysis_coverage.fallacy_per_argument."
        f"{BRANCH_OUTCOMES_KEY} / .{AUTHOR_DISAGREEMENTS_KEY}) — "
        "absent means no walk left a record, never that no walk disagreed",
    ),
}


# --------------------------------------------------------------------------
# the levers
# --------------------------------------------------------------------------


def lever_quote_tail(state: Dict[str, Any]) -> Dict[str, int]:
    """#3961 — the records the unit's own ``[quote: "…"]`` tail invites.

    Read through the census of record; the population the lever gives a
    sentence to is counted here (the units, and the ones carrying the tail).
    """
    counters, _rows = quote_tail.census(state)
    out = {name: counters[name] for name in quote_tail.COUNTERS}
    units = state.get("identified_arguments")
    units = units if isinstance(units, dict) else {}
    out["units_total"] = len(units)
    out["units_carrying_the_tail"] = sum(
        1 for text in units.values() if quote_tail._tail(text)
    )
    return out


def lever_editorial_author(state: Dict[str, Any]) -> Dict[str, int]:
    """#3919 — the ``editorial`` records the document does not support."""
    one = editorial.measure(state)
    out = {
        "records": one["records"],
        "stated": one["stated"],
        "editorial": one["editorial"],
    }
    for name in editorial.CLASSES:
        out[name] = one["classes"].get(name, 0)
    return out


def lever_delp_verdicts(state: Dict[str, Any]) -> Dict[str, int]:
    """#3922 — the DeLP verdicts under the strict filter, and the facts."""
    verdicts = delp.verdict_counts(state)
    out = {
        "decided": verdicts["decided"],
        "strict": verdicts["strict"],
        "strict_yes_no": verdicts["strict_yes_no"],
        "named_before": verdicts["named_before"],
        "named_after": verdicts["named_after"],
        "finding_before": int(bool(verdicts["finding_before"])),
        "finding_after": int(bool(verdicts["finding_after"])),
        "vanishing": int(bool(verdicts["vanishing"])),
    }
    counts, _rows = delp.fact_census(state)
    for name in ("facts", "A", "A_broad", "B", "unsourced", "agree"):
        out[f"facts_{name}"] = counts.get(name, 0)
    return out


def lever_author_disagreements(state: Dict[str, Any]) -> Dict[str, int]:
    """#3747 — the findings that answered another author than their unit.

    The count is the production census', and so is the test of its
    presence (#3995): the lever was measured when the production's
    ``WalkRecord`` reads something off the coverage entry — either key it
    writes. The record writes ``author_disagreements`` only when a walk
    disagreed, so an entry that carries ``branch_outcomes`` and not that key
    is a state whose walks were counted and disagreed zero: **measured, 0**.
    A state from which the record reads nothing counts **nothing**, and says
    so. ``states_without_the_record`` is the number of such states, and the
    disagreements they hold are **not** zero.
    """
    coverage = state.get("analysis_coverage")
    entry = coverage.get("fallacy_per_argument") if isinstance(coverage, dict) else None
    if not isinstance(entry, dict) or not WalkRecord.from_mapping(entry):
        return {
            "states_with_the_record": 0,
            "states_without_the_record": 1,
            "disagreements": 0,
            "units_with_a_disagreement": 0,
        }
    census = walk_outcome_census(state)
    disagreements = census.get("author_disagreements") or {}
    total = 0
    units = 0
    for _unit, passes in disagreements.items():
        if isinstance(passes, dict):
            for count in passes.values():
                if isinstance(count, int) and not isinstance(count, bool):
                    total += count
            units += 1
    return {
        "states_with_the_record": 1,
        "states_without_the_record": 0,
        "disagreements": total,
        "units_with_a_disagreement": units,
    }


def lever_frame_window(state: Dict[str, Any]) -> Dict[str, int]:
    """#3741 — the frames, and how far back their ``before`` reaches.

    The frame is built by the production producer, from the state's own
    provenance (offset and source quote). A unit without an offset, or a
    state without a raw text, is **unmeasured**: it counts in
    ``units_unmeasured``, never in ``frames_without_before``.
    """
    out = {
        "units_total": 0,
        "units_unmeasured": 0,
        "frames_built": 0,
        "frames_without_before": 0,
        "frames_with_before": 0,
        "before_spanning_a_whole_sentence": 0,
        "before_at_the_cap": 0,
        "before_at_the_cap_without_a_sentence": 0,
        "frames_with_after": 0,
        "frames_with_editorial_note": 0,
        "frames_with_source_quote": 0,
    }
    arguments = state.get("identified_arguments")
    arguments = arguments if isinstance(arguments, dict) else {}
    provenance = state.get("argument_provenance")
    provenance = provenance if isinstance(provenance, dict) else {}
    raw = str(state.get("raw_text") or "")
    if not raw:
        out["units_total"] = len(arguments)
        out["units_unmeasured"] = len(arguments)
        return out
    view = SimpleNamespace(raw_text=raw)
    for unit, text in arguments.items():
        out["units_total"] += 1
        entry = provenance.get(unit)
        offset = entry.get("offset") if isinstance(entry, dict) else None
        if not isinstance(offset, int) or isinstance(offset, bool):
            out["units_unmeasured"] += 1
            continue
        quote = entry.get("source_quote") if isinstance(entry, dict) else None
        frame = first_reading.document_frame_for_unit(
            view, str(text or ""), offset, str(quote or "") or None
        )
        if not frame:
            out["units_unmeasured"] += 1
            continue
        out["frames_built"] += 1
        before = str(frame.get("before") or "")
        if not before:
            out["frames_without_before"] += 1
        else:
            out["frames_with_before"] += 1
            ends = len(first_reading._SENTENCE_END_RE.findall(before))
            if ends:
                out["before_spanning_a_whole_sentence"] += 1
            if len(before) >= FRAME_CAP:
                out["before_at_the_cap"] += 1
                if not ends:
                    out["before_at_the_cap_without_a_sentence"] += 1
        if frame.get("after"):
            out["frames_with_after"] += 1
        if frame.get("editorial_annotation"):
            out["frames_with_editorial_note"] += 1
        if frame.get("source_quote"):
            out["frames_with_source_quote"] += 1
    return out


#: The levers, in the order they are printed.
LEVERS = (
    (
        "#3961 quote tail",
        "scripts/panel/census_quote_tail_3961.py",
        lever_quote_tail,
    ),
    (
        "#3919 editorial author",
        "scripts/panel/editorial_author_census.py",
        lever_editorial_author,
    ),
    (
        "#3922 DeLP strict verdicts",
        "scripts/panel/delp_strict_verdicts_replay.py",
        lever_delp_verdicts,
    ),
    (
        "#3747 author disagreements",
        "argumentation_analysis/orchestration/walk_outcomes.py",
        lever_author_disagreements,
    ),
    (
        "#3741 frame window",
        "argumentation_analysis/agents/core/reading/first_reading.py",
        lever_frame_window,
    ),
)


# --------------------------------------------------------------------------
# the reading
# --------------------------------------------------------------------------


def _resolve_states_dir(argument: str) -> Path:
    """A states directory, or the one a bare cycle name names on this seat."""
    path = Path(argument)
    if path.is_dir():
        return path
    for root in CYCLE_ROOTS:
        candidate = root / argument / "states"
        if candidate.is_dir():
            return candidate
    return path


def _read_cycle(states_dir: Path) -> Tuple[Dict[str, Dict[str, int]], int, List[str]]:
    """Every lever's counters over one cycle, and what could not be read."""
    totals: Dict[str, Dict[str, int]] = {}
    failures: Dict[str, int] = {}
    loaded = 0
    notes: List[str] = []
    docs = c.docs_in(states_dir)
    for doc in docs:
        try:
            state = c.load_state(states_dir, doc)
        except Exception as error:  # noqa: BLE001 — named, never fatal
            notes.append(f"unreadable state: {type(error).__name__}")
            continue
        loaded += 1
        for title, _source, lever in LEVERS:
            try:
                counters = lever(state)
            except Exception as error:  # noqa: BLE001 — named, never skipped
                failures[title] = failures.get(title, 0) + 1
                notes.append(f"{title}: {type(error).__name__}")
                continue
            bucket = totals.setdefault(title, {})
            for name, value in counters.items():
                bucket[name] = bucket.get(name, 0) + value
    return totals, loaded, notes


def _table(
    title: str, source: str, before: Optional[Dict[str, int]], after: Dict[str, int]
) -> List[str]:
    """One lever's table: its rows, and the two columns."""
    lines = [f"== {title}  ({source})"]
    names = list(after.keys())
    for name in before or {}:
        if name not in names:
            names.append(name)
    if not names:
        lines.append("  (no counter)")
        return lines
    width = max(len(name) for name in names)
    lines.append(f"  {'counter':<{width}}  {'before':>9}  {'after':>9}")
    for name in names:
        left = (before or {}).get(name)
        left_text = "-" if left is None else str(left)
        lines.append(f"  {name:<{width}}  {left_text:>9}  {after.get(name, 0):>9}")
    return lines


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("states", help="the states directory of the cycle to read")
    parser.add_argument(
        "--before",
        default=None,
        help="the states directory of the cycle to read before it",
    )
    args = parser.parse_args(argv)

    after_dir = _resolve_states_dir(args.states)
    if not after_dir.is_dir():
        print(f"states directory not found: {after_dir}")
        return 2

    before_dir = _resolve_states_dir(args.before) if args.before else None
    if before_dir is not None and not before_dir.is_dir():
        print(f"before states directory not found: {before_dir}")
        return 2

    after_totals, after_loaded, after_notes = _read_cycle(after_dir)
    if after_loaded == 0:
        print(f"no state file loaded in {after_dir}: no measure at all")
        return 2
    before_totals: Dict[str, Dict[str, int]] = {}
    before_loaded = 0
    before_notes: List[str] = []
    if before_dir is not None:
        before_totals, before_loaded, before_notes = _read_cycle(before_dir)
        if before_loaded == 0:
            print(f"no state file loaded in {before_dir}: no measure at all")
            return 2

    print("# lever census — counts only; no text, no document name")
    print(f"after:  {after_dir}  ({after_loaded} state file(s))")
    if before_dir is not None:
        print(f"before: {before_dir}  ({before_loaded} state file(s))")
    else:
        print("before: (none given)")

    for title, source, lever in LEVERS:
        after = after_totals.get(title)
        if after is None:
            print(f"== {title}  ({source})")
            print("  NOT MEASURABLE — no state could be read by this lever.")
            continue
        rule = ABSENCE_RULES.get(title)
        if rule is not None and not after.get(rule[0], 0):
            print(f"== {title}  ({source})")
            print(f"  NOT MEASURABLE — {rule[1]}.")
            if before_dir is not None:
                before = before_totals.get(title)
                if before is not None and before.get(rule[0], 0):
                    print("  before: the lever WAS measurable on the before cycle.")
            continue
        before = before_totals.get(title) if before_dir is not None else None
        for line in _table(title, source, before, after):
            print(line)
        if rule is not None:
            absent = after.get("states_without_the_record", 0)
            if absent:
                print(
                    "  note: the record is ABSENT on "
                    f"{absent} state(s) — no walk left its record there: "
                    "neither « no walk ran » nor « no walk disagreed » can be "
                    "read from it."
                )

    for note in before_notes + after_notes:
        print(f"note: {note}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
