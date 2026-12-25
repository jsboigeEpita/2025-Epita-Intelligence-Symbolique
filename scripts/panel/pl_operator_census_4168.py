#!/usr/bin/env python
"""Census of the PL operators the normaliser used to destroy (#4168).

The issue asks for a FREE COUNT first: on the recorded pipeline states, how
many formulas written by the model carry ``^^``, ``+`` or ``-`` BEFORE
normalisation? Those three are what the propositional agent's prompt lists
(Tweety's exclusive disjunction and its two constants), and the normaliser
sanitised every character it did not know into ``_``.

This instrument is that measurement: it reads the PL formulas recorded in
the pipeline states of a cycle archive and counts the operators they carry.
It reads the RAW formulas — the ones the model wrote, before any
normalisation — so the count answers the question as asked.

Privacy (#2349 / the dataset discipline): the corpus is derived from the
encrypted dataset, so this instrument NEVER prints a formula. It prints
counts and a sha256 prefix per distinct formula, and writes the per-formula
rows only to the ``--out`` file the caller names (kept out of the
repository).

Usage::

    python scripts/panel/pl_operator_census_4168.py \
        --states <cycle-root> [<cycle-root> ...] [--out <file>]
"""

from __future__ import annotations

import argparse
import glob
import hashlib
import json
import os
import sys
from collections import Counter
from typing import Any, Dict, List, Optional

#: The states of a cycle archive: <root>/**/<cycle>/states/state_*.json
_STATE_GLOB = os.path.join("**", "states", "*.json")

#: The operators the issue names. ``^^`` is the exclusive disjunction, ``+``
#: the tautology and ``-`` the contradiction.
OPERATORS = ("^^", "+", "-")


def _state_files(root: str) -> List[str]:
    files = sorted(glob.glob(os.path.join(root, _STATE_GLOB), recursive=True))
    if not files:
        # A bare directory of state files is accepted too.
        files = sorted(glob.glob(os.path.join(root, "*.json")))
    return files


def _digest(formula: str) -> str:
    return hashlib.sha256(formula.encode("utf-8")).hexdigest()[:12]


def _tokens(formula: str) -> List[str]:
    """The tokens of a formula, parentheses apart."""
    return formula.replace("(", " ").replace(")", " ").split()


def census(states_roots: List[str], out_path: Optional[str] = None) -> Dict[str, Any]:
    """Count the operators carried by the recorded formulas, per cycle."""
    per_cycle: Dict[str, Dict[str, int]] = {}
    totals: Counter = Counter()
    raw_rows: List[Dict[str, Any]] = []
    state_files = 0
    entries = 0
    formulas = 0

    for root in states_roots:
        for path in _state_files(root):
            cycle = os.path.basename(os.path.dirname(os.path.dirname(path)))
            try:
                with open(path, encoding="utf-8") as handle:
                    state = json.load(handle)
            except (OSError, json.JSONDecodeError) as exc:
                print(f"[skip] {path}: {exc}", file=sys.stderr)
                continue
            state_files += 1
            bucket = per_cycle.setdefault(
                cycle,
                {"files": 0, "entries": 0, "formulas": 0, "carrying": 0},
            )
            bucket["files"] += 1
            for entry in state.get("propositional_analysis_results") or []:
                if not isinstance(entry, dict):
                    continue
                entries += 1
                bucket["entries"] += 1
                for raw in entry.get("formulas") or []:
                    formula = str(raw)
                    formulas += 1
                    bucket["formulas"] += 1
                    tokens = _tokens(formula)
                    carried = [op for op in OPERATORS if op in tokens]
                    if carried:
                        bucket["carrying"] += 1
                        totals["formulas_carrying_an_operator"] += 1
                        for operator in carried:
                            totals[f"carrying_{operator}"] += 1
                        raw_rows.append(
                            {
                                "cycle": cycle,
                                "digest": _digest(formula),
                                "operators": carried,
                            }
                        )
                    # The character level tells a constant from a name that
                    # merely contains the character ("some-name" is not the
                    # contradiction).
                    for operator in OPERATORS:
                        if operator in formula:
                            totals[f"containing_{operator}_character"] += 1

    summary = {
        "states_roots": list(states_roots),
        "state_files": state_files,
        "entries": entries,
        "formulas": formulas,
        "formulas_carrying_an_operator": totals["formulas_carrying_an_operator"],
        "by_operator": {
            operator: totals[f"carrying_{operator}"] for operator in OPERATORS
        },
        "by_operator_character": {
            operator: totals[f"containing_{operator}_character"]
            for operator in OPERATORS
        },
        "per_cycle": per_cycle,
    }

    if out_path:
        with open(out_path, "w", encoding="utf-8") as handle:
            json.dump({"summary": summary, "rows": raw_rows}, handle, indent=2)
        print(f"[written] {out_path}")

    return summary


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--states",
        nargs="+",
        required=True,
        help="cycle archive roots to read",
    )
    parser.add_argument("--out", default=None, help="optional JSON output path")
    args = parser.parse_args(argv)

    summary = census(args.states, args.out)
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
