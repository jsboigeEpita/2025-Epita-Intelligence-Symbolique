"""Where the whole-text splitter ends one argument unit and starts the next (#4093).

The default arm, ``markers``, is the splitter of #474: a new unit starts at any
sentence whose first clause matches a list of connectives. That list carries no
left word boundary, so ``for`` matches ``or`` and ``also`` matches ``so``: on
the recorded panel, 460 of its 556 cuts sit on a match inside another word.
The cut then falls anywhere in a paragraph, and the unit that starts there
often opens on a pronoun whose antecedent stayed in the unit before.

The ``blocks`` arm cuts where the text itself turns: at a paragraph, at a
speaker's turn, and, inside a long paragraph, before a sentence that stands on
its own. It returns exact spans of the source text.
"""

import os
import re
from typing import List, NamedTuple, Tuple

from argumentation_analysis.core.shared_state import speaker_tag_form

UNIT_CUT_ENV_VAR = "ARGUMENTATION_UNIT_CUT"
UNIT_CUT_MARKERS = "markers"
UNIT_CUT_BLOCKS = "blocks"
_UNIT_CUT_ARMS = frozenset({UNIT_CUT_MARKERS, UNIT_CUT_BLOCKS})

# The length a unit aims at, and the length no unit of two sentences exceeds.
# The target keeps the number of units near that of the ``markers`` arm, so a
# paired run compares two places to cut, not two sizes of unit.
UNIT_TARGET_CHARS = 480
UNIT_MAX_CHARS = 1200

# The price of a cut, on the scale of the length term: a unit twice the target
# costs 1.
_COST_AT_BLOCK = 0.0
_COST_AT_BLOCK_LEANING = 0.3
_COST_INSIDE_BLOCK = 0.5
_COST_LEANING = 2.0

# Starts at the line end: a class of blanks before it would rescan a long run
# of spaces from each of its positions. ``\r`` is the blank line of Windows.
_BLANK_RUN = re.compile(r"\n(?:[ \t\r]*\n)+")

# A share of blank lines above this, each followed by a lower-case letter,
# means the source puts a blank line after every line of print.
_DOUBLE_SPACED_SHARE = 0.2

# A stage direction, an audience reaction or a time stamp before the sentence.
_LEADING_BRACKETS = re.compile(
    r"^(?:\(\\?\[[^\]]{0,40}\]\([^)\s]*\)\)|\([^()]{0,200}\)|\[[^\[\]]{0,200}\])\s*"
)
_OPENING_MARKS = " \t\r\n\"'“”‘’«»_*-–—"

# A sentence that opens on one of these reads its subject, or its reason, in
# the sentence before. Closed-class words only: a language missing here still
# gets its paragraphs and turns.
_LEANING_OPENER = re.compile(
    r"(?:"
    # English
    r"he|she|it|they|him|them|his|her|hers|its|their|theirs|"
    r"this|that|these|those|such|both|neither|either|another|"
    r"and|but|or|nor|yet|so|then|because|therefore|thus|hence|"
    r"consequently|accordingly|also|likewise|otherwise|instead|"
    # French
    r"il|elle|ils|elles|ce|ceci|cela|cette|cet|ces|celui|celle|ceux|celles|"
    r"son|sa|ses|leur|leurs|lui|et|mais|ou|ni|or|donc|ainsi|car|aussi|alors|"
    r"en effet|par conséquent|"
    # German
    r"er|sie|es|sein|seine|ihr|ihre|dies|diese|dieser|dieses|und|aber|oder|"
    r"denn|also|daher|deshalb|darum"
    r")\b|c['’]",
    re.IGNORECASE,
)


# A sentence that ends on one of these is complete. ``U.`` is not an end: the
# splitter cuts after an initial, and the rest of the name follows.
_SENTENCE_END = (".", "!", "?", "…", ";")
_INITIAL_TAIL = re.compile(r"\b[A-HJ-Z]\.$")

# The address of a link is not text a reader reads: it does not count in the
# length of a unit.
_LINK_TARGET = re.compile(r"\]\([^)\s]*\)")


class _Sentence(NamedTuple):
    start: int
    end: int
    length: int
    opens_block: bool
    unfinished_before: bool
    leans: bool


def parse_unit_cut_value(raw: str, env_var: str = UNIT_CUT_ENV_VAR) -> str:
    """Parse the two-arm switch; an unknown value refuses the run."""
    value = (raw or "").strip().lower()
    if not value:
        return UNIT_CUT_MARKERS
    if value in _UNIT_CUT_ARMS:
        return value
    raise ValueError(
        f"{env_var}={value!r} is not a recognised arm "
        f"(arms: {sorted(_UNIT_CUT_ARMS)}) — refusing to run an ambiguous arm "
        "of the paired draw"
    )


def unit_cut_from_env(env_var: str = UNIT_CUT_ENV_VAR) -> str:
    """Read the arm once, at pipeline setup or plugin construction."""
    return parse_unit_cut_value(os.environ.get(env_var, ""), env_var=env_var)


def unit_cut_state_value(arm: str) -> str:
    """The arm as the state names it: ``""`` is the control."""
    return "" if arm == UNIT_CUT_MARKERS else arm


