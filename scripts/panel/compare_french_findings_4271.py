"""Compare three #4271 probe files without reducing the ten-record denominator.

Only nonempty, fully identified final taxonomy label sets are compared. An
empty result, error or budget-capped run is unmeasurable, not an agreement.
The language and length of explanations still require a separate reading.
"""

import argparse
import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from scripts.panel.probe_french_findings_4271 import PASSAGES

EXPECTED = {
    f"{language}_{index + 1}": passage
    for language, units in PASSAGES.items()
    for index, passage in enumerate(units)
}


def _index(run: dict[str, Any]) -> dict[str, dict[str, Any]]:
    records = run.get("records")
    if not isinstance(records, list):
        raise ValueError("records must be a list")
    indexed = {}
    for record in records:
        if not isinstance(record, dict):
            raise ValueError("record must be an object")
        key = record.get("id")
        if (
            key not in EXPECTED
            or key in indexed
            or record.get("passage") != EXPECTED[key]
        ):
            raise ValueError("unexpected, duplicate or altered unit")
        indexed[key] = record
    return indexed


def _labels(record: dict[str, Any] | None) -> tuple[str, ...] | None:
    if not record or record.get("descent_error"):
        return None
    descent = record.get("descent")
    if (
        not isinstance(descent, dict)
        or descent.get("error")
        or descent.get("descent_budget_exceeded")
    ):
        return None
    fallacies = descent.get("fallacies")
    if not isinstance(fallacies, list) or not fallacies:
        return None
    labels = []
    for item in fallacies:
        if (
            not isinstance(item, dict)
            or not isinstance(item.get("taxonomy_pk"), str)
            or not item["taxonomy_pk"].strip()
        ):
            return None
        labels.append(item["taxonomy_pk"].strip())
    return tuple(sorted(set(labels)))


def compare_runs(
    old_a: dict[str, Any], old_b: dict[str, Any], new: dict[str, Any]
) -> dict[str, Any]:
    runs = [old_a, old_b, new]
    for field in ("model", "endpoint"):
        if not old_a.get(field) or any(
            run.get(field) != old_a[field] for run in runs[1:]
        ):
            raise ValueError(f"Runs differ in {field}")
    if (
        any(not isinstance(run.get("utc"), str) for run in runs)
        or len({run["utc"][:10] for run in runs}) != 1
    ):
        raise ValueError("Runs must be from the same UTC day")
    if (
        not old_a.get("head")
        or old_a["head"] != old_b.get("head")
        or not new.get("head")
        or new["head"] == old_a["head"]
    ):
        raise ValueError(
            "The two controls must share a base and the candidate must differ"
        )
    indexes = [_index(run) for run in runs]
    pairs: dict[str, dict[str, Any]] = {}
    for name, left, right in (("old_vs_old", 0, 1), ("old_vs_new", 0, 2)):
        rows = {}
        for key in EXPECTED:
            a, b = _labels(indexes[left].get(key)), _labels(indexes[right].get(key))
            rows[key] = None if a is None or b is None else a == b
        pairs[name] = {
            "agree": sum(value is True for value in rows.values()),
            "comparable": sum(value is not None for value in rows.values()),
            "total": len(EXPECTED),
            "by_unit": rows,
        }
    return pairs


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("old_a", type=Path)
    parser.add_argument("old_b", type=Path)
    parser.add_argument("new", type=Path)
    args = parser.parse_args()
    runs = [
        json.loads(path.read_text(encoding="utf-8"))
        for path in (args.old_a, args.old_b, args.new)
    ]
    print(json.dumps(compare_runs(*runs), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
