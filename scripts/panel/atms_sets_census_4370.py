#!/usr/bin/env python3
"""#4370 — the sets of arguments accepted together, counted on the recorded states.

Reads recorded states, makes no model call, prints counts only — never a name,
an id, nor a passage: a recorded state carries its document in clear.

The question it answers (queue row 422 of #3533): with the rule that repairs
``_generate_hypotheses`` — a fallacy's target read by its id and matched by
identity against the ids of the assumptions — on how many recorded states is
the set ``h_fallacy_excluded`` formed, the set the instrument never produced?
(The rule before #4370 compared that id with the arguments' words.)

What is rebuilt from each state, and what is not:

* the assumptions of the step: ``analysis_coverage.atms.unit_ids`` — the ids
  the step assumed, in its order, written by the step itself;
* their names: ``identified_arguments`` through the engine's own population
  builder, cut to 80 characters as the step does — rebuilt, and **checked**
  against the names the recorded whole set holds; a state whose names do not
  rebuild is counted, and its set is still read on its ids (the rule is an
  identity match, names do not enter it);
* the detections: ``identified_fallacies`` — the state's records, whose target
  is the writer's resolved placement (``target_argument_id``), in phase order
  where the rank was recorded on every record and in the writer's order
  otherwise. The phase's own payload is not in the state. That limit is
  measured, not assumed: the ``contradiction head`` line crosses what the
  first four records flag with what the run recorded of its whole set.

Usage::

    python scripts/panel/atms_sets_census_4370.py <states-dir> [<states-dir> ...] \\
        [--below]

``--below`` also reads the state files of the subdirectories.

Exit codes: ``0`` the census was read; ``2`` no state file was loaded — which
is not a zero, it is no measure at all.

The output opens with its provenance (#2353): which code, which command, how
many states were loaded.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, Iterable, Iterator, List, Mapping, Optional, Sequence

if str(Path(__file__).resolve().parents[2]) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from argumentation_analysis.orchestration.invoke_callables import (  # noqa: E402
    _generate_hypotheses,
)
from argumentation_analysis.orchestration.selection import (  # noqa: E402
    merged_population_units,
)

EXIT_OK, EXIT_NO_STATES = 0, 2

#: The commit the rule before the fix was read on.
BASE_BEFORE_4370 = "6a256cfe6"

EXCLUDED = "h_fallacy_excluded"
WHOLE = "h_full_trust"
RANK_SECOND = "h_partial_accept"
STATE_NAME = "state_full_*.json"


# ---------------------------------------------------------------------------
# Reading
# ---------------------------------------------------------------------------


def state_files(directory: Path, below: bool = False) -> List[Path]:
    """The state files of a directory, in a stable order."""
    pattern = STATE_NAME
    found = directory.rglob(pattern) if below else directory.glob(pattern)
    return sorted(found)


def unwrap(raw: Any) -> Optional[Dict[str, Any]]:
    """The state a file holds: bare, or under ``state`` as a cycle wraps it."""
    if not isinstance(raw, dict):
        return None
    inner = raw.get("state")
    return inner if isinstance(inner, dict) else raw


def load_states(
    directories: Sequence[Path], below: bool = False
) -> Iterator[Dict[str, Any]]:
    """Every state the directories hold, read as the record wrote it."""
    for directory in directories:
        for path in state_files(directory, below):
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                print(f"unreadable state {path.name}: {type(exc).__name__}")
                continue
            state = unwrap(raw)
            if state is not None:
                yield state


def unit_names(state: Mapping[str, Any]) -> Dict[str, str]:
    """The engine's own name of each unit of the population — its first 80
    characters, which is how the ATMS step names its assumptions."""
    population = merged_population_units(
        SimpleNamespace(
            identified_arguments=state.get("identified_arguments"),
            argument_provenance=state.get("argument_provenance"),
        )
    )
    return {unit.unit_id: unit.text[:80] for unit in population}


def selection_ids(state: Mapping[str, Any]) -> List[str]:
    """The ids the ATMS step assumed, in its order — ``[]`` when not recorded."""
    coverage = state.get("analysis_coverage")
    entry = coverage.get("atms") if isinstance(coverage, dict) else None
    ids = entry.get("unit_ids") if isinstance(entry, dict) else None
    if not isinstance(ids, list):
        return []
    return [str(one) for one in ids]


def detections(state: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """The state's fallacy records: in phase order where every record carries
    its rank, in the writer's order otherwise."""
    stored = state.get("identified_fallacies")
    if not isinstance(stored, dict):
        return []
    records = [one for one in stored.values() if isinstance(one, dict)]
    if records and all(isinstance(one.get("phase_index"), int) for one in records):
        return sorted(records, key=lambda one: one["phase_index"])
    return records


