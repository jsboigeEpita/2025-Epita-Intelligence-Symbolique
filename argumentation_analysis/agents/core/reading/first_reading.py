"""#3395 — the first reading: the document read once, whole, before the lenses.

The v1 panel measured the gap (M1, ``#2841`` and cycle 0 of ``#3374``): on 8 of
10 documents, the same-model zero-shot carries the document's defining move and
no line of the render does — the synthesis never sees the text
(``deep_synthesis_agent`` writes from state artefacts only) and the acts see
only the extracted units, which on a long document cover 5-19 % of it. The
zero-shot reads the whole text in one call; that is where it wins.

This module is that reader, made a PRODUCER instead of an adversary: one call,
on the same model, over the whole text — the zero-shot arm's own read
(``max_chars=0``, #2841 rule 4: the same cut on both arms, R1142) — writing
``state.defining_moves``.

**It supplies moves, not verdicts.** Each move is a kind, a one-line reading
and a VERBATIM quote with its offset. No fallacy, no score, no strategy
judgement: the lenses (taxonomy descent, quality, formal branch) still decide,
and the instruments' findings still carry S2 and S3. A first-reading line is
labelled as such wherever it reaches the reader — it is never presented as a
lens's verdict.

**The quote is checked against the text in memory**, with the one citation rule
the repo already owns (#3389's ``normalised_quote_in``): case, whitespace,
typographic apostrophes and quotation marks are normalised, ``[…]`` reads as an
elision gap, and a span under a word or two is a keyword rather than a
citation. A quote that fails is DROPPED and counted — never kept "because the
model probably copied it". The rule itself is untouched (#3415 ask 4): what a
failed quote may gain is a SECOND chance at being evidence, never a cheaper
pass.

**A failed quote is re-anchored on the document, and never invents its words**
(#3415 ask 4). The paid probe of 2026-11-05 measured the defect this repairs:
on the longest panel document the mechanism survived the rule 3/3 and the
thesis 1/3 — a thesis whose citation failed was lost WITH its reading, under an
anonymous « 1 geste écarté ». So the two slots the question asks for first
(``thesis``, ``mechanism``) do not fall on a failed citation any more:

* the document is searched for the passage carrying the longest run of
  consecutive words the quote and the text share (``anchor_quote_in``), and the
  passage must clear BOTH declared floors (``ANCHOR_MIN_RUN`` words,
  ``ANCHOR_MIN_SHARE`` of the quote's own words). Above them the move keeps its
  reading and takes the DOCUMENT's characters as its quote, flagged
  ``anchor="relocated"`` — the model's words are never printed between « »;
* below them the move keeps its reading with NO quote, flagged
  ``anchor="unanchored"``, and the note prints it without guillemets. The
  reading reaching Act II and Act III is the point of #3395; the citation was
  its ornament.

No second model call: the anchor is a deterministic word scan over the text
already in memory. A local move keeps the pre-#3415 rule — a failed citation
costs it, counted — because the measured loss was the centre of the document,
and widening the rule to twelve local moves would buy noise. And the record
NAMES the slot it lost (``dropped_slots``): a slot that produced nothing says
which one and why, so the next probe reads a fact instead of a count.

**The pillars, not only the thesis** (#3432). Cycle 2 of the panel measured
that the render now STATES the central thesis (9/10 documents) but does not
EXAMINE it: 25 severe M1 items remain, on 7 documents, and the zero-shot names
what the thesis rests on — the two or three passages of evidence or reasoning
that carry it — which no line of the render does. Those passages are usually
far from the thesis one, and the per-argument selection (#3395) prefers the
units overlapping a defining move, so they were rarely read at all. The third
slot names them (``slot="pillar"``, bounded by :func:`pillar_budget`), each with its
own verbatim quote and a kind from the closed vocabulary; being moves, their
spans join ``defining_move_spans`` and the selector examines them first. The
slot points the lenses at the passages that carry the thesis — it does not
judge them, and it does not raise ``MAX_MOVES`` to catch them by volume.

What the thesis LEAVES OUT is not a reading of the text: it belongs to the
historian and strategist personas (#3377), labelled ``model_knowledge``, and
never to this module.

**An editor's note is never the speaker's move** (#4037). A document can carry
bracketed notes — the voice of the editor or the translator, describing the
text — and the panel measured a reading taking most of its material from them
(mechanism of #3741, reached through another producer). The door
(:func:`unit_editorial_span`, the rule the fallacy records already follow,
#3741) files a move whose kept quote lies entirely inside such a note with
``move_author: "editorial"`` and NO slot: it is context about the document,
never the thesis, the mechanism or a pillar. It is counted
(``editorial_moves``) and never dropped in silence; the slot it was offered
for is named in ``dropped_slots``. Readers that ask what the SPEAKER does
read :func:`speaker_moves`; the note prints the marked lines as
« note de l'édition », and the prompt names the brackets as the apparatus's
voice when the document carries one.

**Every occurrence, not the first** (#4037 review). The same words can
stand both in the speech and inside a bracketed note; one position cannot
say who speaks them, and the order of the text would decide. The door reads
ALL occurrences of the quote, through the locator's own accessor
(:func:`reading_window.locate_quote_offsets` — the exact, whitespace-run and
citation-fold passes of ``locate_quote``): at least one occurrence outside
every note ⇒ the speaker said these words, the move stays the speaker's,
keeps its slot, sits at the FIRST occurrence outside the notes, and carries
``quote_also_in_note: true`` on the move plus its count
(``quote_also_in_note_moves``) on the record; every occurrence inside notes
⇒ editorial, as before. Both keys are additive and absent when the case does
not occur, so a record without a repeated quote stays byte-identical. The
note states that count in reader words beside the editorial count.

**Not the historian of #3377.** The historian writes what the model knows about
the situation, labelled ``model_knowledge``. This module writes the text's own
content, labelled ``first_reading``. Two fields, two producers, two labels; a
reader never confuses what the text says with what we know about its period.
"""

from __future__ import annotations

import json
import logging
import math
import re
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Dict, List, Optional, Tuple

from argumentation_analysis.core.reading_window import (
    FIRST_READING_WINDOW,
    STATUS_SELECTED,
    WindowSelection,
    folded_words,
    inventory_budget,
    locate_quote,
    locate_quote_offsets,
    per_argument_unit_budget,
    pillar_budget,
    selected_text_and_selection,
)
from argumentation_analysis.core.fallacy_attribution import (
    EDITORIAL_AUTHOR_LABEL_FR,
    MOVE_AUTHOR_EDITORIAL,
    MOVE_AUTHOR_SPEAKER,
    move_author_of,
)
from argumentation_analysis.core.shared_state import (
    speaker_tag_form,
    speaker_tag_head,
    unit_extent,
)

logger = logging.getLogger("FirstReading")

#: The provenance label of every move this module writes. One constant so the
#: state, the render and the export boundary cannot spell it three ways.
FIRST_READING_BASIS = "first_reading"

#: The closed vocabulary of a move's kind. The model picks a word from it; an
#: unknown word is ``other`` (absence, never a measurement — #3029), so the
#: render can print the same eight words it prints for every other document.
MOVE_KINDS = (
    "thesis",
    "concession",
    "device",
    "claim",
    "audience",
    "threat",
    "dilemma",
    "other",
)

#: How many move LINES the NOTE shows (#3511: render-only). The state may
#: carry more — :func:`inventory_budget` bounds what the reading names — but
#: a reader's first page stays a page: the note shows the slots first, then
#: the moves the examination reached and a lens retained a finding on, then
#: a sample spread over the document, and says « N gestes nommés, M montrés
#: ici » when it truncates. Before #3511 this constant also capped the
#: inventory and the prompt — one number, two meanings: the render bar could
#: not measure the inventory (the panel measured 9-12 named where the
#: zero-shot names 11-18, the module full on 3 of 6 long documents).
MAX_MOVES = 12

#: #3432 — the FLOOR of the pillar budget, the former flat bound. Ask 6(a)
#: scales the bound with the document's length via ``pillar_budget``: a long
#: document can rest on more than three supports, while a short one keeps its
#: prompt and state byte-identical. This is a bound on named supports, not a
#: volume of local moves: ``MAX_MOVES`` stays where it was.
MAX_PILLARS = 3

#: #3480 rework (R1148) — step 2's bound sentence, at the floor. The paid
#: probe (0.086 $) measured the model obeying THIS sentence over the hard
#: rules: with "the two or three passages" still in step 2, it named three
#: pillars on every long document whatever ``At most N`` said. The wrap is
#: part of the value so the rendered floor prompt keeps the template's
#: former bytes exactly; above the floor :func:`pillar_prose` names the
#: computed budget instead.
_PILLAR_PROSE_FLOOR = "the two or three passages the\n   thesis would fall without"


def pillar_prose(max_pillars: int) -> str:
    """The sentence step 2 states the pillar bound in (#3480 rework).

    One producer: the caller fills this from its own
    ``pillar_budget(len(excerpt))`` — the number is never restated here. At
    or below :data:`MAX_PILLARS` the sentence is the flat-three prompt's own
    bytes, so a short document's prompt stays byte-identical; above it the
    sentence NAMES the budget, because a bound the model is not told in the
    sentence it reads does not bind (the measured defect).
    """
    if max_pillars <= MAX_PILLARS:
        return _PILLAR_PROSE_FLOOR
    return (
        "the passages the thesis would fall without, at most\n   "
        f"{max_pillars} on a document of this length"
    )


#: #3415 ask 4 — the two floors a document passage must clear before it can
#: anchor a slot whose quote failed the citation rule. Both are DECLARED here,
#: not tuned per call site, so the record can state what it accepted: a run of
#: this many consecutive words, covering at least this share of the quote's own
#: words. A short overlap is a coincidence of vocabulary (« la réforme » occurs
#: everywhere), and anchoring a thesis on one would be the fuzzy match this
#: repo refuses.
ANCHOR_MIN_RUN = 8
ANCHOR_MIN_SHARE = 0.5

#: French words the model tends to answer with, mapped to the vocabulary. The
#: kind is a hint about the move, not a verdict: a synonym is not an error.
_KIND_SYNONYMS = {
    "thèse": "thesis",
    "these": "thesis",
    "concession": "concession",
    "concession faite": "concession",
    "procédé": "device",
    "procede": "device",
    "procédé central": "device",
    "affirmation": "claim",
    "affirmation principale": "claim",
    "revendication": "claim",
    "public": "audience",
    "appel au public": "audience",
    "menace": "threat",
    "menace implicite": "threat",
    "dilemme": "dilemma",
    "autre": "other",
}

#: The French label of each kind — the NOTE's vocabulary (R1142, #3393: the
#: reader's language). The state keeps the English key of the closed
#: vocabulary (the export boundary and the tests read the key); the note is
#: prose, and the report's prose is French.
_KIND_LABELS_FR = {
    "thesis": "thèse",
    "concession": "concession",
    "device": "procédé",
    "claim": "affirmation",
    "audience": "public",
    "threat": "menace",
    "dilemma": "dilemme",
    "other": "autre",
}

#: The two slots the question asks for first, under the names the NOTE prints
#: (#3415). One table so the move line and the lost-slot line cannot spell the
#: same slot two ways.
_SLOT_LABELS_FR = {
    "thesis": "thèse centrale",
    "mechanism": "mécanisme",
    # #3432 — the passages the thesis rests on. The kind of each pillar stays
    # in the closed vocabulary (the state records it); the NOTE prints the
    # slot, because « affirmation » would read as one more local move beside
    # the ones the document makes elsewhere.
    "pillar": "pilier de la thèse",
}

#: #4037 — why a slot was lost when the document puts its quote inside a
#: bracketed note: the apparatus's voice, never the speaker's move.
SLOT_DROP_EDITORIAL_NOTE = "editorial_note"

#: Why a slot produced nothing, in the reader's language (#3415 ask 4). The
#: state keeps the code; the note prints the phrase.
_SLOT_DROP_LABELS_FR = {
    "not_an_object": "réponse illisible",
    "no_reading": "lecture vide",
    "duplicate": "citation en double",
    SLOT_DROP_EDITORIAL_NOTE: "citation prise dans une note de l'édition",
}

