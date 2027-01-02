# -*- coding: utf-8 -*-
"""#4284 — where a detection stands in the document.

A detection that names no argument used to reach the reader as a NUMBER:
the report said « n sophismes détectés sans argument cible résolvable » and
stopped there. Nothing said what was found. Two things were missing, and
both are recoverable WITHOUT a model call:

1. the **passage** the detection's own justification quotes. A justification
   repeats the document's words; a fragment of twenty characters or more
   that the document carries EXACTLY ONCE is a passage the detector saw
   (the rule of #2968 — a shorter or repeated needle resolves to the first
   description that contains it, which is how a one-character echo pointed
   27 counters at the wrong unit);
2. the **reason** the detection keeps no target: no passage at all, a
   passage no identified argument holds, or passages spread over several
   arguments.

A third source came with the c30 cycle: the **examined passage**. The
taxonomy descent is opened on a passage the first sweep quoted, and its
verdict is given on the text around it. That passage was kept on the run's
private plan and lost at the confirmation: ten findings of ten reached the
reader with nothing to look at, and the run knew where each had been read.
It is kept with its own origin, because it says where the detector was
LOOKING, not which words commit the fault.

The rules live HERE, once. The pipeline writer, the conversational writer
and the Acte II evidence builder all read this module, so no two lanes can
read the same finding differently (#1633 site 3, #3011 — one rule, both
lanes).

Nothing here invents a target. A passage is placed only when the document
carries it exactly once, and a target is set only when EVERY located
passage falls in the SAME argument: two candidates mean no target (#1019).
"""

from __future__ import annotations

import re
from bisect import bisect_left
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any, Dict, List, Mapping, Optional, Tuple

from .reading_window import locate_quote, locate_quote_offsets

#: #4284 — the shortest fragment that can be a passage. The rule of #2968:
#: below this length a needle resolves to the first description that
#: contains it, which is a guess and not an identification.
QUOTED_PASSAGE_MIN_CHARS = 20

#: #4284 — the origin of a recorded passage. The field exists to say the
#: passage was LOCATED (from the justification's own quotations) and not
#: given by the detector — an absent field keeps the historical meaning
#: « the detector quoted this ».
PASSAGE_ORIGIN_JUSTIFICATION = "justification"
#: #4284 — the passage the descent was opened on. Read by eye on the ten
#: findings of c30 that had nothing else: eight carry the fault, two stand
#: just beside it. So it is where the detector was looking, never « the
#: words that commit it », and it never sets a target.
PASSAGE_ORIGIN_EXAMINED = "examined"
#: The closed vocabulary, exported — the gate that stores the field and
#: the readers that read it share this tuple, never a literal copy
#: (#1019: an unknown value is an absence, not a measurement).
PASSAGE_ORIGINS = (PASSAGE_ORIGIN_JUSTIFICATION, PASSAGE_ORIGIN_EXAMINED)

#: #4284 — why a detection keeps no target.
#: ``no_passage``: neither the detector nor the justification quotes
#: anything the document carries;
#: ``no_target``: a passage is given, but it names no identified argument;
#: ``outside``: the located passage falls in no identified argument;
#: ``spread``: the located passages do not all fall in the same argument.
UNATTACHED_REASON_NO_PASSAGE = "no_passage"
UNATTACHED_REASON_NO_TARGET = "no_target"
UNATTACHED_REASON_OUTSIDE = "outside"
UNATTACHED_REASON_SPREAD = "spread"
UNATTACHED_REASONS = (
    UNATTACHED_REASON_NO_PASSAGE,
    UNATTACHED_REASON_NO_TARGET,
    UNATTACHED_REASON_OUTSIDE,
    UNATTACHED_REASON_SPREAD,
)

