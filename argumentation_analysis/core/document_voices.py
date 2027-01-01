"""#4435 — who says a passage, read from the document's own turn labels.

A play, a debate or an interview marks who speaks at each turn. The mark is a
fact of the document: no model is needed to know who says a line. Until #4435
the one reader of these marks looked at sentences
(``first_reading._turn_speaker_tags``, #3557), and a label that carries a stage
direction (``NAME (softly).``) is not a sentence in capitals: it was skipped,
and the passage went to the voice of the turn before. Measured on the play of
the panel, 367 turns of 1,815 open on such a label, and 230 recorded passages
of 651 were handed to the fallacy walk under somebody else's name. The same
reader took ``Mr.`` and ``U. S.`` cut at a sentence end for voices.

This module reads the labels where a typesetter puts them, at the start of a
turn, and answers two questions: which voices does the document hold, and
which one says the passage at this offset. It abstains rather than guess:

- a document that marks fewer than two voices holds none for this module, so
  everything built on it stays byte for byte on a speech;
- a passage under a label met only once in a document whose voices come back
  (an act heading, a list of characters, a walk-on part) has no known voice.

No word of any corpus here, only forms.
"""

from __future__ import annotations

import re
from bisect import bisect_right
from collections import Counter
from functools import lru_cache
from typing import Any, Dict, NamedTuple, Optional, Tuple

#: A name in the uppercase convention of #3623: no lowercase letter, no digit,
#: at most 40 characters, and it opens on a letter.
_LOWER = "a-zà-öø-ÿœ"
_NAME = rf"[^\W\d_{_LOWER}][^{_LOWER}0-9\n(\[:]{{0,39}}?"
#: What a label may carry between the name and its end: a stage direction.
_DIRECTION = r"(?:[ \t]*\([^)\n]{0,200}(?:\n[^)\n]{0,200}){0,2}\))?"

#: A label that stands alone on its line: ``NAME.``, ``NAME (direction).``,
#: ``NAME:``. A bracketed note may precede it on the line.
_ALONE = re.compile(
    rf"(?m)^[ \t]*(?:\[[^\]\n]*\][ \t]*)?(?P<name>{_NAME})\.?{_DIRECTION}[ \t]*"
    r"[.:][ \t]*(?:\r?$)"
)
#: A label followed by its reply: ``NAME: reply``, at the start of a line or
#: after the end of a sentence (or of a bracketed note).
_BEFORE_REPLY = re.compile(
    r"(?m)(?:^|(?<=[.!?…»\"”\]])[ \t])[ \t]*(?:\[[^\]\n]*\][ \t]*)?"
    rf"(?P<name>{_NAME}){_DIRECTION}[ \t]*:(?=[ \t]+\S)"
)
_LETTER = re.compile(r"[^\W\d_]")


class Turn(NamedTuple):
    """One label of the document: where it starts, where it ends, its name."""

    start: int
    end: int
    name: str


def _name_of(match: re.Match[str]) -> str:
    return " ".join(match["name"].split()).strip(" .,;-–—")


@lru_cache(maxsize=4)
def _labels(raw: str) -> Tuple[Turn, ...]:
    """Every label of ``raw``, in the order of the document.

    Two passes. The first reads the two forms above. The second reads again
    the names that came back, in the looser forms a printed text gives to a
    label it has already used (``NAME`` alone on its line, ``NAME (quickly)-``):
    a name nobody else carried would not be enough to read a label there.
    """
    found = {}
    for pattern in (_ALONE, _BEFORE_REPLY):
        for match in pattern.finditer(raw):
            name = _name_of(match)
            if len(_LETTER.findall(name)) >= 2:
                found.setdefault(
                    match.start("name"), Turn(match.start("name"), match.end(), name)
                )
    counts = Counter(turn.name for turn in found.values())
    known = [name for name, count in counts.items() if count >= 2]
    if known:
        names = "|".join(
            re.escape(name) for name in sorted(known, key=len, reverse=True)
        )
        loose = re.compile(
            rf"(?m)^[ \t]*(?P<name>{names})\.?{_DIRECTION}[ \t]*[.:–—-]*[ \t]*(?:\r?$)"
        )
        for match in loose.finditer(raw):
            found.setdefault(
                match.start("name"),
                Turn(match.start("name"), match.end(), match["name"]),
            )
    return tuple(found[start] for start in sorted(found))


