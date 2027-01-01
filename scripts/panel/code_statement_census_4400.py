#!/usr/bin/env python3
"""Partial #4400 census: specialist corroboration and applied penalties.

This first slice checks only the corroboration template in specialist_roles;
other templates are not counted and must not be inferred to be correct. It
replays the current producer, then reads the raw penalty record independently.
An applied penalty contradicts the project's reader-visible independence
contract (#3394); absence of one is not proof of method independence. Output
contains aggregate counts only, never document identifiers or statements.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Mapping, Sequence

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from argumentation_analysis.reporting.restitution.specialist_roles import (  # noqa: E402
    ROLE_CORROBORANT,
    classify_specialist_roles,
)


def penalty_verdict(state: Mapping[str, Any], argument: str) -> str:
    """Check the recorded penalty, without using the producer's quality reader.

    False means the stated independence violates #3394's display contract;
    unknown covers every other case, not a finding of independence.
    """
    quality = state.get("argument_quality_scores")
    entry = quality.get(argument) if isinstance(quality, dict) else None
    penalty = entry.get("fallacy_penalty") if isinstance(entry, dict) else None
    if isinstance(penalty, dict) and penalty.get("applied") is True:
        return "false"
    return "unknown"


def measure(state: Mapping[str, Any]) -> Counter[str]:
    """Count emitted corroboration statements by independent penalty check."""
    counts: Counter[str] = Counter()
    for role in classify_specialist_roles(SimpleNamespace(**state)):
        if role.role != ROLE_CORROBORANT:
            continue
        counts["said"] += 1
        counts[penalty_verdict(state, role.cites[0])] += 1
    return counts


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("states", type=Path, help="directory of recorded states")
    args = parser.parse_args(argv)
    files = sorted(args.states.glob("state_full_*.json"))
    if not files:
        print("no states loaded; no measurement")
        return 2
    totals: Counter[str] = Counter()
    affected = 0
    for path in files:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            raise ValueError("state is not an object")
        inner = raw.get("state")
        state = inner if isinstance(inner, dict) else raw
        counts = measure(state)
        totals.update(counts)
        affected += bool(counts["false"])
    print(f"states={len(files)}")
    print(
        "specialist_roles.corroborant "
        f"said={totals['said']} false={totals['false']} "
        f"unknown={totals['unknown']} affected_states={affected}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
