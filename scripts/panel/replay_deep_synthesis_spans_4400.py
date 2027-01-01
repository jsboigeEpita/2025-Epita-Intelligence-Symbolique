#!/usr/bin/env python3
"""Replay standalone fallacy spans and print aggregate document membership.

Usage: python scripts/panel/replay_deep_synthesis_spans_4400.py STATES_DIR
This is a current-code replay, not a count of historical report reads. Production
imports may emit diagnostics on stderr; those are not part of the aggregate.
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

from argumentation_analysis.agents.core.synthesis.deep_synthesis_agent import (  # noqa: E402
    DeepSynthesisAgent,
)


def measure(state: Mapping[str, Any]) -> Counter[str]:
    """Count spans in the document; an absent source does not prove a mismatch."""
    result: Counter[str] = Counter()
    document = state.get("raw_text")
    for diagnosis in DeepSynthesisAgent._build_fallacy_diagnoses(
        SimpleNamespace(**state)
    ):
        result["diagnoses"] += 1
        span = diagnosis.textual_span
        if not span:
            result["withheld"] += 1
        elif not isinstance(document, str) or not document:
            result["unknown"] += 1
        elif span in document:
            result["in_document"] += 1
        else:
            result["not_in_document"] += 1
    return result


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("states", type=Path)
    args = parser.parse_args(argv)
    files = sorted(args.states.glob("state_full_*.json"))
    if not files:
        parser.error("no state_full_*.json files found")
    counts: Counter[str] = Counter()
    for path in files:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            raise ValueError("a state file does not hold an object")
        state = raw.get("state", raw)
        if not isinstance(state, dict):
            raise ValueError("a state is not an object")
        counts.update(measure(state))
    print(
        f"states={len(files)} diagnoses={counts['diagnoses']} "
        f"in_document={counts['in_document']} withheld={counts['withheld']} "
        f"not_in_document={counts['not_in_document']} unknown={counts['unknown']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
