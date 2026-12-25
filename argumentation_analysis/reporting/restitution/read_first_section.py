"""#4138 — the section « À lire d'abord », as the two renderers print it.

The record is built by ``agents.core.reading.read_first``. Its rendering lives
here because the renderer is on the light side: importing anything under
``agents`` loads the whole agent runtime (torch, the kernel, the JVM bridge),
and the campaign runner reads this package without needing any of it (#3640).
"""

from __future__ import annotations

import re
from typing import Any, List

#: The state field the phase writes.
READ_FIRST_FIELD = "read_first"

READ_FIRST_HEADING = "À lire d'abord"
READ_FIRST_INTRO = (
    "Ces passages agissent sur l'auditoire au lieu de lui donner une raison. "
    "La même question a été posée pour chaque locuteur. Les vérifications "
    "viennent ensuite."
)


def _clean(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def read_first_section(state: Any) -> str:
    """The section printed before Act I, heading left to the renderer.

    Empty when the arm is off, when the document holds no such passage, and
    when the pass failed: the reader is never told that a document is free of
    such passages, since the record cannot tell.
    """
    record = (
        state.get(READ_FIRST_FIELD)
        if isinstance(state, dict)
        else getattr(state, READ_FIRST_FIELD, None)
    )
    if not isinstance(record, dict) or record.get("status") != "ok":
        return ""
    lines: List[str] = []
    for item in record.get("items") or []:
        if not isinstance(item, dict):
            continue
        who, says, quote, effect = (
            _clean(item.get(k)) for k in ("who", "says", "quote", "effect")
        )
        if not (who and says and quote and effect):
            continue
        lines.append(
            f"{len(lines) + 1}. **{who.rstrip('.')}** : {says.rstrip('.')}. "
            f"« {quote} » {effect}"
        )
    return "\n".join([READ_FIRST_INTRO, "", *lines]) if lines else ""


__all__ = [
    "READ_FIRST_FIELD",
    "READ_FIRST_HEADING",
    "READ_FIRST_INTRO",
    "read_first_section",
]
