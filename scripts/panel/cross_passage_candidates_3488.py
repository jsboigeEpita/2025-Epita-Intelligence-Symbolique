#!/usr/bin/env python3
"""#3488 (item 113) — the pairs the cross-passage check had in front of it.

Reads recorded states, makes no LLM call, prints counts and opaque labels
only. Label: ``_common.doc_labels`` (#3910) — ``d<N>`` is the document's position in the panel file when ``--panel-file`` is given or the cycle recorded one, ``s<N>`` sorted state-file order otherwise. The ``labels:`` line names the
panel file; one that cannot be read is refused, exit ``2``. The label maps to
no document outside this seat. The output opens with its
provenance (#2353): which code, which command, how many states.

The item's third ask, in full: *re-read on the c23a states how many documents
had candidate pairs at all. Counts only.* The count is recomputed with the
producer's own helpers (``_select_call_entries`` / ``_positioned_pairs``),
so the replay reads what the check would have read — never a second
definition of "candidate". #4062: the check makes ONE call per document, up
to ``CROSS_PASSAGE_CALL_CAP`` quoted passages; the recomputed row says how
many passages that call left out (``left_out``), which is the only way a
pair stays undecided. Where a record carries ``candidate_pairs`` the replay
compares it to the recomputed one: ``agrees=no`` would be a drift between
what the check counted and what the code now counts on the same moves.

Usage::

    python scripts/panel/cross_passage_candidates_3488.py <states-dir> [...]

Exit codes: ``0`` the panel was read; ``2`` no state file was loaded — which
is not a zero, it is no measure at all.
"""

from __future__ import annotations

import argparse
import hashlib
import sys
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

if str(Path(__file__).resolve().parents[2]) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from argumentation_analysis.agents.core.reading.cross_passage import (  # noqa: E402
    _positioned_pairs,
    _select_call_entries,
    _slot_entries,
)
from scripts.panel import _common  # noqa: E402
from scripts.panel.delp_derivation_census import (  # noqa: E402
    EXIT_NO_STATES,
    EXIT_OK,
    _git,
    load_named_states,
)


def per_document(raw: Mapping[str, Any], label: str) -> Dict[str, Any]:
    """One document's counts — no text, no quote, no entry id."""
    entries = _slot_entries(raw)
    quoted = [e for e in entries if e["quote"]]
    positioned = [e for e in quoted if e["offset"] is not None]
    pairs = _positioned_pairs(quoted)
    selected, left_out = _select_call_entries(quoted)
    record = raw.get("cross_passage_consistency")
    if not isinstance(record, dict):
        record = {}
    recorded = record.get("candidate_pairs", "absent")
    if recorded is None:
        agrees = "unknown"
    elif recorded == "absent":
        agrees = "n/a"
    else:
        agrees = "yes" if int(recorded) == len(pairs) else "no"
    return {
        "label": label,
        "slots": len(entries),
        "quoted": len(quoted),
        "positioned": len(positioned),
        "candidate_pairs": len(pairs),
        "selected": len(selected),
        "left_out": left_out,
        "status": str(record.get("status") or "none"),
        "recorded": recorded,
        "agrees": agrees,
        "pairs_decided": int(record.get("pairs_decided") or 0),
        "pairs_not_decided": int(record.get("pairs_not_decided") or 0),
        "findings": len(record.get("findings") or []),
    }


def render(row: Mapping[str, Any]) -> str:
    return (
        f"{row['label']}: slots={row['slots']} quoted={row['quoted']} "
        f"positioned={row['positioned']} | candidate_pairs={row['candidate_pairs']} "
        f"| selected={row['selected']} left_out={row['left_out']} | "
        f"recorded: status={row['status']} candidate_pairs={row['recorded']} "
        f"agrees={row['agrees']} pairs_decided={row['pairs_decided']} "
        f"pairs_not_decided={row['pairs_not_decided']} "
        f"findings={row['findings']}"
    )


def totals(rows: Sequence[Mapping[str, Any]]) -> List[str]:
    """The panel's counts only: what a reader quotes from this run."""
    with_pairs = sum(1 for row in rows if row["candidate_pairs"])
    with_left_out = sum(1 for row in rows if row["left_out"])
    statuses: Dict[str, int] = {}
    for row in rows:
        statuses[str(row["status"])] = statuses.get(str(row["status"]), 0) + 1
    absent = sum(1 for row in rows if row["recorded"] == "absent")
    unknown = sum(1 for row in rows if row["recorded"] is None)
    agree = sum(1 for row in rows if row["agrees"] == "yes")
    disagree = sum(1 for row in rows if row["agrees"] == "no")
    return [
        "TOTAL",
        f"documents={len(rows)} with_candidate_pairs={with_pairs} "
        f"without={len(rows) - with_pairs} "
        f"sum_candidate_pairs={sum(int(row['candidate_pairs']) for row in rows)} "
        f"max_candidate_pairs={max((int(row['candidate_pairs']) for row in rows), default=0)}",
        f"documents_with_left_out={with_left_out} "
        f"sum_left_out={sum(int(row['left_out']) for row in rows)} "
        f"sum_pairs_not_decided={sum(int(row['pairs_not_decided']) for row in rows)}",
        f"records: without_the_count={absent} count_unknown={unknown} "
        f"agrees={agree} disagrees={disagree} "
        "statuses=" + ",".join(f"{k}:{v}" for k, v in sorted(statuses.items())),
    ]


def provenance(argv: List[str], directories: List[Path], loaded: int) -> str:
    """The header the render convention requires (#2353): which code, which command."""
    root = Path(__file__).resolve().parents[2]
    instrument = Path(__file__).resolve()
    try:
        name = instrument.relative_to(root).as_posix()
    except ValueError:  # pragma: no cover — the instrument outside a checkout
        name = str(instrument)
    head = _git(root, "rev-parse", "--short", "HEAD")
    status = _git(root, "status", "--porcelain")
    digest = hashlib.sha256(instrument.read_bytes()).hexdigest()[:12]
    dirty = "unknown" if status is None else ("true" if status else "false")
    return (
        f"provenance: python {name} {' '.join(argv)} | "
        f"head={head or 'unknown'} | dirty={dirty} | instrument_sha256={digest} "
        f"| states dirs={len(directories)} | state files loaded={loaded} "
        "| model calls: 0 (the replay makes none)"
    )


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("states", nargs="+", help="directories of recorded states")
    parser.add_argument(
        "--panel-file",
        type=Path,
        default=None,
        help="the panel's ids, one per line: a label is then the panel position (d<N>)",
    )
    args = parser.parse_args(argv)
    directories = [Path(item) for item in args.states]
    shown: List[str] = list(sys.argv[1:]) if argv is None else list(argv)
    missing = [str(path) for path in directories if not path.is_dir()]
    if missing:
        print("not a directory: " + ", ".join(missing))
        return EXIT_NO_STATES

    try:
        panel, panel_file = _common.resolve_panel(directories[0], args.panel_file)
    except ValueError as exc:
        print(f"panel file refused: {exc}")
        return EXIT_NO_STATES
    loaded: List[Tuple[str, Dict[str, Any]]] = list(load_named_states(directories))
    print(provenance(shown, directories, len(loaded)))
    print(_common.labels_note(panel_file))
    if not loaded:
        print("no state file loaded - this is not a zero, it is no measure")
        return EXIT_NO_STATES

    rows = [
        per_document(raw, label) for label, _doc, raw in _common.labelled(loaded, panel)
    ]
    for row in rows:
        print(render(row))
    for line in totals(rows):
        print(line)
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
