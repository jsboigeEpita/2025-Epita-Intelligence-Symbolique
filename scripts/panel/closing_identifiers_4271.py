#!/usr/bin/env python3
"""Count literal arg_N identifiers in a private #401 reading population.

This is not a map reconstruction or a language classification. Counts before
and after the first pipeline-notes heading describe positions, not semantic
sections. Missing headings and acts are reported separately, never as passes.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import sys
from typing import Any

IDENTIFIER = re.compile(r"(?<![A-Za-z0-9_])arg_\d+(?![A-Za-z0-9_])")
NOTES_HEADING = "Notes du pipeline (ancres de l'analyse)"
ACTS = ("act1_framing", "act2_narrative", "act3_conclusion")


def count_identifiers(population: dict[str, Any]) -> dict[str, int]:
    """Count identifiers by report position and recorded act, without text."""
    docs = population.get("documents")
    if not isinstance(docs, dict) or not docs:
        raise ValueError("empty population")
    keys = (
        "states",
        "full_report_occurrences",
        "full_report_documents",
        "reports_with_heading",
        "reports_without_heading",
        "before_heading_occurrences",
        "after_heading_occurrences",
        "unknown_boundary_occurrences",
        "act_occurrences",
        *("missing_" + act for act in ACTS),
    )
    out = dict.fromkeys(keys, 0)
    out["states"] = len(docs)
    for doc in docs.values():
        if not isinstance(doc, dict):
            raise ValueError("invalid document")
        report = doc.get("judged_text")
        acts = doc.get("complete_acts")
        if not isinstance(report, str) or not report or not isinstance(acts, dict):
            raise ValueError("missing report or acts")
        occurrences = len(IDENTIFIER.findall(report))
        out["full_report_occurrences"] += occurrences
        out["full_report_documents"] += int(occurrences > 0)
        if NOTES_HEADING in report:
            before, after = report.split(NOTES_HEADING, 1)
            out["reports_with_heading"] += 1
            out["before_heading_occurrences"] += len(IDENTIFIER.findall(before))
            out["after_heading_occurrences"] += len(IDENTIFIER.findall(after))
        else:
            out["reports_without_heading"] += 1
            out["unknown_boundary_occurrences"] += occurrences
        for name in ACTS:
            text = acts.get(name)
            if text is None or text == "":
                out["missing_" + name] += 1
            elif not isinstance(text, str):
                raise ValueError("invalid act")
            else:
                out["act_occurrences"] += len(IDENTIFIER.findall(text))
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("population", type=Path)
    args = parser.parse_args()
    try:
        data = json.loads(args.population.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("invalid population")
        print(json.dumps(count_identifiers(data), sort_keys=True))
    except (OSError, ValueError, TypeError):
        print("invalid or missing private population", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