#: The two states a moved anchor can take (#3415 ask 4). One spelling each,
#: in the state, the note and the tests.
ANCHOR_RELOCATED = "relocated"
ANCHOR_UNANCHORED = "unanchored"
#: #3556 — a quote the document DOES carry, but whose passage does not
#: concern the player it was offered for: the anchor exists and is not the
#: player's. Same one-spelling rule.
ANCHOR_UNRELATED = "unrelated"


def _slot_label(slot: str) -> str:
    """The French name of a slot, or ``""`` when the value is not a slot."""
    return _SLOT_LABELS_FR.get(slot, "")


def _move_label(move: Dict[str, Any]) -> str:
    """The note's name for one move: its slot when it has one, else its kind.

    R1142 — the label prints in French (#3393, the reader's vocabulary); the
    English key stays in the state. #3415 — the two slots the question asks
    for first print under their own names, so the writer can point at the
    thesis and the mechanism as such. #4037 — an editorial move (the
    document's apparatus, never the speaker) prints as « note de l'édition »
    whatever its kind says: the kind is a hint about the move, not its owner.
    """
    if is_editorial_move(move):
        return EDITORIAL_AUTHOR_LABEL_FR
    return _slot_label(str(move.get("slot") or "")) or _KIND_LABELS_FR.get(
        str(move.get("kind")), "autre"
    )


FIRST_READING_PROMPT = """You are reading the document below ONCE, whole, before any
specialist sees it. Your job, in this order:

1. Name the document's CENTRAL THESIS — the claim the whole document builds
   toward — and the MECHANISM it argues it by: the device, the proof or the
   chain the document leans on to carry that thesis. On a long document these
   are often stated late, sometimes once, nowhere near the opening; a reader
   who stopped at the first page would miss them. Each of the two comes with
   its own verbatim quote.
2. Name the PILLARS the thesis rests on: {pillar_bound} — the evidence it cites, the premise it leans
   on, the ruling it claims to follow. They are usually FAR from the thesis
   passage, sometimes in another part of the document; that distance is
   exactly why a reader who only looks beside the thesis misses them. Each
   pillar comes with its own verbatim quote and a kind from the closed
   vocabulary.
3. Then EVERY argument the text carries, exhaustively: wherever it sits in
   the document — opening, middle or end, beside the thesis or far from it —
   name it. Each argument comes with ONE verbatim anchor in the text's own
   language, of 8 to 40 words, copied from the document: the anchor is where
   the argument lives, and an argument whose anchor you cannot quote verbatim
   is omitted rather than guessed.

4. Separately, identify at most three concrete details in the document that
   bear on its central thesis: a number, count, qualification, gap between
   cause and remedy, or an admission. For each, explain briefly how it bears
   on the thesis and choose exactly one relation: supports, weakens, does not
   bear, cannot tell. Quote the document verbatim. Do not claim the thesis is
   false; these are observations about its own evidence, not lens verdicts.

Hard rules:
- One call, one pass. Say what the text DOES, not what it should have done.
- No verdict. Never say whether a move is a fallacy, valid, good or bad: the
  instruments decide that afterwards, and your line must not read as their
  verdict.
- Every entry carries a VERBATIM quote copied from the document, character for
  character: no translation, no paraphrase, no ellipsis, no two passages
  joined. A quote the document does not carry is discarded by the pipeline.
- Do not date, place or situate the document in history. Another reader does
  that.
- At most {max_moves} entries in total, thesis, mechanism and pillars
  included. Fewer is a valid answer; an entry you cannot fill with a verbatim
  quote from the document is omitted, and an empty list of other moves is
  valid.
- At most {max_pillars} pillars, and only those the thesis genuinely rests on:
  a pillar is not a restatement of the thesis and not a local remark.

Answer in French, with ONLY this JSON — no fences, no commentary:
{{"thesis": {{"reading": "one sentence naming the central thesis",
             "quote": "a verbatim span of the document"}},
 "mechanism": {{"reading": "one sentence naming the mechanism that carries it",
                "quote": "a verbatim span of the document"}},
 "pillars": [{{"kind": "claim|concession|device|audience|threat|dilemma|other",
              "reading": "one sentence naming what the thesis rests on",
              "quote": "a verbatim span of the document, usually far from the thesis"}}],
 "thesis_evidence": [{{"reading": "how this detail bears on the thesis",
                      "relation": "supports|weakens|does not bear|cannot tell",
                      "quote": "a verbatim span of the document"}}],
 "moves": [{{"kind": "concession|device|claim|audience|threat|dilemma|other",
             "reading": "one sentence naming the move",
             "quote": "a verbatim span of the document, 8 to 40 words — the argument's anchor"}}]}}

Document:
{excerpt}
"""

#: #4037 — the anchor the editorial paragraph is inserted BEFORE, in the
#: template itself: the hard-rules block follows step 3 and precedes the
#: document text. A document without an editorial note never reaches it, so
#: its prompt stays byte-identical (recorded cassettes included).
_HARD_RULES_ANCHOR = "Hard rules:\n"

#: #4037 — added ONLY when the document carries a bracketed note of the
#: length :func:`editorial_span_for` recognises. The prompt is English; the
#: answers stay French. Says what the brackets are (the editor's or the
#: translator's voice), what they are for (context about the document), and
#: which entries must stay outside them (the thesis, the mechanism, the
#: pillars and the moves).
EDITORIAL_PROMPT_PARAGRAPH = """Editorial brackets: the passages the document sets between square brackets
are the voice of the editor or the translator, not of the speaker. Read them
as context about the document — what it is, how it reached us — and never
quote them. The thesis, the mechanism, the pillars and the moves quote the
speaker's own passages, outside every bracket, even where the brackets hold
most of the text; fewer entries is a valid answer."""


@dataclass
class DefiningMove:
    """One move the first reading named, with the text's own words for it.

    ``slot`` marks the entries the question asks for FIRST (#3415, #3432): the
    central thesis (``"thesis"``), the mechanism that carries it
    (``"mechanism"``) and each passage the thesis rests on (``"pillar"``,
    repeated up to :func:`pillar_budget`). Empty for a local move — the record
    carries the key
    only when there is a slot to state (honest absence, so a slot-less
    record stays byte-identical to a pre-#3415 one).

    ``anchor`` states how the quote relates to the document (#3415 ask 4), and
    is EMPTY when the quote passed the citation rule as given — the ordinary
    case, and the one a control record must keep byte-identical:

    * ``"relocated"`` — the model's quote failed the rule; the document
      carries a passage that clears the anchor floors, and ``quote``/``offset``
      are that passage, in the document's own characters;
    * ``"unanchored"`` — the model's quote failed and nothing in the document
      carried enough of it: the reading is kept, ``quote`` is empty and
      ``offset`` is ``None``, and the render prints no guillemets. The model's
      words are never presented as the document's.

    ``move_author`` (#4037) states the record's author in the closed vocabulary
    of :mod:`argumentation_analysis.core.fallacy_attribution` — ``"editorial"``
    when the kept quote lies entirely inside a bracketed note of the document
    (the editor's or translator's voice, never the speaker's), and EMPTY for
    every other move (the key is absent from the record, so a pre-#4037
    record stays byte-identical). An editorial move holds no ``slot``.

    ``quote_also_in_note`` (#4037 review) is the MIXED case: the quote occurs
    at least once outside every note AND at least once inside a bracketed
    note. The move is the speaker's (``offset`` is the first occurrence
    OUTSIDE the notes, the slot is kept) and the flag says the editor's note
    repeats the same words — the reader is told the words are not the
    speaker's alone. Only ``True`` is ever written; the key is absent when
    the case does not occur, so a record without one stays byte-identical.
    """

    kind: str
    reading: str
    quote: str
    offset: Optional[int] = None
    basis: str = FIRST_READING_BASIS
    slot: str = ""
    anchor: str = ""
    move_author: str = ""
    quote_also_in_note: bool = False

    def to_dict(self) -> Dict[str, Any]:
        payload = {
            "kind": self.kind,
            "reading": self.reading,
            "quote": self.quote,
            "offset": self.offset,
            "basis": self.basis,
        }
        if self.slot:
            payload["slot"] = self.slot
        if self.anchor:
            payload["anchor"] = self.anchor
        if self.move_author:
            payload["move_author"] = self.move_author
        if self.quote_also_in_note:
            payload["quote_also_in_note"] = True
        return payload

    def span(self) -> Optional[Tuple[int, int]]:
        """``(start, end)`` in the document, or ``None`` when unpositioned."""
        if self.offset is None:
            return None
        return (self.offset, self.offset + len(self.quote))


@dataclass
class FirstReading:
    """The first reading, ready for the state.

    ``status`` is discriminated on purpose (#3096): an LLM failure must never
    read as "completed, nothing found". ``dropped_quotes`` counts the moves
    whose quote the document does not carry — the number the render can state,
    because a silently discarded move is the defect this module repairs.
    ``malformed_moves`` (#3415) counts the answer objects the document-level
    JSON parse could not read but the per-object salvage could not keep either:
    one bad character must cost its own move, never the whole reading.

    ``dropped_slots`` (#3415 ask 4) NAMES the slot a reading lost, and why:
    ``[{"slot": "thesis", "reason": "no_reading"}]``. ``dropped_quotes`` alone
    could say only « 1 geste écarté » — the paid probe read that count and
    could not tell the central thesis from a local claim, which is how a
    thesis lost to a failed citation stayed invisible. A slot whose citation
    fails is no longer dropped (it is kept, anchored or not); this list is
    therefore the slots that produced NOTHING at all.
    """

    moves: List[DefiningMove] = field(default_factory=list)
    thesis_evidence: List[Dict[str, str]] = field(default_factory=list)
    thesis_evidence_dropped_quotes: int = 0
    dropped_quotes: int = 0
    malformed_moves: int = 0
    dropped_slots: List[Dict[str, str]] = field(default_factory=list)
    status: str = "no_llm"
    error: str = ""
    read_scope: Dict[str, Any] = field(default_factory=dict)
    #: #3658 item 36d — the reading's own call stopped on ``length`` (it spent
    #: its cap mid-answer). The complete objects written before the cut are
    #: kept (the salvage reads the unclosed outer object), so the status stays
    #: ``ok`` — a cut reply is model output, recorded, never raised — but the
    #: record NAMES the cut so the panel can see what a capped reading kept.
    degraded: bool = False
    degraded_reason: str = ""
    #: #4037 — how many kept moves the document puts entirely inside a
    #: bracketed editorial note (``move_author="editorial"``, no slot). An
    #: additive key, present only when at least one was marked, so a record
    #: without one stays byte-identical. Counted, never dropped in silence.
    editorial_moves: int = 0
    #: #4037 review — how many kept speaker moves carry
    #: ``quote_also_in_note: true`` (words the speech says AND a bracketed
    #: note repeats). Present only when at least one exists, so a record
    #: without the mixed case stays byte-identical.
    quote_also_in_note_moves: int = 0

    def to_state(self) -> Dict[str, Any]:
        payload = {
            "moves": [move.to_dict() for move in self.moves],
            "dropped_quotes": self.dropped_quotes,
            "status": self.status,
            "read_scope": dict(self.read_scope),
            "basis": FIRST_READING_BASIS,
        }
        if self.thesis_evidence:
            payload["thesis_evidence"] = [dict(entry) for entry in self.thesis_evidence]
        if self.thesis_evidence_dropped_quotes:
            payload["thesis_evidence_dropped_quotes"] = (
                self.thesis_evidence_dropped_quotes
            )
        if self.malformed_moves:
            payload["malformed_moves"] = self.malformed_moves
        if self.dropped_slots:
            payload["dropped_slots"] = [dict(entry) for entry in self.dropped_slots]
        if self.editorial_moves:
            payload["editorial_moves"] = self.editorial_moves
        if self.quote_also_in_note_moves:
            payload["quote_also_in_note_moves"] = self.quote_also_in_note_moves
        # #3395 — ``error`` only when there IS one: the writers' shared guard
        # treats the presence of the key as a failed invoke (the #3377
        # convention), so an empty string here would make every successful
        # reading look like an error and be dropped silently.
        if self.error:
            payload["error"] = self.error
        if self.degraded:
            payload["degraded"] = True
            payload["degraded_reason"] = self.degraded_reason
        return payload