@lru_cache(maxsize=4)
def _turns(raw: str) -> Tuple[Tuple[Turn, ...], frozenset]:
    """The labels, and the names that are voices (empty: no voice is known)."""
    labels = _labels(raw)
    counts = Counter(turn.name for turn in labels)
    back = frozenset(name for name, count in counts.items() if count >= 2)
    if len(back) >= 2:
        return labels, back
    if len(counts) >= 2 and all(
        raw[turn.end : turn.end + 2].strip() for turn in labels
    ):
        # A short exchange: fewer than two voices come back, and every label
        # is followed by its reply on the same line.
        return labels, frozenset(counts)
    return (), frozenset()


#: How far a bracketed note may run before its bracket is read as unclosed.
_NOTE_MAX = 2000
_CLOSING = {"[": "]", "(": ")"}


def _inside_a_note(raw: str, start: int, offset: int) -> bool:
    """Does ``offset`` lie in a bracketed note opened since ``start``?

    A stage direction or an editor's note inside a turn is not what the voice
    of the turn says. A bracket nobody closes marks nothing.
    """
    opened = []
    for at in range(start, min(offset + 1, len(raw))):
        char = raw[at]
        if char in _CLOSING:
            opened.append(at)
        elif opened and at < offset and char == _CLOSING[raw[opened[-1]]]:
            opened.pop()
    return any(
        raw.find(_CLOSING[raw[at]], offset, at + _NOTE_MAX) >= 0 for at in opened
    )


def _text(source: Any) -> str:
    raw = source if isinstance(source, str) else getattr(source, "raw_text", "")
    return raw if isinstance(raw, str) else ""


def document_voices(source: Any) -> Tuple[Tuple[str, int], ...]:
    """The voices of a document (or of a state's) with their number of turns,
    the most present first. ``()`` when the document marks fewer than two."""
    labels, voices = _turns(_text(source))
    counts = Counter(turn.name for turn in labels if turn.name in voices)
    return tuple(counts.most_common())


def voices_around(source: Any, offset: Any) -> Tuple[str, str]:
    """The labels of the turn that holds ``offset`` and of the turn after it.

    ``""`` for a side nobody is known to speak on: before the first label,
    under a label that is not a voice, inside a bracketed note, in a document
    without voices, or for an offset that is not one.
    """
    raw = _text(source)
    if not isinstance(offset, int) or isinstance(offset, bool):
        return "", ""
    if not raw or not 0 <= offset < len(raw):
        return "", ""
    labels, voices = _turns(raw)
    here = bisect_right([turn.start for turn in labels], offset) - 1
    own = labels[here].name if here >= 0 else ""
    if own in voices and _inside_a_note(raw, labels[here].end, offset):
        own = ""
    after = labels[here + 1].name if here + 1 < len(labels) else ""
    return own if own in voices else "", after if after in voices else ""


def voice_at(source: Any, offset: Any) -> str:
    """Who says the passage at ``offset``, in the document's own capitals."""
    return voices_around(source, offset)[0]


def spoken_name(label: str) -> str:
    """A label as a sentence writes it: ``FIRST SPEAKER`` → ``First Speaker``."""
    return " ".join(
        "-".join(part.capitalize() for part in word.split("-"))
        for word in str(label or "").split()
    )


def voice_of_span(source: Any, offset: Any, length: int) -> str:
    """The one voice of a passage: ``""`` when a turn opens inside it. Such a
    passage shows its own labels, and one name would be false of the rest."""
    raw = _text(source)
    voice = voice_at(raw, offset)
    if not voice:
        return ""
    labels, _voices = _turns(raw)
    starts = [turn.start for turn in labels]
    if bisect_right(starts, offset - 1) != bisect_right(starts, offset + length - 1):
        return ""
    return voice


def voices_of_span(source: Any, offset: Any, length: int) -> Tuple[str, ...]:
    """The voices heard in a passage, in the order they speak. Empty as soon as
    a part of it has no known voice: the names told would not cover it."""
    raw = _text(source)
    voice = voice_at(raw, offset)
    if not voice:
        return ()
    labels, voices = _turns(raw)
    starts = [turn.start for turn in labels]
    inside = labels[
        bisect_right(starts, offset - 1) : bisect_right(starts, offset + length - 1)
    ]
    heard = dict.fromkeys([voice, *(turn.name for turn in inside)])
    return tuple(heard) if all(name in voices for name in heard) else ()


def voice_of_quote(source: Any, quote: Optional[str]) -> str:
    """Who says ``quote``, when the document holds it word for word and every
    place that holds it belongs to one voice; ``""`` otherwise."""
    raw, needle = _text(source), str(quote or "").strip()
    if len(needle) < 8 or not document_voices(raw):
        return ""
    pattern = re.compile(r"\s+".join(re.escape(word) for word in needle.split()))
    voices = {
        voice_of_span(raw, match.start(), match.end() - match.start())
        for match in pattern.finditer(raw)
    }
    return voices.pop() if len(voices) == 1 else ""


