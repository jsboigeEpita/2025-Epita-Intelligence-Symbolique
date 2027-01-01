"""A persona's statement keeps no detail that the document does not hold (#4442).

The historian writes from the model's memory, and nothing checked what it wrote.
Read by hand over four draws of nine panel documents, 42 statements of 246 were
false, and 14 situations of 36: a wrong year, a wrong town, a law dated after its
vote. Each of the 42 carried a figure or a name that the document does not hold.
Asking the same model a second time did not catch them, because a model that
remembers wrongly remembers wrongly twice.

So the historian is asked for what was at stake, which needs none of these
details, and this module looks up each figure and each name it still writes. The
reference is the document itself and what the run already read in it: the
source's metadata, its stakes, its defining moves. A statement that carries one
detail found nowhere is withdrawn whole. Rewriting it without the detail would
be a second statement, which nobody checked.

One line is an exception, because the opening needs it: where and when. The
historian may name a country, and a decade or a century, and nothing finer
(:func:`coarse_setting`): what it got wrong were years, towns and events.

What the lookup cannot see, by construction: a statement that is false without
any figure or name, a name the document holds and the statement misuses, a date
written in words. A sentence that opens on an unusual bare word may be withdrawn
for it: that costs one true remark, never a false one.
"""

from __future__ import annotations

import json
import re
import unicodedata
from typing import Any, List, Optional, Tuple

#: Words that French capitalises without naming anyone, any place or any date.
#: The last four name groups of people: « les Noirs » is no detail to look up.
_COMMON_CAPITALISED = frozenset(
    "etat etats eglise dieu blancs blanches noirs noires".split()
)

#: A sentence opens on a capital whatever its first word is. These open one
#: without naming anything.
_SENTENCE_OPENERS = frozenset(
    "il elle ils elles on ce cela ceci cet cette ces c le la les l un une des du "
    "de d au aux a en dans par pour sur sous sans selon entre contre face vers "
    "chez avec avant apres depuis pendant durant lors lorsque lorsqu quand si "
    "comme car or mais et ou ni donc alors ainsi aussi puis plus moins bien "
    "parce puisque quoique qui que qu quoi dont quel quelle quels quelles son "
    "sa ses leur leurs notre nos votre vos tout toute tous toutes chaque aucun "
    "aucune certains certaines plusieurs beaucoup peu rien personne celui celle "
    "ceux celles autre autres deux trois ne n y pas trop tres".split()
)

#: What follows an ordinary first word (« Accuser le gouvernement », « Enjeu de
#: la succession »). A surname is followed by its verb, by « et » or by « en ».
#: Accents count here: « à » follows a common word, « a » follows a name.
_AFTER_A_COMMON_WORD = frozenset(
    "le la les l un une des du de d à au aux ce cet cette ces son sa ses leur "
    "leurs que qu".split()
)

_SENTENCE_BREAK_RE = re.compile(r"(?<=[.!?:;])\s+|[«»()“”\"]\s*")
_WORD_RE = re.compile(r"[\w'’-]+")
_ELISION_RE = re.compile(r"['’]")
_FIGURE_RE = re.compile(r"\d+")

#: A country is one name: no figure, no comma, no parenthesis.
_COUNTRY_RE = re.compile(r"[^\W\d_][^\W\d_'’.-]*(?:[ '’-][^\W\d_]+){0,8}")

#: « les années 1930 », « fin des années 1930 »: the decade alone is kept.
_DECADE_RE = re.compile(r"ann[ée]es (?P<decade>\d{2,3}0)")

#: « XVIIIe siècle », « début du Ve siècle avant J.-C. »: the century is kept.
_CENTURY_RE = re.compile(
    r"(?P<roman>[IVX]+) ?(?:er|e|ème|ᵉ) siècle"
    r"(?P<before> (?:avant|av\.) (?:J\.-C\.?|Jésus-Christ|notre ère))?"
)

