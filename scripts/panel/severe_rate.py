"""Compare recorded judge-pass losses and surplus without model calls (#4072)."""

from __future__ import annotations

import argparse
import itertools
import json
from collections import defaultdict
from pathlib import Path
from statistics import mean
from typing import Any, Dict, List, Optional, Sequence, Tuple

Counts = Tuple[int, int]


def read_passes(
    root: Path, tag: str, family: str
) -> Tuple[int, int, int, Dict[str, List[Counts]]]:
    """Return pass count, readable/unreadable rows, and counts per document."""
    prefix = f"judge_panel_3375_{tag}_{family}_p"
    dirs = sorted(
        p
        for p in root.glob(prefix + "*")
        if p.is_dir() and p.name[len(prefix) :].isdigit()
    )
    docs: Dict[str, List[Counts]] = defaultdict(list)
    valid = invalid = 0
    for directory in dirs:
        for path in sorted(directory.glob("*.json")):
            if path.name == "META.json":
                continue
            try:
                row: Any = json.loads(path.read_text(encoding="utf-8"))
                if (
                    not isinstance(row, dict)
                    or row.get("status_code") != 200
                    or row.get("state")
                    not in {
                        "PIPELINE_SUPPLIES",
                        "PIPELINE_SUPPLIES_WITH_GAP",
                        "PARITY",
                        "ZEROSHOT_WINS",
                        "BOTH_ABSTAIN",
                    }
                    or row.get("failover_refused")
                    or row.get("failover_notice_problem")
                ):
                    raise ValueError("unreadable record")
                items = row["kept"]
                if not isinstance(items, list) or not all(
                    isinstance(item, dict) for item in items
                ):
                    raise ValueError("unreadable items")
                if any(
                    item.get("code") not in {"M1", "M2", "S1", "S2", "S3", "S4", "S5"}
                    or (
                        item.get("code") == "M1"
                        and not isinstance(item.get("on_central_thesis"), bool)
                    )
                    for item in items
                ):
                    raise ValueError("unreadable item code or centrality")
                doc = row["opaque_id"]
                if not isinstance(doc, str) or not doc or doc != path.stem:
                    raise ValueError("invalid document identity")
                loss = sum(
                    item.get("code") == "M2"
                    or (
                        item.get("code") == "M1"
                        and item.get("on_central_thesis") is True
                    )
                    for item in items
                )
                surplus = sum(
                    item.get("code") in {"S1", "S2", "S3", "S4", "S5"} for item in items
                )
                docs[doc].append((loss, surplus))
                valid += 1
            except (OSError, ValueError, KeyError, TypeError):
                invalid += 1
    return len(dirs), valid, invalid, dict(docs)


def sign_flip(differences: Sequence[float]) -> float:
    """Exact two-sided paired sign-flip p-value, including ties."""
    observed = abs(sum(differences))
    totals = (
        abs(sum(sign * value for sign, value in zip(signs, differences)))
        for signs in itertools.product((-1, 1), repeat=len(differences))
    )
    return float(
        sum(value >= observed - 1e-10 for value in totals) / (2 ** len(differences))
    )


def compare(root: Path, old: str, new: str, family: str) -> Dict[str, Any]:
    before = read_passes(root, old, family)
    after = read_passes(root, new, family)
    result: Dict[str, Any] = {
        "family": family,
        "before_passes": before[0],
        "after_passes": after[0],
        "before_valid": before[1],
        "after_valid": after[1],
        "before_unreadable": before[2],
        "after_unreadable": after[2],
    }
    for label, reading in (("before", before), ("after", after)):
        documents = reading[3]
        if documents:
            result[f"{label}_descriptive"] = {
                "documents": len(documents),
                "severe": mean(
                    mean(row[0] for row in rows) for rows in documents.values()
                ),
                "surplus": mean(
                    mean(row[1] for row in rows) for rows in documents.values()
                ),
            }
    if before[0] < 2 or after[0] < 2:
        result["refused"] = "fewer than two passes on one side"
        return result
    paired = sorted(before[3].keys() & after[3].keys())
    if not paired:
        result["refused"] = "no paired readable documents"
        return result
    result["paired_documents"] = len(paired)
    result["unpaired_before"] = len(before[3].keys() - after[3].keys())
    result["unpaired_after"] = len(after[3].keys() - before[3].keys())
    for index, name in enumerate(("severe", "surplus")):
        a = [mean(row[index] for row in before[3][doc]) for doc in paired]
        b = [mean(row[index] for row in after[3][doc]) for doc in paired]
        delta = [y - x for x, y in zip(a, b)]
        result[name] = {
            "before": mean(a),
            "after": mean(b),
            "down": sum(x < -1e-10 for x in delta),
            "up": sum(x > 1e-10 for x in delta),
            "p": sign_flip(delta),
        }
    return result


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results-root", type=Path, required=True)
    parser.add_argument("--before", required=True)
    parser.add_argument("--after", required=True)
    parser.add_argument("--judge", action="append", required=True)
    args = parser.parse_args(argv)
    for family in args.judge:
        print(
            json.dumps(
                compare(args.results_root, args.before, args.after, family),
                sort_keys=True,
            )
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
