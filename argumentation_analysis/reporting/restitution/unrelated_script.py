"""Detect writer sentences using scripts absent from the source (#4368)."""

import re
from functools import lru_cache
from typing import List, Tuple, cast

import regex  # type: ignore[import-untyped]

# The regex package ships the Unicode script property table. Group aliases by
# value rather than maintaining a list of languages or forbidden scripts.
_SCRIPT_PROPERTY, _SCRIPT_NAMES = cast(
    Tuple[int, dict[str, int]], regex._regex.get_properties()["SCRIPT"]
)
_IGNORED = {_SCRIPT_NAMES[name] for name in ("UNKNOWN", "COMMON", "INHERITED")}
_SCRIPT_VALUES = sorted(set(_SCRIPT_NAMES.values()) - _IGNORED)
# Decimal points and common French titles do not end a sentence.
_SENTENCES = re.compile(
    r"(?:(?<!\w)(?:M|Mme|Mlle|Dr|Pr)\.(?=\s)|[^.!?…\n]|(?<=\d)\.(?=\d))+[.!?…]*"
)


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
        match.group().strip()
        for match in _SENTENCES.finditer(body)
        if any(_script(ch) not in allowed for ch in match.group())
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
    count = 0

    def remove(match: re.Match[str]) -> str:
        nonlocal count
        if match.group().strip() in flagged:
            count += 1
            return ""
        return match.group()

    return _SENTENCES.sub(remove, body).strip(), count
