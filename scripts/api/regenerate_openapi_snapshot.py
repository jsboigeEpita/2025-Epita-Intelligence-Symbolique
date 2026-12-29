#!/usr/bin/env python3
"""Write the OpenAPI snapshot the contract test reads, and say what "current" is.

Usage:
    python scripts/api/regenerate_openapi_snapshot.py

Outputs api/openapi.snapshot.json from api.main:app. The OpenAPI schema
can be read without starting the app or initializing a JVM. Run this when
intentionally adding/removing/changing endpoints, then commit the snapshot.

The contract test (``tests/integration/api/test_openapi_contract.py``) takes
from this module what "the snapshot is current" means: ``normalise``,
``snapshot_differences`` (one line per place where the committed file is not
the document the code gives) and ``assert_snapshot_is_current``. Before that
test, only removals were compared, and the description had drifted on 19
points with no test saying so (#3533, row 364). The writer and the test share
the definition, so they cannot disagree on what the file should hold.
"""

import json
import os
import sys
from typing import Any, Dict, List, Sequence

# Project root = two levels up from this script
_PROJECT_ROOT = os.path.normpath(
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")
)
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

SNAPSHOT_RELATIVE_PATH = "api/openapi.snapshot.json"
SNAPSHOT_PATH = os.path.join(_PROJECT_ROOT, "api", "openapi.snapshot.json")
REGENERATE_COMMAND = "python scripts/api/regenerate_openapi_snapshot.py"
MAX_PRINTED_DIFFERENCES = 40
_MAX_INLINE = 80


def write_snapshot(spec: Dict[str, Any], output_path: str) -> None:
    """Write the snapshot with LF bytes, whatever the seat (#3714 item 50).

    The snapshot is a TRACKED file, and in text mode ``"\\n"`` becomes the
    platform's line ending: a seat with ``core.autocrlf=false`` would commit
    the CRLF and the whole file would differ from ``main`` where the patch
    touches a handful of lines. The writer owns its bytes.
    """
    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    with open(output_path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(spec, f, indent=2, ensure_ascii=False)


def normalise(spec: Dict[str, Any]) -> Dict[str, Any]:
    """The same document, with the paths and the component schemas sorted.

    This is the order the file is written in, so a deterministic diff: the
    argument is not modified.
    """
    normalised = dict(spec)
    if "paths" in normalised:
        normalised["paths"] = dict(sorted(normalised["paths"].items()))
    components = normalised.get("components")
    if isinstance(components, dict) and "schemas" in components:
        normalised["components"] = {
            **components,
            "schemas": dict(sorted(components["schemas"].items())),
        }
    return normalised


def live_snapshot() -> Dict[str, Any]:
    """What the code gives today: the schema of the served app, normalised."""
    # Imported here, not at module level: the helpers above are exercised by
    # unit tests that must not build the FastAPI app.
    from api.main import _JTMS_AVAILABLE, app

    if not _JTMS_AVAILABLE:
        raise RuntimeError("Cannot regenerate OpenAPI snapshot without JTMS routes")
    return normalise(app.openapi())


def _pointer(parent: str, key: Any) -> str:
    """JSON pointer of ``key`` under ``parent`` (RFC 6901: ``~`` and ``/`` escaped)."""
    escaped = str(key).replace("~", "~0").replace("/", "~1")
    return f"{parent}/{escaped}"


def _short(value: Any) -> str:
    text = repr(value)
    return text if len(text) <= _MAX_INLINE else text[: _MAX_INLINE - 3] + "..."


def _at(pointer: str) -> str:
    return pointer or "the whole document"


def snapshot_differences(snapshot: Any, live: Any, pointer: str = "") -> List[str]:
    """One line per place where ``snapshot`` is not the document ``live`` is.

    The list is empty exactly when both would print the same file: the same
    keys in the same order in every object, the same items in the same order
    in every list, and at every leaf the same value of the same type (``1``
    is not ``1.0``, and ``true`` is not ``1``). Each line opens with the JSON
    pointer of the place (RFC 6901, the form OpenAPI itself uses for
    ``operationRef``: a ``/`` inside a key, a path for instance, reads
    ``~1``), then says which side holds what.
    """
    differences: List[str] = []

    def walk(expected: Any, actual: Any, at: str) -> None:
        if isinstance(expected, dict) and isinstance(actual, dict):
            expected_place = {key: place for place, key in enumerate(expected)}
            actual_place = {key: place for place, key in enumerate(actual)}
            for key in expected:
                if key not in actual_place:
                    differences.append(f"{_pointer(at, key)}: only in the snapshot")
                elif expected_place[key] != actual_place[key]:
                    differences.append(
                        f"{_pointer(at, key)}: place {expected_place[key] + 1} "
                        f"in the snapshot, {actual_place[key] + 1} in the code"
                    )
                else:
                    walk(expected[key], actual[key], _pointer(at, key))
            for key in actual:
                if key not in expected_place:
                    differences.append(f"{_pointer(at, key)}: only in the code")
            return
        if isinstance(expected, list) and isinstance(actual, list):
            common = min(len(expected), len(actual))
            for index in range(common):
                walk(expected[index], actual[index], f"{at}/{index}")
            for index in range(common, len(expected)):
                differences.append(f"{at}/{index}: only in the snapshot")
            for index in range(common, len(actual)):
                differences.append(f"{at}/{index}: only in the code")
            return
        # ``repr`` and not ``==``: it tells 1 from 1.0, true from 1, and -0.0
        # from 0.0, as the printed file does.
        if repr(expected) != repr(actual):
            differences.append(
                f"{_at(at)}: {_short(expected)} in the snapshot, "
                f"{_short(actual)} in the code"
            )

    walk(snapshot, live, pointer)
    return differences


def stale_snapshot_message(differences: Sequence[str]) -> str:
    """What a red contract test says: the differences, then the way out."""
    lines = [
        f"The committed OpenAPI snapshot is not what the code gives "
        f"({len(differences)} difference(s)).",
        f"{SNAPSHOT_RELATIVE_PATH} must be the schema of api.main:app, "
        f"as `{REGENERATE_COMMAND}` writes it.",
        "If the change of the API is wanted: run that command, and commit "
        "the snapshot in the same pull request as the change that caused it.",
        "If it is not: the code changed the API by accident. Repair the "
        "code; rewriting the snapshot would hide it.",
        "Differences:",
    ]
    lines.extend(f"  {line}" for line in differences[:MAX_PRINTED_DIFFERENCES])
    unprinted = len(differences) - MAX_PRINTED_DIFFERENCES
    if unprinted > 0:
        lines.append(f"  ... {unprinted} more")
    return "\n".join(lines)


def assert_snapshot_is_current(snapshot: Any, live: Any) -> None:
    """Fail, naming the places and the command, unless both are the same document."""
    differences = snapshot_differences(snapshot, live)
    if differences:
        raise AssertionError(stale_snapshot_message(differences))


def main() -> None:
    spec = live_snapshot()
    write_snapshot(spec, SNAPSHOT_PATH)

    n_paths = len(spec.get("paths", {}))
    n_schemas = len(spec.get("components", {}).get("schemas", {}))
    print(f"Snapshot written to {SNAPSHOT_PATH}")
    print(f"  Paths: {n_paths}")
    print(f"  Schemas: {n_schemas}")


if __name__ == "__main__":
    main()
