"""Read the document again before it is said to leave something out (#3748).

The historian and the strategist each name what the thesis LEAVES OUT
(``blind_spot``, #3432 ask 2). The field is model knowledge by design, and
Act III prints it as such. But it also makes a claim about the document — "the
text does not speak of this" — and nothing read the document to check it.
Four false statements were traced back by hand through the recorded cycles c23
to c27b: three were not invented by the act that printed them, they were copied
from this field, and one of the three came back in three cycles.

So the field is split into the things it names, and the WHOLE document is
searched for each. A thing stays on the persona's list only when the search finds
nothing: once it copies a passage the document holds (the citation rule's own
fold), the thing is withdrawn, and Act III is told nothing about it. The search
is allowed to be wrong: a wrong withdrawal costs one true remark, never a false
statement. A failed call leaves the field as it was, with its status on the
record.

Two richer forms were measured and dropped (#3748). Handing Act III the withdrawn
things with their passage cost 3 to 5 wrong sentences out of 16: the passage of a
wrong find got relayed, and the two lists got mixed. Three votes per passage kept
on the list 39 things of 197, and the text spoke of about 24 of them.

The ``named`` arm adds one call per document, after the search: for each thing
still on a list, the actor it is about and whether the document names that
actor. A thing can stay left out while its actor is named in another role, and
nothing on the record said so. No act reads these fields; the prompts of the
three acts are those of ``withdraw``.

On by default: over two paid draws of the ten panel documents, read blind, the
acts printed 6 false absences taken from these lists without the check, and none
with it. ``ARGUMENTATION_BLIND_SPOT_CHECK=off`` is the control. The switch
follows the setup convention of the other arms — resolved once by
``unified_pipeline``, carried by the state, never read from the environment by
an act.
"""

from __future__ import annotations

import asyncio
import logging
import os
from typing import Any, Awaitable, Callable, Dict, List, Mapping, Optional, Tuple

from argumentation_analysis.core.wall_clock import scaled

from ._json_reply import request_json_reply

logger = logging.getLogger(__name__)

BLIND_SPOT_CHECK_OFF = "off"
BLIND_SPOT_CHECK_WITHDRAW = "withdraw"
BLIND_SPOT_CHECK_NAMED = "named"
#: The arms that run the check; ``named`` also records the actors.
_ARMS_THAT_CHECK = (BLIND_SPOT_CHECK_WITHDRAW, BLIND_SPOT_CHECK_NAMED)
BLIND_SPOT_CHECK_ENV_VAR = "ARGUMENTATION_BLIND_SPOT_CHECK"

HISTORIAN = "historian"
STRATEGIST = "strategist"
#: persona -> the state dict that carries its ``blind_spot``.
PERSONA_FIELDS: Dict[str, str] = {
    HISTORIAN: "historical_context",
    STRATEGIST: "strategic_read",
}

#: What the search found for one thing. Only ``spoken`` takes it off the
#: persona's list.
SPOKEN = "spoken"  # a passage the document holds
LEFT_OUT = "left_out"  # no passage the document holds
UNREAD = "unread"  # the search's reply carried no entry for it

#: How many passages the search may offer for one thing.
MAX_QUOTES = 2
#: The judge's floor for a citation (#3375): a word or two is a keyword.
MIN_QUOTE_CHARS = 8
#: Output cap of each call. Well above the longest measured reply: the cap has
#: to hold the reasoning of a model that reasons before it answers.
CHECK_MAX_TOKENS = 3000
#: Wall budget of the whole check, in seconds. It runs inside Act III's phase
#: (180 s), before the act's own call; a check that is not done by then leaves
#: the field as the persona wrote it.
CHECK_BUDGET_S = 45.0
#: Attempts at a reply that decodes (:func:`request_json_reply`).
CHECK_ATTEMPTS = 3

#: How many things of one field are searched for; the rest stay ``unread``.
#: The recorded fields name four on average.
MAX_THINGS = 12
#: The most calls the check can make on one document, malformed replies
#: included: what a paid re-draw announces before it spends.
MAX_CALLS = CHECK_ATTEMPTS * len(PERSONA_FIELDS) * 2
#: What the ``named`` arm adds: one call for the two lists together.
MAX_NAMING_CALLS = CHECK_ATTEMPTS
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

