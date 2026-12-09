#!/usr/bin/env python3
"""#3875 (item 120) — the geometry census of ``document_statements_for_unit``.

Reads recorded states, makes no LLM call, prints counts and opaque labels
only. For every ordinary positioned unit, each recorded concession the
producer's rule would carry is classed by geometry:

* ``adjacent``   — the concession starts at most 400 characters after the unit;
* ``identity``   — the concession's extent IS the unit's extent (#3875);
* ``containing`` — the concession strictly contains the unit;
* ``contained``  — the unit strictly contains the concession;
* ``partial``    — the two extents cross, with no containment.

Two counts are printed beside the geometry: what the CODE carries today
(``document_statements_for_unit`` itself) and what the geometry says the
producer's exclusions leave — the identity of #3875 and the containment of
#3881, both read from :data:`EXCLUDED`. They must agree; a difference means
the code and this census no longer read the same rule. The identity-only
figure is kept beside the rule's one, so a report written before #3881 stays
readable against this instrument.

For the kept overlap pairs the census also says whether the concession's
quote already sits, word for word, inside the unit TEXT the descent reads:
the measure that separates « the document speaking about the claim » from
« the unit's own sentence » (the containment question #3875 leaves open).

The ANCHORED units (#3518) get their own line. The descent's #3416 reader
reads the state's provenance only, and an anchored unit has none: it reads
``[]`` for every one of them today — #3741 named that, and held the wiring
back until the identity edge is closed. The census says what the producer
WOULD hand over for them (``document_statements_for_unit`` on the unit's own
record) and what the geometry leaves after the identity exclusion, so that
wiring them is decided on a count. They count in the agreement line.

A document is labelled by ``_common.doc_labels`` (#3910): ``d<N>`` is its
panel position when ``--panel-file`` is given or the cycle recorded one,
``s<N>`` sorted file order otherwise: the label
maps to no document outside this seat. The ``labels:`` line names the panel
file; one that cannot be read is refused, exit ``2``. Each directory is
labelled on its own, behind its ``--- <path>`` line. The output opens with
its provenance (#2353).

Usage::

    python scripts/panel/document_statement_geometry.py <cycle>/states [<cycle>/states ...]

The argument is the ``states`` directory of a cycle (the one holding
``state_full_*.json``), not the cycle's own directory: measured on this
seat, a cycle directory handed over instead loads its tables, reads no
positioned unit and prints zeros — the census then exits ``2``.

Exit codes: ``0`` the census ran; ``2`` no state file was loaded, or none
carried a positioned unit — which is not a zero, it is no measure at all.
"""

from __future__ import annotations

import argparse
import hashlib
import subprocess
import sys
from collections import Counter
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List, Mapping, Optional, Tuple

if str(Path(__file__).resolve().parents[2]) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import argumentation_analysis.agents.core.reading.first_reading as measured_module  # noqa: E402
from argumentation_analysis.agents.core.reading.first_reading import (  # noqa: E402
    DOCUMENT_STATEMENT_AFTER_UNIT,
    defining_moves,
    document_statements_for_unit,
)
from argumentation_analysis.core.shared_state import unit_extent  # noqa: E402
from argumentation_analysis.orchestration.selection import (  # noqa: E402
    anchored_units_for_named_moves,
    merged_population_units,
)

# The loader is the census's own (#2353): one definition of "which files are
# states", so two census runs over one directory never disagree on the panel.
from scripts.panel import _common  # noqa: E402
from scripts.panel.delp_derivation_census import load_named_states  # noqa: E402

EXIT_OK, EXIT_NO_STATES = 0, 2

CLASSES = ("adjacent", "identity", "containing", "contained", "partial")

#: The geometries the producer excludes: the unit's own extent (#3875,
#: identity) and any concession held inside it (#3881, contained). The
#: agreement line reads them from here, so the census follows the rule
#: instead of restating it.
EXCLUDED = ("identity", "contained")


def geometry(
    unit_start: int, unit_end: int, move_offset: int, move_end: int
) -> Optional[str]:
    """The class of one (unit, concession) pair, ``None`` when not carried."""
    if unit_start < move_end and move_offset < unit_end:
        if (move_offset, move_end) == (unit_start, unit_end):
            return "identity"
        if move_offset <= unit_start and move_end >= unit_end:
            return "containing"
        if unit_start <= move_offset and move_end <= unit_end:
            return "contained"
        return "partial"
    if unit_end <= move_offset <= unit_end + DOCUMENT_STATEMENT_AFTER_UNIT:
        return "adjacent"
    return None


def _concession_span(move: Mapping[str, Any]) -> Optional[Tuple[int, int]]:
    """The ``(offset, end)`` of a recorded, positioned concession move — the
    producer's own admissibility rule, read the same way on both paths."""
    if str(move.get("kind") or "") != "concession":
        return None
    quote = str(move.get("quote") or "")
    offset = move.get("offset")
    if not quote or not isinstance(offset, int) or isinstance(offset, bool):
        return None
    return offset, offset + len(quote)


