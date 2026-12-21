#!/usr/bin/env python3
"""#3919 — the free census of the records filed ``editorial`` on a frame that
names no note.

`editorial` is a fact of the document, not of the detector's sentence: a move
belongs to the text's apparatus only when the unit lies entirely inside a
bracketed editor's or translator's note (#3741, #3742). On panel cycle 25 one
record kept `editorial` with an empty label — the render printed « NOTE :
geste de l'appareil du texte » — while the unit's own offset lay in none of
its document's bracketed spans and the speaker tag of its turn was a
participant's. This instrument counts that shape on the recorded states.

For every recorded state it reads the fallacy records that STORE
`move_author="editorial"` and asks the document's own fact, through the
production code (`core.fallacy_attribution.unit_editorial_note`, which reads
`first_reading.unit_editorial_span`) — never through a copy of the rule:

- ``inside``  — the unit lies entirely inside a bracketed note: the value is
  the document's, nothing to correct;
- ``outside`` — it lies in none: the record carries a note the document does
  not, and the door (#3919) would now replace it by the unit's provenance
  author, or leave the field absent;
- ``no_target``   — the record names no unit, so no frame exists to judge;
- ``unmeasured``  — the state cannot answer (no raw text, no position for the
  unit, no identified unit text): a zero is not a measurement, and this class
  is printed rather than folded into ``outside``.

It also prints, for the ``outside`` records, what the door would store
instead: the unit's provenance author, or ``absent``. No text, no document id,
no corpus word is printed — labels and counts only; a document is labelled by
`scripts.panel._common.doc_labels` (#3910), i.e. its panel position in the
panel file ``--panel-file`` names, else the one the first directory's cycle
recorded (`resolve_panel`), and ``s<N>`` (an explicit non-panel form) without
one — the ``labels:`` line says which. Zero model call, no JVM, no network.

Usage::

    python scripts/panel/editorial_author_census.py <states-dir> [<states-dir> ...]
    python scripts/panel/editorial_author_census.py <states-dir> --panel-file <panel.txt>

Exit codes: ``0`` the census was read; ``2`` no state file was loaded, or the
panel file (given or recorded) cannot be read — which is no measure at all, not
a zero.
"""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List, Optional, Sequence

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from argumentation_analysis.core.fallacy_attribution import (  # noqa: E402
    MOVE_AUTHORS,
    MOVE_AUTHOR_EDITORIAL,
    move_author_on_frame,
    unit_editorial_note,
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

#: The classes printed for one ``editorial`` record. Order is the print order.
CLASSES = ("inside", "outside", "no_target", "unmeasured")


def _frame_view(state: Dict[str, Any]) -> Any:
    """The state as the fact's reader expects it (attributes, no copy).

    ``defining_moves`` is here because the fact reads an ANCHORED unit's
    position through the producer that mints it (#3518): without the moves
    the producer cannot derive the unit, and the record reads "frame never
    measured" — a class the census would print instead of the fact.
    """
    return SimpleNamespace(
        argument_provenance=state.get("argument_provenance"),
        raw_text=state.get("raw_text"),
        identified_arguments=state.get("identified_arguments"),
        defining_moves=state.get("defining_moves"),
    )


def measure(state: Dict[str, Any]) -> Dict[str, Any]:
    """One state's counts: records, the ``editorial`` ones, and their classes."""
    fallacies = state.get("identified_fallacies")
    fallacies = fallacies if isinstance(fallacies, dict) else {}
    provenance = state.get("argument_provenance")
    provenance = provenance if isinstance(provenance, dict) else {}
    view = _frame_view(state)
    classes: Counter[str] = Counter()
    replacements: Counter[str] = Counter()
    total = 0
    stated = 0
    editorial = 0
    for fdata in fallacies.values():
        if not isinstance(fdata, dict):
            continue
        total += 1
        author = fdata.get("move_author")
        if isinstance(author, str) and author in MOVE_AUTHORS:
            stated += 1
        if author != MOVE_AUTHOR_EDITORIAL:
            continue
        editorial += 1
        target = fdata.get("target_argument_id")
        if not isinstance(target, str) or not target:
            classes["no_target"] += 1
            replacements["absent"] += 1
            continue
        fact = unit_editorial_note(view, target)
        if fact is None:
            classes["unmeasured"] += 1
            replacements["unmeasured"] += 1
            continue
        if fact:
            classes["inside"] += 1
            replacements["unchanged"] += 1
            continue
        classes["outside"] += 1
        prov_entry = provenance.get(target)
        prov_author = (
            prov_entry.get("move_author") if isinstance(prov_entry, dict) else ""
        )
        stored, _label, refusal = move_author_on_frame(
            author,
            fdata.get("move_author_label"),
            prov_author if isinstance(prov_author, str) else "",
            False,
        )
        replacements[f"->{stored or 'absent'}"] += 1
    return {
        "records": total,
        "stated": stated,
        "editorial": editorial,
        "classes": classes,
        "replacements": replacements,
    }


def per_state(one: Dict[str, Any], label: str) -> str:
    classes = one["classes"]
    parts = " ".join(f"{name}={classes.get(name, 0)}" for name in CLASSES)
    return (
        f"{label}: records={one['records']} stated={one['stated']} "
        f"editorial={one['editorial']} {parts}"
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

    measured: List[Dict[str, Any]] = []
    for directory in directories:
        docs = docs_in(directory)
        labels = doc_labels(docs, panel)
        loaded = 0
        print(f"== {directory}")
        for doc in docs:
            state = load_state(directory, doc)
            if not isinstance(state, dict):
                continue
            one = measure(state)
            measured.append(one)
            loaded += 1
            print(per_state(one, labels[doc]))
        if not loaded:
            print("  no state loaded in this directory")

    print(
        render_provenance(
            Path(__file__).resolve(),
            shown,
            directories=directories,
            loaded=len(measured),
        )
    )
    if not measured:
        print("no state file loaded - this is not a zero, it is no measure")
        return EXIT_NO_STATES

    classes: Counter[str] = Counter()
    replacements: Counter[str] = Counter()
    for one in measured:
        classes.update(one["classes"])
        replacements.update(one["replacements"])
    print("TOTAL")
    print(
        f"states: {len(measured)} records: {sum(o['records'] for o in measured)} "
        f"stated: {sum(o['stated'] for o in measured)} "
        f"editorial: {sum(o['editorial'] for o in measured)}"
    )
    print(
        "editorial records by class: "
        + " ".join(f"{name}={classes.get(name, 0)}" for name in CLASSES)
    )
    print(
        "what the door stores instead: "
        + " ".join(f"{name}={count}" for name, count in sorted(replacements.items()))
    )
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
