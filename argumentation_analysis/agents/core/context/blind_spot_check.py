"""Read the document again before it is said to leave something out (#3748).

The historian and the strategist each name what the thesis LEAVES OUT
(``blind_spot``, #3432 ask 2). The field is model knowledge by design, and
Act III prints it as such. But it also makes a claim about the document — "the
text does not speak of this" — and nothing read the document to check it.
Four false statements were traced back by hand through the recorded cycles c23
to c27b: three were not invented by the act that printed them, they were copied
from this field, and one of the three came back in three cycles.

So the field is split into the things it names, the WHOLE document is searched
for each, and a thing counts as spoken of only when three conditions hold:

1. the search copies a passage where the document speaks of it;
2. the document holds that passage (the citation rule's own fold);
3. three separate readings of the passage in place all agree.

A thing that fails one of the three stays where the persona put it: the check
only ever REMOVES a false absence, it never confirms a true one, and a failed
call leaves the field as it was, with its status on the record.

Measured by hand on the recorded fields of three cycles, through the route a run
takes: 36 of 45 flags right over two readings (#3748). Of the three things two
known false sentences named, two were found in both readings, the third in one.
A wrong flag costs one true remark, never a false statement.

Off by default (``ARGUMENTATION_BLIND_SPOT_CHECK``): the switch follows the
setup convention of the other arms — resolved once by ``unified_pipeline``,
carried by the state, never read from the environment by an act.
"""

from __future__ import annotations

import asyncio
import logging
import os
from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Dict, List, Mapping, Optional, Tuple

from ._json_reply import request_json_reply

logger = logging.getLogger(__name__)

BLIND_SPOT_CHECK_OFF = "off"
BLIND_SPOT_CHECK_CONFRONT = "confront"
BLIND_SPOT_CHECK_ENV_VAR = "ARGUMENTATION_BLIND_SPOT_CHECK"

HISTORIAN = "historian"
STRATEGIST = "strategist"
#: persona -> the state dict that carries its ``blind_spot``.
PERSONA_FIELDS: Dict[str, str] = {
    HISTORIAN: "historical_context",
    STRATEGIST: "strategic_read",
}

#: What the check found for one thing. Only ``spoken`` moves it out of the
#: persona's list; the three others name why it stayed.
SPOKEN = "spoken"
UNCONFIRMED = "unconfirmed"  # a passage the document holds, not a unanimous vote
LEFT_OUT = "left_out"  # no passage the document holds
UNREAD = "unread"  # the search's reply carried no entry for it

#: How many separate readings must ALL agree that the passage speaks of it.
VOTES = 3
#: How many passages the search may offer for one thing.
MAX_QUOTES = 2
#: The document's text shown on each side of the marked passage.
PLACE_RADIUS = 400
#: The judge's floor for a citation (#3375): a word or two is a keyword.
MIN_QUOTE_CHARS = 8
#: Calls in flight at once, per document.
MAX_PARALLEL_CALLS = 8
#: Output cap of each call. Well above the longest measured reply: the cap has
#: to hold the reasoning of a model that reasons before it answers.
CHECK_MAX_TOKENS = 3000
#: Wall budget of the whole check, in seconds. It runs inside Act III's phase
#: (180 s), before the act's own call; a check that is not done by then leaves
#: the field as the persona wrote it.
CHECK_BUDGET_S = 45.0
#: Cap on a passage as Act III prints it.
PASSAGE_CAP = 240
#: Attempts at a reply that decodes (:func:`request_json_reply`).
CHECK_ATTEMPTS = 3

#: How many things of one field are searched for; the rest stay ``unread``.
#: The recorded fields name four on average.
MAX_THINGS = 12
#: The most calls the check can make on one document, malformed replies
#: included: what a paid re-draw announces before it spends.
MAX_CALLS = CHECK_ATTEMPTS * len(PERSONA_FIELDS) * (2 + MAX_THINGS * MAX_QUOTES * VOTES)
#: Cap on the persona's field (#3432 ask 2): it rides the Act III prompt, so an
#: unbounded sentence would crowd the conclusion it is there to sharpen. Same
#: order of magnitude as the interpretive question's cap (#1914).
BLIND_SPOT_CAP = 400

