#!/usr/bin/env python3
"""Partial #4400 census: specialist corroboration and applied penalties.

This partial slice checks specialist-role corroboration, quality percentages,
and PL/FOL/modal count components; other templates and the interpretation of
formal results and quality disagreements are not checked. It replays the producer, then reads raw records independently.
An applied penalty contradicts the project's reader-visible independence
contract (#3394); absence of one is not proof of method independence. For
formal statements, true applies to the count and recorded verdicts only.
Output contains aggregate counts, never document identifiers or statements.
"""

from __future__ import annotations

import argparse
import json
import re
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


def formal_count_verdict(state: Mapping[str, Any], axis: str, statement: str) -> str:
    """Check only the formal count and recorded boolean verdicts, not interpretation."""
    match = re.search(r"a vérifié (\d+) ", statement)
    if match is None:
        return "unknown"
    field = {
        "PL": "propositional_analysis_results",
        "FOL": "fol_analysis_results",
        "modal": "modal_analysis_results",
    }[axis]
    records = state.get(field)
    if not isinstance(records, list):
        return "unknown"
    verdicts = []
    for record in records:
        if not isinstance(record, dict):
            continue
        if axis == "modal":
            formulas = record.get("formulas")
            if isinstance(formulas, str):
                formulas = [formulas]
            if not isinstance(formulas, (list, tuple)) or not any(
                "[]" in str(formula) or "<>" in str(formula) for formula in formulas
            ):
                continue
            verdict = record.get("valid")
        else:
            verdict = (
                record.get("satisfiable") if axis == "PL" else record.get("consistent")
            )
        if axis == "PL" and verdict is None:
            verdict = record.get("consistent")
        if isinstance(verdict, bool):
            verdicts.append(verdict)
    if not verdicts or False in verdicts or int(match.group(1)) != len(verdicts):
        return "false"
    return "true"


def quality_percentage_verdict(
    state: Mapping[str, Any], argument: str, statement: str
) -> str:
    """Check the displayed quality percentage, not the claimed disagreement."""
    match = re.search(r"\((\d+)% du maximum applicable\)", statement)
    quality = state.get("argument_quality_scores")
    entry = quality.get(argument) if isinstance(quality, dict) else None
    if match is None or not isinstance(entry, dict):
        return "unknown"
    scores = entry.get("scores")
    if not isinstance(scores, dict) or not scores:
        return "unknown"
    score = entry.get("overall")
    penalty = entry.get("fallacy_penalty")
    if isinstance(penalty, dict) and penalty.get("applied"):
        original = penalty.get("original_score")
        if isinstance(original, (int, float)):
            score = original
    if not isinstance(score, (int, float)):
        return "unknown"
    displayed = f"{score / len(scores):.0%}"
    return "true" if displayed == f"{match.group(1)}%" else "false"


def measure(state: Mapping[str, Any]) -> Counter[str]:
    """Count emitted corroboration statements by independent penalty check."""
    counts: Counter[str] = Counter()
    for role in classify_specialist_roles(SimpleNamespace(**state)):
        if role.role == ROLE_CORROBORANT:
            counts["said"] += 1
            counts[penalty_verdict(state, role.cites[0])] += 1
        if role.role in (ROLE_CORROBORANT, "contradictoire"):
            kind = role.role
            counts[f"{kind}_percentage_said"] += 1
            verdict = quality_percentage_verdict(state, role.cites[0], role.statement)
            counts[f"{kind}_percentage_{verdict}"] += 1
        elif role.role == "non_discriminant" and role.cites[0] in (
            "PL",
            "FOL",
            "modal",
        ):
            axis = role.cites[0]
            counts[f"{axis}_said"] += 1
            verdict = formal_count_verdict(state, axis, role.statement)
            counts[f"{axis}_{verdict}"] += 1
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
    for kind in ("corroborant", "contradictoire"):
        prefix = f"{kind}_percentage"
        print(
            f"specialist_roles.{prefix} "
            f"said={totals[f'{prefix}_said']} true={totals[f'{prefix}_true']} "
            f"false={totals[f'{prefix}_false']} unknown={totals[f'{prefix}_unknown']}"
        )
    for axis in ("PL", "FOL", "modal"):
        print(
            f"specialist_roles.{axis}.recorded_count "
            f"said={totals[f'{axis}_said']} true={totals[f'{axis}_true']} "
            f"false={totals[f'{axis}_false']} unknown={totals[f'{axis}_unknown']}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