def _cut_degraded_reason(cap: Optional[int] = None, kept_nothing: bool = False) -> str:
    """The reason a length-stopped reading records (#3658 items 36d and 41c).

    Names the length stop AND the cap the reading spent, so a reader can tell
    an 8 192 stop from a 4 096 one without re-deriving it. The signal is the
    reading's OWN call's finish reason, never an inference from the count.
    ``kept_nothing`` (#3658 item 41c) is the other measured outcome: the cap
    was spent before one complete object was written, so the salvage kept
    NOTHING — the wording must not claim kept objects (doc_J i1207 read as a
    bare ``parse_error`` with no mention of the cut).
    """
    cap_text = f" (cap {cap})" if cap else ""
    if kept_nothing:
        return (
            f"the reading's call stopped on finish_reason=length{cap_text}: the "
            "answer was cut mid-object and no complete object survived the cut "
            "— nothing was kept"
        )
    return (
        f"the reading's call stopped on finish_reason=length{cap_text}: the "
        "answer was cut mid-object; the complete objects written before the "
        "cut were kept, the rest of the answer was never produced"
    )


def move_kind(value: Any) -> str:
    """The closed-vocabulary kind of a move, ``other`` when unknown.

    A kind is how the report names the move ("the concession", "the central
    device"), so it must be one of eight words the render knows how to print.
    An unrecognised answer — including a French synonym the model reached for —
    reads as ``other``: absence is stated, never passed through as a made-up
    vocabulary word (#3029).
    """
    if not isinstance(value, str):
        return "other"
    candidate = value.strip().lower()
    if candidate in MOVE_KINDS:
        return candidate
    return _KIND_SYNONYMS.get(candidate, "other")


def _parse_json_object(content: str) -> Any:
    """The model's JSON, fenced or not."""
    text = (content or "").strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[-1].rsplit("```", 1)[0].strip()
    return json.loads(text) if text else {}


def _key_before(text: str, start: int) -> Optional[str]:
    """The object key naming the span that starts at ``start``, if any.

    ``"thesis": {`` names the span; an array element (``[`` or ``,`` before
    it) does not, and answers ``None``. Only plain names read as keys — the
    answer's own vocabulary — so a quote's tail never passes for one.

    #3415 rework (R1144, CI) — the scan reads the buffer IN PLACE. It used to
    take ``text[:start]``, which the #2850 census rightly reads as a head
    slice: a coverage-ish window over the answer, and a full-answer copy for
    every recovered object. Nothing needs the copy — the only thing the scan
    wants is what lies before ``start``, and it can walk there.
    """

    def _before_whitespace(index: int) -> int:
        while index >= 0 and text[index] in " \t\r\n":
            index -= 1
        return index

    colon = _before_whitespace(start - 1)
    if colon < 0 or text[colon] != ":":
        return None
    end = _before_whitespace(colon - 1)
    if end < 0 or text[end] != '"':
        return None
    i = end - 1
    while i >= 0:
        if text[i] == '"' and (i == 0 or text[i - 1] != "\\"):
            key = text[i + 1 : end]
            return key if key and all(c.isalnum() or c in "_-" for c in key) else None
        i -= 1
    return None


def _balanced_object_spans(text: str) -> List[Tuple[Optional[str], str]]:
    """The outermost balanced ``{...}`` spans of ``text``, string-aware, each
    with the key that names it (``None`` for an array element).

    #3415 rework (R1144): a bare span lost the key that said WHICH object it
    was — the salvage re-scans a failed wrapper's inside, and without the key
    it could no longer tell the thesis from the mechanism: both came back as
    anonymous moves, and the note printed « autre : » instead of their names.
    """
    spans: List[Tuple[Optional[str], str]] = []
    depth = 0
    start = -1
    in_string = False
    escape = False
    for i, ch in enumerate(text):
        if escape:
            escape = False
            continue
        if ch == "\\":
            escape = True
            continue
        if ch == '"':
            in_string = not in_string
            continue
        if in_string:
            continue
        if ch == "{":
            if depth == 0:
                start = i
            depth += 1
        elif ch == "}" and depth:
            depth -= 1
            if depth == 0 and start >= 0:
                spans.append((_key_before(text, start), text[start : i + 1]))
                start = -1
    return spans


def _salvage_objects(
    text: str,
) -> Tuple[List[Tuple[Optional[str], Dict[str, Any]]], int]:
    """Parse every balanced object on its own; count what nothing could read.

    #3415 ask 2 — cycle 1 measured the failure class: one bad character (a
    stray ``','``) made the document-level ``json.loads`` reject the whole
    answer and cost every move. Salvage is per-object: an outer span that
    fails is re-scanned INSIDE (the wrapper is structure, not a move — it
    counts only when it swallowed nothing readable), and a leaf span that
    fails is one lost move. Each readable object keeps the key it was found
    under (R1144), so the splice can route a slot back to its name.

    #3658 item 36d — a CUT answer (the reading spent its cap mid-object) never
    closes its outer ``{``, so the balanced scan above yields nothing and the
    inside is never re-scanned: the thesis, the mechanism and every complete
    move written before the cut were lost, and only ``pillars`` came back via
    its own key. When the outer object never closes, re-scan its INTERIOR so
    the complete objects written before the cut are recovered with their keys.
    """
    spans = _balanced_object_spans(text)
    if not spans:
        interior = _unclosed_outer_interior(text)
        if interior is not None:
            inner, inner_bad = _salvage_objects(interior)
            return inner, inner_bad
    objects: List[Tuple[Optional[str], Dict[str, Any]]] = []
    malformed = 0
    for key, span in spans:
        try:
            obj = json.loads(span)
        except json.JSONDecodeError:
            inner, inner_bad = _salvage_objects(span[1:-1])
            objects.extend(inner)
            malformed += inner_bad if inner else 1
        else:
            if isinstance(obj, dict):
                objects.append((key, obj))
            else:
                malformed += 1
    return objects, malformed


def _unclosed_outer_interior(text: str) -> Optional[str]:
    """The inside of an outer ``{`` that never closes, or ``None``.

    #3658 item 36d — a reply cut at its cap stops mid-object: the first ``{``
    opens and no matching ``}`` ever comes, so ``_balanced_object_spans``
    yields no span at all. This returns the text AFTER that unclosed brace
    (string-aware, so a ``{`` inside a quote does not count), letting the
    salvage re-scan the complete objects written before the cut. ``None``
    when every opened object closes (the ordinary malformed case, already
    handled by the per-object path).
    """
    depth = 0
    first_open = -1
    in_string = False
    escape = False
    for i, ch in enumerate(text):
        if escape:
            escape = False
            continue
        if ch == "\\":
            escape = True
            continue
        if ch == '"':
            in_string = not in_string
            continue
        if in_string:
            continue
        if ch == "{":
            if depth == 0 and first_open < 0:
                first_open = i
            depth += 1
        elif ch == "}" and depth:
            depth -= 1
    if depth > 0 and first_open >= 0:
        return text[first_open + 1 :]
    return None


def _array_span(text: str, key: str) -> Optional[Tuple[int, int]]:
    """``(start, end)`` of the top-level array named ``key``, string-aware.

    #3432 — the salvage could route back a slot that is an OBJECT (``thesis``,
    ``mechanism``), because ``_key_before`` names a ``{`` preceded by
    ``"key":``. An array's elements are preceded by ``[`` or ``,`` and carry
    no name at all: inside a failed wrapper, every pillar came back anonymous
    and was spliced as one more local move. This scan gives the array its own
    address, so its elements can be recovered with their slot.
    """
    needle = f'"{key}"'
    at = text.find(needle)
    while at != -1:
        i = at + len(needle)
        while i < len(text) and text[i] in " \t\r\n":
            i += 1
        if i < len(text) and text[i] == ":":
            i += 1
            while i < len(text) and text[i] in " \t\r\n":
                i += 1
            if i < len(text) and text[i] == "[":
                depth = 0
                in_string = False
                escape = False
                for j in range(i, len(text)):
                    ch = text[j]
                    if escape:
                        escape = False
                        continue
                    if ch == "\\":
                        escape = True
                        continue
                    if ch == '"':
                        in_string = not in_string
                        continue
                    if in_string:
                        continue
                    if ch == "[":
                        depth += 1
                    elif ch == "]":
                        depth -= 1
                        if depth == 0:
                            return (i, j + 1)
                return None
        at = text.find(needle, at + len(needle))
    return None


def _array_open_interior(text: str, key: str) -> Optional[str]:
    """The inside of an array named ``key`` that opens but never closes (#3658
    item 36d), or ``None`` when the array is absent or closed.

    A reply cut inside ``pillars`` leaves ``"pillars": [ {…}, {…`` with no
    closing ``]``: ``_array_span`` returns None, and the complete elements
    written before the cut were lost. This returns the text after the opening
    ``[`` so the salvage can read those complete elements. String-aware: a
    ``[`` inside a quote does not count.
    """
    needle = f'"{key}"'
    at = text.find(needle)
    while at != -1:
        i = at + len(needle)
        while i < len(text) and text[i] in " \t\r\n":
            i += 1
        if i < len(text) and text[i] == ":":
            i += 1
            while i < len(text) and text[i] in " \t\r\n":
                i += 1
            if i < len(text) and text[i] == "[":
                depth = 0
                in_string = False
                escape = False
                for j in range(i, len(text)):
                    ch = text[j]
                    if escape:
                        escape = False
                        continue
                    if ch == "\\":
                        escape = True
                        continue
                    if ch == '"':
                        in_string = not in_string
                        continue
                    if in_string:
                        continue
                    if ch == "[":
                        depth += 1
                    elif ch == "]":
                        depth -= 1
                        if depth == 0:
                            return None  # closed: _array_span owns this case
                # opened, never closed: the interior runs to the reply's end
                return text[i + 1 :]
        at = text.find(needle, at + len(needle))
    return None


def _salvage_array(text: str, key: str) -> Tuple[List[Any], int]:
    """Every readable element of the array named ``key``, and what was lost.

    Same principle as ``_salvage_objects``: one unreadable element costs that
    element, never the array.

    #3658 item 36d — a reply cut INSIDE the array never closes it, so
    ``_array_span`` returns None and every complete element written before the
    cut was lost. When the array is open but unclosed, salvage its interior up
    to the end of the reply: the complete elements before the cut are kept.
    """
    span = _array_span(text, key)
    inner: Optional[str]
    if span is not None:
        inner = text[span[0] + 1 : span[1] - 1]
    else:
        inner = _array_open_interior(text, key)
        if inner is None:
            return [], 0
    values: List[Any] = []
    malformed = 0
    for _name, element in _balanced_object_spans(inner):
        try:
            value = json.loads(element)
        except json.JSONDecodeError:
            malformed += 1
            continue
        if isinstance(value, dict):
            values.append(value)
        else:
            malformed += 1
    return values, malformed


def _parse_answer(content: str, max_pillars: int) -> Tuple[Dict[str, Any], int]:
    """The answer dict and the count of objects no path could read.

    ``max_pillars`` is the bound already stated in this call's prompt: the
    salvage must not silently restore the old flat-three bound on a long text.

    Clean parse first; on a document-level ``JSONDecodeError`` the salvage
    path keeps every object that reads on its own, splices a wrapper's
    ``moves`` list and slots back in, and counts the rest — so a malformed
    answer costs its own objects, never the reading.
    """
    text = (content or "").strip()
    try:
        parsed = _parse_json_object(text)
    except json.JSONDecodeError:
        objects, malformed = _salvage_objects(text)
        spliced: Dict[str, Any] = {}
        extra_moves: List[Any] = []
        # #3432 — the pillars array is recovered by its own address, before
        # the object splice. Its elements are anonymous to ``_key_before``
        # (« ``[`` or ``,`` before it »), so without this they were spliced as
        # local moves and the slot they name was lost with the malformed
        # sibling that cost the wrapper its parse.
        recovered_pillars, pillar_bad = _salvage_array(text, "pillars")
        malformed += pillar_bad
        if recovered_pillars:
            spliced["pillars"] = recovered_pillars[:max_pillars]
        recovered_evidence, evidence_bad = _salvage_array(text, "thesis_evidence")
        malformed += evidence_bad
        if recovered_evidence:
            spliced["thesis_evidence"] = recovered_evidence[:3]
        for key, obj in objects:
            if any(obj == entry for entry in recovered_evidence):
                continue
            # R1144 — the key that named a slot object is how salvage knows
            # it is the thesis or the mechanism, never a local move. Without
            # it the recovered object came back anonymous ("autre"), losing
            # the very thing the question had asked for first.
            if key in ("thesis", "mechanism"):
                if key not in spliced:
                    spliced[key] = obj
                continue
            if isinstance(obj.get("moves"), list):
                extra_moves.extend(obj["moves"])
                for slot in ("thesis", "mechanism"):
                    if isinstance(obj.get(slot), dict) and slot not in spliced:
                        spliced[slot] = obj[slot]
                # #3432 — the pillars are a LIST under their own key, so the
                # pre-#3432 salvage could not route them back to their slot:
                # one bad character elsewhere and every pillar arrived as an
                # anonymous local move. Same principle as the two dict slots.
                if isinstance(obj.get("pillars"), list) and "pillars" not in spliced:
                    spliced["pillars"] = obj["pillars"]
            elif "kind" in obj or ("reading" in obj and "quote" in obj):
                # A pillar already recovered from its array must not come
                # back a second time as a local move (#3432).
                if recovered_pillars and any(obj == p for p in recovered_pillars):
                    continue
                extra_moves.append(obj)
        if extra_moves:
            spliced["moves"] = extra_moves
        return spliced, malformed
    return parsed if isinstance(parsed, dict) else {}, 0