SPLIT_PROMPT = """You get a French remark on what a document's account leaves out. \
List every thing the remark says is left out, ignored, invisible or not considered: \
one entry per thing, in French, as a short noun phrase that keeps the names and the \
role ('le rôle de X dans Y'), without any negation. A thing named only as an example \
inside parentheses belongs to the entry it illustrates. Leave out what the remark says \
the account DOES hold, and the remark's own reasoning. When the remark is cut before \
its end, leave out the unfinished last thing.
Answer with only a JSON object: {"left_out": ["..."]}"""

FIND_PROMPT = """You get a whole document, then a numbered list of things. Someone is \
about to write, for each thing, 'the text says nothing about it'. For each thing, \
search the whole document and say whether that sentence would be false.
- spoken: yes when the document itself speaks of this very thing, at any place, even \
briefly: it names it, states it, describes it or argues about it. No when the document \
only speaks of a near subject, of the same people in another role, or of something from \
which the thing could be guessed.
- quotes: when yes, up to 2 passages copied character for character from the document, \
each of at least five words, where it speaks of the thing.
Answer with only a JSON object, one entry per number: {"things": [{"n": 1, "spoken": \
"yes|no", "quotes": ["..."]}]}"""

CONFIRM_PROMPT = """You get a passage of a document with one part marked by [[[ and \
]]], and the name of a thing. A critic says the text leaves this thing out. Someone \
answers by reading the marked part aloud. Must the critic give in?
First write, in at most 25 words, what the marked part says about the thing: who does \
or undergoes what. Then answer.
- yes: the marked part speaks of this very thing, under any name (night nurses are \
hospital staff), even if briefly or to deny it;
- no: it speaks of its opposite, of a near subject, of the same people in another role, \
of a case that did not happen, or of something from which the thing could only be \
guessed.
Answer with only a JSON object: {"says": "...", "answer": "yes|no"}"""

# What Act III prints when — and only when — a thing was found in the document.
SPOKEN_BLOCK_HEAD = (
    "[CE DONT LE TEXTE PARLE — rangé par une persona parmi ce que la thèse "
    "laisse de côté, retrouvé dans le document]"
)
SPOKEN_CONSIGNE = (
    "- CE DONT LE TEXTE PARLE : le document entier a été relu, et chaque ligne\n"
    "  de ce bloc donne le passage qui parle du sujet. N'écris JAMAIS d'un de\n"
    "  ces sujets, sous aucune forme, que le texte, la thèse ou le locuteur\n"
    "  l'ignore, le tait ou le laisse de côté. Tu peux n'en rien dire. Si tu\n"
    "  t'en sers, pars de ce que le passage en dit ; que la thèse n'y réponde\n"
    "  pas ne s'écrit que si les données ci-dessus l'établissent.\n"
)
_PERSONA_LABELS_FR = {HISTORIAN: "l'historien", STRATEGIST: "le stratège"}


def cap_blind_spot(value: Any) -> str:
    """The persona's field under its cap, cut where a sentence or a word ends.

    A bare slice ended 32 of 109 recorded fields inside a word, and Act III
    printed the stump (#3748). One rule for the two personas; the mark that
    says "cut" is counted in the cap, so ``BLIND_SPOT_CAP`` stays the bound.
    """
    from argumentation_analysis.reporting.restitution.cited_units import (
        CUT_MARKER,
        truncate_at_boundary,
    )

    text = str(value or "").strip()
    if len(text) <= BLIND_SPOT_CAP:
        return text
    return truncate_at_boundary(text, BLIND_SPOT_CAP - len(CUT_MARKER))


def parse_blind_spot_check_value(
    raw: str, env_var: str = BLIND_SPOT_CHECK_ENV_VAR
) -> str:
    """The switch's closed vocabulary; blank is off, an unknown value refuses."""
    value = (raw or "").strip().lower()
    if not value or value == BLIND_SPOT_CHECK_OFF:
        return BLIND_SPOT_CHECK_OFF
    if value == BLIND_SPOT_CHECK_CONFRONT:
        return BLIND_SPOT_CHECK_CONFRONT
    raise ValueError(
        f"{env_var}={value!r} is not a recognised arm "
        f"(arms: {[BLIND_SPOT_CHECK_OFF, BLIND_SPOT_CHECK_CONFRONT]}) — "
        "refusing to run an ambiguous arm of the paired draw"
    )


