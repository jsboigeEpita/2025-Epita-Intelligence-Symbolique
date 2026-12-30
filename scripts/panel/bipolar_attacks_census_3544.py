#!/usr/bin/env python3
"""#3544 — how many attacks between a document's own passages reach the
bipolar solver, on recorded states.

The solver's answer is never kept (this issue, 29/12): the extensions
``BipolarHandler`` asks Tweety for are returned by the phase and dropped by
the writer. Two ways out were named — a question only the solver can answer,
which needs the frame to receive attacks BETWEEN the document's own passages,
or the call leaves the phase, with the count as the reason. This instrument
is the count. It comes first, without a model and without a JVM.

What it replays, per recorded state, through the production functions
(imported, never copied):

- **the frame** is the one the run recorded — ``bipolar_results[*]``:
  ``arguments`` (the unit ids) and ``argument_labels`` (their texts). The
  label→id map is built the way ``_af_family_frame`` builds it.
- **the attacks** are the list the phase builds on its own:
  ``_generate_attacks_from_args`` over the state's fallacy and counter
  records. (The phase reads a caller-supplied ``attacks`` key first; no
  phase of the pipeline writes one to the context it shares.)
- **the join** is ``_edges_labels_to_ids``, the one that decides what enters
  the frame: an edge whose endpoint names no node of the frame is dropped.

``attacks reaching`` is the number of edges whose two endpoints are nodes of
the frame — the attacks the handler receives.

One limit of a replay from a state, said here because a count without it
reads better than it is: the fallacy target the state records is the
placement, not the phase's raw reference — the state does not record the raw
one. A detection whose reference named no unit — the phase then built no
edge — and whose passage the placement located afterwards builds an edge
here that the run did not build. That changes the count of edges built,
never the count reaching the solver: the source of such an edge joins no
frame. Measured on c29a: one document of nine builds one edge more than the
run dropped, and on the eight others the replay's count equals the recorded
figure.

**Fidelity control.** The state records ``dropped_unresolved``: the
endpoints the run's join could not resolve, attacks and supports alike. The
replay counts the attack part alone, so the run's figure must be at least
the replay's. Where it is lower, the replay built edges the run did not:
the document is flagged ``replay above record`` and its lines are not read
as the run's.

**Context column.** ``dung retained`` is the sum of ``attacks_retained`` over
the state's Dung frames — the sibling family, whose attacks a translator
derives between the frame's own texts. It says whether attacks between a
document's own passages reach any solver at all.

A document is labelled by ``_common.doc_labels`` (#3910): ``d<N>`` is its
position in the panel file when ``--panel-file`` is given or the cycle
recorded one, ``s<N>`` is sorted file order otherwise. The ``labels:`` line
names the panel file; one that cannot be read is refused, exit ``2``. The
output opens with its provenance (#2353).

Usage::

    python scripts/panel/bipolar_attacks_census_3544.py <states-dir> [<states-dir> ...] \\
        [--panel-file <panel.txt>] [--threshold 3]

Exit codes: ``0`` the census was read; ``2`` no state file was loaded — which
is not a zero, it is no measure at all.

Privacy: counts and the label a document is given, never a passage.
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

if str(Path(__file__).resolve().parents[2]) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.panel import _common  # noqa: E402

EXIT_OK, EXIT_NO_STATES = 0, 2

#: The bar of the issue's queue row: at or below it, the call leaves the phase.
DEFAULT_THRESHOLD = 3

#: A fallacy record that declares no rank sorts after every declared rank.
_NO_RANK = 10**9

FIDELITY_OK = "ok"
FIDELITY_REPLAY_ABOVE_RECORD = "replay above record"
FIDELITY_NO_RECORD = "no record"


@dataclass(frozen=True)
class BipolarFrame:
    """The frame a recorded bipolar entry holds. No passage leaves a reading."""

    node_ids: Tuple[str, ...]
    labels: Tuple[str, ...]
    node_by_label: Dict[str, str]
    dropped_unresolved: Optional[int]


@dataclass(frozen=True)
class AttackReading:
    """One document's counts."""

    label: str
    frame: Optional[int]
    attacks_built: int
    attacks_reaching: int
    endpoints_dropped: int
    recorded_dropped: Optional[int]
    fidelity: str
    dung_retained: Optional[int]

    @property
    def has_frame(self) -> bool:
        return self.frame is not None


