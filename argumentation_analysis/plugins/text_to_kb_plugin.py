"""TextToKB SK Plugin — NL extraction to knowledge base with iterative descent.

Wraps NL argument/belief extraction as @kernel_function methods for LLM agents.
Supports PL, FOL, and Modal logic targets with Pydantic-validated output.
For long texts, splits into paragraphs and extracts in parallel via asyncio.gather.

Issue #474: Semantic plugin TextToKBPlugin (NL extraction with iterative descent).
"""

import asyncio
import json
import logging
import re
from typing import Dict, List, Optional, Tuple

from pydantic import BaseModel, Field
from semantic_kernel.functions import kernel_function

from argumentation_analysis.core.shared_state import speaker_tag_form
from argumentation_analysis.plugins.unit_cut import (
    UNIT_CUT_BLOCKS,
    UNIT_CUT_MARKERS,
    cut_units,
    parse_unit_cut_value,
    unit_cut_from_env,
)

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Pydantic models for validated extraction output
# ---------------------------------------------------------------------------


class ExtractedPremise(BaseModel):
    text: str = Field(..., description="Original NL premise text")
    formal: Optional[str] = Field(None, description="Formal representation")
    sort: Optional[str] = Field(None, description="FOL sort/category")


class ExtractedArgument(BaseModel):
    id: str = Field(..., description="Unique argument identifier")
    text: str = Field(..., description="Full argument text")
    premises: List[ExtractedPremise] = Field(default_factory=list)
    conclusion: str = Field(..., description="Argument conclusion")
    confidence: float = Field(0.0, ge=0.0, le=1.0)
    # #2973 (Expected 2): the offset the heuristic producer extracted this
    # argument's first sentence FROM, in the source text — recorded at split
    # time, where the position is known exactly, so no search is needed.
    # None when the producer could not record it (the search in
    # ``add_argument`` remains the fallback for those).
    text_offset: Optional[int] = Field(
        None, description="Source-text offset of the argument's first sentence"
    )


class FOLSignature(BaseModel):
    predicates: List[str] = Field(default_factory=list)
    constants: List[str] = Field(default_factory=list)
    sorts: List[str] = Field(default_factory=list)


class KBExtractionResult(BaseModel):
    arguments: List[ExtractedArgument] = Field(default_factory=list)
    belief_candidates: List[str] = Field(
        default_factory=list,
        description="NL statements suitable for formal belief sets",
    )
    fol_signature: Optional[FOLSignature] = None
    target_logic: str = Field(
        "fol", description="Target logic type: propositional, fol, or modal"
    )
    source_length: int = Field(0, description="Character count of source text")
    chunk_count: int = Field(1, description="Number of chunks processed")


# ---------------------------------------------------------------------------
# Internal extraction helpers
# ---------------------------------------------------------------------------

_ARG_PATTERN = re.compile(
    r"(?:premièrement|deuxièmement|tout d'abord|en outre|par ailleurs|de plus|"
    r"en effet|or|donc|ainsi|par conséquent|c'est pourquoi|il s'ensuit|"
    r"firstly|secondly|moreover|furthermore|therefore|thus|hence|consequently|"
    r"because|since|so|accordingly)\b",
    re.IGNORECASE,
)

_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+")

# The period of a common abbreviation is not a sentence end. This list is a
# convenience, not the guarantee: a missed abbreviation merges two sentences,
# it never drops text (the JOIN rule below is what guarantees no word is
# lost — #2982).
# #4464 — ``Gen`` is the one title the ten documents of the last cycle use
# (three times, a name follows each time); the seven others the issue names
# do not occur there, so they are not added.
_ABBREVIATION_TAIL = re.compile(
    r"(?:\b(?:Mr|Mrs|Ms|Dr|Prof|St|Jr|Sr|Gen|vs|etc|al|cf|no|art|p|pp|M|Mme|Mlle)\.|"
    r"(?:e\.g|i\.e|etc)\.)$",
    re.IGNORECASE,
)

# A fragment this short is not a sentence of its own: it joins its neighbour.
# It is a JOIN threshold, never a drop threshold (#2982 — a piece of 20
# characters or fewer used to be discarded, losing the attribution words).
_MIN_SENTENCE_CHARS = 20