def blind_spot_check_from_env(env_var: str = BLIND_SPOT_CHECK_ENV_VAR) -> str:
    """Read the switch once, at pipeline setup; never from an act."""
    return parse_blind_spot_check_value(os.environ.get(env_var, ""), env_var=env_var)


def blind_spot_check_state_value(arm: str) -> str:
    """The arm as the state names it: ``""`` is the control."""
    return "" if arm == BLIND_SPOT_CHECK_OFF else arm


def blind_spot_check_armed(state: Any) -> bool:
    """Read the arm the setup recorded on the state, never an environment pin."""
    return getattr(state, "blind_spot_check_armed", "") == BLIND_SPOT_CHECK_CONFRONT


# ---------------------------------------------------------------------------
# The check
# ---------------------------------------------------------------------------


class _Document:
    """The document and its citation fold, computed once for all the quotes."""

    def __init__(self, text: str) -> None:
        from argumentation_analysis.reporting.restitution.quote_fidelity import (
            folded_with_offsets,
        )

        self.text = text
        self.folded, self.offsets = folded_with_offsets(text)

    def span(self, quote: Any) -> Optional[Tuple[int, int]]:
        """Where the document holds ``quote``, by the citation rule's fold.

        A quote with an elision gap is refused: the vote reads ONE marked
        passage, and two fragments joined by a gap are not one.
        """
        from argumentation_analysis.reporting.restitution.quote_fidelity import (
            citation_fragments,
        )

        fragments = citation_fragments(str(quote or "").strip(' ".'))
        if len(fragments) != 1 or len(fragments[0]) < MIN_QUOTE_CHARS:
            return None
        found = self.folded.find(fragments[0])
        if found < 0:
            return None
        last = found + len(fragments[0]) - 1
        return self.offsets[found], self.offsets[last] + 1

    def in_place(self, span: Tuple[int, int]) -> str:
        """The passage marked inside its surroundings, for the votes."""
        start, end = span
        before = self.text[max(0, start - PLACE_RADIUS) : start]
        after = self.text[end : end + PLACE_RADIUS]
        return f"{before}[[[{self.text[start:end]}]]]{after}"


def _object_text(reply: Any) -> str:
    """The JSON object of a reply, without the words around it.

    Haiku sometimes adds a remark before or after the object it was asked for,
    on the same prompt again and again, so a retry does not help. Nothing inside
    the object is touched: a malformed one still fails to decode.
    """
    text = str(reply or "")
    start, end = text.find("{"), text.rfind("}")
    return text[start : end + 1] if 0 <= start < end else text


def _entries(payload: Any, key: str) -> Optional[List[Any]]:
    """The list a reply carries under ``key``, or None when it carries none."""
    value = payload.get(key) if isinstance(payload, dict) else None
    return value if isinstance(value, list) else None


async def _confirmed(
    thing: str, passage: str, ask: Callable[[str], Awaitable[Any]]
) -> bool:
    """True when every vote says the marked passage speaks of ``thing``."""
    prompt = f"{CONFIRM_PROMPT}\n\nTHE THING\n{thing}\n\nPASSAGE\n<<<\n{passage}\n>>>"
    replies = await asyncio.gather(*[ask(prompt) for _ in range(VOTES)])
    return all(
        isinstance(reply.payload, dict)
        and str(reply.payload.get("answer", "")).strip().lower() == "yes"
        for reply in replies
    )