#: #4284 — the ONE French sentence per reason, in the place the vocabulary
#: lives: the Acte II block prints it, so a reader is told WHY the
#: detection stays unattached instead of being told a bare number.
UNATTACHED_REASON_LABELS_FR: Dict[str, str] = {
    UNATTACHED_REASON_NO_PASSAGE: "aucune citation du texte n'est donnée",
    UNATTACHED_REASON_NO_TARGET: (
        "la citation donnée ne se rattache à aucun argument identifié"
    ),
    UNATTACHED_REASON_OUTSIDE: (
        "le passage cité n'appartient à aucun argument identifié"
    ),
    UNATTACHED_REASON_SPREAD: (
        "les passages cités ne se rapportent pas au même argument"
    ),
}

#: #4284 — the state's own apparatus leaves marks in the justification
#: (``[taxonomy:…]``, ``[trace:…]``). They are the RUN's words, not the
#: document's: they are stripped before the search, or a taxonomy label
#: that happens to occur in the document would be read as a passage.
_JUSTIFICATION_TAG_RE = re.compile(r"\s*\[(?:taxonomy|trace):[^\]]*\]")

_WORD_RE = re.compile(r"\w+")
#: #4284 — a dot right after a one- or two-letter word belongs to an
#: abbreviation ("Mr.", "St."), not to a sentence.
_ABBREVIATION_DOT_RE = re.compile(r"\b[A-Za-z]{1,2}\.$")
#: #4284 — the sentence ends a passage may be cut at.
_SENTENCE_END_RE = re.compile(r"[.!?](?=\s|$)")
#: #4424 — a passage that already closes its sentence (the mark may be
#: followed by a closing quote or bracket).
_SENTENCE_COMPLETE_RE = re.compile(r"[.!?…][\"'»\)\]]*\s*$")


def justification_without_tags(justification: Any) -> str:
    """The justification as the detector wrote it, without the state's marks.

    The writer appends ``[taxonomy:…]`` and ``[trace:…]`` to the justification
    it stores. They are the RUN's words, not the detector's: the passage
    search strips them before it looks for the document (#4284), and the
    « Spectacular » tab shows the justification without them (#4347). The
    pattern has one home — a new mark is removed here for every reader.

    Only the marks are removed: the detector's own text is handed back as it
    was written, so the passage search reads exactly what it read before
    (#4284). A reader that wants it trimmed trims it on its side.
    """
    return _JUSTIFICATION_TAG_RE.sub("", justification or "")


@dataclass
class QuotedPassage:
    """One passage of the document, quoted by a justification.

    ``start``/``end`` are the document's own offsets, so the passage can
    be compared with an argument's recorded span without a second search.
    ``owners`` are the identified arguments whose span holds it — empty when
    no argument covers it, more than one when the passage straddles two.
    """

    text: str
    start: int
    end: int
    owners: Tuple[str, ...] = ()


@dataclass
class JustifiedPlacement:
    """What a justification's own quotations say about a detection.

    ``target_arg_id`` is set only when EVERY located passage falls in the
    same argument — a passage that no argument holds, or two passages that
    belong to two arguments, leave it empty (#1019).
    """

    passages: List[QuotedPassage] = field(default_factory=list)
    target_arg_id: Optional[str] = None
    reason: str = ""
    #: #4284 — the origin of the recorded passage: ``justification`` when
    #: the passage was located from the detection's own quotations, empty
    #: when the detector gave it.
    passage_origin: str = ""

    @property
    def passage(self) -> str:
        """The longest located passage — the most specific one the
        justification quotes. Empty when nothing was located."""
        if not self.passages:
            return ""
        best = max(self.passages, key=lambda p: (len(p.text), -p.start))
        return best.text


def _state_value(state: Any, name: str) -> Any:
    """Read a state field from either form: the attribute form and the
    mapping form of an archived state (item 25b)."""
    if isinstance(state, Mapping):
        return state.get(name)
    return getattr(state, name, None)


def document_text(state: Any) -> str:
    """The document the state's arguments are spans of. Empty when the
    state carries none — no text, no passage, no guess."""
    raw = _state_value(state, "raw_text")
    return raw if isinstance(raw, str) else ""


def _words(text: str) -> List[Tuple[str, int, int]]:
    """The document's (or the justification's) words: the word itself,
    lowercased, and its character offsets."""
    return [(m.group(0).lower(), m.start(), m.end()) for m in _WORD_RE.finditer(text)]