# #4464 — a run of initials ("U.", "U. S.", "U.S.") is a NAME, not the end of a
# sentence — when it stands INSIDE a sentence ("the U. S. Board", "to J. P.
# Harbour"). The cut the splitter makes after such a run falls inside the
# name: the piece that follows is the rest of the name, and it was read as
# the label of a speaker ("S." as a tag of its own). A run that OPENS a
# sentence ("The vote was long. J. P. Harbour did not think ...") has the
# form of a label, and the label path reads it as it always did: the cut
# before it stays, and an interview written with initials keeps its turns.
# The class is read by its form: a capital letter and a period, alone or in a
# row. No word of any corpus is consulted.

# « M. » has the form of an initial and is not one: the list above says it is
# a French title, and it keeps that reading here as in the tag one.
_MISTER = "M."

# What may stand between a sentence end and the run that follows it.
_CLOSERS = "\"'”’»)]}"

# The titles that precede a name (« Mr. J. Harbour »): the period of one is
# not a sentence end, so the initials after it are inside the sentence. Not
# the whole list of ``_ABBREVIATION_TAIL``: it holds ``no``, and « A. No. Q. »
# would be joined again.
_TITLES_BEFORE_A_NAME = frozenset(
    ("mr", "mrs", "ms", "dr", "prof", "st", "gen", "m", "mme", "mlle")
)
_LONGEST_TITLE = max(len(title) for title in _TITLES_BEFORE_A_NAME)


def _is_capital(letter: str) -> bool:
    """A capital letter: « A »–« Z » and the accented capitals of Latin-1
    (« À »–« Ö », « Ø »–« Þ »)."""
    return "A" <= letter <= "Z" or "À" <= letter <= "Ö" or "Ø" <= letter <= "Þ"


def _ends_with_a_title(text: str, end: int) -> bool:
    """True when a title that precedes a name ends right before ``end``
    (« Mr. » in « Mr. J. Harbour »). Only the letters before ``end`` are
    read: a longer word they end (« letter. ») is not a title."""
    if end < 2 or text[end - 1] != ".":
        return False
    at = end - 1
    letters = ""
    while at > 0 and len(letters) < _LONGEST_TITLE and text[at - 1].isalpha():
        letters = text[at - 1] + letters
        at -= 1
    if letters.lower() not in _TITLES_BEFORE_A_NAME:
        return False
    return at == 0 or not text[at - 1].isalnum()


def _ends_on_initial_run(text: str, end: int) -> bool:
    """True when the cut at ``end`` falls inside a name: the text before it
    ends on a run of initials ("U.", "U. S.", "U.S.") that stands INSIDE a
    sentence (#4464).

    The text is read walking back from ``end``, a few letters at a time and
    never from its start: what a cut costs does not grow with the length of
    what precedes it. No slice of the text is taken.

    1. the run, backwards: a capital letter and a period, whitespace between
       (a paragraph break included — the name is one across it);
    2. no run, or the capital is the last letter of a word (« MARA. »), or
       the initial right before the cut is « M. »: the cut stays;
    3. nothing before the run, or a sentence end before it (a closing quote or
       bracket may stand between): the cut stays — the run OPENS a sentence,
       and the label path reads it;
    4. except after a title that precedes a name (« Mr. J. Harbour »): the cut
       is left out.
    """
    at = end
    first = end
    rightmost = ""
    while True:
        while at > 0 and text[at - 1].isspace():
            at -= 1
        if at < 2 or text[at - 1] != "." or not _is_capital(text[at - 2]):
            break
        at -= 2
        first = at
        if not rightmost:
            rightmost = text[at]
    if not rightmost or rightmost + "." == _MISTER:
        return False
    if first > 0 and (text[first - 1].isalnum() or text[first - 1] == "_"):
        return False  # the end of a word ("MARA."), not an initial
    before = first
    while before > 0 and (text[before - 1].isspace() or text[before - 1] in _CLOSERS):
        before -= 1
    if before == 0:
        return False
    if _ends_with_a_title(text, before):
        return True
    return text[before - 1] not in ".!?…"