def build_first_reading_prompt(excerpt: str) -> str:
    """The one prompt of the first reading, with its length-aware bounds.

    #3480 rework (R1148) — the pillar bound is computed ONCE and reaches the
    prompt twice, as the number of the hard rule and as the sentence of step
    2 (:func:`pillar_prose`): the model obeyed the sentence, never the rule,
    so both must name the same figure from this single call.

    #3511 — the total bound is the INVENTORY budget (:func:`inventory_budget`),
    computed from the same excerpt: a bound the model is not told does not
    bind (the #3480 lesson, at the inventory's scale). It is never the render
    cap — ``MAX_MOVES`` says what the NOTE shows, not what the reading may
    name.
    """
    bound = pillar_budget(len(excerpt))
    template = FIRST_READING_PROMPT
    if document_has_editorial_note(excerpt):
        # #4037 — the paragraph rides BEFORE the template's hard-rules block,
        # inserted on the template itself (never on the formatted prompt, whose
        # document text could carry the anchor's words). A document without a
        # bracketed note keeps the template's bytes untouched.
        head, anchor, tail = template.partition(_HARD_RULES_ANCHOR)
        if not anchor:  # pragma: no cover - pinned by the witness
            raise RuntimeError(
                "FIRST_READING_PROMPT lost its hard-rules anchor "
                f"({_HARD_RULES_ANCHOR!r}); the editorial paragraph has no place"
            )
        template = f"{head}{EDITORIAL_PROMPT_PARAGRAPH}\n\n{anchor}{tail}"
    return template.format(
        max_moves=inventory_budget(len(excerpt)),
        max_pillars=bound,
        pillar_bound=pillar_prose(bound),
        excerpt=excerpt,
    )


async def build_first_reading(
    state: Any,
    llm_callable: Optional[Callable[[str], Awaitable[str]]] = None,
) -> FirstReading:
    """Read ``state.raw_text`` once and write ``state.defining_moves``.

    The text is read WHOLE — no cut, the zero-shot arm's own read (#2841
    rule 4, R1142): a 30 000 bound left the four longest panel documents
    (47 644 to 179 139 characters) partially unread, exactly where M1 is
    worst. ``FIRST_READING_WINDOW = 0`` means the window is the document;
    a bounded value keeps the shared #1737 selector's windowed path for
    non-panel use. The selection is recorded on the state like every other
    read, so the scope is a measured claim, and a text past the model's
    context fails loud (``llm_error``) rather than reading a window the
    comparison cannot use.

    Quotes are verified against ``state.raw_text`` — the text IN MEMORY, not
    the window — so a quote found outside the read window still verifies; only
    its offset is then unknown. No LLM → status ``no_llm`` and an empty read,
    never a fabricated one.
    """
    raw_text = getattr(state, "raw_text", "") or ""
    if not raw_text.strip():
        result = FirstReading(status="empty_input")
        return result

    # Resolved before the slice: ``next()`` falls back for a state that cannot
    # record, and the value is what the payload states about its own scope.
    # It is the STATE (the shared selector's own ``state`` argument), not a
    # callable: the no-cut branch below once called it as one, and every
    # spectacular run of cycle 1 failed on « 'UnifiedAnalysisState' object is
    # not callable » (R1143) — the witnesses used a bare namespace that never
    # reached that call.
    recording_state = state if hasattr(state, "record_reading_window") else None
    if FIRST_READING_WINDOW > 0:
        excerpt, selection = selected_text_and_selection(
            raw_text, FIRST_READING_WINDOW, "first_reading", recording_state
        )
    else:
        # R1142 — no cut: the zero-shot arm's own read (#2841 rule 4, the
        # same cut on both arms). The window IS the document, offset 0 by
        # construction — no head selection applies, because there is no
        # "where" to decide when everything is read. Recorded like every
        # other read so the scope stays a measured claim.
        selection = WindowSelection(0, len(raw_text), STATUS_SELECTED)
        excerpt = raw_text
        if recording_state is not None:
            recording_state.record_reading_window("first_reading", selection)

    result = FirstReading(
        read_scope={
            "offset": selection.offset,
            "window": selection.window,
            "status": selection.status,
            "text_length": len(raw_text),
            # The whole document was read iff the window covers it: the acts
            # print this, so "read once, whole" is a measured claim.
            "whole_document": selection.offset == 0
            and len(raw_text) <= selection.window,
        }
    )
    if llm_callable is None:
        logger.debug("FirstReading: no LLM callable; returning an empty read.")
        return result

    try:
        max_pillars = pillar_budget(len(excerpt))
        # #3511 — the inventory bound the PROMPT stated is the bound the
        # parse enforces: what the model was told it may name is what the
        # state may carry. The render cap (``MAX_MOVES``) never truncates
        # the record — the note chooses what it shows, and says so.
        max_inventory = inventory_budget(len(excerpt))
        content = await llm_callable(build_first_reading_prompt(excerpt))
        # #3658 item 36d — the cut signal is the reading's OWN call's finish
        # reason, never an inference from the token count. The production
        # persona callable records it from the SDK envelope; a plain callable
        # (a test double) exposes it as ``last_finish_reason``.
        finish_reason = getattr(llm_callable, "last_finish_reason", None)
        cut_cap = getattr(llm_callable, "last_max_tokens", None)
        parsed, malformed = _parse_answer(content or "", max_pillars)
        raw_moves = parsed.get("moves")
        if not isinstance(raw_moves, list):
            raw_moves = None
        _pillars = parsed.get("pillars")
        has_slot = (
            isinstance(parsed.get("thesis"), dict)
            or isinstance(parsed.get("mechanism"), dict)
            or (isinstance(_pillars, list) and bool(_pillars))
        )
        if (
            raw_moves is None
            and not has_slot
            and not isinstance(parsed.get("thesis_evidence"), list)
        ):
            # Nothing readable: a clean answer with no entry at all, or a
            # malformed one the salvage could not save anything from. The
            # malformed count says which of the two it was.
            result.status = "parse_error"
            result.error = (
                f"no readable entry in the answer ({malformed} unreadable object(s))"
                if malformed
                else "no 'moves' list in the answer"
            )
            result.malformed_moves = malformed
            # #3658 item 41c — a cut that kept NOTHING still names the cut: the
            # measured doc_J run (i1207) spent its whole cap before one
            # readable object and the record said only "parse_error", so the
            # panel could not tell an empty answer from a cut one.
            if finish_reason == "length":
                result.degraded = True
                result.degraded_reason = _cut_degraded_reason(
                    cap=cut_cap, kept_nothing=True
                )
            return result

        evidence = parsed.get("thesis_evidence")
        if isinstance(evidence, list):
            for entry in evidence[:3]:
                if not isinstance(entry, dict):
                    continue
                reading = entry.get("reading")
                relation = entry.get("relation")
                quote = entry.get("quote")
                if not isinstance(quote, str) or not quote_occurs_in(raw_text, quote):
                    result.thesis_evidence_dropped_quotes += 1
                    continue
                if (
                    not isinstance(reading, str)
                    or not reading.strip()
                    or relation
                    not in ("supports", "weakens", "does not bear", "cannot tell")
                ):
                    continue
                result.thesis_evidence.append(
                    {
                        "reading": reading.strip(),
                        "relation": relation,
                        "quote": quote.strip(),
                    }
                )

        moves: List[DefiningMove] = []
        dropped = 0

        def _file(
            kept_kind: str,
            kept_reading: str,
            kept_quote: str,
            kept_slot: str,
            kept_anchor: str,
        ) -> None:
            """One kept entry, through the editorial door (#4037).

            The door reads EVERY occurrence of the quote the document carries
            (:func:`quote_placement`, on the locator's own three passes —
            #4037 review), never the first position alone: the same words can
            stand in the speech and inside a bracketed note, and the order of
            the text must not decide whose they are. A quote the document
            puts ENTIRELY inside bracketed notes — the same test the fallacy
            records' door reads (``unit_editorial_span``, #3741) — is the
            editor's or translator's voice, not the speaker's: the move is
            kept with ``move_author="editorial"`` and NO slot, counted
            (``editorial_moves``), never dropped in silence, and a slot it was
            offered for is NAMED in ``dropped_slots`` with its reason.

            At least one occurrence outside every note ⇒ the speaker said
            these words: the move keeps its slot, sits at the FIRST occurrence
            OUTSIDE the notes, and — when a note repeats the same words too
            (the mixed case) — carries ``quote_also_in_note=True`` on the move
            and is counted (``quote_also_in_note_moves``) on the record. No
            occurrence at all ⇒ the quote is not positioned (``offset=None``,
            unmeasured is not marked): the move keeps its ordinary shape.
            """
            placed = quote_placement(raw_text, kept_quote)
            if placed is not None and placed["placement"] == MOVE_AUTHOR_EDITORIAL:
                result.editorial_moves += 1
                if kept_slot:
                    result.dropped_slots.append(
                        {
                            "slot": kept_slot,
                            "reason": SLOT_DROP_EDITORIAL_NOTE,
                        }
                    )
                moves.append(
                    DefiningMove(
                        kind=kept_kind,
                        reading=kept_reading,
                        quote=kept_quote,
                        offset=placed["offset"],
                        move_author=MOVE_AUTHOR_EDITORIAL,
                    )
                )
                return
            also_in_note = bool(placed is not None and placed["also_in_note"])
            if also_in_note:
                result.quote_also_in_note_moves += 1
            moves.append(
                DefiningMove(
                    kind=kept_kind,
                    reading=kept_reading,
                    quote=kept_quote,
                    offset=placed["offset"] if placed is not None else None,
                    slot=kept_slot,
                    anchor=kept_anchor,
                    quote_also_in_note=also_in_note,
                )
            )

        def _keep(entry: Any, kind: str, slot: str) -> None:
            """One entry, through the citation rule — then, for a slot only,
            through the anchor (#3415 ask 4), and every kept quote through the
            editorial door (#4037, ``_file``).

            A local move keeps the pre-#3415 rule: a quote the document does
            not carry is counted and dropped. The two slots the question asks
            for FIRST are what the panel measures, and a thesis that falls on
            its citation takes its reading with it — so a failed citation
            sends them to ``anchor_quote_in``: a document passage that clears
            the floors re-anchors the move on the DOCUMENT's words, and one
            that does not leaves the move with its reading and no quote at all.
            In neither case do the model's words reach a guillemet."""
            nonlocal dropped
            if not isinstance(entry, dict):
                if slot:
                    result.dropped_slots.append(
                        {"slot": slot, "reason": "not_an_object"}
                    )
                else:
                    dropped += 1
                return
            reading = str(entry.get("reading", "") or "").strip()
            quote = str(entry.get("quote", "") or "").strip()
            if not reading:
                # A slot with no reading has nothing to record: it is NAMED
                # (#3415 ask 4), where the counter alone could not say which.
                if slot:
                    result.dropped_slots.append({"slot": slot, "reason": "no_reading"})
                else:
                    dropped += 1
                return
            if quote and quote_occurs_in(raw_text, quote):
                _file(kind, reading, quote, slot, "")
                return
            if slot:
                anchored = anchor_quote_in(raw_text, quote) if quote else None
                if anchored is not None:
                    passage = anchored[0]
                    logger.info(
                        "FirstReading: slot %s re-anchored on a document passage",
                        slot,
                    )
                    _file(kind, reading, passage, slot, ANCHOR_RELOCATED)
                    return
                logger.info(
                    "FirstReading: slot %s kept unanchored (no document passage)", slot
                )
                moves.append(
                    DefiningMove(
                        kind=kind,
                        reading=reading,
                        quote="",
                        offset=None,
                        slot=slot,
                        anchor=ANCHOR_UNANCHORED,
                    )
                )
                return
            # The one citation rule (#3389). Counted, never kept.
            dropped += 1
            logger.info("FirstReading: dropped an entry whose quote is absent")

        # #3415 ask 1 — the two entries the question asks for FIRST: the
        # central thesis and the mechanism that carries it. The kinds stay in
        # the closed vocabulary (thesis / device); the slot marks what each
        # is, and both are kept ahead of the local moves whatever their
        # position in the document (a late mechanism is the measured case).
        _keep(parsed.get("thesis"), "thesis", "thesis")
        _keep(parsed.get("mechanism"), "device", "mechanism")
        # #3432 — the pillars the thesis rests on, kept AHEAD of the local
        # moves whatever their position in the document. The panel measured
        # them far from the thesis passage (the zero-shot finds them, the
        # per-argument selection does not), and the selection prefers the
        # units a recorded move overlaps (``defining_move_spans``): kept at
        # their document order, a pillar would lose its place to a local
        # claim that happens to sit beside the thesis. Bounded by
        # ``pillar_budget(len(excerpt))``, the SAME bound stated to the model;
        # ``MAX_MOVES`` never moves.
        pillars = parsed.get("pillars")
        if isinstance(pillars, list):
            for raw in pillars[:max_pillars]:
                pillar_kind = (
                    move_kind(raw.get("kind")) if isinstance(raw, dict) else "other"
                )
                if pillar_kind == "other":
                    # A pillar without a kind from the closed vocabulary is
                    # still a claim the thesis rests on — the kind is a hint,
                    # not a verdict, and refusing it would lose the passage.
                    pillar_kind = "claim"
                _keep(raw, pillar_kind, "pillar")
                if len(moves) >= max_inventory:
                    break
        for raw in raw_moves or []:
            if not isinstance(raw, dict):
                continue
            _keep(raw, move_kind(raw.get("kind")), "")
            if len(moves) >= max_inventory:
                break

        # A move the model repeated (same quote) is one move: the reading is
        # kept once, in its first position, and the duplicate is counted as
        # dropped like any other unreadable answer. An UNANCHORED slot has no
        # quote to compare (#3415 ask 4), so it keys on its own slot and
        # reading — keying on the empty string collapsed every unanchored move
        # into the first one.
        unique: List[DefiningMove] = []
        seen = set()
        for move in moves:
            key = move.quote or f"#{move.slot}:{move.reading}"
            if key in seen:
                if move.slot:
                    result.dropped_slots.append(
                        {"slot": move.slot, "reason": "duplicate"}
                    )
                else:
                    dropped += 1
                continue
            seen.add(key)
            unique.append(move)

        result.moves = unique
        result.dropped_quotes = dropped
        result.malformed_moves = malformed
        result.status = "ok"
        # #3658 item 36d — a cut reading that kept something is NOT a
        # parse_error: a cut reply is model output, recorded, never raised. The
        # record NAMES the cut so the panel can see what a capped reading kept.
        if finish_reason == "length":
            result.degraded = True
            result.degraded_reason = _cut_degraded_reason(cap=cut_cap)
        logger.info(
            "FirstReading: %d move(s), %d dropped, %d malformed, whole_document=%s",
            len(result.moves),
            result.dropped_quotes,
            result.malformed_moves,
            result.read_scope.get("whole_document"),
        )
    except Exception as e:  # pragma: no cover - provider failures
        result.status = "llm_error"
        result.error = f"{type(e).__name__}: {e}"
        logger.warning("FirstReading LLM error: %s", e)
    return result


