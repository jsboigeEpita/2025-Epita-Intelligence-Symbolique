"""Select bracketed scene cues without asking a model to find them (#4031)."""

from __future__ import annotations

import re
from collections import Counter
from typing import Any, Dict, List

MAX_CUES = 12
_CUE = re.compile(r"\[[^\[\]\n]+\]|\([^()\n]+\)")
_TIMESTAMP = re.compile(r"\s*\d{1,2}:\d{2}(?::\d{2}(?:[.,]\d+)?)?\s*")
_AUDIENCE = re.compile(
    r"\b(?:audience|crowd|public|auditoire|foule|applause|applaudissements|"
    r"laughter|rires|cheers|ovations)\b",
    re.IGNORECASE,
)


def select_cues(document: str) -> List[Dict[str, Any]]:
    """Select up to 12 exact spans: singletons first, then repeats, by offset.

    Consecutive identical reactions separated only by whitespace or punctuation
    count once. Only explicit audience wording fixes the author in code; other
    authors remain unknown rather than being guessed from a name.
    """
    found: List[Dict[str, Any]] = []
    previous_key = ""
    previous_end = -1
    for match in _CUE.finditer(document):
        quote = match.group()
        inside = quote[1:-1].strip()
        if _TIMESTAMP.fullmatch(inside):
            continue
        key = " ".join(inside.casefold().split())
        between = document[previous_end : match.start()] if previous_end >= 0 else ""
        if key == previous_key and not any(ch.isalnum() for ch in between):
            previous_end = match.end()
            continue
        found.append(
            {
                "offset": match.start(),
                "end": match.end(),
                "quote": quote,
                "author": "audience" if _AUDIENCE.search(inside) else "",
                "_key": key,
            }
        )
        previous_key, previous_end = key, match.end()
    counts = Counter(str(item["_key"]) for item in found)
    selected = sorted(
        found, key=lambda item: (counts[str(item["_key"])] != 1, item["offset"])
    )[:MAX_CUES]
    selected.sort(key=lambda item: item["offset"])
    return [
        {key: value for key, value in item.items() if key != "_key"}
        for item in selected
    ]
