"""Where the record enumerates what a weakness counts (#3748).

A weakness record quotes a passage that states a count (« four bridges ») while
the list of those things sits in another unit of the same record. A writer that
receives only the weak passage reports the list as absent from the text.

The link is read from the words alone: the same count of the same noun, and in
the other unit a list of at least three items introduced after that count.
Neither unit offsets nor extract membership carry it on the recorded states:
the list sits several units away from the passage it details, and no extract
holds both. Nothing is judged and nothing is forbidden: the weakness line says
where the detail is, and quotes it.
"""

import re
from dataclasses import dataclass
from typing import Any, FrozenSet, Iterator, Mapping, Optional, Tuple

from argumentation_analysis.reporting.restitution.cited_units import (
    truncate_at_boundary,
)

_NUMBER_WORDS = {
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "eleven": 11,
    "twelve": 12,
    "twenty": 20,
    "thirty": 30,
    "trois": 3,
    "quatre": 4,
    "cinq": 5,
    "sept": 7,
    "huit": 8,
    "neuf": 9,
    "dix": 10,
    "onze": 11,
    "douze": 12,
    "vingt": 20,
    "trente": 30,
}

# Time, money, size and crowd nouns: a count of these is a quantity, and no
# list of its members is expected.
_NOT_LISTABLE = frozenset(
    "ans années jours semaines heures secondes mois fois months years days weeks "
    "hours minutes seconds times decades centuries décennies siècles percent "
    "millions billions trillions thousands hundreds milliards milliers centaines "
    "dollars euros pounds points pages miles meters kilometers kilomètres degrees "
    "degrés personnes".split()
)

# Words that sit between a count and its noun, or follow it, and end like a
# plural without being the thing counted.
_NOT_HEADS = frozenset(
    "is was has this its his as us does yes plus less thus perhaps "
    "grandes grands autres nouvelles nouveaux différentes différents premières "
    "premiers dernières derniers mêmes principales principaux anciennes anciens "
    "vraies vrais petites petits bonnes bons mauvaises".split()
)

_MIN_ITEMS = 3
_EXCERPT_CAP = 240

_NUMBER = r"(?:" + "|".join(_NUMBER_WORDS) + r"|[12]\d|30|[3-9])"
_COUNT = re.compile(
    rf"(?<![\w.,$€£])(?P<number>{_NUMBER})"
    r"(?P<words>(?:[ \t]+[a-zà-ÿ-]+){1,2})(?![\w-])",
    re.IGNORECASE,
)
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")
_INTRODUCER = re.compile(
    r"\b(?:includ(?:es|ing)|namely|such as|these are|they are|specifically|"
    r"notamment|à savoir|parmi lesquel(?:le)?s)\b\s*|:\s+",
    re.IGNORECASE,
)
_SEPARATOR = re.compile(r",\s*(?:and\s+|et\s+)?|\s+(?:and|et)\s+|;\s*", re.IGNORECASE)

Count = Tuple[int, str]


@dataclass(frozen=True)
class CountedListLink:
    """The unit of the record that enumerates what a passage counts."""

    phrase: str  # the count as the listing unit writes it
    unit_id: str
    excerpt: str  # verbatim: from the sentence that introduces the list


def _counts(text: str) -> Iterator[Tuple[Count, "re.Match[str]", int]]:
    """Every counted noun of ``text``, with its match and the noun's end."""
    for match in _COUNT.finditer(text):
        raw = match.group("number").lower()
        value = _NUMBER_WORDS.get(raw) or int(raw)
        for word in re.finditer(r"[a-zà-ÿ-]+", match.group("words"), re.IGNORECASE):
            noun = word.group().lower()
            if noun in _NOT_LISTABLE:
                break
            if noun in _NOT_HEADS or noun.endswith(("ss", "ous")):
                continue
            if noun.endswith(("s", "x")):
                yield (value, noun), match, match.start("words") + word.end()
                break


def _items(sentence: str) -> int:
    """How many short items open ``sentence``, read as a list."""
    total = 0
    for segment in _SEPARATOR.split(sentence):
        if not 1 <= len(segment.split()) <= 5:
            break
        total += 1
    return total


def _listing(text: str, wanted: FrozenSet[Count]) -> Optional[Tuple[int, str, str]]:
    """``(items, phrase, rest)`` of the longest list ``text`` introduces for one
    of the ``wanted`` counts, in the count's sentence or the two that follow.

    ``rest`` is ``text`` from the sentence that introduces the list.
    """
    best: Optional[Tuple[int, str, str]] = None
    for count, match, noun_end in _counts(text):
        if count not in wanted:
            continue
        ends = [m.end() for m in _SENTENCE_END.finditer(text, noun_end)]
        window_end = ends[2] if len(ends) > 2 else len(text)
        starts = [match.start(), *ends[:2]]
        for introducer in _INTRODUCER.finditer(text, noun_end, window_end):
            tail = _SENTENCE_END.split(text[introducer.end() :], maxsplit=1)[0]
            found = _items(tail)
            if found >= _MIN_ITEMS and (best is None or found > best[0]):
                start = max(s for s in starts if s <= introducer.start())
                best = (found, text[match.start() : noun_end], text[start:])
    return best


def counted_list_link(
    passage: str, units: Mapping[str, Any], own_unit_id: str
) -> Optional[CountedListLink]:
    """The unit that lists what ``passage`` counts, or None.

    None when the passage counts nothing, or already gives the list itself, or
    when no other unit of the record lists at least three of the things.
    """
    wanted = frozenset(count for count, _, _ in _counts(passage))
    if not wanted or _listing(passage, wanted) is not None:
        return None
    best: Optional[Tuple[int, CountedListLink]] = None
    for unit_id, text in units.items():
        if str(unit_id) == own_unit_id or not isinstance(text, str):
            continue
        listing = _listing(text, wanted)
        if listing is not None and (best is None or listing[0] > best[0]):
            best = (
                listing[0],
                CountedListLink(
                    phrase=listing[1],
                    unit_id=str(unit_id),
                    excerpt=truncate_at_boundary(listing[2], _EXCERPT_CAP),
                ),
            )
    return best[1] if best else None


def counted_list_note(state: Any, detection: Mapping[str, Any]) -> str:
    """The clause a weakness line carries when the record lists what it counts.

    ``detection`` is a fallacy record. Its quoted span and the text of the unit
    it targets are the passage judged weak. Empty when there is nothing to say,
    and then the line it is appended to does not change.
    """
    units = getattr(state, "identified_arguments", None)
    if not isinstance(units, Mapping) or not units:
        return ""
    target = str(detection.get("target_argument_id") or "")
    passage = " ".join(
        str(part)
        for part in (detection.get("problematic_quote"), units.get(target))
        if part
    )
    link = counted_list_link(passage, units, target)
    if link is None:
        return ""
    return (
        f" — le relevé détaille ailleurs ce décompte (« {link.phrase} »), "
        f"dans l'unité {link.unit_id} : « {link.excerpt} »"
    )