def _sentence_cuts(text: str) -> List[Tuple[int, int]]:
    """The sentence boundaries of ``text`` — the ones inside a name left out.

    #4464 — the same boundaries as ``_SENTENCE_SPLIT``, except that a cut
    after a run of initials that stands inside a sentence is not a sentence
    end. The rule reads the FORM of what precedes the cut and the FORM of
    what follows it — never a word of the corpus, never a length of its own.
    """
    cuts: List[Tuple[int, int]] = []
    for m in _SENTENCE_SPLIT.finditer(text):
        if m.end() < len(text) and _ends_on_initial_run(text, m.start()):
            continue
        cuts.append((m.start(), m.end()))
    return cuts


# #3625 — a paragraph break (a blank line, spaces allowed on the blank line).
_PARAGRAPH_BREAK = re.compile(r"\n[ \t]*\n")


def _paragraph_tag_cuts(text: str) -> List[Tuple[int, int]]:
    """#3625 — paragraph breaks whose next paragraph opens on a speaker tag.

    Returns ``(whitespace_start, tag_start)`` pairs: the break's whitespace
    runs from its first newline, and the tag starts at the first non-space
    character of the next paragraph. A break only cuts when the piece the
    cut would open — the segment up to the next sentence split — reads as a
    speaker tag by ``speaker_tag_form`` (the shared #3584 vocabulary), and
    is not an abbreviation tail: the check runs on the WHOLE opening piece,
    so « M. » (a name's abbreviation, ``_ABBREVIATION_TAIL``) opens no turn
    even at a paragraph break, and a break with no tag after it cuts
    nothing — the split stays byte for byte as before.
    """
    cuts: List[Tuple[int, int]] = []
    for break_match in _PARAGRAPH_BREAK.finditer(text):
        # #4464 — a break that falls inside a name is not a turn: the text
        # before it ends on a run of initials that stands inside a sentence,
        # and the name goes on after it.
        if _ends_on_initial_run(text, break_match.start()):
            continue
        rest = text[break_match.end() :]
        stripped = rest.lstrip()
        if not stripped:
            continue
        tag_at = break_match.end() + (len(rest) - len(stripped))
        next_split = _SENTENCE_SPLIT.search(stripped)
        head = stripped if next_split is None else stripped[: next_split.start()]
        if speaker_tag_form(head) in (
            "tag_only",
            "tag_prefix",
        ) and not _ABBREVIATION_TAIL.search(head):
            cuts.append((break_match.start(), tag_at))
    return cuts


def _split_sentences_with_offsets(text: str) -> List[Tuple[str, int]]:
    """#2973 — the same split as ``_split_sentences``, positionally.

    Each surviving sentence carries the offset of its FIRST content
    character in ``text``. A sentence assembled by the join rule (short
    piece, or previous piece ending on an abbreviation) keeps the offset of
    the piece that opened it — the group starts where its first sentence
    starts. #3623 — a short piece that has the FORM of a speaker tag is not
    joined backward: it opens the NEXT sentence, which therefore starts at
    the tag. The sentence TEXTS are byte-identical to ``_split_sentences``
    (same pieces, same joins): only positions are added.
    """
    # Pieces between separators, with their absolute positions. The sentence
    # splits (lookbehind, no capture groups) partition the text exactly the
    # way .split() pieces do; the #3625 paragraph cuts interleave with them
    # as additional boundaries — same partition discipline, more events.
    # #4464 — a cut after a run of initials is left out (``_sentence_cuts``):
    # the text is still partitioned exactly, on one boundary fewer.
    bounds: List[Tuple[int, int]] = _sentence_cuts(text)
    bounds.extend(_paragraph_tag_cuts(text))
    bounds.sort()
    pieces: List[Tuple[str, int]] = []
    last = 0
    for cut_at, resume_at in bounds:
        if resume_at <= last or cut_at < last:
            # Already-consumed region (a sentence split that ate the same
            # whitespace, or a stale duplicate break inside one run).
            continue
        pieces.append((text[last:cut_at], last))
        last = resume_at
    pieces.append((text[last:], last))

    sentences: List[Tuple[str, int]] = []
    # #3623 — une étiquette de locuteur OUVRE le tour suivant : elle ne
    # referme jamais le précédent. Une pièce courte qui EST une étiquette est
    # retenue ici et préfixe la pièce suivante ; sa phrase démarre À
    # l'étiquette (#2973).
    pending_tags: List[Tuple[str, int]] = []
    for piece, piece_at in pieces:
        stripped = piece.strip()
        if not stripped:
            continue
        content_at = piece_at + (len(piece) - len(piece.lstrip()))
        form = speaker_tag_form(stripped)
        is_short = len(stripped) <= _MIN_SENTENCE_CHARS
        if form == "tag_only" and is_short:
            pending_tags.append((stripped, content_at))
            continue
        if pending_tags:
            prefix = " ".join(tag for tag, _ in pending_tags)
            first_at = pending_tags[0][1]
            pending_tags = []
            sentences.append((f"{prefix} {stripped}", first_at))
            continue
        if form:
            # Étiquette longue, ou « NOM: suite » : la pièce ouvre un tour,
            # elle ne rejoint pas la phrase précédente (#3623, même classe).
            sentences.append((stripped, content_at))
            continue
        if sentences and (is_short or _ABBREVIATION_TAIL.search(sentences[-1][0])):
            sentences[-1] = (f"{sentences[-1][0]} {stripped}", sentences[-1][1])
        else:
            sentences.append((stripped, content_at))
    # Une étiquette sans tour après elle (fin de texte ou de chunk) survit
    # seule : #2982 interdit de la perdre, et la porte #3584 la refuse comme
    # non propositionnelle plutôt que de la laisser refermer le dernier tour.
    for tag, tag_at in pending_tags:
        sentences.append((tag, tag_at))
    return sentences