NAMED_PROMPT = """You get a whole document, then a numbered list of things that a \
remark says the document leaves out. For each thing, say which actor it is about and \
whether the document names that actor.
- actor: the person, group, people, institution or state the thing is about, as a short \
French noun phrase; an empty string when the thing is about no actor.
- words: when the document names that actor, at any place, under any name or in any \
language, the words that name it, copied character for character from the document; \
an empty string when it does not.
Answer with only a JSON object, one entry per number: {"things": [{"n": 1, "actor": \
"...", "words": "..."}]}"""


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
    """The switch's closed vocabulary; blank is the check, an unknown value
    refuses."""
    value = (raw or "").strip().lower()
    if not value:
        return BLIND_SPOT_CHECK_WITHDRAW
    if value in (BLIND_SPOT_CHECK_OFF, *_ARMS_THAT_CHECK):
        return value
    raise ValueError(
        f"{env_var}={value!r} is not a recognised arm "
        f"(arms: {[BLIND_SPOT_CHECK_OFF, *_ARMS_THAT_CHECK]}) — "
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
    return getattr(state, "blind_spot_check_armed", "") in _ARMS_THAT_CHECK


def blind_spot_check_calls(arm: str) -> int:
    """The most calls ``arm`` can add to one document."""
    if arm == BLIND_SPOT_CHECK_NAMED:
        return MAX_CALLS + MAX_NAMING_CALLS
    return MAX_CALLS if arm in _ARMS_THAT_CHECK else 0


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

        A quote with an elision gap is refused: two fragments joined by a gap
        are not one passage.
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

    def name_span(self, words: Any) -> Optional[Tuple[int, int]]:
        """Where the document holds the name ``words``, as whole words.

        A name has no length floor, so it must not be read inside another word.
        """
        from argumentation_analysis.reporting.restitution.quote_fidelity import (
            citation_fragments,
        )

        fragments = citation_fragments(str(words or "").strip(' ".'))
        if len(fragments) != 1:
            return None
        found = self.folded.find(fragments[0])
        while found >= 0:
            start = self.offsets[found]
            end = self.offsets[found + len(fragments[0]) - 1] + 1
            if not (self.text[:start][-1:].isalnum() or self.text[end:][:1].isalnum()):
                return start, end
            found = self.folded.find(fragments[0], found + 1)
        return None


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


def _read_thing(thing: str, entry: Any, document: _Document) -> Dict[str, Any]:
    """The record of one thing: the verdict, and the passage it rests on."""
    if not isinstance(entry, dict):
        return {"thing": thing, "verdict": UNREAD}
    quotes = entry.get("quotes")
    spoken = str(entry.get("spoken", "")).strip().lower() == "yes"
    for quote in (quotes if spoken and isinstance(quotes, list) else [])[:MAX_QUOTES]:
        span = document.span(quote)
        if span is not None:
            return {
                "thing": thing,
                "verdict": SPOKEN,
                "quote": document.text[span[0] : span[1]],
                "offset": span[0],
            }
    return {"thing": thing, "verdict": LEFT_OUT}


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
    found = await ask(_about(document, FIND_PROMPT, things[:MAX_THINGS]))
    if found.status != "ok":
        return found.status, []
    by_number = _by_number(found.payload)
    if by_number is None:
        return "parse_error", []
    return "ok", [
        _read_thing(thing, by_number.get(str(i)), document)
        for i, thing in enumerate(things, start=1)
    ]


def _about(document: _Document, instruction: str, things: List[str]) -> str:
    """A question about numbered things, asked of the whole document.

    The document comes FIRST and the instruction after it. The other way round,
    in one message, the search overlooked a thing the text speaks of in 4 of 6
    paired calls, against 0 of 3 in this order (#3748).
    """
    listed = "\n".join(f"{i}. {thing}" for i, thing in enumerate(things, start=1))
    return (
        f"DOCUMENT\n<<<\n{document.text}\n>>>\n\n{instruction}\n\nTHE THINGS\n{listed}"
    )


def _by_number(payload: Any) -> Optional[Dict[str, Any]]:
    """The reply's ``things`` keyed by their number, or None without the list."""
    entries = _entries(payload, "things")
    if entries is None:
        return None
    return {str(e.get("n")).strip(): e for e in entries if isinstance(e, dict)}


def _read_actor(entry: Any, document: _Document) -> Dict[str, Any]:
    """What the record says of the actor of one thing.

    ``actor_named`` is absent when the reply does not settle it: no entry, or
    words the document does not hold.
    """
    if not isinstance(entry, dict) or "actor" not in entry:
        return {}
    actor = str(entry.get("actor") or "").strip()
    if not actor:
        return {"actor": ""}
    words = str(entry.get("words") or "").strip()
    if not words:
        return {"actor": actor, "actor_named": False}
    span = document.name_span(words)
    if span is None:
        return {"actor": actor}
    return {
        "actor": actor,
        "actor_named": True,
        "actor_words": document.text[span[0] : span[1]],
        "actor_offset": span[0],
    }


async def _name_actors(
    things: List[Dict[str, Any]],
    document: _Document,
    ask: Callable[[str], Awaitable[Any]],
) -> str:
    """Add the actor fields to ``things``; return the status of the call."""
    reply = await ask(_about(document, NAMED_PROMPT, [t["thing"] for t in things]))
    if reply.status != "ok":
        return str(reply.status)
    by_number = _by_number(reply.payload)
    if by_number is None:
        return "parse_error"
    for i, thing in enumerate(things, start=1):
        thing.update(_read_actor(by_number.get(str(i)), document))
    return "ok"


async def check_blind_spots(
    document: str,
    fields: Mapping[str, str],
    llm_callable: Optional[Callable[[str], Awaitable[str]]],
    *,
    budget_s: float = CHECK_BUDGET_S,
    name_actors: bool = False,
) -> Dict[str, Any]:
    """Confront each persona's blind spot with the whole document.

    ``fields`` maps a persona to its recorded ``blind_spot``. The record:

    - ``status``: per persona, ``ok``, ``no_field`` (nothing was named),
      ``no_document``, ``no_llm``, ``llm_error``, ``parse_error`` or
      ``timeout``;
    - ``things``: one entry per thing of an ``ok`` persona, with its verdict
      and, for a thing found, the document's own words and their offset.
      With ``name_actors``, a thing not found also carries ``actor`` (``""``
      when it is about none), ``actor_named`` and, when the document names it,
      ``actor_words`` and ``actor_offset``;
    - ``naming``: the status of that second question, when it was asked.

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
    call = llm_callable

    async def _reply(prompt: str) -> str:
        return _object_text(await call(prompt))

    async def _ask(prompt: str) -> Any:
        return await request_json_reply(_reply, prompt, attempts=CHECK_ATTEMPTS)

    async def _one(persona: str, text: str) -> Tuple[str, List[Dict[str, Any]]]:
        try:
            return await asyncio.wait_for(
                _check_field(text, source, _ask), timeout=scaled(budget_s)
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
    record: Dict[str, Any] = {"status": status, "things": things}
    kept = [thing for thing in things if thing["verdict"] != SPOKEN]
    if name_actors and kept:
        try:
            record["naming"] = await asyncio.wait_for(
                _name_actors(kept, source, _ask), timeout=scaled(budget_s)
            )
        except asyncio.TimeoutError:
            record["naming"] = "timeout"
        except Exception as exc:  # noqa: BLE001 — named, and the act still runs
            logger.warning("Blind-spot check (actors) failed: %s", type(exc).__name__)
            record["naming"] = "llm_error"
    return record


async def run_blind_spot_check(
    state: Any, llm_callable: Optional[Callable[[str], Awaitable[str]]]
) -> Dict[str, Any]:
    """Check the two recorded fields and leave the record on the state."""
    fields = {
        persona: str((getattr(state, key, None) or {}).get("blind_spot", "") or "")
        for persona, key in PERSONA_FIELDS.items()
    }
    record = await check_blind_spots(
        str(getattr(state, "raw_text", "") or ""),
        fields,
        llm_callable,
        name_actors=getattr(state, "blind_spot_check_armed", "")
        == BLIND_SPOT_CHECK_NAMED,
    )
    state.blind_spot_checks = record
    return record


# ---------------------------------------------------------------------------
# What Act III reads
# ---------------------------------------------------------------------------


def blind_spots_for_act(state: Any) -> Dict[str, str]:
    """persona -> its field, minus what the state's record found in the document.

    The sentence as written when nothing was found, the things that remain when
    something was. The record is read whatever the arm: it exists only when the
    arm ran, and an act that ignored it would print the absence the run refuted.
    """
    fields = {
        persona: str(
            (getattr(state, key, None) or {}).get("blind_spot", "") or ""
        ).strip()
        for persona, key in PERSONA_FIELDS.items()
    }
    record = getattr(state, "blind_spot_checks", None) or {}
    recorded = record.get("things") if isinstance(record, dict) else None
    things = [t for t in recorded or [] if isinstance(t, dict)]
    for persona in PERSONA_FIELDS:
        mine = [t for t in things if t.get("persona") == persona]
        left = [str(t.get("thing", "")) for t in mine if t.get("verdict") != SPOKEN]
        if len(left) < len(mine):
            fields[persona] = " ; ".join(left)
    return fields


__all__ = [
    "BLIND_SPOT_CAP",
    "BLIND_SPOT_CHECK_WITHDRAW",
    "BLIND_SPOT_CHECK_NAMED",
    "BLIND_SPOT_CHECK_ENV_VAR",
    "BLIND_SPOT_CHECK_OFF",
    "blind_spot_check_armed",
    "blind_spot_check_calls",
    "blind_spot_check_from_env",
    "blind_spot_check_state_value",
    "blind_spots_for_act",
    "cap_blind_spot",
    "check_blind_spots",
    "parse_blind_spot_check_value",
    "run_blind_spot_check",
]
