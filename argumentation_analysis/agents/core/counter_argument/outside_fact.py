"""Does this objection rest on a fact the text does not state? (#4288)

The report prints objections the analysis writes against a passage. Read by
hand on the documents of one panel cycle, half of the printed objections
rested on a fact from outside the document — a date, a figure, what an
institution did — stated in the report's own name, with no source and no
reservation. Nothing in the run checks these facts, and the instruction that
asks for the objections said nothing about them.

So the instruction asks for one more field, ``outside_fact``: the fact the
objection relies on that the text does not state, in one short sentence, or an
empty string. Where an objection that declares one is printed, the report says
so, in its own language (:data:`OUTSIDE_FACT_NOTE`), and the map prefers an
objection that rests on the passage.

Three states, never two. A non-empty fact: the objection says it rests on one.
An empty string: the objection says it rests on none. No key: the run did not
ask, or the model did not answer — "not said" is never read as "none".

Checking the facts themselves is not done here.
"""

from __future__ import annotations

from typing import Any, Mapping, Optional

#: What the report says of an objection that declares an outside fact.
OUTSIDE_FACT_NOTE = "s'appuie sur un fait extérieur au texte, non vérifié ici."

#: How much of a declared fact is kept.
OUTSIDE_FACT_CAP = 400


def declared_outside_fact(counter: Mapping[str, Any]) -> Optional[str]:
    """The fact the objection says it relies on.

    The fact, cut at :data:`OUTSIDE_FACT_CAP`, when it declares one; ``""``
    when it says it relies on none; ``None`` when nothing was said — no key,
    or a value that is not a string.
    """
    if "outside_fact" not in counter:
        return None
    value = counter.get("outside_fact")
    if not isinstance(value, str):
        return None
    text = " ".join(value.split())
    if not text:
        return ""
    if len(text) > OUTSIDE_FACT_CAP:
        text = text[:OUTSIDE_FACT_CAP].rsplit(" ", 1)[0] + " […]"
    return text


def outside_fact_note(counter: Mapping[str, Any]) -> str:
    """What a reader is told of a counter that declares an outside fact, or
    nothing."""
    fact = declared_outside_fact(counter)
    return OUTSIDE_FACT_NOTE if fact else ""