def _cut_at_sentence_end(document: str, start: int, end: int) -> int:
    """The end of the passage, cut at a sentence end it reaches.

    #4284 — a passage is a span of the document; it does not run past the
    end of the sentence it belongs to. The cut happens only when ONE word
    at most follows the sentence end inside the span: a stray word the
    justification's next words happened to match. A quotation that spans
    two sentences keeps both — there the sentence end is followed by more
    than one word. A dot that belongs to an abbreviation ("Mr.") is not a
    sentence end.
    """
    span = document[start:end]
    for match in _SENTENCE_END_RE.finditer(span):
        if match.group(0) == "." and _ABBREVIATION_DOT_RE.search(span[: match.end()]):
            continue
        if len(span[match.end() :].split()) <= 1:
            return start + match.end()
    return end


def _occurrences(
    index: Dict[Tuple[str, str], List[int]],
    doc_words: List[Tuple[str, int, int]],
    seq: List[Tuple[str, int, int]],
) -> int:
    """How many times the document carries the word sequence."""
    if not seq:
        return 0
    if len(seq) == 1:
        return sum(1 for word in doc_words if word[0] == seq[0][0])
    count = 0
    for k in index.get((seq[0][0], seq[1][0]), []):
        if all(doc_words[k + i][0] == seq[i][0] for i in range(len(seq))):
            count += 1
    return count


def quoted_fragments(
    document: str, justification: str
) -> List[Tuple[str, int, int, int]]:
    """The passages of ``document`` that ``justification`` quotes.

    A fragment is a MAXIMAL run of words the two texts share (case
    insensitive, like ``locate_quote``), read in the DOCUMENT's own words:
    the returned text is the document's verbatim span, never the
    justification's spelling of it. The span stops at the sentence end it
    reaches (``_cut_at_sentence_end``).

    Each fragment carries the number of times the document carries it: a
    fragment the document holds ONCE is an identification, one it holds
    twice is not (#2968).

    Returns ``(text, start, end, occurrences)`` per fragment.
    """
    if not document or not justification:
        return []
    doc_words = _words(document)
    just_words = _words(justification)
    if len(doc_words) < 2 or len(just_words) < 2:
        return []
    # the document's word pairs, indexed by their first position
    index: Dict[Tuple[str, str], List[int]] = {}
    for k in range(len(doc_words) - 1):
        index.setdefault((doc_words[k][0], doc_words[k + 1][0]), []).append(k)
    best = [0] * (len(just_words) + 1)
    hits: List[List[int]] = [[] for _ in range(len(just_words) + 1)]
    for i in range(len(just_words) - 1):
        key = (just_words[i][0], just_words[i + 1][0])
        longest = 0
        found: List[Tuple[int, int]] = []
        for k in index.get(key, []):
            length = 2
            while (
                i + length < len(just_words)
                and k + length < len(doc_words)
                and just_words[i + length][0] == doc_words[k + length][0]
            ):
                length += 1
            found.append((k, length))
            longest = max(longest, length)
        best[i] = longest
        hits[i] = [k for k, length in found if length == longest]
    fragments: List[Tuple[str, int, int, int]] = []
    for i in range(len(just_words) - 1):
        length = best[i]
        if length < 2:
            continue
        if i > 0 and best[i - 1] > length:
            # a longer run starts before: this one is inside it
            continue
        for k in hits[i]:
            start = doc_words[k][1]
            end = _cut_at_sentence_end(document, start, doc_words[k + length - 1][2])
            # a passage that ends a sentence carries its end mark, so two
            # passages read alike whether the run stopped at the last word
            # or at the sentence end.
            if end < len(document) and document[end] in ".!?":
                end += 1
            words = [w for w in doc_words[k : k + length] if w[1] < end]
            count = _occurrences(index, doc_words, words)
            fragments.append((document[start:end], start, end, count))
    return fragments


def _written(text: str) -> str:
    """The characters of a text that are not blank."""
    return "".join(text.split())


