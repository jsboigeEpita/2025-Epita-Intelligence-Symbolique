"""Check current-code map heading quotations on recorded states, aggregate only.

Usage: python scripts/panel/map_heading_replay_4437.py <states-directory>
Uses a high budget rather than reconstructing each historical report's budget.
"""

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Mapping, Optional, Sequence

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from argumentation_analysis.reporting.restitution.reference_map import (  # noqa: E402
    render_card,
)


def screen(state: Mapping[str, Any]) -> Counter[str]:
    """Independently compare emitted snippets to the document, ignoring whitespace."""
    result: Counter[str] = Counter(states=1)
    reading = state.get("argument_map_reading")
    document = state.get("raw_text")
    if not isinstance(reading, dict) or not isinstance(reading.get("mouvements"), list):
        result["missing_reading"] += 1
        return result
    if not isinstance(document, str):
        result["missing_document"] += 1
        return result
    report = render_card(dict(state), reading, 1000000)
    result["rendered"] += 1
    normalized = " ".join(document.split())
    headings = re.findall(r"(?m)^\*\*\d+(?: à \d+)?\. (.*?)\*\*", report)
    for heading in headings:
        for quote in re.findall(r"« (.*?) \[…] »", heading):
            result["said"] += 1
            result["true" if " ".join(quote.split()) in normalized else "false"] += 1
    return result


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("states", type=Path)
    args = parser.parse_args(argv)
    files = sorted(args.states.glob("state_full_*.json"))
    if not files:
        print("no states loaded; no measurement")
        return 2
    totals: Counter[str] = Counter()
    for path in files:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            raise ValueError("state is not an object")
        inner = raw.get("state")
        totals.update(screen(inner if isinstance(inner, dict) else raw))
    print(
        " ".join(
            f"{key}={totals[key]}"
            for key in (
                "states",
                "rendered",
                "missing_reading",
                "missing_document",
                "said",
                "true",
                "false",
            )
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