async def _read_thing(
    thing: str,
    entry: Any,
    document: _Document,
    ask: Callable[[str], Awaitable[Any]],
) -> Dict[str, Any]:
    """The record of one thing: the verdict, and the passage it rests on."""
    if not isinstance(entry, dict):
        return {"thing": thing, "verdict": UNREAD}
    quotes = entry.get("quotes")
    spoken = str(entry.get("spoken", "")).strip().lower() == "yes"
    held: Optional[Tuple[int, int]] = None
    for quote in (quotes if spoken and isinstance(quotes, list) else [])[:MAX_QUOTES]:
        span = document.span(quote)
        if span is None:
            continue
        held = held or span
        if await _confirmed(thing, document.in_place(span), ask):
            return {
                "thing": thing,
                "verdict": SPOKEN,
                "quote": document.text[span[0] : span[1]],
                "offset": span[0],
            }
    if held is None:
        return {"thing": thing, "verdict": LEFT_OUT}
    return {"thing": thing, "verdict": UNCONFIRMED, "offset": held[0]}


async def _check_field(
    field_text: str,
    document: _Document,
    ask: Callable[[str], Awaitable[Any]],
) -> Tuple[str, List[Dict[str, Any]]]:
    """``(status, things)`` for one persona's field."""
    split = await ask(f"{SPLIT_PROMPT}\n\nTHE REMARK\n{field_text}")
    if split.status != "ok":
        return split.status, []
    named = _entries(split.payload, "left_out")
    if named is None:
        return "parse_error", []
    things = [str(thing).strip() for thing in named if str(thing or "").strip()]
    if not things:
        return "ok", []
    listed = "\n".join(
        f"{i}. {thing}" for i, thing in enumerate(things, start=1) if i <= MAX_THINGS
    )
    # The document comes FIRST and the instruction after it. The other way round,
    # in one message, the search overlooked a thing the text speaks of in 4 of 6
    # paired calls, against 0 of 3 in this order (#3748).
    found = await ask(
        f"DOCUMENT\n<<<\n{document.text}\n>>>\n\n{FIND_PROMPT}\n\nTHE THINGS\n{listed}"
    )
    if found.status != "ok":
        return found.status, []
    entries = _entries(found.payload, "things")
    if entries is None:
        return "parse_error", []
    by_number = {str(e.get("n")).strip(): e for e in entries if isinstance(e, dict)}
    records = await asyncio.gather(
        *[
            _read_thing(thing, by_number.get(str(i)), document, ask)
            for i, thing in enumerate(things, start=1)
        ]
    )
    return "ok", list(records)


async def check_blind_spots(
    document: str,
    fields: Mapping[str, str],
    llm_callable: Optional[Callable[[str], Awaitable[str]]],
    *,
    budget_s: float = CHECK_BUDGET_S,
) -> Dict[str, Any]:
    """Confront each persona's blind spot with the whole document.

    ``fields`` maps a persona to its recorded ``blind_spot``. The record:

    - ``status``: per persona, ``ok``, ``no_field`` (nothing was named),
      ``no_document``, ``no_llm``, ``llm_error``, ``parse_error`` or
      ``timeout``;
    - ``things``: one entry per thing of an ``ok`` persona, with its verdict
      and, for a thing found, the document's own words and their offset.

    Fail-open by design, and named: whatever is not ``ok`` leaves the persona's
    sentence as it was. The check never raises, because the act it serves is
    worth more than the check.
    """
    status: Dict[str, str] = {}
    things: List[Dict[str, Any]] = []
    named = {p: str(t or "").strip() for p, t in fields.items()}
    asked = {p: t for p, t in named.items() if t}
    status.update({p: "no_field" for p in named if p not in asked})
    if not asked:
        return {"status": status, "things": things}
    if llm_callable is None or not (document or "").strip():
        reason = "no_llm" if llm_callable is None else "no_document"
        status.update({p: reason for p in asked})
        return {"status": status, "things": things}

    source = _Document(document)
    gate = asyncio.Semaphore(MAX_PARALLEL_CALLS)
    call = llm_callable

    async def _gated(prompt: str) -> str:
        async with gate:
            return _object_text(await call(prompt))

    async def _ask(prompt: str) -> Any:
        return await request_json_reply(_gated, prompt, attempts=CHECK_ATTEMPTS)

    async def _one(persona: str, text: str) -> Tuple[str, List[Dict[str, Any]]]:
        try:
            return await asyncio.wait_for(
                _check_field(text, source, _ask), timeout=budget_s
            )
        except asyncio.TimeoutError:
            return "timeout", []
        except Exception as exc:  # noqa: BLE001 — named, and the act still runs
            logger.warning(
                "Blind-spot check (%s) failed, the field stays as written: %s",
                persona,
                type(exc).__name__,
            )
            return "llm_error", []

    results = await asyncio.gather(*[_one(p, t) for p, t in asked.items()])
    for persona, (outcome, records) in zip(asked, results):
        status[persona] = outcome
        things.extend({"persona": persona, **record} for record in records)
    logger.info(
        "Blind-spot check: %s; %d thing(s) named, %d found in the document",
        status,
        len(things),
        sum(1 for thing in things if thing["verdict"] == SPOKEN),
    )
    return {"status": status, "things": things}


