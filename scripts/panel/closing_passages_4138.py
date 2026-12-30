#!/usr/bin/env python3
"""Count a private, manually classified passage reading; never classify it here.

The reference, report population and reading contain private text. Only aggregate
counts are printed. A quote must occur in the corresponding recorded report.
"""

import argparse
import collections
import json
from pathlib import Path
from typing import Any


def count_reading(
    reference: dict[str, Any], population: dict[str, Any], reading: dict[str, Any]
) -> dict[str, int]:
    """Validate complete coverage and evidence, then count the supplied labels."""
    passages = reference["passages"]
    answers = reading["answers"]
    documents = population["documents"]
    expected: dict[str, str] = {}
    for passage in passages:
        identifier, document = passage["id"], passage["d"]
        if identifier in expected:
            raise ValueError("duplicate reference passage")
        expected[identifier] = document
    if not expected:
        raise ValueError("empty reference population")
    labels: collections.Counter[str] = collections.Counter()
    seen: set[str] = set()
    for answer in answers:
        identifier = answer["id"]
        if identifier not in expected or identifier in seen:
            raise ValueError("unknown or duplicate reading")
        seen.add(identifier)
        label, quote = answer["label"], answer["quote"]
        if label not in {"NAMED", "SCENE", "ABSENT"} or not isinstance(quote, str):
            raise ValueError("invalid label or quote")
        report = documents[expected[identifier]]["judged_text"]
        if not isinstance(report, str) or not report.strip():
            raise ValueError("missing judged report")
        if label == "ABSENT":
            if quote:
                raise ValueError("absent reading has a quote")
        elif not quote.strip() or quote not in report:
            raise ValueError("reading evidence is not in its judged report")
        labels[label] += 1
    if seen != set(expected):
        raise ValueError("incomplete reading")
    return {
        "total": len(expected),
        **{label: labels[label] for label in ("NAMED", "SCENE", "ABSENT")},
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference", type=Path)
    parser.add_argument("population", type=Path)
    parser.add_argument("reading", type=Path)
    args = parser.parse_args()
    try:
        values = []
        for path in (args.reference, args.population, args.reading):
            with path.open(encoding="utf-8") as source:
                values.append(json.load(source))
        print(json.dumps(count_reading(*values)))
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(f"Refused: {type(error).__name__}")
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