#: What may stand before a decade or a century without making it finer.
_PERIOD_LEAD_RE = re.compile(
    r"(?:(?:le|la|les|au|du|des|à la|début|fin|milieu|première moitié|"
    r"seconde moitié|deuxième moitié|tournant|de la|de) )*",
    re.IGNORECASE,
)

_ROMAN = {"I": 1, "V": 5, "X": 10}


def _fold(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(c for c in decomposed if not unicodedata.combining(c)).lower()


def reference_text(state: Any) -> str:
    """Everything a detail may be found in: the document and its record."""
    parts = [getattr(state, "raw_text", "") or ""]
    for name in ("source_metadata", "stakes_and_stakeholders", "defining_moves"):
        value = getattr(state, name, None)
        if value:
            parts.append(json.dumps(value, ensure_ascii=False, default=str))
    return _fold(" ".join(parts))


def _details(statement: str) -> List[str]:
    """The figures and the names a statement carries, in reading order."""
    found: List[str] = []
    for sentence in _SENTENCE_BREAK_RE.split(statement):
        words = _WORD_RE.findall(sentence)
        for position, word in enumerate(words):
            figures = _FIGURE_RE.findall(word)
            if figures:
                found.extend(figures)
                continue
            parts = _ELISION_RE.split(word)
            bare = parts[-1]
            if not bare[:1].isupper() or _fold(bare) in _COMMON_CAPITALISED:
                continue
            if position == 0 and len(parts) == 1:
                following = words[1] if len(words) > 1 else ""
                after = _ELISION_RE.split(following)[0].lower()
                if _fold(bare) in _SENTENCE_OPENERS or after in _AFTER_A_COMMON_WORD:
                    continue
            found.append(bare)
    return found


def unconfirmed_details(statement: str, reference: str) -> List[str]:
    """The figures and names of ``statement`` that ``reference`` does not hold.

    ``reference`` is what :func:`reference_text` returned. A detail is found as
    a whole word, accents and capitals aside.
    """
    missing: List[str] = []
    for detail in _details(statement):
        pattern = rf"(?<!\w){re.escape(_fold(detail))}(?!\w)"
        if detail not in missing and not re.search(pattern, reference):
            missing.append(detail)
    return missing


def _century(roman: str) -> int:
    values = [_ROMAN[letter] for letter in roman]
    return sum(
        -value if value < following else value
        for value, following in zip(values, values[1:] + [0])
    )


def coarse_setting(country: str, period: str) -> Tuple[str, List[str]]:
    """The setting in its coarse form, and what was refused.

    A country, and a decade or a century: « Valdovie, années 1930 ». A part in
    any other form is left out: a year, a month, a town beside the country. The
    form is all that is checked here; whether it is the right country is not.
    """
    kept: List[str] = []
    refused: List[str] = []
    country = " ".join(country.split()).rstrip(".")
    if country:
        (kept if _COUNTRY_RE.fullmatch(country) else refused).append(country)
    period = " ".join(period.split())
    if period:
        bare = period[_PERIOD_LEAD_RE.match(period).end() :]
        decade = _DECADE_RE.fullmatch(bare)
        century = _CENTURY_RE.fullmatch(bare)
        if decade:
            kept.append(f"années {decade['decade']}")
        elif century:
            number = century["roman"]
            kept.append(
                f"{number}{'er' if number == 'I' else 'e'} siècle"
                + (" avant J.-C." if century["before"] else "")
            )
        else:
            refused.append(period)
    return ", ".join(kept), refused


def setting_last_year(setting: str) -> Optional[int]:
    """The last year a kept setting allows, or ``None`` when it gives no period."""
    decade = _DECADE_RE.search(setting)
    if decade:
        return int(decade["decade"]) + 9
    century = _CENTURY_RE.search(setting)
    if not century:
        return None
    number = _century(century["roman"])
    return -100 * (number - 1) - 1 if century["before"] else 100 * number


__all__ = [
    "coarse_setting",
    "reference_text",
    "setting_last_year",
    "unconfirmed_details",
]
