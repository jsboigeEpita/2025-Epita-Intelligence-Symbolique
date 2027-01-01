#!/usr/bin/env python3
"""Validate and count a private manual reading of recorded modal statements.

This validates evidence, not the completeness or correctness of human labels.
Only main-phase modal results are checked, not coverage-review translations.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any


def count_reading(
    population: dict[str, Any], reading: dict[str, Any]
) -> dict[str, int]:
    documents = population["documents"]
    answers = reading["answers"]
    if (
        not isinstance(documents, dict)
        or not documents
        or not isinstance(answers, list)
    ):
        raise ValueError("invalid population or answers")
    seen: set[tuple[str, str]] = set()
    covered: set[str] = set()
    categories = {"without_any_result": 0, "with_operator": 0, "without_operator": 0}
    for answer in answers:
        doc, quote = answer["doc"], answer["quote"]
        if not isinstance(doc, str) or not isinstance(quote, str) or not quote.strip():
            raise ValueError("invalid evidence")
        key = (doc, quote)
        if key in seen or doc not in documents:
            raise ValueError("duplicate or unknown document")
        seen.add(key)
        record = documents[doc]
        if (
            not isinstance(record.get("judged_text"), str)
            or quote not in record["judged_text"]
        ):
            raise ValueError("evidence absent from report")
        results = record.get("modal_analysis_results")
        if not isinstance(results, list):
            raise ValueError("invalid main-phase modal results")
        has_operator = False
        for result in results:
            if not isinstance(result, dict):
                raise ValueError("invalid main-phase modal result")
            formulas = result.get("formulas")
            if not isinstance(formulas, list) or not all(
                isinstance(f, str) for f in formulas
            ):
                raise ValueError("invalid formula population")
            has_operator |= any("[]" in f or "<>" in f for f in formulas)
        category = (
            "without_any_result"
            if not results
            else "with_operator" if has_operator else "without_operator"
        )
        categories[category] += 1
        covered.add(doc)
    return {"sentences": len(seen), "documents": len(covered), **categories}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("population", type=Path)
    parser.add_argument("reading", type=Path)
    args = parser.parse_args()
    try:
        with args.population.open(encoding="utf-8") as source:
            population = json.load(source)
        with args.reading.open(encoding="utf-8") as source:
            reading = json.load(source)
        result = count_reading(population, reading)
    except (OSError, ValueError, TypeError, KeyError) as exc:
        print(f"refused: {type(exc).__name__}", file=sys.stderr)
        return 2
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