def _split_sentences(text: str) -> List[str]:
    """Split into sentences WITHOUT losing text (#2982).

    Two traps, both measured on the 06/10 paid run:

    * a period after an abbreviation (``Mr.``) is not a sentence end, yet the
      splitter cut there;
    * a fragment of 20 characters or fewer was DISCARDED, which dropped the
      attribution words (``He knows that``) from the unit.

    A piece no real sentence end separates — because the previous piece ends
    on an abbreviation, or because the piece is too short to stand alone —
    joins its neighbour. Every character of ``text`` survives into some
    returned sentence, whitespace-normalised.
    """
    return [sentence for sentence, _ in _split_sentences_with_offsets(text)]


def _split_into_chunks(text: str, max_chars: int = 2000) -> List[Tuple[str, int]]:
    """Split text into paragraph-based chunks for parallel processing.

    #2973 — each chunk is an EXACT SUBSTRING of ``text`` (from its first
    paragraph's first content character to its last paragraph's last content
    character) and carries the source offset of that first character. A
    position measured inside the chunk translates to a source-text position
    by simple addition — no search, no ambiguity between duplicate
    occurrences. The extraction OUTPUT is unchanged: paragraphs are the same
    stripped strings, the greedy max_chars grouping follows the same
    arithmetic, and only the whitespace BETWEEN paragraphs of one chunk
    (previously normalised to ``\\n\\n``) now travels through as written.
    """
    # Paragraph spans on the original text. re.finditer over "\n\n+" yields
    # the same non-empty paragraph sequence text.split("\n\n") did (runs of
    # separators produced empty pieces that the old filter dropped).
    paragraphs: List[Tuple[str, int]] = []  # (stripped paragraph, content start)
    last = 0
    for m in re.finditer(r"\n\n+", text):
        para = text[last : m.start()]
        if para.strip():
            paragraphs.append((para.strip(), last + (len(para) - len(para.lstrip()))))
        last = m.end()
    para = text[last:]
    if para.strip():
        paragraphs.append((para.strip(), last + (len(para) - len(para.lstrip()))))
    if not paragraphs:
        return [(text, 0)]

    def _chunk_span(paras: List[Tuple[str, int]]) -> Tuple[str, int]:
        """Exact substring covering ``paras``: first content char to last."""
        start = paras[0][1]
        last_para, last_start = paras[-1]
        return text[start : last_start + len(last_para)], start

    chunks: List[Tuple[str, int]] = []
    current: List[Tuple[str, int]] = []
    current_len = 0  # joined length of ``current`` (same arithmetic as before)
    for para, pstart in paragraphs:
        add = len(para) + (2 if current else 0)
        if current_len + add > max_chars and current:
            chunks.append(_chunk_span(current))
            current = [(para, pstart)]
            current_len = len(para)
        else:
            current.append((para, pstart))
            current_len += add
    if current:
        chunks.append(_chunk_span(current))
    return chunks if chunks else [(text, 0)]