def _unit_span(state: Any, unit_id: Any) -> Optional[Tuple[Any, int]]:
    """Where the recorded passage of a unit starts, and its length."""
    provenance = getattr(state, "argument_provenance", None)
    entry = provenance.get(unit_id) if isinstance(provenance, dict) else None
    if not isinstance(entry, dict):
        return None
    units = getattr(state, "identified_arguments", None)
    text = units.get(unit_id) if isinstance(units, dict) else ""
    quote = entry.get("source_quote")
    # A unit without a recorded passage is the passage itself, cut out.
    length = len(quote if isinstance(quote, str) and quote else str(text or ""))
    return entry.get("offset"), length


def voice_of_unit(state: Any, unit_id: Any) -> str:
    """Who says an extracted unit of ``state``: its recorded passage, read at
    its recorded place. ``""`` when no place is recorded, or no single voice."""
    span = _unit_span(state, unit_id)
    return voice_of_span(state, *span) if span else ""


#: The words that hand a passage to its voice, in a line a writer reads.
SAID_BY = "dit par"


def said_by(label: str) -> str:
    """The mention a line carries: ``(dit par First Speaker)``."""
    return f"({SAID_BY} {spoken_name(label)})"


#: The words of a passage several voices share, and how many are named.
EXCHANGE = "échange entre"
_EXCHANGE_SHOWN = 4


def unit_mentions(state: Any) -> Dict[str, str]:
    """The mention of each extracted unit of ``state``: its voice, or the
    voices that answer each other in it. A unit without a mention has a part
    whose voice is not known. Empty when the document marks no voices."""
    if not document_voices(state):
        return {}
    mentions = {}
    for unit_id in getattr(state, "identified_arguments", None) or {}:
        span = _unit_span(state, unit_id)
        heard = (
            [spoken_name(name) for name in voices_of_span(state, *span)] if span else []
        )
        if len(heard) == 1:
            mentions[unit_id] = f"({SAID_BY} {heard[0]})"
        elif heard:
            shown, rest = heard[:_EXCHANGE_SHOWN], heard[_EXCHANGE_SHOWN:]
            last = "d'autres" if rest else shown.pop()
            mentions[unit_id] = f"({EXCHANGE} {', '.join(shown)} et {last})"
    return mentions


def quotes_another_voice(source: Any, sentence: str, quote: Any) -> bool:
    """Does ``sentence`` open on one voice and quote a line of another one,
    which it does not name? Such a quotation does not show what it says."""
    said = voice_of_quote(source, quote) if isinstance(quote, str) else ""
    if not said or not any(
        re.match(rf"{re.escape(spoken_name(name))}\b", sentence)
        for name, _count in document_voices(source)
    ):
        return False
    named = set(re.findall(r"\w+", sentence))
    return not named.intersection(re.findall(r"\w+", spoken_name(said)))


#: The passages of the document as our lines quote them: between guillemets,
#: or as the quotation an extracted unit carries (closed, or cut by our own
#: shortening before its closing mark).
_QUOTED = re.compile(
    r"«\s*(?P<text>[^«»]{12,900}?)\s*»"
    r"|\[quote: \"(?P<unit>[^\n]{12,}?)(?:\"\]|\s*\[…\](?:\"\])?|(?=\n)|$)"
)
_MENTION = re.compile(rf"\({SAID_BY} [^)\n]*\)")


def _voice_of_passage(raw: str, quote: str) -> str:
    """The one voice of a passage our lines may have shortened (``[…]``)."""
    parts = [part for part in quote.split("[…]") if len(part.strip()) >= 12]
    voices = {voice_of_quote(raw, part) for part in parts}
    return voices.pop() if len(voices) == 1 else ""


def say_who_speaks(text: str, source: Any) -> str:
    """``text`` with its voice after every passage of the document it quotes.

    A passage is found word for word, never guessed: one the document does not
    hold, or holds in two mouths, keeps no mention. A line that already names
    the voice is not told it twice in a row. ``text`` comes back unchanged
    when the document marks no voices.
    """
    raw = _text(source)
    if not document_voices(raw):
        return text
    written, done, at = "", 0, 0
    while match := _QUOTED.search(text, at):
        voice = _voice_of_passage(raw, match["text"] or match["unit"])
        if not voice:
            # Our own sentence between guillemets may hold a quotation.
            at = match.start() + 1
            continue
        written += text[done : match.end()]
        done = at = match.end()
        told = _MENTION.findall(written[written.rfind("\n") + 1 :])
        if not told or told[-1] != said_by(voice):
            written += f" {said_by(voice)}"
    return written + text[done:]
