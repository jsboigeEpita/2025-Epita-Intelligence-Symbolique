"""Detect writer sentences using scripts absent from the source (#4368)."""

import re
from functools import lru_cache
from typing import Iterator, List, Tuple, cast

import regex  # type: ignore[import-untyped]

# The regex package ships the Unicode script property table. Group aliases by
# value rather than maintaining a list of languages or forbidden scripts.
_SCRIPT_PROPERTY, _SCRIPT_NAMES = cast(
    Tuple[int, dict[str, int]], regex._regex.get_properties()["SCRIPT"]
)
_IGNORED = {_SCRIPT_NAMES[name] for name in ("UNKNOWN", "COMMON", "INHERITED")}
_SCRIPT_VALUES = sorted(set(_SCRIPT_NAMES.values()) - _IGNORED)
# These titles may precede a capital without ending the sentence.
_TITLE = re.compile(r"(?<!\w)(?:M|Mme|Mlle|Dr|Pr)\.$")


def _sentences(body: str) -> Iterator[Tuple[int, int, str]]:
    """Yield conservative sentence spans, retaining locally opened delimiters."""
    start = i = 0
    opened: List[Tuple[str, int]] = []
    pairs = {")": "(", "]": "[", "»": "«"}
    while i < len(body):
        ch = body[i]
        if body.startswith("**", i):
            if opened and opened[-1][0] == "**":
                opened.pop()
            else:
                opened.append(("**", i))
            i += 2
            continue
        if ch in "([«":
            opened.append((ch, i))
        elif ch in pairs and opened and opened[-1][0] == pairs[ch]:
            opened.pop()
        if ch == "\n":
            yield start, i + 1, ""
            start = i + 1
        elif ch in ".!?…":
            end = i + 1
            while end < len(body) and body[end] in ".!?…":
                end += 1
            closing = end
            pending = opened.copy()
            retained = ""
            while pending:
                mark, position = pending[-1]
                close = {"**": "**", "(": ")", "[": "]", "«": "»"}[mark]
                mark_start = closing
                while mark_start < len(body) and body[mark_start] in " \t":
                    mark_start += 1
                if not body.startswith(close, mark_start):
                    break
                if position < start:
                    retained += body[closing:mark_start] + close
                closing = mark_start + len(close)
                pending.pop()
            after = closing
            while after < len(body) and body[after] in " \t":
                after += 1
            boundary = closing == len(body) or (
                closing < len(body) and body[closing].isspace()
            )
            if after < len(body) and body[after] != "\n":
                boundary = boundary and not (
                    body[after].islower() or body[after].isdigit()
                )
            if ch == "." and _TITLE.search(body[start:end]):
                boundary = False
            if boundary:
                yield start, closing, retained
                start = closing
                opened = pending
                i = closing
                continue
        i += 1
    if start < len(body):
        yield start, len(body), ""


@lru_cache(maxsize=8192)
def _script(character: str) -> int:
    if not character.isalpha():
        return -1
    codepoint = ord(character)
    for value in _SCRIPT_VALUES:
        if regex._regex.has_property_value((_SCRIPT_PROPERTY << 16) | value, codepoint):
            return value
    return -1


def unrelated_script_sentences(body: str, document: str) -> List[str]:
    """Return exact sentences containing a script absent from source and French.

    With no source text no absence can be established, so no sentence is
    classified. The report writers explicitly request French (Latin script).
    """
    if not document or not document.strip():
        return []
    allowed = {_script(ch) for ch in document}
    allowed.add(_SCRIPT_NAMES["LATIN"])
    allowed.add(-1)
    return [
        body[start:end].strip()
        for start, end, _ in _sentences(body)
        if any(_script(ch) not in allowed for ch in body[start:end])
    ]


def script_retry_instruction(sentences: List[str]) -> str:
    """Ask the same writer to repair the exact flagged sentences."""
    if not sentences:
        return ""
    quoted = "\n".join(f"- {sentence}" for sentence in sentences)
    return (
        "\n\nCORRECTION DEMANDÉE — ces phrases contiennent une écriture "
        "absente du document et de la langue du rapport :\n"
        f"{quoted}\nRéécris le texte entier dans la langue du rapport, sans "
        "changer les citations présentes dans le document. Ne commente pas "
        "cette consigne."
    )


def withdraw_unrelated_script_sentences(body: str, document: str) -> Tuple[str, int]:
    """Withdraw whole flagged sentences and return the number withdrawn."""
    flagged = set(unrelated_script_sentences(body, document))
    if not flagged:
        return body, 0
    pieces = []
    count = 0
    for start, end, retained in _sentences(body):
        sentence = body[start:end]
        if sentence.strip() in flagged:
            count += 1
            pieces.append(retained)
        else:
            pieces.append(sentence)
    return "".join(pieces).strip(), count
