"""Verify speaker and party labels against the document (#3556).

The check is an optional experimental arm. A located quotation establishes
only that the model supplied a passage in the document, not that its semantic
classification is correct.
"""

from __future__ import annotations

from typing import Any, Dict, List


def verified_entries(
    document: str, payload: Any, key: str, count: int
) -> List[Dict[str, Any]]:
    """Keep uniquely numbered entries with exact document passages.

    Party designations must also be exact substrings of their quoted passage.
    Ambiguous duplicate numbers are rejected rather than resolved by order.
    """
    entries = payload.get(key) if isinstance(payload, dict) else None
    if not isinstance(entries, list):
        return []
    groups: Dict[int, List[Dict[str, Any]]] = {}
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        n = entry.get("n")
        if isinstance(n, bool) or not isinstance(n, int) or not 1 <= n <= count:
            continue
        groups.setdefault(n, []).append(entry)
    verified: List[Dict[str, Any]] = []
    for n, group in groups.items():
        if len(group) != 1:
            continue
        entry = group[0]
        quote = entry.get("quote")
        if not isinstance(quote, str) or not quote.strip() or quote not in document:
            continue
        if key == "parties":
            words = entry.get("words")
            if not isinstance(words, str) or not words.strip() or words not in quote:
                continue
        if key == "names" and entry.get("is") not in {"character", "speaker", "other"}:
            continue
        verified.append(dict(entry))
    return verified