def format_thesis_evidence(record: Any) -> str:
    """Render sourced observations, without promoting them to verdicts."""
    if not isinstance(record, dict) or not isinstance(record.get("items"), list):
        return ""
    labels = {
        "supports": "pèse en faveur de la thèse",
        "weakens": "pèse contre la conclusion du document",
        "does not bear": "ne porte pas sur la thèse",
        "cannot tell": "a un rapport indéterminé avec la thèse",
    }
    lines = []
    for item in record["items"][:3]:
        if not isinstance(item, dict):
            continue
        relation, reading, quote = (
            item.get("relation"),
            item.get("reading"),
            item.get("quote"),
        )
        if (
            isinstance(relation, str)
            and relation in labels
            and isinstance(reading, str)
            and reading
            and isinstance(quote, str)
            and quote
        ):
            lines.append(f"- {labels[relation]} : {reading} — « {quote} »")
    if not lines:
        return ""
    return (
        "**Ce que le document apporte à sa thèse** (première lecture) :\n\n"
        + "\n".join(lines)
    )


def quote_occurs_in(text: str, quote: str) -> bool:
    """#3389's citation rule, applied to a defining move's quote.

    Imported lazily: the restitution package pulls the render's own
    dependencies, and the producer must remain importable from a test that
    never renders anything.
    """
    from argumentation_analysis.reporting.restitution.quote_fidelity import (
        normalised_quote_in,
    )

    return normalised_quote_in(text, quote)


def _folded_words(text: str) -> List[Tuple[str, int, int]]:
    """``(folded, start, end)`` per word — the fold, with original offsets.

    #3517 — the implementation lives in :func:`reading_window.folded_words`
    now: the locator and the anchor are the same question ("where do these
    folded words sit in the document?") and must read the same fold. This
    name stays as the anchor module's local handle on it.
    """
    return folded_words(text)


def anchor_quote_in(text: str, quote: str) -> Optional[Tuple[str, int]]:
    """The document passage carrying the longest shared word run, or ``None``.

    #3415 ask 4. A quote the citation rule refused is not thereby a
    fabrication: the model may have joined two passages, changed one word, or
    re-cut the span. This scan looks for what the two DO share — the longest
    run of consecutive words equal after the citation rule's own folding — and
    answers the document's characters for that run plus their offset.

    ``None`` unless the run clears BOTH floors (:data:`ANCHOR_MIN_RUN`
    consecutive words, :data:`ANCHOR_MIN_SHARE` of the quote's words). Under
    them the overlap is a coincidence of vocabulary, and a passage anchored on
    one would put the reader's eye on a sentence the model never quoted.

    The passage returned is a substring of ``text`` by construction — it is
    cut from the document at word boundaries — so printing it between « » is
    honest, and the citation rule accepts it without any relaxation.

    Deterministic and local: no model call, no network, no RNG. Cost is one
    pass over the document's words plus one extension per candidate position of
    each quote word.
    """
    words = _folded_words(text)
    needle = [folded for folded, _start, _end in _folded_words(quote)]
    if not words or not needle:
        return None
    positions: Dict[str, List[int]] = {}
    for index, (folded, _start, _end) in enumerate(words):
        positions.setdefault(folded, []).append(index)
    best_run = 0
    best_text = -1
    for qi, folded in enumerate(needle):
        for pi in positions.get(folded, ()):
            run = 0
            while (
                qi + run < len(needle)
                and pi + run < len(words)
                and needle[qi + run] == words[pi + run][0]
            ):
                run += 1
            if run > best_run:
                best_run, best_text = run, pi
    required = max(ANCHOR_MIN_RUN, math.ceil(ANCHOR_MIN_SHARE * len(needle)))
    if best_run < required:
        return None
    start = words[best_text][1]
    end = words[best_text + best_run - 1][2]
    return text[start:end], start


def quote_placement(raw_text: str, quote: str) -> Optional[Dict[str, Any]]:
    """#4037 review — where the document carries ``quote``, and in whose voice.

    Reads EVERY occurrence of the quote through the locator's own accessor
    (:func:`reading_window.locate_quote_offsets` — the exact, whitespace-run
    and citation-fold passes of ``locate_quote``; never a second, weaker
    matcher), and tests each occurrence against the editorial door's own rule
    (:func:`unit_editorial_span`). One position cannot tell an author when
    the same words stand both in the speech and inside a bracketed note; this
    reading can.

    ``None`` when the document carries no occurrence at all (the caller keeps
    ``offset=None``, unmeasured is not marked). Otherwise:

    * ``placement="editorial"`` — EVERY occurrence lies inside a note: the
      editor's or translator's voice, never the speaker's, ``offset`` is the
      position :func:`locate_quote` gives;
    * ``placement="speaker"`` — at least one occurrence lies outside every
      note: the speaker said these words, ``offset`` is the position
      :func:`locate_quote` gives when it lies outside the notes, else the
      FIRST occurrence OUTSIDE them, and ``also_in_note`` is ``True`` exactly
      in the mixed case (a note repeats the same words too).

    Deterministic and local: no model call, no network, no RNG.
    """
    text = str(raw_text or "")
    needle = str(quote or "").strip()
    if not text or not needle:
        return None
    offsets = locate_quote_offsets(text, needle)
    if not offsets:
        return None
    inside: List[int] = []
    outside: List[int] = []
    for offset in offsets:
        if unit_editorial_span(text, offset, needle) is not None:
            inside.append(offset)
        else:
            outside.append(offset)
    # The union is sorted by position, so a folded look-alike standing earlier
    # would outrank the exact quote. The locator's own answer (strongest pass
    # first) stays the position whenever it lies on the right side.
    primary = locate_quote(text, needle)
    if not outside:
        return {
            "placement": MOVE_AUTHOR_EDITORIAL,
            "offset": primary if primary in inside else inside[0],
            "also_in_note": False,
        }
    return {
        "placement": MOVE_AUTHOR_SPEAKER,
        "offset": primary if primary in outside else outside[0],
        "also_in_note": bool(inside),
    }


async def extract_first_reading(**kwargs: Any) -> Dict[str, Any]:
    """State-shaped wrapper: the dict the invoke returns and the writer persists."""
    return (await build_first_reading(**kwargs)).to_state()


# --- the consumers' ONE reader ---------------------------------------------


def defining_moves(state: Any) -> List[Dict[str, Any]]:
    """The recorded moves, in document order, dict-shaped and verified.

    #4037 — EVERY recorded move, including the editorial ones (a bracketed
    note of the document, ``move_author="editorial"``): this is the record's
    own content, and the render prints the editorial lines as context. A
    reader that asks what the SPEAKER does — the selection, the seams that
    key on the thesis, the concessions about a unit — reads
    :func:`speaker_moves`, the one sibling accessor for that rule, never its
    own local test.
    """
    record = getattr(state, "defining_moves", None)
    if isinstance(state, dict):
        record = state.get("defining_moves")
    if not isinstance(record, dict):
        return []
    moves = [m for m in (record.get("moves") or []) if isinstance(m, dict)]
    moves.sort(key=lambda m: (m.get("offset") is None, m.get("offset") or 0))
    return moves


def is_editorial_move(move: Any) -> bool:
    """#4037 — the record files ``move`` as the document's apparatus's.

    ``move_author_of`` in the closed vocabulary's own home
    (:mod:`argumentation_analysis.core.fallacy_attribution`): ``editorial``
    only when the record stores exactly that value — an absent, empty or
    unknown author is the speaker's (the historical default), never a third
    party invented here. The door is the ONE writer of the value; this is
    the ONE reader.
    """
    return isinstance(move, dict) and move_author_of(move) == MOVE_AUTHOR_EDITORIAL


def speaker_moves(state: Any) -> List[Dict[str, Any]]:
    """#4037 — the recorded moves that are NOT an editor's or translator's note.

    The one accessor for the rule every "what does the speaker do" reader
    follows: a move inside a bracketed note is context about the document,
    never the speaker's thesis, mechanism, pillar or concession. Same order
    and same shape as :func:`defining_moves`; unmarked records (every
    recorded state before #4037) are returned unchanged.
    """
    return [move for move in defining_moves(state) if not is_editorial_move(move)]


