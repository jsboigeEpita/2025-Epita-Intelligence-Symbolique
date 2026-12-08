#!/usr/bin/env python3
"""#3545 (item 94b) — the free replay of the DeLP derivation over recorded states.

Reads recorded states, makes no LLM call, prints counts and opaque ids only.
A document is labelled by ``_common.doc_labels`` (#3910): ``d<N>`` is its
position in the panel file — the order the cycle's verdict tables use — when
``--panel-file`` is given or the cycle recorded one, ``s<N>`` is sorted file
order otherwise. The ``labels:`` line names the panel file; one that cannot
be read is refused, exit ``2``. The label maps to no document outside this
seat. The output
opens with its provenance (#2353): which code, which command, how many
states — so that two replays from two seats can be compared, or seen not to
compare.

Usage::

    python scripts/panel/delp_derivation_census.py <states-dir> [<states-dir> ...] \\
        [--panel-file <panel.txt>]

Exit codes: ``0`` the census was read; ``2`` no state file was loaded — which
is not a zero, it is no measure at all.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, Iterator, List, Mapping, Optional, Tuple

if str(Path(__file__).resolve().parents[2]) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.panel import _common  # noqa: E402

from argumentation_analysis.orchestration.delp_derivation import (  # noqa: E402
    DelpCensus,
    census,
    census_table,
    read_delp_record,
)

EXIT_OK, EXIT_NO_STATES = 0, 2

#: Files a cycle directory holds that are not a state.
NOT_STATES = {"META.json", "TABLE.json", "STABILITY.json"}


def state_files(directory: Path) -> List[Path]:
    """The state files of a directory, in a stable order.

    A directory that names its states (``state_full_*.json``) is read by that
    name; otherwise every JSON file that is not a cycle's own table is one.
    """
    named = sorted(directory.glob("state_full_*.json"))
    if named:
        return named
    return [
        path for path in sorted(directory.glob("*.json")) if path.name not in NOT_STATES
    ]


def load_states(directories: List[Path]) -> Iterator[Dict[str, Any]]:
    """Every state the directories hold, read as the record wrote it."""
    for directory in directories:
        for path in state_files(directory):
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                print(f"unreadable state {path.name}: {type(exc).__name__}")
                continue
            if isinstance(raw, dict):
                yield raw


def load_named_states(directories: List[Path]) -> Iterator[Tuple[str, Dict[str, Any]]]:
    """Like :func:`load_states`, keeping the document id of each state (#3910).

    An instrument that prints a label per document needs the id the label is
    derived from; renumbering the loaded list would label by position in a
    merge order instead.
    """
    for directory in directories:
        for path in state_files(directory):
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                print(f"unreadable state {path.name}: {type(exc).__name__}")
                continue
            if isinstance(raw, dict):
                yield _common.doc_of_path(path), raw


def per_document(raw: Mapping[str, Any], label: str) -> str:
    """One line per document: counts only."""
    record = read_delp_record(raw)
    pairs = [d for d in record.derivations if d.kind == "rule"]
    facts = [d for d in record.derivations if d.kind == "fact"]
    covered = sum(1 for d in pairs if d.coverage == "all")
    some = sum(1 for d in pairs if d.coverage == "some")
    exact_all = sum(1 for d in pairs if d.coverage_exact == "all")
    return (
        f"{label}: program={record.has_program} inventory={len(record.inventory)} "
        f"pairs={len(pairs)} facts={len(facts)} queries={record.queries} | "
        f"pairs all={covered} some={some} | strict all={exact_all}"
    )


def _git(root: Path, *args: str) -> Optional[str]:
    """One read-only git query, ``None`` when git is absent or the query fails.

    A seat without git still measures: its header says the code identity is
    unknown instead of omitting it.
    """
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
    """The header the render convention requires (#2353): which code, which command.

    Nothing here is corpus-derived: a path, two shas, two counts. The digests
    are cut to twelve characters, as a fingerprint is quoted on an indexed
    surface. The model-call count is stated because the replay makes none, not
    because a counter measured it.
    """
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
    named: List[Tuple[str, Dict[str, Any]]] = list(load_named_states(directories))
    print(provenance(shown, directories, len(named)))
    print(_common.labels_note(panel_file))
    if not named:
        print("no state file loaded - this is not a zero, it is no measure")
        return EXIT_NO_STATES

    for label, _doc, raw in _common.labelled(named, panel):
        print(per_document(raw, label))
    report: DelpCensus = census([raw for _doc, raw in named])
    print("TOTAL")
    print(census_table(report))
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
