"""Selection for the paired quote-tail probe (#3741).

This first increment only selects recorded units. It makes no model calls and
is not yet the plan/paid instrument requested by the dispatch.
"""

import re
from typing import Any, Dict, List, Optional

from scripts.panel.replay_quote_tail_3741 import RUN_READ, TAIL, _norm, longest_run


class SelectionError(ValueError):
    """The record cannot supply the requested comparison population."""


def watched_spec(spec: Optional[str]) -> Dict[str, str]:
    """Parse opaque panel labels and watched finding IDs, rejecting ambiguity."""
    if spec is None:
        return {}
    result: Dict[str, str] = {}
    for item in spec.split(","):
        match = re.fullmatch(r"\s*(doc_[A-Z]):(fallacy_[0-9]+)\s*", item)
        if match is None or match.group(1) in result:
            raise SelectionError("invalid or duplicate watched finding specification")
        result[match.group(1)] = match.group(2)
    return result


def select_units(
    state: Dict[str, Any], watched_record: Optional[str] = None
) -> List[str]:
    """Return deduplicated recorded unit ids, without exposing their text.

    A selected finding carries at least RUN_READ consecutive characters from
    its stored quote tail. The watched finding is included regardless of that
    screen; a missing watched finding or unit is an error, never a silent skip.
    """
    arguments = state.get("identified_arguments")
    findings = state.get("identified_fallacies")
    if not isinstance(arguments, dict) or not isinstance(findings, dict):
        raise SelectionError("state lacks arguments or findings")
    if watched_record is not None and watched_record not in findings:
        raise SelectionError("watched finding is missing")
    selected: List[str] = []
    seen = set()
    for key, finding in findings.items():
        if not isinstance(finding, dict):
            if key == watched_record:
                raise SelectionError("watched finding is malformed")
            continue
        unit = finding.get("target_argument_id")
        text = arguments.get(unit) if isinstance(unit, str) else None
        if not isinstance(text, str) or not text:
            if key == watched_record:
                raise SelectionError("watched unit is missing")
            continue
        match = TAIL.search(text)
        passage = _norm(match.group(1)) if match else ""
        justification = _norm(str(finding.get("justification") or ""))
        hit = bool(passage and longest_run(passage, justification) >= RUN_READ)
        if (hit or key == watched_record) and unit not in seen:
            selected.append(unit)
            seen.add(unit)
    return selected