def defining_move_spans(state: Any) -> List[Tuple[int, int]]:
    """The ``(start, end)`` spans of the positioned moves — the selection hint.

    #4037 — the SPEAKER's moves only: an editorial move is context, not a
    range the budget should examine first.

    Unpositioned moves (a verified quote the exact/windowed locator could not
    place) contribute no span: a selection cannot be told to prefer a range it
    cannot name, and inventing one would put the units somewhere they are not.
    """
    spans = []
    for move in speaker_moves(state):
        offset = move.get("offset")
        quote = str(move.get("quote") or "")
        if not isinstance(offset, int) or isinstance(offset, bool) or not quote:
            continue
        spans.append((offset, offset + len(quote)))
    return spans


def examined_unit_budget(state: Any, bound: Optional[int] = None) -> Optional[int]:
    """#3511 (R1164 rework) — the per-argument budget once the reading has
    named its arguments: ``min(N, max(k(L), named))``.

    A function of the STATE deliberately, so the coordinator replays panel
    states through this one seam, free. The named never REDUCE the budget
    (``max(k(L), named)``) — and the pass never outnames the inventory
    (``min`` against ``N``, the inventory bound, defaulting to
    :func:`inventory_budget` over the same text): examining more arguments
    than were named would spend units the reading never pointed at. The
    R1164 replay measured this configuration at 20/39 passages examined
    against 12/39 with the pass capped at 30. ``bound`` is the seam's own
    injection point — a replay or a witness states the bound it wants; the
    production call site passes the state alone.

    ``None`` when the state carries no readable text: the caller keeps its
    own length fallback rather than inventing a number here.
    """
    raw = getattr(state, "raw_text", None)
    if isinstance(state, dict):
        raw = state.get("raw_text")
    if not isinstance(raw, str) or not raw:
        return None
    inventory = bound if bound is not None else inventory_budget(len(raw))
    return min(
        inventory,
        max(per_argument_unit_budget(len(raw)), len(speaker_moves(state))),
    )


#: #3416 — how far AFTER a unit's end a recorded concession still counts as
#: the passage around the claim (the August method's « next sentence »). A
#: concession further away belongs to another part of the document, and a
#: statement that is not about the claim is not evidence about it.
DOCUMENT_STATEMENT_AFTER_UNIT = 400


def document_statements_for_unit(
    state: Any,
    entry: Any,
    unit_text: str = "",
) -> List[Dict[str, Any]]:
    """#3416 (ask 2) — what the document ITSELF says about a unit's claim.

    The descent reads one unit at a time. A unit extracted as a fragment
    loses the document's own caveat — the concession the speaker makes two
    sentences away — and the descent then confirms the family that caveat
    refutes (the cycle-1 M2 defect). This producer hands the descent the
    document's own words, never a verdict about them:

    * ``relation="overlap"`` — a concession move the first reading recorded
      whose span intersects the unit's;
    * ``relation="adjacent"`` — a recorded concession that starts at most
      ``DOCUMENT_STATEMENT_AFTER_UNIT`` characters after the unit's end: the
      passage around the claim, the way the speaker restates it next.

    #3502 — the unit's extent is its PASSAGE, read from the provenance
    ``entry`` by ``shared_state.unit_extent``: the source quote when the
    entry carries one, the text otherwise. The paraphrase the descent hands
    over runs ×2.6 past the located passage in the median (the coordinator's
    panel measure), and a concession recorded in that overrun is the document
    speaking about the NEXT passage — not carried here.

    No geometry (no offset on either side) means no statement: a citation
    that cannot be placed is not evidence about this claim (the same rule as
    ``defining_move_spans``). Nothing recorded means nothing carried — the
    caller's behaviour is then byte-identical to the pre-#3416 path.

    #3875 — a move whose extent IS the unit's extent is not a statement
    about the unit: it is the unit itself. The prompt labels what rides
    here « from outside the unit above » and arms the #3416 caveat on it,
    so the unit's own passage was handed back as the document's word about
    it (measured on 50 recorded states: 12 pairs over 4 documents, 10 units
    with no other statement). Nothing is lost: the frame (#3428) already
    hands the passage over under its true label. The rule is the exact
    coincidence of the two extents. The other geometries keep their
    statement, each decided on the same measure: a concession CONTAINING
    the unit (1 pair) is the sentence the fragment was cut from — #3416's
    own defect; a concession CROSSING the unit (1 pair) stays carried as
    ``overlap``; whether a statement inside the unit is the document
    speaking ABOUT it was #3881's question.

    #3881 — a concession INSIDE the unit's passage is not the document
    speaking ABOUT it « from outside ». It is a piece of the passage the
    descent already reads as the unit, and this producer's label plus the
    #3416 caveat armed on it made the unit answer itself (measured on the
    same 50 states: 48 contained pairs over 44 units, in 8 of the 10
    documents). Excluded by geometry — ``unit_start <= move_offset`` and
    ``move_end <= unit_end`` — the identity case being the exact
    coincidence #3875 had already taken. Nothing is lost: the words are in
    the unit's text for 30 of the 34 recorded contained readings, the frame
    (#3428) gives them for 3; one paraphrase-only unit loses them, a
    provenance gap rather than a statement about the unit.

    #4037 — a concession whose quote lies in a bracketed note (the editor's
    voice) never rides here: the speaker does not hold it, and handing it
    over would let an editor's sentence refute or support the speaker's
    claim. ``speaker_moves`` is that one rule.
    """
    extent = unit_extent(entry, unit_text)
    if extent is None:
        return []
    unit_start, unit_end = extent
    statements: List[Dict[str, Any]] = []
    for move in speaker_moves(state):
        if str(move.get("kind") or "") != "concession":
            continue
        quote = str(move.get("quote") or "")
        move_offset = move.get("offset")
        if (
            not quote
            or not isinstance(move_offset, int)
            or isinstance(move_offset, bool)
        ):
            continue
        move_end = move_offset + len(quote)
        if (move_offset, move_end) == extent:
            # #3875 — the unit is not a statement about itself.
            continue
        if unit_start <= move_offset and move_end <= unit_end:
            # #3881 — nor is a concession held inside the unit's own passage:
            # the descent already reads those words as the unit, and the
            # reader renders every quote under « from outside the unit
            # above ». Identity is the equal-extent case #3875 took; this is
            # the strict containment beside it.
            continue
        if unit_start < move_end and move_offset < unit_end:
            relation = "overlap"
        elif unit_end <= move_offset <= unit_end + DOCUMENT_STATEMENT_AFTER_UNIT:
            relation = "adjacent"
        else:
            continue
        statements.append(
            {"source": "first_reading_concession", "relation": relation, "quote": quote}
        )
    return statements


#: #3428 — how much frame text rides on either side of the unit. On the
#: ``after`` side the window is one sentence, so it is bounded by
#: construction — the cap only tames a document whose "sentence" runs for
#: pages without a full stop, and keeps the head of that side (adjacent to
#: the unit). #3741 — on the ``before`` side the cap is the BUDGET the reach
#: in sentences spends: whole sentences ride backward, nearest first, for as
#: long as the side stays under it, and no sentence is cut to make it fit.
FRAME_CONTEXT_MAX_CHARS = 600

#: #3428 — a sentence ends at a run of terminal punctuation followed by
#: whitespace: ``.`` ``!`` ``?`` ``…`` (with optional closing quotes/brackets
#: before the space). Deterministic local scan, no model, no segmentation
#: library — the frame says where the sentence boundaries are, it does not
#: interpret them.
_SENTENCE_END_RE = re.compile(r'[.!?…]+[»"”\')\]]*\s+')


_LEADING_DIRECTIONS_RE = re.compile(r"^(?:\s*\[[^\]\n]{0,200}\])+\s*")
"""#3559 — the bracketed stage directions that may open a sentence BEFORE
its speaker tag (``[He nods]\\n\\nINTERPRETE: sa réplique``). Anchored at the
piece's start, square brackets only, single line, capped: strip nothing
else, so the #3623 form definition stays the one vocabulary."""


#: #3741 — the shortest bracketed span the frame will name as an editorial
#: annotation. Below it the brackets are notation (``[sic]``, ``[1]``, an
#: interval), not a note ABOUT the text.
EDITORIAL_SPAN_MIN_CHARS = 20


def _bracket_spans(raw: str) -> List[Tuple[int, int]]:
    """#3741/#4037 — the bracketed spans of ``raw``, innermost-first pairs.

    The ONE scan every editorial test reads — ``editorial_span_for`` (does
    this range lie inside a note?) and ``document_has_editorial_note`` (does
    the document carry a note at all?). Square brackets only, string-blind,
    stack-paired (an unclosed ``[`` is never a span), spans in document order.
    A pure text scan: no model, no segmentation library, no corpus vocabulary.
    """
    spans: List[Tuple[int, int]] = []
    stack: List[int] = []
    for position, char in enumerate(raw):
        if char == "[":
            stack.append(position)
        elif char == "]" and stack:
            spans.append((stack.pop(), position + 1))
    return spans


def editorial_span_for(raw: str, start: int, end: int) -> Optional[Tuple[int, int]]:
    """#3741 — the bracketed span that CONTAINS ``[start, end)``, or ``None``.

    An editor's or translator's note is a bracketed span describing the
    text around it (``[the speaker looks aside as he answers]``, ``[the
    source of this part is uncertain]``). A unit lying entirely
    inside one is not a participant's utterance, and the nearest speaker
    tag belongs to the APPARATUS: measured on panel cycle 22, where the
    #3557 tag rule fires and returns a translator's label for an editor's
    note — the one bracketed unit of the ten documents that carries a
    finding is attributed to the editorial voice.

    Square brackets only, innermost span wins, a span shorter than
    ``EDITORIAL_SPAN_MIN_CHARS`` is notation and is never named. A pure
    text scan: no model, no segmentation library, no corpus vocabulary.
    #4037 — the scan itself lives in :func:`_bracket_spans`, shared with the
    door's document test, so the two questions read the same brackets.
    """
    if not isinstance(start, int) or not isinstance(end, int):
        return None
    if start < 0 or end < start or end > len(raw):
        return None
    containing = [
        span
        for span in _bracket_spans(raw)
        if span[0] <= start
        and span[1] >= end
        and span[1] - span[0] >= EDITORIAL_SPAN_MIN_CHARS
    ]
    if not containing:
        return None
    return min(containing, key=lambda span: span[1] - span[0])


def document_has_editorial_note(raw: str) -> bool:
    """#4037 — does the document carry a bracketed note the door recognises?

    Built on the SAME scan and the SAME floor as :func:`editorial_span_for`
    (:func:`_bracket_spans` + ``EDITORIAL_SPAN_MIN_CHARS``), never a second
    rule: a document is said to carry an editorial note exactly when a
    bracketed span of that length exists for the door to name. Short
    notation (``[sic]``, ``[1]``) marks nothing, so a document whose brackets
    are all notation keeps its prompt byte-identical.
    """
    return any(
        end - start >= EDITORIAL_SPAN_MIN_CHARS for start, end in _bracket_spans(raw)
    )


def unit_editorial_span(
    raw: str,
    offset: object,
    unit_text: object = "",
    source_quote: object = None,
) -> Optional[Tuple[int, int]]:
    """#3919 — the editorial note a unit lies entirely inside, or ``None``.

    The one statement of the document fact ``document_frame_for_unit``
    reads (``editorial_annotation``) and that the state door and the
    readers re-read from a recorded state: a unit made of nothing but a
    bracketed note is the apparatus's voice. "Entirely" is judged on the
    LONGEST span the caller gives — never on the quote-bounded end, which
    would name a long unit inside a note its text overruns (measured: a
    520-character unit inside a 354-character note). No offset, no raw
    text, or an offset outside the text ⇒ ``None`` — an unmeasured frame
    is not a frame without notes.
    """
    if not isinstance(offset, int) or isinstance(offset, bool):
        return None
    text = str(raw or "")
    if not text or not (0 <= offset < len(text)):
        return None
    end = offset + max(len(str(unit_text or "")), len(str(source_quote or "")))
    return editorial_span_for(text, offset, min(end, len(text)))