def _int(value: Any) -> Optional[int]:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def frame_from_state(state: Mapping[str, Any]) -> Optional[BipolarFrame]:
    """The frame the run recorded, or ``None`` when the state holds none.

    The label→id map follows ``_af_family_frame``: the join key is the
    STRIPPED label, and the first node carrying a label keeps it.
    """
    entry = bipolar_entry(state)
    if entry is None:
        return None
    raw_labels = entry.get("argument_labels")
    labels_map = raw_labels if isinstance(raw_labels, dict) else {}
    node_ids: List[str] = []
    labels: List[str] = []
    node_by_label: Dict[str, str] = {}
    for node in entry.get("arguments") or []:
        if not isinstance(node, str):
            continue
        label = str(labels_map.get(node, ""))
        node_ids.append(node)
        labels.append(label)
        node_by_label.setdefault(label.strip(), node)
    return BipolarFrame(
        node_ids=tuple(node_ids),
        labels=tuple(labels),
        node_by_label=node_by_label,
        dropped_unresolved=_int(entry.get("dropped_unresolved")),
    )


def bipolar_entry(state: Mapping[str, Any]) -> Optional[Mapping[str, Any]]:
    """The state's first bipolar entry, or ``None``."""
    for entry in state.get("bipolar_results") or []:
        if isinstance(entry, dict):
            return entry
    return None


def phase_context(state: Mapping[str, Any]) -> Dict[str, Any]:
    """The context the bipolar phase reads, rebuilt from the state's records.

    The fallacy records are the state's own — ``target_arg_id`` is one of the
    three keys the production reader accepts — in the phase's order where the
    rank was recorded. The counter records are renamed to the phase's keys.
    """
    ranked: List[Tuple[int, int, Dict[str, Any]]] = []
    identified = state.get("identified_fallacies")
    if isinstance(identified, dict):
        for position, record in enumerate(identified.values()):
            if isinstance(record, dict):
                rank = _int(record.get("phase_index"))
                ranked.append((_NO_RANK if rank is None else rank, position, record))
    ranked.sort(key=lambda item: (item[0], item[1]))

    counters: List[Dict[str, Any]] = []
    for record in state.get("counter_arguments") or []:
        if not isinstance(record, dict):
            continue
        counters.append(
            {
                "target_unit_id": record.get("target_arg_id"),
                "target_text": record.get("original_argument"),
                "counter_argument": record.get("counter_content"),
            }
        )

    identified_arguments = state.get("identified_arguments")
    return {
        "phase_hierarchical_fallacy_output": {
            "fallacies": [record for _rank, _position, record in ranked]
        },
        "phase_counter_output": {"llm_counter_arguments": counters},
        "_state_object": SimpleNamespace(
            identified_arguments=(
                identified_arguments if isinstance(identified_arguments, dict) else {}
            )
        ),
    }


def fidelity_of(replay_dropped: int, recorded: Optional[int]) -> str:
    """Whether the replay stays inside the figure the run recorded."""
    if recorded is None:
        return FIDELITY_NO_RECORD
    if replay_dropped > recorded:
        return FIDELITY_REPLAY_ABOVE_RECORD
    return FIDELITY_OK


def dung_retained(state: Mapping[str, Any]) -> Optional[int]:
    """The attacks the state's Dung frames retained, over all of them.

    The sum, not the largest: a document holds several Dung frames, and the
    question this column answers is whether attacks between the document's
    own passages reach ANY solver — a figure per document, not per frame.
    """
    frameworks = state.get("dung_frameworks")
    if not isinstance(frameworks, dict):
        return None
    kept = [
        value
        for value in (
            _int(entry.get("attacks_retained"))
            for entry in frameworks.values()
            if isinstance(entry, dict)
        )
        if value is not None
    ]
    return sum(kept) if kept else None


def count_reaching(
    node_by_label: Mapping[str, str], edges: Sequence[Any]
) -> Tuple[int, int]:
    """``(edges that join the frame, endpoints dropped)`` — the production join.

    The join is ``_edges_labels_to_ids``: an edge whose endpoint names no node
    of the frame is dropped, and the number of endpoints it could not resolve
    is counted.
    """
    from argumentation_analysis.orchestration.invoke_callables import (
        _edges_labels_to_ids,
    )

    reaching, dropped = _edges_labels_to_ids(dict(node_by_label), list(edges))
    return len(reaching), dropped