def _git(root: Path, *args: str) -> Optional[str]:
    """One read-only git query, ``None`` when git is absent or the query fails."""
    try:
        done = subprocess.run(
            ["git", "-C", str(root), *args],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.strip() if done.returncode == 0 else None


def provenance(argv: List[str], directories: List[Path], loaded: int) -> str:
    """The header the render convention requires (#2353): which code, which
    command. Nothing here is corpus-derived: a path, two shas, two counts.

    The second digest names the MEASURED module — the producer whose rule the
    census checks — because on a dirty tree the HEAD sha does not say which
    ``first_reading.py`` answered.
    """
    root = Path(__file__).resolve().parents[2]
    try:
        name = Path(__file__).resolve().relative_to(root).as_posix()
    except ValueError:  # pragma: no cover — the instrument outside a checkout
        name = str(Path(__file__).resolve())
    head = _git(root, "rev-parse", "--short", "HEAD")
    status = _git(root, "status", "--porcelain")
    digest = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()[:12]
    measured = Path(str(measured_module.__file__)).resolve()
    measured_digest = hashlib.sha256(measured.read_bytes()).hexdigest()[:12]
    dirty = "unknown" if status is None else ("true" if status else "false")
    return (
        f"provenance: python {name} {' '.join(argv)} | "
        f"head={head or 'unknown'} | dirty={dirty} | instrument_sha256={digest} "
        f"| measured_sha256={measured_digest} | states dirs={len(directories)} "
        f"| state files loaded={loaded} | model calls: 0 (the census makes none)"
    )


def census_directory(
    states: List[Dict[str, Any]], labels: Optional[List[str]] = None
) -> Tuple[Counter[str], Counter[str]]:
    """The (totals, per-document identity) counts of one directory.

    ``labels`` names the documents the way the caller prints them (#3910): a
    census that numbered them itself would put its own order on the panel's
    labels. Without it the position in ``states`` is ``s<N>`` — the caller
    told the counter nothing about the order, so the count cannot claim a
    panel position.
    """
    if labels is not None:
        labels = list(labels)
    else:
        labels = [f"s{index}" for index in range(len(states))]
    totals: Counter[str] = Counter()
    per_document: Counter[str] = Counter()
    for index, raw in enumerate(states):
        state = SimpleNamespace(**raw)
        merged = merged_population_units(state)
        anchored = anchored_units_for_named_moves(state, merged)
        anchored_ids = {unit.unit_id for unit in anchored}
        provenance = raw.get("argument_provenance")
        provenance_ids = set(provenance) if isinstance(provenance, dict) else set()
        moves = defining_moves(state)
        # The anchored path (#3518): what the producer WOULD hand over, read
        # on the unit's own record — the entry ``anchored_unit_record`` hands
        # back (#3741). The descent's #3416 reader reads provenance only, so
        # a unit with no entry there reads [] today; the count says how many.
        for unit in anchored:
            entry = {"offset": unit.offset, "source_quote": unit.source_quote}
            extent = unit_extent(entry, unit.text)
            left = 0
            for move in moves:
                span = _concession_span(move)
                if span is None or extent is None:
                    continue
                kind = geometry(*extent, *span)
                if kind is None:
                    continue
                totals[f"anchored {kind}"] += 1
                left += int(kind not in EXCLUDED)
                if kind == "identity":
                    totals["anchored units built from a concession"] += 1
            totals["anchored units"] += 1
            totals["anchored units with a provenance entry"] += int(
                unit.unit_id in provenance_ids
            )
            totals["anchored pairs the producer would carry"] += len(
                document_statements_for_unit(state, entry, unit.text)
            )
            totals["anchored pairs the geometry leaves"] += left
        for unit in merged:
            if unit.unit_id in anchored_ids:
                continue
            entry = {"offset": unit.offset, "source_quote": unit.source_quote}
            extent = unit_extent(entry, unit.text)
            if extent is None:
                continue
            totals["positioned ordinary units"] += 1
            kinds: List[str] = []
            for move in moves:
                span = _concession_span(move)
                if span is None:
                    continue
                move_offset, move_end = span
                kind = geometry(*extent, *span)
                if kind is None:
                    continue
                kinds.append(kind)
                totals[kind] += 1
                if kind != "identity":
                    totals["pairs after an identity exclusion"] += 1
                if kind not in EXCLUDED:
                    totals["pairs after the exclusions"] += 1
                if kind in ("containing", "contained", "partial"):
                    # #3875 follow-up (#3881) — what separates « the document
                    # speaking about the claim » from « the unit's own
                    # sentence »: a quote the unit text already holds word
                    # for word.
                    totals["kept overlap pairs"] += 1
                    totals["... quote already inside the unit text"] += int(
                        str(move.get("quote") or "") in str(unit.text or "")
                    )
                    totals["... on a unit without source quote"] += int(
                        not unit.source_quote
                    )
            carried = document_statements_for_unit(state, entry, unit.text)
            totals["pairs the code carries"] += len(carried)
            if kinds:
                totals["units with a statement"] += 1
            if any(kind != "identity" for kind in kinds):
                totals["units with a statement after an identity exclusion"] += 1
            if any(kind not in EXCLUDED for kind in kinds):
                totals["units with a statement after the exclusions"] += 1
            if kinds and all(kind in ("identity", "contained") for kind in kinds):
                totals["units whose only statement is inside them"] += 1
            if "identity" in kinds:
                totals["units with an identity pair"] += 1
                per_document[labels[index]] += 1
                if len(kinds) == 1:
                    totals["units whose only statement is themselves"] += 1
    return totals, per_document


def agreement(totals: Counter[str]) -> Tuple[int, int]:
    """``(what the code carries, what the geometry leaves)`` — both paths.

    Ordinary units: the producer's own output against the count of pairs
    that are not one of :data:`EXCLUDED`'s geometries. Anchored units: what
    the producer hands over on the unit's record against the same count.
    Equal totals mean the code and this census read one rule; a difference
    means they no longer do.
    """
    code = (
        totals["pairs the code carries"]
        + totals["anchored pairs the producer would carry"]
    )
    left = (
        totals["pairs after the exclusions"]
        + totals["anchored pairs the geometry leaves"]
    )
    return code, left


def directory_lines(totals: Counter[str], per_document: Counter[str]) -> List[str]:
    """The report of one directory: one line per measure, counts only."""
    identity = ", ".join(
        f"{label}={count}" for label, count in sorted(per_document.items())
    )
    return [
        f"  positioned ordinary units: {totals['positioned ordinary units']}",
        "  pairs by geometry: "
        + ", ".join(f"{name}={totals[name]}" for name in CLASSES),
        f"  pairs the code carries: {totals['pairs the code carries']} | after the "
        f"producer's exclusions the geometry leaves: "
        f"{totals['pairs after the exclusions']} (identity alone: "
        f"{totals['pairs after an identity exclusion']})",
        f"  units with a statement: {totals['units with a statement']} | after the "
        "producer's exclusions: "
        f"{totals['units with a statement after the exclusions']} (identity alone: "
        f"{totals['units with a statement after an identity exclusion']})",
        f"  units with an identity pair: {totals['units with an identity pair']} "
        f"(only themselves: {totals['units whose only statement is themselves']}) "
        f"{identity}",
        f"  kept overlap pairs: {totals['kept overlap pairs']} | quote already "
        f"inside the unit text: "
        f"{totals['... quote already inside the unit text']} | on a unit without "
        f"source quote: {totals['... on a unit without source quote']} | units "
        f"whose only statement is inside them: "
        f"{totals['units whose only statement is inside them']}",
        f"  anchored units: {totals['anchored units']} (built from a concession: "
        f"{totals['anchored units built from a concession']}, with a provenance "
        f"entry: {totals['anchored units with a provenance entry']}) | pairs by "
        "geometry: "
        + ", ".join(f"{name}={totals['anchored ' + name]}" for name in CLASSES)
        + f" | the producer would carry: "
        f"{totals['anchored pairs the producer would carry']} | the geometry "
        f"leaves: {totals['anchored pairs the geometry leaves']}",
    ]


def summary_lines(grand: Counter[str]) -> List[str]:
    """The report of every directory together, and the agreement line."""
    code, left = agreement(grand)
    return [
        "--- all directories: "
        + ", ".join(f"{name}={grand[name]}" for name in CLASSES)
        + f" | positioned ordinary units={grand['positioned ordinary units']} | "
        f"units with a statement={grand['units with a statement']} -> "
        f"{grand['units with a statement after the exclusions']}",
        "--- all directories: anchored units="
        f"{grand['anchored units']} (built from a concession: "
        f"{grand['anchored units built from a concession']}, with a provenance "
        f"entry: {grand['anchored units with a provenance entry']}) | pairs by "
        "geometry: "
        + ", ".join(f"{name}={grand['anchored ' + name]}" for name in CLASSES),
        "--- all directories: the code and the geometry "
        f"{'agree' if code == left else 'DISAGREE'} — the code carries {code} "
        f"pair(s) (ordinary {grand['pairs the code carries']}, anchored "
        f"{grand['anchored pairs the producer would carry']}), the geometry "
        f"leaves {left}",
    ]


def main(argv: List[str] | None = None) -> int:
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
    loaded = sum(len(list(load_named_states([directory]))) for directory in directories)
    print(provenance(shown, directories, loaded))
    print(_common.labels_note(panel_file))
    if not loaded:
        print("no state file loaded: this is no measure at all")
        return EXIT_NO_STATES
    grand: Counter[str] = Counter()
    for directory in directories:
        named = list(load_named_states([directory]))
        labelled = _common.labelled(named, panel)
        totals, per_document = census_directory(
            [raw for _label, _doc, raw in labelled],
            [label for label, _doc, _raw in labelled],
        )
        grand.update(totals)
        print(f"--- {directory}")
        for line in directory_lines(totals, per_document):
            print(line)
        if not totals["positioned ordinary units"] and not totals["anchored units"]:
            print(
                "  WARNING: no positioned unit read — these files carry no analysis "
                "state; the argument is the states/ directory of a cycle"
            )
    if not grand["positioned ordinary units"]:
        print("no positioned unit read in any directory: this is no measure at all")
        return EXIT_NO_STATES
    for line in summary_lines(grand):
        print(line)
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