def _tag_reading_piece(piece: str) -> str:
    """The piece with any LEADING bracketed directions removed (#3559).

    Measured, c7: a turn whose tag sits right after a glued stage
    direction read the PREVIOUS turn's tag — the form check is anchored
    at the piece's start and the bracket hid the tag. A piece with no
    leading direction comes back unchanged, byte for byte.
    """
    return _LEADING_DIRECTIONS_RE.sub("", piece)


def _turn_speaker_tags(
    raw: str, breaks: List[re.Match], starts: List[int], idx: int
) -> Dict[str, str]:
    """#3557 — the speaker tags of the unit's turn and of the turn that
    answers it, read from the sentence starts alone. ``{}`` when no tag
    rule fires — the frame then keeps its pre-#3557 parts byte for byte.

    The rule, stated for the reader (the pull request carries the same
    statement and the misses): scanning sentence starts BACKWARD from the
    unit's own sentence, the first sentence that OPENS on a speaker tag
    (``NOM:`` + its reply, the ``tag_prefix`` form) is the tag of the turn
    the unit belongs to, and a BARE tag sentence (``NOM.`` or a childless
    ``NOM:``, the ``tag_only`` form) opens the FOLLOWING turn, so it
    governs the unit only when it sits before it — the #3623 semantics the
    splitter already reads. The answering turn is the first tag FORWARD
    from the unit's sentence. One form definition for the whole pipeline
    (``speaker_tag_form``): uppercase-convention tags of at most 40
    characters, no corpus word, no learned model. #3559 — leading
    bracketed stage directions are skipped before the form check
    (``_tag_reading_piece``). What the rule MISSES: markings outside the
    #3623 convention (a lowercase or dash-introduced tag), a bracketed
    direction NAMING the speaker (never read as a tag), and a tag glued
    after prose inside a sentence with no sentence end before it — the
    #3623/#3625 splitters prevent that form at extraction, but a recorded
    state that still carries one reads no tag.
    """
    tags: Dict[str, str] = {}
    for i in range(idx, -1, -1):
        piece = _tag_reading_piece(
            raw[starts[i] : breaks[i].end()] if i < len(breaks) else raw[starts[i] :]
        )
        form = speaker_tag_form(piece)
        if form == "tag_prefix" or (form == "tag_only" and i < idx):
            head = speaker_tag_head(piece)
            if head:
                tags["speaker"] = head
            break
    for i in range(idx + 1, len(starts)):
        piece = _tag_reading_piece(
            raw[starts[i] : breaks[i].end()] if i < len(breaks) else raw[starts[i] :]
        )
        if speaker_tag_form(piece):
            head = speaker_tag_head(piece)
            if head:
                tags["next_speaker"] = head
            break
    return tags


def own_sentence_speaker_tag(state: Any, offset: Any) -> str:
    """#3559 — the speaker tag of the unit's OWN sentence, ``""`` otherwise.

    The narrow read Act III's claim marker uses: only a ``tag_prefix``
    opening the very sentence the offset falls in (leading bracketed
    directions skipped) — no backward or forward scan, so a claim never
    inherits another turn's tag from a paragraph note or a didascalie.
    """
    if not isinstance(offset, int) or isinstance(offset, bool):
        return ""
    raw = str(getattr(state, "raw_text", "") or "")
    if not raw or not (0 <= offset < len(raw)):
        return ""
    breaks = list(_SENTENCE_END_RE.finditer(raw))
    starts = [0] + [m.end() for m in breaks]
    idx = 0
    for i, s in enumerate(starts):
        if s <= offset:
            idx = i
        else:
            break
    end = breaks[idx].end() if idx < len(breaks) else len(raw)
    for variant in (raw[starts[idx] : end], _tag_reading_piece(raw[starts[idx] : end])):
        if speaker_tag_form(variant) == "tag_prefix":
            return speaker_tag_head(variant)
    return ""


def document_frame_for_unit(
    state: Any,
    unit_text: str = "",
    offset: Optional[int] = None,
    source_quote: Optional[str] = None,
) -> Dict[str, str]:
    """#3428 — the document's frame AROUND one unit, or ``{}``.

    The per-unit descent reads the extracted unit alone. Cycle 2 measured
    what that loses (13 of the 27 M2 contresens): a unit cut from its
    sentence drops the antecedent of a noun and the premises before it; a
    unit extracted as a paraphrase drops the document's own modality. This
    producer hands the descent the LOCAL frame, verbatim, from the run's
    own memory — no second call:

    * ``before`` — #3741: the WHOLE sentences before the unit's sentence,
      nearest first, for as long as the side stays under
      ``FRAME_CONTEXT_MAX_CHARS``, then the opening of the unit's own
      sentence up to the unit's start (so a unit cut out of its sentence
      keeps what precedes it in that sentence). Measured, panel cycle 25: a
      claim's ground 4 to 6 sentences back (258 to 382 characters) lay
      outside a window of one sentence (37 characters), and two findings
      reported that ground as missing. The cap does not change and the cut
      falls on a sentence start — no sentence is cut to fit. One case keeps
      the #3428 cut: when even the nearest sentence is longer than the cap
      (a "sentence" that runs for pages), the cap keeps the tail of the
      side adjacent to the unit;
    * ``after`` — from the unit's end to the end of the sentence AFTER the
      unit's sentence (the unit's own completion plus the next sentence);
    * ``source_quote`` — the verbatim passage the provenance recorded,
      i.e. the document's own words where a PARAPHRASE was extracted. For
      a paraphrase the offsets describe the quote, so the unit's end is
      computed on the quote, not on the paraphrase's length.
    * ``speaker`` / ``next_speaker`` — #3557: the speaker tag of the turn
      the unit belongs to, and of the turn that answers it, read from the
      sentence starts by ``_turn_speaker_tags`` (the rule and its misses
      are stated there). On a document that marks who speaks, a tag can
      sit OUTSIDE the sentence window above (measured, cycle 7: the tag
      185 characters before the unit, the window reaching 92 back), and
      the descent then read a reply with no idea who speaks it. No window
      is widened by a fixed number of characters — the tags ride as their
      own short parts, and a document no tag rule fires on keeps the
      pre-#3557 parts byte for byte.
    * ``editorial_annotation`` — #3741: the unit sits entirely inside a
      bracketed note of the document (``editorial_span_for``). Then the
      note is named and NO speaker tag rides: the nearest tag belongs to
      the apparatus, and an attributive finding built on it is false of
      the document (measured, cycle 22).

    Offsets come from the caller (provenance) — never from a search of the
    unit text in the document: a paraphrase would cite the wrong passage,
    and a wrong frame is worse than none (#1019). No offset, no raw text
    or an offset outside the text ⇒ ``{}``, and the descent then emits its
    pre-#3428 prompts byte for byte.
    """
    if not isinstance(offset, int) or isinstance(offset, bool):
        return {}
    raw = str(getattr(state, "raw_text", "") or "")
    if not raw or not (0 <= offset < len(raw)):
        return {}
    parts: Dict[str, str] = {}
    key = str(source_quote) if source_quote else str(unit_text or "")
    unit_end = min(offset + max(len(key), 0), len(raw))
    breaks = list(_SENTENCE_END_RE.finditer(raw))
    # before: from a sentence start up to the unit's start (starts[0] = 0 —
    # the opening of the document's first sentence).
    starts = [0] + [m.end() for m in breaks]
    idx = 0
    for i, s in enumerate(starts):
        if s <= offset:
            idx = i
        else:
            break
    s_prev = starts[idx - 1] if idx >= 1 else 0
    side = raw[s_prev:offset].strip()
    if len(side) > FRAME_CONTEXT_MAX_CHARS:
        # #3428 — not one sentence boundary lies within the cap (a « sentence »
        # that runs for pages): the cap keeps the side ADJACENT to the unit.
        before = side[-FRAME_CONTEXT_MAX_CHARS:].strip()
    else:
        # #3741 — the reach in sentences: one more whole sentence back while
        # the side still fits under the same cap. A candidate only grows as
        # its start moves back, so the first that overflows ends the walk.
        first = idx
        while first > 0:
            if len(raw[starts[first - 1] : offset].strip()) > FRAME_CONTEXT_MAX_CHARS:
                break
            first -= 1
        before = raw[starts[first] : offset].strip()
    if before:
        parts["before"] = before
    # after: from the unit's end past TWO sentence-end boundaries (the
    # unit's own completion, then the whole next sentence). A document
    # that ends sooner keeps what is there — the remainder is the next
    # sentence, terminated or not.
    after_matches = [m for m in breaks if m.start() >= unit_end]
    if len(after_matches) >= 2:
        after_end = after_matches[1].end()
    else:
        after_end = len(raw)
    after = raw[unit_end:after_end].strip()[:FRAME_CONTEXT_MAX_CHARS].strip()
    if after:
        parts["after"] = after
    quote = str(source_quote or "").strip()
    if quote:
        parts["source_quote"] = quote
    # #3741 — a unit lying entirely inside a bracketed editorial note is the
    # apparatus's voice, not a participant's: name the span and hand over NO
    # speaker tag (the nearest tag belongs to the note's own frame). #3919 —
    # the "entirely inside" test itself lives in ``unit_editorial_span``, so
    # the state door and the readers judge a recorded unit on the same fact.
    editorial = unit_editorial_span(raw, offset, unit_text, source_quote)
    if editorial is not None:
        parts["editorial_annotation"] = (
            "the unit sits inside a bracketed editorial annotation of the "
            f"document ({editorial[1] - editorial[0]} characters, from index "
            f"{editorial[0]}): an editor's or translator's note, not a "
            "participant's utterance — do not attribute it to a speaker of "
            "the debate"
        )
        return parts
    # #3557 — the turn's speaker tags ride as their own parts; no tag
    # rule fires ⇒ the parts stay byte for byte.
    parts.update(_turn_speaker_tags(raw, breaks, starts, idx))
    return parts


#: #3431 — the reader's position bands: (lower bound of the share, its part).
#: Below the first bound the part is the opening. A raw character offset
#: names nothing to a writer who does not hold the document (measured, panel
#: cycle 2: a thesis at 94 % read as an opening); the share and its part do.
#: The péroraison band exists because a peroration is a rhetorical fact a
#: « fin » at 98 % would hide.
_POSITION_BANDS_FR = (
    (0.25, "vers le milieu du texte"),
    (0.75, "vers la fin du texte"),
    (0.95, "dans la péroraison"),
)
_POSITION_OPENING_FR = "vers le début du texte"


def _reader_position_fr(offset: Any, text_length: Any) -> str:
    """The move's position in the READER's terms, or ``""``.

    Computed from the record's own ``text_length`` (the length of the text
    the producer read): the share of the text at which the quote starts and
    the part that share falls in, e.g. ``", vers la fin du texte (94 %)"``.
    No raw offset is printed to a writer — the offset itself stays in the
    state, where the selection and the census read it.
    """
    if not isinstance(offset, int) or isinstance(offset, bool):
        return ""
    if not isinstance(text_length, int) or isinstance(text_length, bool):
        return ""
    if text_length <= 0:
        return ""
    share = min(1.0, max(0.0, offset / text_length))
    percent = int(round(share * 100))
    part = next(
        (label for bound, label in reversed(_POSITION_BANDS_FR) if share >= bound),
        _POSITION_OPENING_FR,
    )
    return f", {part} ({percent} %)"


def _unexamined_move_indices(state: Any) -> Optional[frozenset]:
    """#3511 — the indices (in ``defining_moves`` order) the examined set did
    NOT reach.

    Read from the selector's coverage record: the selector computes the
    residue over the SAME list with the SAME sort, so an index here is an
    index there. ``None`` when no selection was recorded (a state the
    per-argument pass never ran on, an older snapshot): the caller shows no
    « atteint par l'examen » tier rather than inventing the claim. An empty
    frozenset is a MEASURED « every named move was reached ».
    """
    coverage = getattr(state, "analysis_coverage", None)
    if isinstance(state, dict):
        coverage = state.get("analysis_coverage")
    if not isinstance(coverage, dict):
        return None
    entry = coverage.get("fallacy_per_argument")
    if not isinstance(entry, dict):
        return None
    residue = entry.get("named_unexamined")
    if not isinstance(residue, list):
        return None
    return frozenset(
        i
        for i in (item.get("index") for item in residue if isinstance(item, dict))
        if isinstance(i, int) and not isinstance(i, bool)
    )


