# -*- coding: utf-8 -*-
"""A letter the writer printed is replaced by its passage's first words (#4082).

The prompts name each unit by a Greek letter (:mod:`.unit_labels`, #3296). The
legend tells the writer never to print one, the readability gate counts the
letters printed anyway (#3317), and one retry asks for a rewrite (#3367). An
act can come out of all three with letters: measured on the c28 panel cycle, 16
of 36 second acts and 3 of 36 last acts. The reader then meets « l'unité γ »
with no legend to resolve it.

The writer uses its letters correctly. On the 41 letters of 8 recorded acts,
the sentence around the letter is about the unit the table names in 40 cases.
So the letter is resolved, never guessed: the table of the prompt that
produced the draft gives the unit, and the unit's own words, checked against
the document (:func:`~.lens_convergence.verbatim_anchor`), take its place. The
letter stands where a noun phrase stands, so the sentence stays whole.

A letter outside the table, or a unit none of whose words are found in the
document, is left as printed. The gate still counts it and the motif says how
many: an unresolved letter stays visible, it is not deleted with its sentence.
"""

import re
from typing import Any, Dict, Tuple

from .fr_accord import accord
from .lens_convergence import in_guillemets, reads_clean, verbatim_anchor
from .readability_gate import _GREEK_LABEL_RE, _QUOTED_SPAN_RE, _find_greek_labels
from .unit_labels import unit_letters

#: A name inside a running sentence, not a quotation of the passage: enough
#: words to find it in the document, half of the convergence anchor's bound.
LETTER_NAME_CAP = 70

#: What stands between two letters of one list (« ρ, τ », « ρ et τ »).
_JOINED_RE = re.compile(r"\s*(?:,|et|/)\s*")


def name_printed_letters(
    narrative: str, writer_prompt: str, state: Any, act_label: str
) -> Tuple[str, str]:
    """``(prose, motif)`` — every resolvable letter replaced by its passage.

    ``writer_prompt`` is the assembled prompt of the draft that was kept,
    BEFORE its ids became letters: the table is rebuilt from it by the function
    the relabelling uses. ``motif`` carries counts, never a quote (#3249), and
    is empty when the act prints no letter.
    """
    if not _find_greek_labels(narrative):
        return narrative, ""
    unit_of = {letter: unit for unit, letter in unit_letters(writer_prompt).items()}
    units = getattr(state, "identified_arguments", None) or {}
    document = str(getattr(state, "raw_text", "") or "")
    names: Dict[str, str] = {}

    def name_of(letter: str) -> str:
        if letter not in names:
            anchor = verbatim_anchor(
                str(units.get(unit_of.get(letter, "")) or ""),
                document,
                admit=lambda printed: reads_clean(
                    f"Le passage dit {in_guillemets(printed)}."
                ),
                cap=LETTER_NAME_CAP,
            )
            names[letter] = in_guillemets(anchor) if anchor else ""
        return names[letter]

    named = left = 0
    last = ""
    pieces = []
    at = 0
    quoted = [match.span() for match in _QUOTED_SPAN_RE.finditer(narrative)]
    for match in _GREEK_LABEL_RE.finditer(narrative):
        if any(start <= match.start() < end for start, end in quoted):
            continue  # a quotation's own letter, never a designation
        name = name_of(match.group(0))
        if not name:
            left += 1
            continue
        named += 1
        between = narrative[at : match.start()]
        if name == last and _JOINED_RE.fullmatch(between):
            between = name = ""  # two units of one passage: named once
        else:
            last = name
        pieces.append(between + name)
        at = match.end()
    text = "".join(pieces) + narrative[at:]
    motif = (
        f"{act_label} : {accord(named, 'lettre de désignation remplacée', 'lettres de désignation remplacées')} "
        "par les premiers mots du passage"
    )
    if left:
        motif += (
            f" ; {accord(left, 'lettre laissée', 'lettres laissées')} telle quelle, "
            "aucun mot du passage n'étant retrouvé dans le document"
        )
    return text, motif + " (#4082)."