def read_document(label: str, state: Mapping[str, Any]) -> AttackReading:
    """Replay the bipolar phase's attack list on one recorded state."""
    from argumentation_analysis.orchestration.invoke_callables import (
        _generate_attacks_from_args,
    )

    frame = frame_from_state(state)
    if frame is None:
        return AttackReading(
            label=label,
            frame=None,
            attacks_built=0,
            attacks_reaching=0,
            endpoints_dropped=0,
            recorded_dropped=None,
            fidelity=FIDELITY_NO_RECORD,
            dung_retained=dung_retained(state),
        )
    built = _generate_attacks_from_args(list(frame.labels), phase_context(state))
    reaching, dropped = count_reaching(frame.node_by_label, built)
    return AttackReading(
        label=label,
        frame=len(frame.node_ids),
        attacks_built=len(built),
        attacks_reaching=reaching,
        endpoints_dropped=dropped,
        recorded_dropped=frame.dropped_unresolved,
        fidelity=fidelity_of(dropped, frame.dropped_unresolved),
        dung_retained=dung_retained(state),
    )


def census(readings: Sequence[AttackReading]) -> Dict[str, int]:
    """The panel's totals, over the documents that hold a frame."""
    with_frame = [reading for reading in readings if reading.has_frame]
    return {
        "documents": len(readings),
        "with_frame": len(with_frame),
        "attacks_built": sum(reading.attacks_built for reading in with_frame),
        "attacks_reaching": sum(reading.attacks_reaching for reading in with_frame),
        "documents_reaching": sum(
            1 for reading in with_frame if reading.attacks_reaching > 0
        ),
        "flagged": sum(
            1
            for reading in with_frame
            if reading.fidelity == FIDELITY_REPLAY_ABOVE_RECORD
        ),
        "dung_documents_retained": sum(
            1 for reading in with_frame if (reading.dung_retained or 0) > 0
        ),
        "dung_attacks_retained": sum(
            reading.dung_retained or 0 for reading in with_frame
        ),
    }


def line(reading: AttackReading) -> str:
    """One line per document: counts only."""
    if not reading.has_frame:
        return f"{reading.label} | no bipolar frame in the state"
    recorded = (
        "none recorded"
        if reading.recorded_dropped is None
        else str(reading.recorded_dropped)
    )
    dung = (
        "none recorded" if reading.dung_retained is None else str(reading.dung_retained)
    )
    return (
        f"{reading.label} | frame={reading.frame} | attacks built="
        f"{reading.attacks_built} | attacks reaching the solver="
        f"{reading.attacks_reaching} | endpoints dropped={reading.endpoints_dropped} | "
        f"dropped, all causes, as recorded={recorded} | {reading.fidelity} | "
        f"dung retained={dung}"
    )


def render(readings: Sequence[AttackReading], threshold: int) -> None:
    """The table: one line per document, then the panel's totals and the bar."""
    print(
        "doc | frame | attacks built | attacks reaching the solver | "
        "endpoints dropped | dropped, all causes, as recorded | fidelity | "
        "dung retained"
    )
    for reading in readings:
        print(line(reading))
    totals = census(readings)
    print("TOTAL")
    for key, value in totals.items():
        print(f"{key}={value}")
    count, of = totals["documents_reaching"], totals["documents"]
    side = "at or below" if count <= threshold else "above"
    print(
        f"documents with at least one attack reaching the solver: {count} of {of} "
        f"— {side} the bar of {threshold}"
    )


def named_states(
    directories: Sequence[Path],
) -> List[Tuple[str, Dict[str, Any]]]:
    """Every state the directories hold, with the document id of each.

    A state file that cannot be read is named and skipped — never counted as
    a document without a frame.
    """
    named: List[Tuple[str, Dict[str, Any]]] = []
    for directory in directories:
        for doc in _common.docs_in(directory):
            path = _common.state_path(directory, doc)
            try:
                state = _common.load_state(directory, doc)
            except (OSError, ValueError) as exc:
                print(f"unreadable state {path.name}: {type(exc).__name__}")
                continue
            named.append((doc, state))
    return named


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("states", nargs="+", help="directories of recorded states")
    parser.add_argument(
        "--panel-file",
        type=Path,
        default=None,
        help="the panel's ids, one per line: a label is then the panel position (d<N>)",
    )
    parser.add_argument(
        "--threshold",
        type=int,
        default=DEFAULT_THRESHOLD,
        help=(
            "documents with at least one attack at or below which "
            "the call leaves the phase"
        ),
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

    named = named_states(directories)
    print(
        _common.render_provenance(
            Path(__file__), shown, directories=directories, loaded=len(named)
        )
    )
    print(_common.labels_note(panel_file))
    if not named:
        print("no state file loaded - this is not a zero, it is no measure")
        return EXIT_NO_STATES

    readings = [
        read_document(label, state)
        for label, _doc, state in _common.labelled(named, panel)
    ]
    render(readings, args.threshold)
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