def _spread_sample(pool: List[int], count: int) -> List[int]:
    """An even-position sample of ``pool`` (already in document order).

    The positional stratum of the page (#3511 ask 4): when the note cannot
    show every gesture, the ones it does show still stand for the whole
    document — first, middle and last — instead of crowding the head.
    """
    if count <= 0 or not pool:
        return []
    if len(pool) <= count:
        return list(pool)
    step = len(pool) / count
    return [pool[min(len(pool) - 1, round(i * step))] for i in range(count)]


def _shown_move_indices(
    moves: List[Dict[str, Any]],
    unexamined: Optional[frozenset],
    findings: Optional[frozenset] = None,
) -> List[int]:
    """#3511 — which moves the page shows, and in what order.

    Under :data:`MAX_MOVES` every gesture shows, in document order (the
    #3431 render). Over it the page is CHOSEN, never cut from the tail:

    1. the slots — thesis, mechanism, pillars — in document order;
    2. the moves the examination reached AND a lens retained a finding on
       (``findings`` is a measured set), spread-sampled over the document
       — never the first ``room`` of them (R1164 review §3: with
       ``k_eff`` every positioned move is meant to be reached, so
       "reached" stops discriminating and fills from the head);
    3. a positional sample of the remainder (:func:`_spread_sample`).

    ``unexamined is None`` (no selection recorded) skips tier 2: the note
    shows the slots and a spread, and claims no examination it cannot read.
    ``findings`` empty is a MEASURED « no lens retained anything » — tier 2
    is then empty and the spread carries the page.
    """
    if len(moves) <= MAX_MOVES:
        return list(range(len(moves)))
    slot_idx = [i for i, m in enumerate(moves) if _slot_label(str(m.get("slot") or ""))]
    rest_idx = [
        i for i, m in enumerate(moves) if not _slot_label(str(m.get("slot") or ""))
    ]
    room = MAX_MOVES - len(slot_idx)
    if room <= 0:
        return slot_idx[:MAX_MOVES]
    if unexamined is None:
        return slot_idx + _spread_sample(rest_idx, room)
    carried = findings or frozenset()
    finding = [i for i in rest_idx if i not in unexamined and i in carried]
    rest3 = [i for i in rest_idx if i not in set(finding)]
    take = _spread_sample(finding, room)
    return slot_idx + take + _spread_sample(rest3, room - len(take))


def _finding_move_indices(state: Any) -> frozenset:
    """#3511 (R1164 review §3) — the moves a lens retained a finding on.

    ONE predicate, reused not copied: ``named_moves_with_retained_finding``
    (orchestration/selection.py) binds #3510's ``coverage_family_by_unit``
    — an argument the review's walk retained a fallacy on — to the named
    moves by the selector's own overlap rule. Imported lazily: the render
    path pulls its dependencies at call time, like ``quote_fidelity``
    (``quote_occurs_in``), so importing this module never drags the
    orchestration package in.
    """
    from argumentation_analysis.orchestration.selection import (
        named_moves_with_retained_finding,
    )

    return named_moves_with_retained_finding(state)


def first_reading_note(state: Any) -> str:
    """The labelled block a writer prepends to its own prompt (#3395 ask 3).

    ONE producer for the wording, like ``context_note`` (#3377): every writer
    that reads the moves says the same thing about them, and the label is the
    first line — a first-reading line never reads as a lens's verdict.

    Three states, each printed as what it is:

    * moves recorded — the label, the read scope (whole document or the window
      actually read), and one line per move with its verbatim quote;
    * the producer ran and found nothing — the label and that finding, so the
      writer does not silently invent a centre;
    * the producer did not run or failed — the absence is stated with its
      status, so a writer knows the difference between "nothing to say" and
      "nobody read the document".
    """
    record = getattr(state, "defining_moves", None)
    if isinstance(state, dict):
        record = state.get("defining_moves")
    if not isinstance(record, dict):
        return ""
    status = str(record.get("status") or "")
    moves = defining_moves(state)
    scope = record.get("read_scope") or {}
    dropped = record.get("dropped_quotes") or 0

    evidence_record = (
        state.get("thesis_evidence")
        if isinstance(state, dict)
        else getattr(state, "thesis_evidence", None)
    )
    evidence = (
        evidence_record.get("items", []) if isinstance(evidence_record, dict) else []
    )
    if not moves and not (status == "ok" and evidence):
        detail = str(record.get("error") or "").strip()
        if status in ("", "no_llm"):
            # #3658 item 42 — the « aucun lecteur » sentence is a claim about
            # the document, so it is printed only when the record names no
            # cause. A record that carries one (the producer ran and stopped)
            # would otherwise tell the writer nobody tried.
            if detail:
                return (
                    "LECTURE PREMIÈRE — non enregistrée : le lecteur n'a pas "
                    f"abouti ({detail}). Ne présente aucune ligne comme une "
                    "lecture d'ensemble."
                )
            return (
                "LECTURE PREMIÈRE — non enregistrée : aucun lecteur n'a lu le "
                "document en entier. Ne présente aucune ligne comme une lecture "
                "d'ensemble."
            )
        if status != "ok":
            # #3658 item 42 — the measured defect: a phase killed by its
            # budget kept the ``no_llm`` default, so this note said « aucun
            # lecteur n'a lu le document » about a reading that had been
            # attempted and cut. The executor now files ``timeout`` (or
            # ``phase_failed``) with its own message — which names the
            # budget (#1608) — and the note says it. A failed record that
            # names nothing keeps the generic sentence: no invented cause
            # (#1019).
            if status == "timeout":
                cause = f" ({detail})" if detail else ""
                return (
                    "LECTURE PREMIÈRE — interrompue sur son budget de temps"
                    f"{cause}. Aucun geste n'a été enregistré ; ne présente "
                    "aucune ligne comme une lecture d'ensemble."
                )
            if detail:
                return (
                    f"LECTURE PREMIÈRE — lecture en échec ({status}) : "
                    f"{detail}. Aucun geste n'a été enregistré."
                )
            return "LECTURE PREMIÈRE — lecture en échec, aucun geste enregistré."
        # R1142 — « lu en entier » follows the scope the producer RECORDED,
        # never a declaration: a bounded read states its window, so the
        # writer cannot claim a whole reading it did not do.
        if scope.get("whole_document"):
            return (
                "LECTURE PREMIÈRE — le document a été lu en entier, aucun "
                "geste définissant n'y a été relevé. Ne comble pas ce vide "
                "par une lecture d'ensemble de ton cru."
            )
        return (
            "LECTURE PREMIÈRE — lecture bornée à une fenêtre de "
            f"{scope.get('window')} caractères à partir du {scope.get('offset')}, "
            "aucun geste définissant n'y a été relevé. Ne comble pas ce vide "
            "par une lecture d'ensemble de ton cru."
        )

    if scope.get("whole_document"):
        extent = "document entier lu une fois"
    else:
        window = scope.get("window")
        offset = scope.get("offset")
        extent = f"fenêtre lue : {window} caractères à partir du {offset}"
    # #3511 — the page stays a page: at most MAX_MOVES move lines. Under the
    # cap every gesture shows, in document order (the #3431 render,
    # byte-identical). Over it the page is chosen — the slots, then the moves
    # the examination reached and a lens retained a finding on, then a spread
    # — and the count line says what is not shown, never a silent truncation.
    unexamined = _unexamined_move_indices(state)
    shown_idx = _shown_move_indices(moves, unexamined, _finding_move_indices(state))
    truncating = len(shown_idx) < len(moves)
    if truncating:
        order_line = (
            "  Ordre : thèse, mécanisme et piliers d'abord, puis les gestes "
            "que l'examen a atteints et dont une lentille a retenu un "
            "constat, puis un échantillon étalé sur le document — la "
            "position de chaque geste est dans sa ligne."
        )
    else:
        # #3431 ask 2 — the order is STATED, because the record beneath it
        # stores the thesis and mechanism slots first (#3420) while this note
        # lists the gestures as the document lays them out: a writer told
        # nothing was reading the first slot as the opening (measured, panel
        # cycle 2: a thesis at 94 % read as the speech's opening call).
        order_line = "  Ordre : celui du document, du premier geste au dernier."
    lines = [
        "LECTURE PREMIÈRE — un seul lecteur, sur le texte entier, avant les "
        "instruments. Ce sont des GESTES DU TEXTE, pas un verdict d'instrument : "
        "ne les présente jamais comme un sophisme ni comme une note.",
        f"  Portée : {extent}.",
        order_line,
    ]
    if evidence:
        lines.append(
            "  Constats de première lecture sur la thèse (pas des verdicts "
            "d'instrument, ni la preuve que la thèse est fausse) :"
        )
        for entry in evidence:
            if isinstance(entry, dict):
                lines.append(
                    f"  - {entry.get('relation')} : {entry.get('reading')} "
                    f"— « {entry.get('quote')} »"
                )
    if truncating:
        lines.append(
            f"  {len(moves)} gestes nommés, {len(shown_idx)} montrés ici — "
            "échantillonné, pas exhaustif."
        )
    malformed = record.get("malformed_moves") or 0
    text_length = scope.get("text_length")
    for i in shown_idx:
        move = moves[i]
        offset = move.get("offset")
        # #3431 ask 1 — the position in the READER's terms (share of the text
        # and its part), never a raw character offset a writer cannot place
        # without the document in hand. The offset stays in the state.
        position = _reader_position_fr(offset, text_length)
        label = _move_label(move)
        anchor = str(move.get("anchor") or "")
        if anchor == ANCHOR_UNANCHORED:
            # #3415 ask 4 — the reading survived its failed citation, without
            # one. No guillemets: the model's words are not the document's.
            lines.append(
                f"  - {label} : {move.get('reading')} "
                "— citation non ancrée : le document ne porte pas ce passage."
            )
            continue
        marker = (
            " (réancrée sur un passage du document)"
            if anchor == ANCHOR_RELOCATED
            else ""
        )
        # #4037 review — the mixed case, stated on the line itself in reader
        # words: the speech says these words and a note of the edition repeats
        # them; the line stays the speaker's. Absent for every ordinary move.
        also_marker = (
            " (ces mots figurent aussi dans une note de l'édition)"
            if move.get("quote_also_in_note")
            else ""
        )
        lines.append(
            f"  - {label} : {move.get('reading')} "
            f"— « {move.get('quote')} »{position}{marker}{also_marker}"
        )
    if dropped:
        lines.append(f"  {dropped} geste(s) écarté(s) : citation absente du document.")
    if malformed:
        # #3415 ask 2 — a malformed object costs its own move, never the
        # reading; what was lost is stated, not hidden.
        lines.append(f"  {malformed} objet(s) illisible(s) : geste(s) perdu(s).")
    editorial_count = record.get("editorial_moves") or 0
    mixed_count = record.get("quote_also_in_note_moves") or 0
    if editorial_count or mixed_count:
        # #4037 — the door's count is stated in plain French: how many lines
        # of this reading are the editor's or translator's voice, kept as
        # context and never as a move of the speaker. #4037 review — the
        # mixed case (the speech AND a note carry the same words) is stated
        # on the same line, in reader words: such a line stays the speaker's.
        # The editorial-only sentence is byte-identical to #4037's.
        sentence = ""
        if editorial_count:
            sentence = (
                f"  {editorial_count} ligne(s) relèvent d'une note de l'édition : "
                "elles renseignent le document, le locuteur ne les tient pas."
            )
        if mixed_count:
            mixed_sentence = (
                f"{mixed_count} ligne(s) reprennent des mots que la note de "
                "l'édition porte aussi : elles restent celles du locuteur."
            )
            sentence = (
                f"{sentence} {mixed_sentence}" if sentence else f"  {mixed_sentence}"
            )
        lines.append(sentence)
    for lost in record.get("dropped_slots") or []:
        # #3415 ask 4 — the slot is NAMED. « 1 geste écarté » could not tell
        # the central thesis from a local claim, which is how the probe read
        # a lost thesis as a count.
        if not isinstance(lost, dict):
            continue
        label = _slot_label(str(lost.get("slot") or ""))
        reason = _SLOT_DROP_LABELS_FR.get(str(lost.get("reason") or ""), "geste perdu")
        lines.append(f"  - {label} : aucun geste retenu ({reason}).")
    return "\n".join(lines)