def _heuristic_extract_arguments(
    text: str, base_offset: int = 0
) -> List[ExtractedArgument]:
    """Extract arguments heuristically from text when LLM is unavailable.

    #2973 — ``base_offset`` is the source-text offset of ``text[0]`` (0 for a
    whole document, the chunk origin otherwise). Each argument records
    ``text_offset = base_offset + (offset of its first sentence)``: the TRUE
    position it was extracted from, known exactly at split time — not a
    ``find()`` first-occurrence guess that conflates duplicate sentences.
    """
    arguments: List[ExtractedArgument] = []
    sentences = _split_sentences_with_offsets(text)

    # Group consecutive sentences into argument-like units
    # triggered by argument markers
    current_group: List[str] = []
    group_start = 0  # offset (within ``text``) of the group's first sentence
    arg_idx = 0

    def _flush() -> None:
        nonlocal arg_idx
        arg_idx += 1
        arg_text = " ".join(current_group)
        premises = [ExtractedPremise(text=s) for s in current_group[:-1] if len(s) > 15]
        conclusion = current_group[-1] if current_group else arg_text
        arguments.append(
            ExtractedArgument(
                id=f"arg_{arg_idx}",
                text=arg_text,
                premises=premises,
                conclusion=conclusion,
                confidence=0.3,
                text_offset=base_offset + group_start,
            )
        )

    for sent, sent_at in sentences:
        # #3623 — une phrase réduite à une étiquette de locuteur est une
        # unité à part : elle ne referme jamais celle du tour précédent, et
        # la porte #3584 la refuse (aucune proposition). Sans cette règle,
        # une étiquette en fin de chunk resterait collée en fin d'unité.
        if speaker_tag_form(sent) == "tag_only":
            if current_group:
                _flush()
            current_group = [sent]
            group_start = sent_at
            _flush()
            current_group = []
            continue
        is_marker = bool(_ARG_PATTERN.search(sent.split(",")[0]))
        if is_marker and current_group:
            _flush()
            current_group = [sent]
            group_start = sent_at
        else:
            if not current_group:
                group_start = sent_at
            current_group.append(sent)

    if current_group:
        _flush()

    return arguments


def _extract_fol_signature(arguments: List[ExtractedArgument]) -> FOLSignature:
    """Derive FOL signature from extracted arguments."""
    predicates: set = set()
    constants: set = set()
    sorts: set = set()

    for arg in arguments:
        for premise in arg.premises:
            if premise.sort:
                sorts.add(premise.sort)
            if premise.formal:
                # Extract predicate names: word followed by (
                preds = re.findall(r"(\w+)\s*\(", premise.formal)
                predicates.update(preds)
                # Extract constants: lowercase words not followed by (
                consts = re.findall(r"\b([a-z]\w*)\b", premise.text[:100])
                constants.update(consts[:3])  # Limit per premise

    return FOLSignature(
        predicates=sorted(predicates)[:20],
        constants=sorted(constants)[:20],
        sorts=sorted(sorts)[:10],
    )


def _block_extract_arguments(text: str) -> List[ExtractedArgument]:
    """The units of the ``blocks`` arm (#4093), over the WHOLE text.

    No chunk first: a chunk border is one more accidental cut, and on a source
    that puts a blank line after every printed line it can fall inside a
    sentence. Each unit is an exact span of ``text``, so its recorded offset
    and its length place it without a search (#2973).
    """
    arguments: List[ExtractedArgument] = []
    for start, end in cut_units(text):
        unit = text[start:end]
        *before, last = _split_sentences(unit) or [unit]
        arguments.append(
            ExtractedArgument(
                id=f"arg_{len(arguments) + 1}",
                text=unit,
                premises=[ExtractedPremise(text=s) for s in before if len(s) > 15],
                conclusion=last,
                confidence=0.3,
                text_offset=start,
            )
        )
    return arguments