@lru_cache(maxsize=4)
def _written_positions(document: str) -> Tuple[int, ...]:
    """Where the document's non-blank characters stand."""
    return tuple(i for i, char in enumerate(document) if not char.isspace())


def _end_of_words(document: str, start: int, words: str) -> int:
    """Where ``words``, read in the document from ``start``, end there.

    #4284 — a quotation forgives the line breaks and the double spaces of the
    document, so its length is not the length of the passage: four arguments
    of the c30 play ended one or two characters before their own last word,
    and a detection quoting that very sentence belonged to nobody.
    """
    positions = _written_positions(document)
    last = bisect_left(positions, start) + len(_written(words)) - 1
    if not positions or not words.strip():
        return start + len(words)
    return positions[min(last, len(positions) - 1)] + 1


def argument_owners(state: Any, start: int, end: int) -> Tuple[str, ...]:
    """The identified arguments whose recorded span holds ``[start, end)``.

    A span is the argument's provenance: its offset in the document and
    the quotation it was read from (#3518). An argument cut from the text
    itself records no quotation, because its text IS the passage (#4284): it
    covers that passage when the document carries the text at that offset. It
    answers only where no quoted argument does, since the two kinds overlap.
    Any other argument without an offset or a quotation covers nothing — a
    named absence, never a guess.
    """
    document = document_text(state)
    arguments = _state_value(state, "identified_arguments")
    provenance = _state_value(state, "argument_provenance")
    if not isinstance(arguments, Mapping):
        return ()
    if not isinstance(provenance, Mapping):
        provenance = {}
    quoted: List[str] = []
    cut: List[str] = []
    for arg_id, text in arguments.items():
        entry = provenance.get(arg_id)
        if not isinstance(entry, Mapping):
            continue
        offset = entry.get("offset")
        if not isinstance(offset, int) or offset > start:
            continue
        quote = entry.get("source_quote")
        words = quote if isinstance(quote, str) and quote else text
        if not isinstance(words, str) or not words:
            continue
        last = _end_of_words(document, offset, words)
        if end > last:
            continue
        if words is quote:
            quoted.append(str(arg_id))
        elif _written(document[offset:last]) == _written(words):
            cut.append(str(arg_id))
    return tuple(quoted or cut)


def quotation_of_document(state: Any, words: Any) -> str:
    """The words a detection says it quotes, when the document carries them.

    #4284 — the per-argument pass fills an empty quotation with the opening of
    the unit it read, so that the writer can find the argument again. Where the
    unit is our own sentence about the passage, that opening is ours too: 64 of
    the 162 quotations those walks recorded on c30 are not in the document, and
    the conclusion received them as « passage cité ». A state that carries no
    document checks nothing and keeps the words as they came.
    """
    quote = words.strip() if isinstance(words, str) else ""
    document = document_text(state)
    return (
        quote if quote and (not document or locate_quote(document, quote) >= 0) else ""
    )


def passage_in_document(state: Any, words: Any) -> Optional[QuotedPassage]:
    """The passage of the document these words name, or None (#4284).

    The rule is the one the justification's fragments follow (#2968): twenty
    characters or more, found exactly once. The words are located by the
    citation rule (``locate_quote_offsets``), which forgives the line breaks
    and the typographic marks a model does not copy; the text handed back is
    the document's own wherever only the line breaks differ.
    """
    document = document_text(state)
    needle = words.strip() if isinstance(words, str) else ""
    if not document or len(needle) < QUOTED_PASSAGE_MIN_CHARS:
        return None
    offsets = locate_quote_offsets(document, needle)
    if len(offsets) != 1:
        return None
    start = offsets[0]
    end = _end_of_words(document, start, needle)
    found = document[start:end]
    return QuotedPassage(
        text=found if _written(found) == _written(needle) else needle,
        start=start,
        end=end,
        owners=argument_owners(state, start, end),
    )


def passage_ends_a_sentence(text: Any) -> bool:
    """Does this passage end a sentence? (#4424)

    The mark may be followed by a closing quote or a bracket: a French
    quotation ends with « … » and still ends a sentence.
    """
    return bool(_SENTENCE_COMPLETE_RE.search(str(text or "")))


