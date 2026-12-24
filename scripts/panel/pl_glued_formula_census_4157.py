#!/usr/bin/env python
"""Census of the PL formulas the #4157 shape check newly refuses (#4157).

The issue asks for the count of formulas the change newly rejects, measured
**on recorded pipeline states before it is applied**. This instrument is that
measurement: it reads the PL formulas recorded in the pipeline states of a
cycle archive and, for each one, reports what the parser of a given checkout
accepts today.

Run it twice on the SAME corpus — once against the checkout that still has the
defect, once against the checkout that carries the fix — and compare the two
summaries (``--compare``) to get the count of formulas the change newly
rejects. The shape check itself is read from the checkout under test, so a
checkout that predates the fix reports no defect (nothing to refuse).

Privacy (#2349 / the dataset discipline): the corpus is derived from the
encrypted dataset, so this instrument NEVER prints a formula. It prints counts
and a sha256 prefix per distinct formula, and writes the per-formula rows only
to the ``--out`` file the caller names (kept out of the repository).

Usage::

    python scripts/panel/pl_glued_formula_census_4157.py \
        --states <cycle-root> [--repo <checkout>] [--out <file>]

    python scripts/panel/pl_glued_formula_census_4157.py \
        --states <cycle-root> --repo <fixed> --compare <before-summary.json>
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


def _state_files(root: str) -> List[str]:
    files = sorted(glob.glob(os.path.join(root, _STATE_GLOB), recursive=True))
    if not files:
        # A bare directory of state files is accepted too.
        files = sorted(glob.glob(os.path.join(root, "*.json")))
    return files


def _digest(formula: str) -> str:
    return hashlib.sha256(formula.encode("utf-8")).hexdigest()[:12]


def _load_handler(repo: str):
    """The real PL handler of ``repo`` (its JVM is started by the constructor)."""
    if repo not in sys.path:
        sys.path.insert(0, repo)
    import argumentation_analysis

    from argumentation_analysis.agents.core.logic.pl_handler import PLHandler
    from argumentation_analysis.agents.core.logic.tweety_bridge import TweetyBridge

    bridge = TweetyBridge.get_instance()
    init = bridge.initializer
    init.initialize_pl_components()
    return PLHandler(init), os.path.dirname(argumentation_analysis.__file__)


def _shape_defect(formula: str, normalized: str) -> Optional[str]:
    """The #4157 defect of ``normalized``, or None.

    The rule lives in the checkout under test: a checkout that predates the fix
    has no rule to offer, and the answer is None (nothing to refuse).
    """
    try:
        from argumentation_analysis.agents.core.logic.pl_handler import (
            formula_shape_defect,
        )
    except ImportError:
        return None
    return formula_shape_defect(normalized.split())


def census(
    repo: str,
    states_root: str,
    out_path: Optional[str] = None,
) -> Dict[str, Any]:
    handler, module_path = _load_handler(repo)
    files = _state_files(states_root)

    total_entries = 0
    total_formulas = 0
    accepted = 0
    rejected = 0
    defect_counter: Counter = Counter()
    per_cycle: Dict[str, Dict[str, int]] = {}
    refused_examples: Dict[str, Dict[str, Any]] = {}
    raw_rows: List[Dict[str, Any]] = []

    for path in files:
        cycle = os.path.basename(os.path.dirname(os.path.dirname(path)))
        try:
            with open(path, encoding="utf-8") as fh:
                state = json.load(fh)
        except (OSError, json.JSONDecodeError) as exc:
            print(f"[skip] {path}: {exc}", file=sys.stderr)
            continue
        entries = state.get("propositional_analysis_results") or []
        bucket = per_cycle.setdefault(
            cycle,
            {"files": 0, "entries": 0, "formulas": 0, "accepted": 0, "rejected": 0},
        )
        bucket["files"] += 1
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            total_entries += 1
            bucket["entries"] += 1
            for raw in entry.get("formulas") or []:
                formula = str(raw)
                total_formulas += 1
                bucket["formulas"] += 1
                try:
                    parsed = handler.parse_pl_formula(formula)
                    ok = parsed is not None
                except Exception:  # noqa: BLE001 — a refusal is a verdict
                    ok = False
                if ok:
                    accepted += 1
                    bucket["accepted"] += 1
                else:
                    rejected += 1
                    bucket["rejected"] += 1
                normalized = handler._normalize_formula(formula)
                defect = _shape_defect(formula, normalized)
                if defect is not None:
                    defect_counter[defect] += 1
                    refused_examples.setdefault(
                        defect,
                        {
                            "digest": _digest(formula),
                            "tokens": len(normalized.split()),
                            "chars": len(formula),
                        },
                    )
                    raw_rows.append(
                        {"cycle": cycle, "digest": _digest(formula), "defect": defect}
                    )

    summary = {
        "repo": repo,
        "module_path": module_path,
        "states_root": states_root,
        "state_files": len(files),
        "entries": total_entries,
        "formulas": total_formulas,
        "accepted_by_parser": accepted,
        "rejected_by_parser": rejected,
        "formulas_carrying_a_shape_defect": sum(defect_counter.values()),
        "defects_by_kind": dict(defect_counter),
        "per_cycle": per_cycle,
        "refused_examples": refused_examples,
    }

    if out_path:
        with open(out_path, "w", encoding="utf-8") as fh:
            json.dump({"summary": summary, "rows": raw_rows}, fh, indent=2)
        print(f"[written] {out_path}")

    return summary


def compare(before: Dict[str, Any], after: Dict[str, Any]) -> Dict[str, Any]:
    """The count of formulas the change newly rejects, per cycle."""
    cycles = sorted(set(before.get("per_cycle", {})) | set(after.get("per_cycle", {})))
    per_cycle = {}
    for cycle in cycles:
        b = before.get("per_cycle", {}).get(cycle, {})
        a = after.get("per_cycle", {}).get(cycle, {})
        per_cycle[cycle] = {
            "formulas": a.get("formulas", b.get("formulas", 0)),
            "accepted_before": b.get("accepted", 0),
            "accepted_after": a.get("accepted", 0),
            "newly_rejected": b.get("accepted", 0) - a.get("accepted", 0),
        }
    return {
        "formulas": after.get("formulas", 0),
        "accepted_before": before.get("accepted_by_parser", 0),
        "accepted_after": after.get("accepted_by_parser", 0),
        "newly_rejected": before.get("accepted_by_parser", 0)
        - after.get("accepted_by_parser", 0),
        "formulas_carrying_a_shape_defect": after.get(
            "formulas_carrying_a_shape_defect", 0
        ),
        "defects_by_kind": after.get("defects_by_kind", {}),
        "per_cycle": per_cycle,
    }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--states", required=True, help="cycle archive root")
    parser.add_argument(
        "--repo",
        default=os.path.dirname(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        ),
        help="checkout whose parser is measured",
    )
    parser.add_argument("--out", default=None, help="optional JSON output path")
    parser.add_argument(
        "--compare",
        default=None,
        help="summary JSON of the checkout BEFORE the change (delta is printed)",
    )
    args = parser.parse_args(argv)

    summary = census(args.repo, args.states, args.out)
    print(json.dumps(summary, indent=2))

    if args.compare:
        with open(args.compare, encoding="utf-8") as fh:
            before = json.load(fh)
        before = before.get("summary", before)
        delta = compare(before, summary)
        print("\n=== DELTA (before -> after) ===")
        print(json.dumps(delta, indent=2))

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
