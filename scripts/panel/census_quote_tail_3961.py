#!/usr/bin/env python3
"""#3961 — the census of the fallacy records that read the unit's own
``[quote: "…"]`` tail as words quoted from a third party.

Free, no LLM call, no network, no JVM: the recorded states are read, and
nothing else. Counts, opaque labels and identifiers only — **no argument text
and no justification ever reaches the output** (a justification is measured by
its length and by one lexical screen, never quoted).

The population
--------------
A fallacy record of the walk, on a unit the state holds:

* ``stated`` — the author the EXTRACTION states for that unit
  (``argument_provenance[unit].move_author``);
* ``answered`` — the author the WALK stored on the record
  (``move_author``);
* ``tail`` — the unit's stored text ends on the writer's ``[quote: "…"]``
  tail (``state_writers.py`` writes ``{text} [quote: "{quote[:100]}"]``);
* ``quot`` — the record's justification speaks of a quotation at all. This is
  a **screen, not the class**: it is a locator. The class (a) — the
  justification reads the tail itself as a third party's words — is a
  **reading**, and a reading has one reader. The instrument says where to
  look; the reading says which rows are class (a).

The population of the class is therefore the records the screen points at,
and the class count is the reader's, not the regex's. Both are printed:
``speaker_answered_reported`` (the population), ``population_screen_hits``
(the rows the screen points at, inside that population) and ``screen_hits``
(the screen over every record). The class count is the reader's.

Usage::

    python scripts/panel/census_quote_tail_3961.py <states-dir> [<states-dir> ...]
    python scripts/panel/census_quote_tail_3961.py <states-dir> --panel-file <panel.txt>

Exit codes: ``0`` the census ran; ``2`` no state file was loaded, or the
states directory does not exist (no measure at all).
"""

from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.panel import _common as c  # noqa: E402

#: The writer's tail, at the end of the stored unit.
TAIL = re.compile(r'\[quote: ".*"\]\s*$', re.DOTALL)

#: The lexical screen: a justification that speaks of a quotation.
QUOTED = re.compile(r"quot", re.IGNORECASE)

#: The counters one document contributes to.
COUNTERS = (
    "records",
    "records_with_unit",
    "unit_carries_tail",
    "stated_speaker",
    "answered_reported",
    "speaker_answered_reported",
    "screen_hits",
    "population_screen_hits",
)


def _empty() -> Dict[str, int]:
    return {name: 0 for name in COUNTERS}


def _tail(text: Any) -> bool:
    """Whether the stored unit ends on the writer's ``[quote: "…"]`` tail."""
    return bool(TAIL.search(str(text or "")))


def _screen(justification: Any) -> bool:
    """Whether the justification speaks of a quotation at all (a locator)."""
    return bool(QUOTED.search(str(justification or "")))


def census(state: Dict[str, Any]) -> Tuple[Dict[str, int], List[str]]:
    """The counters and the per-record rows of one state.

    A row carries identifiers, flags and the justification's length — never
    the justification, never the unit's text.
    """
    counters = _empty()
    rows: List[str] = []
    fallacies = state.get("identified_fallacies") or {}
    arguments = state.get("identified_arguments") or {}
    provenance = state.get("argument_provenance") or {}
    for fid, record in sorted(fallacies.items()):
        if not isinstance(record, dict):
            continue
        counters["records"] += 1
        unit = str(record.get("target_argument_id") or "")
        text = arguments.get(unit)
        if not unit or not text:
            continue
        counters["records_with_unit"] += 1
        has_tail = _tail(text)
        if has_tail:
            counters["unit_carries_tail"] += 1
        stated = str((provenance.get(unit) or {}).get("move_author") or "")
        answered = str(record.get("move_author") or "")
        if stated == "speaker":
            counters["stated_speaker"] += 1
        if answered == "reported":
            counters["answered_reported"] += 1
        justification = str(record.get("justification") or "")
        speaks = _screen(justification)
        if speaks:
            counters["screen_hits"] += 1
        if stated == "speaker" and answered == "reported":
            counters["speaker_answered_reported"] += 1
            if speaks:
                counters["population_screen_hits"] += 1
            rows.append(
                f"  {unit} {fid} stated={stated or '-'} "
                f"answered={answered or '-'} tail={'yes' if has_tail else 'no'} "
                f"quot={'yes' if speaks else 'no'} jlen={len(justification)}"
            )
    return counters, rows


def _totals(counters: Dict[str, int]) -> str:
    return " ".join(f"{name}={counters[name]}" for name in COUNTERS)


def main(argv: List[str]) -> int:
    dirs: List[Path] = []
    panel_file: Optional[Path] = None
    index = 0
    while index < len(argv):
        arg = argv[index]
        if arg == "--panel-file":
            index += 1
            if index >= len(argv):
                print("panel file refused: --panel-file needs a path")
                return 2
            panel_file = Path(argv[index])
        else:
            dirs.append(Path(arg))
        index += 1

    if not dirs:
        print("no states directory given: no measure at all")
        return 2

    loaded = 0
    totals = _empty()
    for states_dir in dirs:
        if not states_dir.is_dir():
            print(f"states directory not found: {states_dir}")
            return 2
        try:
            panel, panel_source = c.resolve_panel(states_dir, panel_file)
        except ValueError as error:
            print(f"panel file refused: {error}")
            return 2
        docs = c.docs_in(states_dir)
        labels = c.doc_labels(docs, panel)
        print(f"== {states_dir}")
        print(f"  labels: {c.labels_note(panel_source)}")
        for doc in docs:
            try:
                state = c.load_state(states_dir, doc)
            except Exception as error:  # noqa: BLE001 — named, never fatal
                print(f"  unreadable state {doc}: " f"{type(error).__name__}")
                continue
            loaded += 1
            counters, rows = census(state)
            for name in COUNTERS:
                totals[name] += counters[name]
            print(f"  {labels[doc]}: {_totals(counters)}")
            for row in rows:
                print(row)
        print(f"  units: {_unit_counts(states_dir, docs)}")
    print(f"state files loaded={loaded}")
    print(f"TOTAL {_totals(totals)}")
    if loaded == 0:
        return 2
    return 0


def _unit_counts(states_dir: Path, docs: List[str]) -> str:
    """The units that carry the tail — the prompts the lever gives a sentence to."""
    total = 0
    with_tail = 0
    for doc in docs:
        try:
            state = c.load_state(states_dir, doc)
        except Exception:  # noqa: BLE001 — an unreadable state is counted by none
            continue
        for text in (state.get("identified_arguments") or {}).values():
            total += 1
            if _tail(text):
                with_tail += 1
    return f"total={total} carrying_the_tail={with_tail}"


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