async def run_blind_spot_check(
    state: Any, llm_callable: Optional[Callable[[str], Awaitable[str]]]
) -> Dict[str, Any]:
    """Check the two recorded fields and leave the record on the state."""
    fields = {
        persona: str((getattr(state, key, None) or {}).get("blind_spot", "") or "")
        for persona, key in PERSONA_FIELDS.items()
    }
    record = await check_blind_spots(
        str(getattr(state, "raw_text", "") or ""), fields, llm_callable
    )
    state.blind_spot_checks = record
    return record


# ---------------------------------------------------------------------------
# What Act III reads
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class BlindSpotView:
    """The two personas' fields as Act III prints them.

    ``fields`` holds the sentence as written when nothing was found, and the
    things that remain when something was. ``spoken`` is ``(persona label,
    thing, passage)``; empty, it adds nothing to the prompt.
    """

    fields: Dict[str, str]
    spoken: Tuple[Tuple[str, str, str], ...] = ()


def blind_spots_for_act(state: Any) -> BlindSpotView:
    """The fields of ``state``, minus what its record found in the document.

    The record is read whatever the arm: it exists only when the arm ran, and
    an act that ignored it would print the absence the run has refuted.
    """
    from argumentation_analysis.reporting.restitution.cited_units import (
        truncate_at_boundary,
    )

    fields = {
        persona: str(
            (getattr(state, key, None) or {}).get("blind_spot", "") or ""
        ).strip()
        for persona, key in PERSONA_FIELDS.items()
    }
    record = getattr(state, "blind_spot_checks", None) or {}
    recorded = record.get("things") if isinstance(record, dict) else None
    things = [t for t in recorded or [] if isinstance(t, dict)]
    spoken: List[Tuple[str, str, str]] = []
    for persona in PERSONA_FIELDS:
        mine = [t for t in things if t.get("persona") == persona]
        found = [t for t in mine if t.get("verdict") == SPOKEN]
        if not found:
            continue
        fields[persona] = " ; ".join(
            str(t.get("thing", "")) for t in mine if t.get("verdict") != SPOKEN
        )
        for thing in found:
            passage = truncate_at_boundary(
                " ".join(str(thing.get("quote", "")).split()), PASSAGE_CAP
            )
            spoken.append(
                (_PERSONA_LABELS_FR[persona], str(thing.get("thing", "")), passage)
            )
    return BlindSpotView(fields=fields, spoken=tuple(spoken))


def spoken_block(spoken: Tuple[Tuple[str, str, str], ...]) -> str:
    """The block of what the text does speak of; ``""`` when there is nothing."""
    if not spoken:
        return ""
    lines = "\n".join(
        f"  - {thing} (relevé par {label}) : le texte en parle — « {passage} »"
        for label, thing, passage in spoken
    )
    return f"{SPOKEN_BLOCK_HEAD}\n{lines}\n\n"


__all__ = [
    "BLIND_SPOT_CAP",
    "BLIND_SPOT_CHECK_CONFRONT",
    "BLIND_SPOT_CHECK_ENV_VAR",
    "BLIND_SPOT_CHECK_OFF",
    "BlindSpotView",
    "SPOKEN_CONSIGNE",
    "blind_spot_check_armed",
    "blind_spot_check_from_env",
    "blind_spot_check_state_value",
    "blind_spots_for_act",
    "cap_blind_spot",
    "check_blind_spots",
    "parse_blind_spot_check_value",
    "run_blind_spot_check",
    "spoken_block",
]
