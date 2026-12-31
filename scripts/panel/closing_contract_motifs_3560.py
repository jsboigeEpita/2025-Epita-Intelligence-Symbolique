#!/usr/bin/env python3
"""Count recorded #3560 contract motifs, without replay or corpus output.

A motif records the producer's own diagnosis, not an independent judgment of
faithful rendering. Absence of a motif does not prove that the contract held.
Coverage partitions describe items handed to the writer, not items treated.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import sys
from typing import Any

PARTITION = re.compile(
    r"(\d+) sur unités examinées, (\d+) sur unités non examinées"
    r"(?:, (\d+) sans unité portée par un mouvement examiné)?"
)


def count_motifs(states: list[dict[str, Any]]) -> dict[str, int]:
    """Count per-state motifs and coverage partitions; reject unknown shapes."""
    if not states:
        raise ValueError("empty population")
    result = dict.fromkeys(
        (
            "states",
            "act2_motifs",
            "act3_motifs",
            "coverage_unmeasured_motifs",
            "coverage_on_examined_units",
            "coverage_on_unexamined_units",
            "coverage_without_unit_anchor",
            "act2_writer_total_disagreement_motifs",
        ),
        0,
    )
    result["states"] = len(states)
    for state in states:
        degraded = state.get("restitution_acts_degraded") or {}
        if not isinstance(degraded, dict):
            raise ValueError("invalid degraded map")
        for act, key, counter in (
            ("act2_narrative", "act2_render_contract", "act2_motifs"),
            ("act3_conclusion", "act3_render_contract", "act3_motifs"),
        ):
            entry = degraded.get(act) or {}
            if not isinstance(entry, dict):
                raise ValueError("invalid act map")
            motif = entry.get(key, "")
            if not isinstance(motif, str):
                raise ValueError("invalid motif")
            if not motif:
                continue
            result[counter] += 1
            if act != "act2_narrative":
                continue
            if "mesure non éprouvée sur ce canal" in motif:
                match = PARTITION.search(motif)
                if match is None:
                    raise ValueError("unrecognized coverage partition")
                result["coverage_unmeasured_motifs"] += 1
                for field, value in zip(
                    (
                        "coverage_on_examined_units",
                        "coverage_on_unexamined_units",
                        "coverage_without_unit_anchor",
                    ),
                    match.groups(),
                ):
                    result[field] += int(value or 0)
            if "total du rédacteur" in motif:
                result["act2_writer_total_disagreement_motifs"] += 1
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("states_dir", type=Path)
    args = parser.parse_args()
    try:
        paths = sorted(args.states_dir.glob("state_full_*.json"))
        states = [json.loads(path.read_text(encoding="utf-8")) for path in paths]
        if not all(isinstance(state, dict) for state in states):
            raise ValueError("invalid state")
        print(json.dumps(count_motifs(states), sort_keys=True))
    except (OSError, ValueError, TypeError):
        print("invalid or missing recorded states", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
