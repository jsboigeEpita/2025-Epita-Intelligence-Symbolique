#!/usr/bin/env python3
"""Replay arbitration-note definitions on recorded states, without a model.

Counts only what the current note actually renders. Omitted contests are not
measured as if they were rendered, and replay is not the historical prompt.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable

ROOT = Path(__file__).resolve().parents[2]


def measure(
    states: list[dict[str, Any]], render: Callable[..., str], loader: Any
) -> dict[str, Any]:
    if not states:
        raise ValueError("empty population")
    original: Callable[[str, str | None], str] = loader.taxonomy_definition
    output: dict[str, Any] = {"states": len(states)}
    try:
        for decided in (False, True):
            counts = {
                "notes": 0,
                "contests": 0,
                "lookup_calls": 0,
                "resolved": 0,
                "unresolved": 0,
                "missing_rendered_definitions": 0,
                "added_characters": 0,
                "notes_reporting_omissions": 0,
            }
            for data in states:
                observed: list[tuple[str, str]] = []

                def lookup(name: str, path: str | None = None) -> str:
                    definition = original(name, path)
                    observed.append((name, definition))
                    return definition

                loader.taxonomy_definition = lookup
                full = render(SimpleNamespace(**data), decided_only=decided)
                loader.taxonomy_definition = lambda *args, **kwargs: ""
                bare = render(SimpleNamespace(**data), decided_only=decided)
                counts["notes"] += bool(full)
                counts["contests"] += full.count(
                    " » résiste à « " if decided else " se contestent sur la même unité"
                )
                counts["notes_reporting_omissions"] += "sans noms résolus" in full
                counts["lookup_calls"] += len(observed)
                counts["resolved"] += sum(
                    bool(definition) for _, definition in observed
                )
                counts["unresolved"] += sum(
                    not definition for _, definition in observed
                )
                counts["missing_rendered_definitions"] += sum(
                    bool(definition) and f"{name} ({definition})" not in full
                    for name, definition in observed
                )
                counts["added_characters"] += len(full) - len(bare)
            output["decided_only" if decided else "full"] = counts
    finally:
        loader.taxonomy_definition = original
    return output


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("states", type=Path)
    args = parser.parse_args()

    def no_credentials_or_network(event: str, arguments: tuple[Any, ...]) -> None:
        if event == "socket.connect":
            raise PermissionError("network forbidden")
        if (
            event == "open"
            and arguments
            and isinstance(arguments[0], (str, Path))
            and Path(arguments[0]).name == ".env"
        ):
            raise PermissionError("dotenv forbidden")

    sys.addaudithook(no_credentials_or_network)
    try:
        sys.path.insert(0, str(ROOT))
        from argumentation_analysis.reporting.restitution.native_dung import (
            arbitration_note,
        )
        from argumentation_analysis.utils import taxonomy_loader

        if not taxonomy_loader.TAXONOMY_FILE.is_file():
            raise ValueError("vendored taxonomy missing")
        paths = sorted(args.states.glob("state_full_*.json"))
        states = [json.loads(path.read_text(encoding="utf-8")) for path in paths]
        print(json.dumps(measure(states, arbitration_note, taxonomy_loader)))
    except (OSError, ValueError, TypeError, KeyError) as exc:
        print(f"refused: {type(exc).__name__}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