async def _extract_chunk(
    chunk: str,
    target_logic: str,
    chunk_idx: int,
    base_offset: int = 0,
    unit_cut: str = UNIT_CUT_MARKERS,
) -> KBExtractionResult:
    """Extract KB from a single chunk (heuristic-only, LLM path available via SK).

    #2973 — ``base_offset`` is the chunk's origin in the source text, so the
    arguments carry true source-text offsets. Under the ``blocks`` arm (#4093)
    the one chunk is the whole text.
    """
    arguments = (
        _block_extract_arguments(chunk)
        if unit_cut == UNIT_CUT_BLOCKS
        else _heuristic_extract_arguments(chunk, base_offset)
    )

    belief_candidates = [
        arg.conclusion for arg in arguments if len(arg.conclusion) > 10
    ]

    fol_sig = (
        _extract_fol_signature(arguments) if target_logic in ("fol", "all") else None
    )

    return KBExtractionResult(
        arguments=arguments,
        belief_candidates=belief_candidates,
        fol_signature=fol_sig,
        target_logic=target_logic,
        source_length=len(chunk),
        chunk_count=1,
    )


# ---------------------------------------------------------------------------
# Plugin class
# ---------------------------------------------------------------------------


class TextToKBPlugin:
    """Semantic Kernel plugin for NL → Knowledge Base extraction.

    Provides @kernel_function methods that extract arguments, beliefs,
    and FOL signatures from natural language text. Supports iterative
    descent for long texts via paragraph splitting + asyncio.gather.

    Usage:
        kernel.add_plugin(TextToKBPlugin(), plugin_name="text_to_kb")

    ``unit_cut`` names the arm that places the units' borders (#4093). The
    pipeline passes the arm it resolved at setup; built alone, the plugin reads
    the environment once, here.
    """

    def __init__(self, unit_cut: Optional[str] = None) -> None:
        self._unit_cut = (
            unit_cut_from_env() if unit_cut is None else parse_unit_cut_value(unit_cut)
        )

    def _chunks(self, text: str) -> List[Tuple[str, int]]:
        """The pieces cut one by one: the whole text under ``blocks``."""
        if self._unit_cut == UNIT_CUT_BLOCKS:
            return [(text, 0)]
        return _split_into_chunks(text)

    def _units(self, chunk: str, origin: int) -> List[ExtractedArgument]:
        if self._unit_cut == UNIT_CUT_BLOCKS:
            return _block_extract_arguments(chunk)
        return _heuristic_extract_arguments(chunk, origin)

    @kernel_function(
        name="extract_kb",
        description=(
            "Extraire une base de connaissances structuree a partir d'un texte. "
            "Identifie arguments, premisses, conclusions, croyances candidates. "
            "Supporte PL, FOL, Modal via parametre target_logic. "
            "Entree: texte NL. Retourne JSON valide avec arguments, fol_signature."
        ),
    )
    async def extract_kb(self, text: str, target_logic: str = "fol") -> str:
        """Extract KB from NL text with iterative descent for long texts."""
        if not text or not text.strip():
            return json.dumps({"error": "Empty text provided"})

        target_logic = target_logic.lower().strip()
        if target_logic not in ("propositional", "fol", "modal", "all"):
            target_logic = "fol"

        chunks = self._chunks(text)

        if len(chunks) == 1:
            result = await _extract_chunk(
                chunks[0][0], target_logic, 0, chunks[0][1], self._unit_cut
            )
        else:
            tasks = [
                _extract_chunk(chunk, target_logic, idx, origin)
                for idx, (chunk, origin) in enumerate(chunks)
            ]
            chunk_results = await asyncio.gather(*tasks, return_exceptions=True)

            # Merge results
            all_args: List[ExtractedArgument] = []
            all_beliefs: List[str] = []
            fol_sig = FOLSignature()
            total_len = 0

            for idx, cr in enumerate(chunk_results):
                if isinstance(cr, Exception):
                    logger.warning("Chunk %d extraction failed: %s", idx, cr)
                    continue
                # Re-index arguments to avoid ID collisions across chunks
                for arg in cr.arguments:
                    arg.id = f"arg_{len(all_args) + 1}"
                    all_args.append(arg)
                all_beliefs.extend(cr.belief_candidates)
                total_len += cr.source_length
                if cr.fol_signature:
                    fol_sig.predicates.extend(cr.fol_signature.predicates)
                    fol_sig.constants.extend(cr.fol_signature.constants)
                    fol_sig.sorts.extend(cr.fol_signature.sorts)

            result = KBExtractionResult(
                arguments=all_args,
                belief_candidates=all_beliefs,
                fol_signature=fol_sig if fol_sig.predicates or fol_sig.sorts else None,
                target_logic=target_logic,
                source_length=total_len,
                chunk_count=len(chunks),
            )

        return result.model_dump_json()

    @kernel_function(
        name="extract_arguments_only",
        description=(
            "Extraire uniquement les arguments d'un texte (sans signature FOL). "
            "Entree: texte NL. Retourne JSON avec liste d'arguments structures."
        ),
    )
    async def extract_arguments_only(self, text: str) -> str:
        """Extract only arguments from text (lighter-weight extraction)."""
        if not text or not text.strip():
            return json.dumps({"error": "Empty text provided"})

        chunks = self._chunks(text)

        if len(chunks) == 1:
            arguments = self._units(chunks[0][0], chunks[0][1])
            return json.dumps(
                {
                    "arguments": [a.model_dump() for a in arguments],
                    "count": len(arguments),
                    "source_length": len(text),
                }
            )

        # Parallel extraction for multi-chunk
        async def _extract_args(chunk: str, origin: int) -> List[ExtractedArgument]:
            return self._units(chunk, origin)

        results = await asyncio.gather(
            *[_extract_args(c, origin) for c, origin in chunks],
            return_exceptions=True,
        )

        all_args: List[ExtractedArgument] = []
        for r in results:
            if isinstance(r, Exception):
                continue
            for arg in r:
                arg.id = f"arg_{len(all_args) + 1}"
                all_args.append(arg)

        return json.dumps(
            {
                "arguments": [a.model_dump() for a in all_args],
                "count": len(all_args),
                "source_length": len(text),
                "chunk_count": len(chunks),
            }
        )

    @kernel_function(
        name="write_kb_to_state",
        description=(
            "Ecrire les resultats d'extraction KB dans l'etat d'analyse. "
            "Entree: JSON avec 'arguments', 'belief_candidates', 'target_logic'. "
            "Retourne JSON avec IDs assignes."
        ),
    )
    def write_kb_to_state(self, input: str, state: object = None) -> str:
        """Write extracted KB results into the analysis state."""
        if state is None:
            return json.dumps({"error": "No state provided"})

        try:
            params = json.loads(input) if isinstance(input, str) else input
        except (json.JSONDecodeError, TypeError):
            return json.dumps({"error": "Invalid JSON input"})

        arguments = params.get("arguments", [])
        belief_candidates = params.get("belief_candidates", [])
        target_logic = params.get("target_logic", "fol")

        arg_ids = []
        belief_ids = []

        # Write arguments to state
        add_arg = getattr(state, "add_argument", None)
        if callable(add_arg):
            for arg_data in arguments:
                if isinstance(arg_data, dict):
                    text = arg_data.get("text", "")
                    # #2973 — the producer-recorded source offset rides the
                    # payload; ``add_argument`` uses it directly (search is
                    # only the fallback).
                    offset = arg_data.get("text_offset")
                    if isinstance(offset, bool) or not isinstance(offset, int):
                        offset = None
                else:
                    text = str(arg_data)
                    offset = None
                if text:
                    arg_ids.append(add_arg(text, offset=offset))

        # Write belief candidates as belief sets
        add_bs = getattr(state, "add_belief_set", None)
        if callable(add_bs):
            for belief_text in belief_candidates:
                if isinstance(belief_text, str) and belief_text.strip():
                    belief_ids.append(add_bs(target_logic, belief_text))

        return json.dumps(
            {
                "arguments_written": len(arg_ids),
                "argument_ids": arg_ids,
                "beliefs_written": len(belief_ids),
                "belief_ids": belief_ids,
            }
        )