def _sentence_end_after(document: str, end: int) -> int:
    """The end of the sentence that carries on after ``end``.

    The sentence mark is kept: a passage that ends a sentence says so. A
    dot that belongs to an abbreviation ("Mr.") is not a sentence end.
    """
    for match in _SENTENCE_END_RE.finditer(document, end):
        if match.group(0) == "." and _ABBREVIATION_DOT_RE.search(
            document[max(0, match.start() - 3) : match.end()]
        ):
            continue
        return match.end()
    return end


def passage_to_sentence_end(state: Any, words: Any) -> Optional[QuotedPassage]:
    """The passage these words open, carried to the end of its sentence.

    #4424 — the state keeps a unit's quote cut (the writer stores 100
    characters), so the passage a reader draws from it stops mid-word and
    reads as the end of the document's own sentence. This resolver takes
    the located passage to the end of the sentence it belongs to, in the
    DOCUMENT's own words — the text never leaves the process, only the
    passage the unit quotes.

    ``None`` when the document does not carry the words, or carries them
    more than once: an ambiguous passage is not guessed (#1019).
    """
    document = document_text(state)
    needle = words.strip() if isinstance(words, str) else ""
    if not document or len(needle) < QUOTED_PASSAGE_MIN_CHARS:
        return None
    offsets = locate_quote_offsets(document, needle)
    if len(offsets) != 1:
        return None
    start = offsets[0]
    end = _end_of_words(document, start, needle)
    found = document[start:end]
    passage = found if _written(found) == _written(needle) else needle
    if _SENTENCE_COMPLETE_RE.search(passage):
        # the passage already ends a sentence: nothing to carry.
        stop = end
    else:
        stop = _sentence_end_after(document, end)
        if stop <= end:
            return None
    return QuotedPassage(
        text=document[start:stop],
        start=start,
        end=stop,
        owners=argument_owners(state, start, stop),
    )


def place_from_justification(
    state: Any,
    justification: str,
    given_quote: str = "",
) -> JustifiedPlacement:
    """Place a detection from the fragments its own justification quotes.

    ``given_quote`` is the passage the DETECTOR gave (empty when it gave
    none): it is not searched here — the resolver's own text match owns
    that — but it decides the reason when nothing else can be located.
    """
    text = justification_without_tags(justification)
    document = document_text(state)
    located: List[QuotedPassage] = []
    seen: set[Tuple[int, int]] = set()
    for fragment, start, end, occurrences in quoted_fragments(document, text):
        if len(fragment) < QUOTED_PASSAGE_MIN_CHARS or occurrences != 1:
            continue
        if (start, end) in seen:
            continue
        seen.add((start, end))
        located.append(
            QuotedPassage(
                text=fragment,
                start=start,
                end=end,
                owners=argument_owners(state, start, end),
            )
        )
    if not located:
        reason = (
            UNATTACHED_REASON_NO_TARGET if given_quote else UNATTACHED_REASON_NO_PASSAGE
        )
        return JustifiedPlacement(passages=[], target_arg_id=None, reason=reason)
    owner_sets = {passage.owners for passage in located}
    if all(len(owners) == 1 for owners in owner_sets) and len(owner_sets) == 1:
        # every located passage falls in the SAME argument: the detection
        # is attached there, and only there.
        target = next(iter(owner_sets))[0]
        return JustifiedPlacement(passages=located, target_arg_id=target, reason="")
    if all(not owners for owners in owner_sets):
        reason = UNATTACHED_REASON_OUTSIDE
    else:
        reason = UNATTACHED_REASON_SPREAD
    return JustifiedPlacement(passages=located, target_arg_id=None, reason=reason)


def unattached_reason_label_fr(reason: str) -> str:
    """The reason's French sentence — one line for the report. An unknown
    reason prints the honest absence, never an invented one (#1019)."""
    return UNATTACHED_REASON_LABELS_FR.get(reason, "raison non enregistrée")
