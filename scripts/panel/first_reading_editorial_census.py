#!/usr/bin/env python3
"""#4037 — the free census of the first reading's moves inside an editorial note.

A bracketed span of the document that names at least ``EDITORIAL_SPAN_MIN_CHARS``
characters is the editor's or translator's voice (``first_reading.
editorial_span_for``, #3741). A first-reading move whose kept quote lies
ENTIRELY inside one of them is context about the document, never the speaker's
thesis, mechanism, pillar or move; the door now files such a move
``move_author="editorial"`` with no slot (``first_reading._file``, #4037).
This instrument applies the door's OWN test — ``first_reading.
unit_editorial_span`` on the recorded raw text, the recorded offset and the
recorded quote — to every move of the recorded states, so the count it prints
is the count the door would mark. No copy of the rule, no model call, no
network, no JVM.

For each recorded state:

- ``moves``     — the moves the first reading recorded;
- ``inside``    — the moves the door's test marks as lying inside a note;
- ``outside``   — the located moves that lie outside every note;
- ``unplaced``  — the moves with no usable offset (no position, or outside the
  text): the door cannot read them, and they are counted here, never folded
  into ``outside`` — an unmeasured move is not a measured outside;
- ``notes``     — the bracketed notes the document carries;
- ``slots``     — how many of the ``inside`` moves carried a slot (thesis,
  mechanism or pillar), the slots the door now drops;
- ``thesis``    — whether the document's thesis move lies inside a note.

No document text, no name and no 8-hex id is printed — labels and counts
only; a document is labelled by ``scripts.panel._common.doc_labels`` (#3910),
i.e. its panel position in the panel file (``d<N>``), else ``s<N>`` without
one, the ``labels:`` line saying which.

Usage::

    python scripts/panel/first_reading_editorial_census.py <states-dir> [<states-dir> ...]
    python scripts/panel/first_reading_editorial_census.py <states-dir> --panel-file <panel.txt>

Exit codes: ``0`` the census was read; ``2`` no state file was loaded, or the
panel file (given or recorded) cannot be read — which is no measure at all,
not a zero.
"""

from __future__ import annotations

import argparse
import sys
from collections import OrderedDict
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from argumentation_analysis.agents.core.reading.first_reading import (  # noqa: E402
    EDITORIAL_SPAN_MIN_CHARS,
    _bracket_spans,
    unit_editorial_span,
)
from scripts.panel._common import (  # noqa: E402
    doc_labels,
    docs_in,
    labels_note,
    load_state,
    render_provenance,
    resolve_panel,
)

EXIT_OK = 0
EXIT_NO_STATES = 2


def move_class(raw: str, move: Dict[str, Any]) -> str:
    """The door's test on ONE recorded move: ``inside``, ``outside`` or ``unplaced``.

    The same helper the door reads (``unit_editorial_span``, #4037/#3919),
    on the recorded raw text, offset and quote. A move whose offset is
    missing, not an int, or outside the text is ``unplaced`` — the door does
    not read it and the census does not guess a position.
    """
    quote = str(move.get("quote") or "")
    offset = move.get("offset")
    if not isinstance(offset, int) or isinstance(offset, bool) or not quote:
        return "unplaced"
    if not (0 <= offset < len(raw)):
        return "unplaced"
    return (
        "inside" if unit_editorial_span(raw, offset, quote) is not None else "outside"
    )


def notes_in(raw: str) -> int:
    """How many bracketed spans of the document reach the editorial floor."""
    return sum(
        1
        for start, end in _bracket_spans(raw)
        if end - start >= EDITORIAL_SPAN_MIN_CHARS
    )


def measure(state: Dict[str, Any]) -> Dict[str, Any]:
    """One state's counts: every recorded move classified by the door's test."""
    raw = state.get("raw_text")
    raw = raw if isinstance(raw, str) else ""
    record = state.get("defining_moves")
    record = record if isinstance(record, dict) else {}
    moves = [m for m in (record.get("moves") or []) if isinstance(m, dict)]
    counts = {"moves": len(moves), "inside": 0, "outside": 0, "unplaced": 0}
    slots_lost = 0
    thesis_inside = False
    for move in moves:
        cls = move_class(raw, move)
        counts[cls] += 1
        if cls != "inside":
            continue
        slot = str(move.get("slot") or "")
        if slot:
            slots_lost += 1
        if slot == "thesis":
            thesis_inside = True
    return {
        **counts,
        "notes": notes_in(raw),
        "slots": slots_lost,
        "thesis": thesis_inside,
    }


def _label_line(label: str, sums: Dict[str, int]) -> str:
    # Definite columns, same spelling as the per-state line: the thesis lies
    # inside a note on at least one of the label's states.
    thesis = "yes" if sums["thesis"] else "no"
    return (
        f"{label}: moves={sums['moves']} inside={sums['inside']} "
        f"outside={sums['outside']} unplaced={sums['unplaced']} "
        f"slots={sums['slots']} thesis_inside={thesis}"
    )


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("states", nargs="+", help="directories of recorded states")
    parser.add_argument(
        "--panel-file",
        default="",
        help=(
            "the panel's ids, one per line: a label is then the panel position "
            "(d<N>); without one, the panel the first directory's cycle recorded"
        ),
    )
    args = parser.parse_args(argv)
    directories = [Path(item) for item in args.states]
    shown: List[str] = list(sys.argv[1:]) if argv is None else list(argv)
    missing = [str(path) for path in directories if not path.is_dir()]
    if missing:
        print("not a directory: " + ", ".join(missing))
        return EXIT_NO_STATES
    explicit = Path(args.panel_file) if args.panel_file else None
    try:
        panel, panel_file = resolve_panel(directories[0], explicit)
    except ValueError as exc:
        print(f"the panel file is refused ({exc}) — no label, no measure")
        return EXIT_NO_STATES
    print(labels_note(panel_file))

    keys: Tuple[str, ...] = (
        "moves",
        "inside",
        "outside",
        "unplaced",
        "notes",
        "slots",
        "thesis",
    )
    by_label: "OrderedDict[str, Dict[str, int]]" = OrderedDict()
    loaded = 0
    for directory in directories:
        docs = docs_in(directory)
        labels = doc_labels(docs, panel)
        seen = 0
        print(f"== {directory}")
        for doc in docs:
            state = load_state(directory, doc)
            if not isinstance(state, dict):
                continue
            one = measure(state)
            label = labels[doc]
            sums = by_label.setdefault(label, {key: 0 for key in keys})
            for key in keys:
                sums[key] += int(one[key])
            seen += 1
            loaded += 1
            print(
                f"{label}: moves={one['moves']} inside={one['inside']} "
                f"outside={one['outside']} unplaced={one['unplaced']} "
                f"notes={one['notes']} slots={one['slots']} "
                f"thesis_inside={'yes' if one['thesis'] else 'no'}"
            )
        if not seen:
            print("  no state loaded in this directory")

    print(
        render_provenance(
            Path(__file__).resolve(),
            shown,
            directories=directories,
            loaded=loaded,
        )
    )
    if not loaded:
        print("no state file loaded - this is not a zero, it is no measure")
        return EXIT_NO_STATES

    print("BY DOCUMENT LABEL (all directories)")
    totals = {key: 0 for key in keys}
    for label, sums in sorted(by_label.items()):
        print(_label_line(label, sums))
        for key in keys:
            totals[key] += sums[key]
    print(_label_line("TOTAL", totals))
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