def _block_breaks(text: str) -> List[Tuple[int, int]]:
    """The blank runs that separate two paragraphs or two turns.

    Some sources put a blank line after every printed line; there, a paragraph
    is separated by a longer run, and the shortest run separates nothing.
    """
    runs = list(_BLANK_RUN.finditer(text))
    if not runs:
        return []
    counts = [run.group(0).count("\n") for run in runs]
    shortest = min(counts)
    inner = [run for run, count in zip(runs, counts) if count == shortest]
    inside_sentence = sum(text[run.end() : run.end() + 1].islower() for run in inner)
    if inside_sentence > _DOUBLE_SPACED_SHARE * len(inner):
        runs = [run for run, count in zip(runs, counts) if count > shortest]
    return [(run.start(), run.end()) for run in runs]


def text_blocks(text: str) -> List[Tuple[int, int]]:
    """The ``(start, end)`` spans of the paragraphs and speaking turns.

    A speaker's tag that ends the text introduces nothing: it is no block.
    """
    rough: List[Tuple[int, int]] = []
    last = 0
    for start, end in _block_breaks(text) + [(len(text), len(text))]:
        # A line that opens on a speaker's tag starts a turn, blank line or not.
        line_at = last
        for newline in re.finditer(r"\n", text[last:start]):
            at = last + newline.end()
            line_end = text.find("\n", at, start)
            line = text[at : start if line_end < 0 else line_end]
            if speaker_tag_form(line):
                rough.append((line_at, at))
                line_at = at
        rough.append((line_at, start))
        last = end

    blocks: List[Tuple[int, int]] = []
    tag_at = -1
    for start, end in rough:
        content = text[start:end]
        stripped = content.strip()
        if not stripped:
            continue
        start += len(content) - len(content.lstrip())
        end = start + len(stripped)
        if tag_at >= 0:
            start, tag_at = tag_at, -1
        # A tag alone on its paragraph names the speaker of the next one.
        if speaker_tag_form(text[start:end]) == "tag_only":
            tag_at = start
            continue
        blocks.append((start, end))
    return blocks


def ends_unfinished(previous: str) -> bool:
    """True when the text that follows ``previous`` completes it.

    A page break inside a sentence, a heading, a colon that announces a
    quotation, the initial of a name.
    """
    before = previous.rstrip(_OPENING_MARKS + ")]")
    return not before.endswith(_SENTENCE_END) or bool(_INITIAL_TAIL.search(before))


def leans_on_previous(sentence: str, previous: str) -> bool:
    """True when ``sentence`` needs ``previous`` to say who or why.

    It completes an unfinished sentence, it follows a question, it is only an
    audience reaction, or it opens on a pronoun, a demonstrative or a
    connective.
    """
    if ends_unfinished(previous):
        return True
    if previous.rstrip(_OPENING_MARKS + ")]").endswith("?"):
        return True
    rest = sentence.lstrip(_OPENING_MARKS)
    while True:
        bracket = _LEADING_BRACKETS.match(rest)
        if not bracket:
            break
        rest = rest[bracket.end() :].lstrip(_OPENING_MARKS)
    if not rest:
        return True
    return bool(_LEANING_OPENER.match(rest))


def _sentences(text: str) -> List[_Sentence]:
    from argumentation_analysis.plugins.text_to_kb_plugin import (
        _split_sentences_with_offsets,
    )

    found: List[_Sentence] = []
    for start, end in text_blocks(text):
        block = text[start:end]
        starts = [at for _, at in _split_sentences_with_offsets(block)]
        for index, at in enumerate(starts):
            stop = starts[index + 1] if index + 1 < len(starts) else len(block)
            sentence = block[at:stop].rstrip()
            previous = text[found[-1].start : found[-1].end] if found else ""
            found.append(
                _Sentence(
                    start=start + at,
                    end=start + at + len(sentence),
                    length=len(sentence)
                    - sum(len(m.group(0)) for m in _LINK_TARGET.finditer(sentence)),
                    opens_block=index == 0,
                    unfinished_before=bool(previous) and ends_unfinished(previous),
                    leans=bool(previous) and leans_on_previous(sentence, previous),
                )
            )
    return found


def _cut_cost(sentence: _Sentence) -> float:
    if sentence.unfinished_before:
        return _COST_LEANING
    if sentence.opens_block:
        return _COST_AT_BLOCK_LEANING if sentence.leans else _COST_AT_BLOCK
    return _COST_LEANING if sentence.leans else _COST_INSIDE_BLOCK


def cut_units(text: str) -> List[Tuple[int, int]]:
    """The ``(start, end)`` spans of the argument units of ``text``.

    The spans follow the text and cover every sentence of it, a speaker's tag
    left alone at its end apart. Among all the ways to group consecutive sentences under :data:`UNIT_MAX_CHARS`, this is
    the cheapest: the price of a unit is its distance to the target length,
    the price of a cut is set by the place where it falls.
    """
    sentences = _sentences(text)
    count = len(sentences)
    best: List[float] = [0.0] + [float("inf")] * count
    came_from = [0] * (count + 1)
    for stop in range(1, count + 1):
        length = 0
        for first in range(stop - 1, -1, -1):
            length += sentences[first].length + 1
            if length > UNIT_MAX_CHARS and first < stop - 1:
                break
            price = (
                best[first] + ((length - UNIT_TARGET_CHARS) / UNIT_TARGET_CHARS) ** 2
            )
            if first > 0:
                price += _cut_cost(sentences[first])
            if price < best[stop]:
                best[stop] = price
                came_from[stop] = first
    units: List[Tuple[int, int]] = []
    stop = count
    while stop > 0:
        first = came_from[stop]
        units.append((sentences[first].start, sentences[stop - 1].end))
        stop = first
    units.reverse()
    return units
