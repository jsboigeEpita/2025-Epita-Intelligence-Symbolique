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

What the lookup cannot see, by construction: a statement that is false without
any figure or name, a name the document holds and the statement misuses, a date
written in words. A sentence that opens on an unusual bare word may be withdrawn
for it: that costs one true remark, never a false one.
"""

from __future__ import annotations

import json
import re
import unicodedata
from typing import Any, List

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


__all__ = ["reference_text", "unconfirmed_details"]