def recorded_contexts(state: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """The sets the run recorded, in the order the file holds them."""
    contexts = state.get("atms_contexts")
    if not isinstance(contexts, list):
        return []
    return [
        one for one in contexts if isinstance(one, dict) and one.get("hypothesis_id")
    ]


# ---------------------------------------------------------------------------
# The rule before the fix, as it reads on ``BASE_BEFORE_4370``
# ---------------------------------------------------------------------------


def kept_before_4370(arg_names: Sequence[str], fallacies: Sequence[Any]) -> List[str]:
    """What the second hypothesis kept before #4370 — the base commit's rule.

    A fallacy's target — its **id** — was compared with the assumptions'
    **words**: equality, then a prefix match either way. An id never equals,
    starts, nor is started by a sentence, so every name always came back.
    """
    fallacy_targets = set()
    for f in fallacies[:6]:
        if isinstance(f, dict):
            target = f.get("target_argument", f.get("argument", ""))
            if target:
                fallacy_targets.add(str(target))
    return [
        a
        for a in arg_names
        if not any(
            t and (a == t or a.startswith(t) or t.startswith(a))
            for t in fallacy_targets
        )
    ]


def _excluded_of(hypotheses: Sequence[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    return next((one for one in hypotheses if one["id"] == EXCLUDED), None)


#: The hypothesis ids the engine writes (its own templates), and no other: an
#: id a state holds that is not one of them is counted, never printed.
ENGINE_IDS = frozenset(
    {WHOLE, EXCLUDED, RANK_SECOND, "h_high_quality", "h_skeptical", "h_first_half"}
)


def _named(hypothesis_id: str) -> str:
    return hypothesis_id if hypothesis_id in ENGINE_IDS else "another id"


#: An assumption no detection can name: the probe the census adds to a
#: selection to read which ids the rule drops (it holds a NUL, which no id of
#: a population carries).
PROBE = "\x00census probe"


# ---------------------------------------------------------------------------
# The census
# ---------------------------------------------------------------------------


def census(states: Iterable[Mapping[str, Any]]) -> Dict[str, int]:
    """Count the facts of every state.

    A label is written here, never read from a state: nothing a state holds
    can reach the output through a label.
    """
    counts: Counter = Counter()
    for state in states:
        counts["state files loaded"] += 1
        contexts = recorded_contexts(state)
        if not contexts:
            continue
        counts["states carrying sets"] += 1
        counts["sets recorded"] += len(contexts)
        # Every set the engine can write is named, counted or at zero: the
        # set of #4370 missing from a recording is a zero that is read, not a
        # line the reader has to miss.
        for engine_id in sorted(ENGINE_IDS):
            counts[f"recorded set: {engine_id}"] += 0
        sets: Dict[str, Dict[str, Any]] = {
            str(one["hypothesis_id"]): one for one in contexts
        }
        for hypothesis_id, record in sets.items():
            counts[f"recorded set: {_named(hypothesis_id)}"] += 1
            if record.get("coherent") is False:
                counts[f"recorded set incoherent: {_named(hypothesis_id)}"] += 1
        whole = sets.get(WHOLE) or {}
        whole_state = "incoherent" if whole.get("coherent") is False else "coherent"

        ids = selection_ids(state)
        if not ids:
            counts["no selection ids recorded: the rule is not applied"] += 1
            continue
        counts["selection ids recorded"] += 1
        counts[f"selected units: {len(ids)}"] += 1
        fallacies = detections(state)

        # The rule of this checkout, read on the ids alone — it is an identity
        # match, so it is read on every state that recorded its selection. The
        # census re-implements none of it: one extra assumption that no
        # detection can name stands beside the selection; the set the rule
        # forms on the probe drops the flagged ids and keeps that one.
        probe_ids = ids + [PROBE]
        probe = _excluded_of(
            _generate_hypotheses(probe_ids, [], fallacies, {}, arg_ids=probe_ids)
        )
        kept_ids = (
            ids
            if probe is None
            else [one for one in probe["assumptions"] if one != PROBE]
        )
        flagged = len(ids) - len(kept_ids)
        # Recounted against the records themselves: the state's records carry
        # one target key, so a direct read of it must count the same units.
        head_six = {
            str(one.get("target_argument_id"))
            for one in fallacies[:6]
            if one.get("target_argument_id")
        }
        direct = sum(1 for one in ids if one in head_six)
        counts[
            "flagged units, the rule against a direct read of the records: "
            + ("agree" if direct == flagged else "DISAGREE")
        ] += 1
        counts[f"selected units flagged by the first six detections: {flagged}"] += 1
        on_ids = _excluded_of(_generate_hypotheses(ids, [], fallacies, {}, arg_ids=ids))
        if on_ids:
            counts["rule of this checkout: the set is formed"] += 1
            counts[
                f"formed: left out {flagged} of {len(ids)}, {len(kept_ids)} remain"
            ] += 1
        elif flagged == len(ids):
            counts["rule of this checkout: every selected unit is flagged, no set"] += 1
        else:
            counts["rule of this checkout: no flagged unit among the assumptions"] += 1
        counts[
            f"cross: whole set recorded {whole_state}, set "
            f"{'formed' if on_ids else 'not formed'}"
        ] += 1

        head_four = {
            str(one.get("target_argument_id"))
            for one in fallacies[:4]
            if one.get("target_argument_id")
        }
        counts[
            "contradiction head (first four records): a selected unit flagged "
            + ("yes" if any(one in head_four for one in ids) else "no")
            + f", whole set recorded {whole_state}"
        ] += 1
        names_of = unit_names(state)
        names = [names_of.get(one, "") for one in ids]
        recorded_names = whole.get("assumptions")
        if (
            not all(names)
            or not isinstance(recorded_names, list)
            or set(names) != set(recorded_names)
        ):
            counts[
                "names not rebuilt from the state (the set is read on ids only)"
            ] += 1
            continue
        counts["names rebuilt, equal to the recorded whole set"] += 1

        if set(kept_before_4370(names, fallacies)) == set(names):
            counts["rule before #4370, same inputs: nothing left out"] += 1
        else:
            counts["rule before #4370, same inputs: a set is formed"] += 1

        formed = _excluded_of(
            _generate_hypotheses(names, [], fallacies, {}, arg_ids=ids)
        )
        if formed is None:
            counts["on the names: no set formed"] += 1
            if on_ids is not None:
                # The step names an assumption by its words: two selected
                # units sharing their first eighty characters are one name
                # there, and leaving one of them out leaves the same names.
                counts[
                    "formed on the ids and not on the names (selected units sharing "
                    "their first eighty characters)"
                ] += 1
            continue
        counts["on the names: the set is formed"] += 1
        left_out = [name for name in names if name not in formed["assumptions"]]
        expected = [name for name, one in zip(names, ids) if one not in kept_ids]
        if left_out == expected and len(formed["assumptions"]) == len(kept_ids):
            counts["formed set: leaves out exactly the flagged selected units"] += 1
        else:
            counts["formed set: does not leave out exactly the flagged units"] += 1
        same = sorted(
            hypothesis_id
            for hypothesis_id, record in sets.items()
            if hypothesis_id != WHOLE
            and isinstance(record.get("assumptions"), list)
            and set(record["assumptions"]) == set(formed["assumptions"])
        )
        if same:
            counts[
                "formed set: names an already recorded set holds ("
                + ", ".join(_named(one) for one in same)
                + ")"
            ] += 1
        else:
            counts["formed set: names no recorded set holds"] += 1
    return dict(counts)


_DIGITS = re.compile(r"(\d+)")

#: The groups of the report, in the order a reader takes them.
GROUP_ORDER = (
    "state files loaded",
    "states carrying sets",
    "sets recorded",
    "recorded set",
    "recorded set incoherent",
    "selection ids recorded",
    "no selection ids recorded",
    "selected units",
    "flagged units",
    "selected units flagged",
    "rule of this checkout",
    "cross",
    "contradiction head (first four records)",
    "names rebuilt",
    "names not rebuilt",
    "rule before #4370",
    "on the names",
    "formed",
    "formed set",
)


def report(counts: Mapping[str, int], order: Sequence[str] = ()) -> str:
    """The counts as lines: a group per fact, the variants in numeric order."""
    groups: Dict[str, List[str]] = {}
    for label in counts:
        groups.setdefault(label.split(":", 1)[0], []).append(label)
    ranked = {name: index for index, name in enumerate(order)}

    def group_rank(name: str) -> int:
        return ranked.get(name, len(order))

    lines: List[str] = []
    for group in sorted(groups, key=lambda name: (group_rank(name), name)):
        labels = sorted(
            groups[group],
            key=lambda label: [
                int(part) if part.isdigit() else part for part in _DIGITS.split(label)
            ],
        )
        for label in labels:
            lines.append(f"{label}: {counts[label]}")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Provenance and entry point
# ---------------------------------------------------------------------------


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


def provenance(argv: Sequence[str], directories: Sequence[Path], loaded: int) -> str:
    """The header the render convention requires (#2353): which code, which
    command, how many states.

    Nothing here is corpus-derived: a path, two shas, two counts. The digest
    is cut to twelve characters, as a fingerprint is quoted on an indexed
    surface.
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
        "| model calls: 0 (the census makes none)"
    )


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("states", nargs="+", help="directories of recorded states")
    parser.add_argument(
        "--below",
        action="store_true",
        help="also read the state files of the subdirectories",
    )
    args = parser.parse_args(argv)
    directories = [Path(item) for item in args.states]
    shown: List[str] = list(sys.argv[1:]) if argv is None else list(argv)
    missing = [str(path) for path in directories if not path.is_dir()]
    if missing:
        print("not a directory: " + ", ".join(missing))
        return EXIT_NO_STATES

    loaded = list(load_states(directories, args.below))
    print(provenance(shown, directories, len(loaded)))
    if not loaded:
        print("no state file loaded - this is not a zero, it is no measure")
        return EXIT_NO_STATES
    print(f"rule before the fix read on: {BASE_BEFORE_4370}")
    print(report(census(loaded), order=GROUP_ORDER))
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
