"""Reference normalized quotation locations, with the original prefix fallback."""


def _normalized(text: str) -> tuple[str, list[int]]:
    chars: list[str] = []
    offsets: list[int] = []
    for i, char in enumerate(text):
        lower = char.lower()
        if lower.isalnum():
            chars.append(lower)
            offsets.append(i)
    return "".join(chars), offsets


def _locate_full(document: str, quote: str) -> int | None:
    """Locate the whole normalized quotation: what is printed is in the document."""
    normalized, offsets = _normalized(document)
    query, _ = _normalized(quote)
    if len(query) < 12:
        return None
    position = normalized.find(query)
    return offsets[position] if position >= 0 else None


def _locate(document: str, quote: str) -> int | None:
    """Reference reading check: first normalized match, then its first 40 characters."""
    normalized, offsets = _normalized(document)
    query, _ = _normalized(quote)
    if len(query) < 12:
        return None
    position = normalized.find(query)
    if position < 0:
        position = normalized.find(query[:40])
    return offsets[position] if position >= 0 else None
