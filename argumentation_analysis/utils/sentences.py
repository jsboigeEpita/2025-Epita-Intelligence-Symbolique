"""Lightweight sentence boundaries shared by offline readings and quality checks."""

import re
from typing import List, Tuple

_SENTENCE_SPLIT = re.compile(r"(?<=[.!?…])\s+")
_LINE_LEAD = re.compile(r"^\s*(?:>+\s*)?(?:[-*+]\s+|\d+[.)]\s+)?")


def split_sentences(text: str) -> List[Tuple[int, int]]:
    """Return offsets of nonempty regex-delimited sentences."""
    sentences: List[Tuple[int, int]] = []
    start = 0
    for match in _SENTENCE_SPLIT.finditer(text):
        sentences.append((start, match.start()))
        start = match.end()
    if start < len(text):
        sentences.append((start, len(text)))
    return [(s, e) for s, e in sentences if text[s:e].strip()]


def act_sentences(text: str) -> List[str]:
    """Return report sentences, excluding headings and table rules."""
    sentences: List[str] = []
    for line in str(text or "").splitlines():
        body = _LINE_LEAD.sub("", line).strip()
        if not body or body.startswith("#") or set(body) <= set("|-: "):
            continue
        sentences.extend(body[s:e].strip() for s, e in split_sentences(body))
    return sentences
