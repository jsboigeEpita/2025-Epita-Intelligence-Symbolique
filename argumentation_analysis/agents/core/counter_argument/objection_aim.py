"""Is this objection aimed at the speaker? (#4176, item 309)

The report prints counter-arguments as objections to the speaker. On c28a and
c28b, 29 of 100 printed objections were not aimed at them: they defended the
speaker against one of our own labels, or they answered a position the speaker
only reports. Each counter-argument is asked about once, after it is generated,
and the ones not aimed at the speaker are not printed.

The question is the one measured on #4176: the objection, and the speech around
the passage it answers. The record keeps the answer; nothing is deleted.

On by default since 2026-12-29 (item 365): on the nine recorded states of c29 it
set 23 of 230 objections aside, and a reading blind to the answers found 3 of the
23 set aside wrongly, for 4 allowed. ``ARGUMENTATION_OBJECTION_AIM=off`` is the
control.
"""

from __future__ import annotations

import os
import re
from typing import (
    Any,
    Awaitable,
    Callable,
    Dict,
    Iterator,
    List,
    Mapping,
    Optional,
    Tuple,
)

from argumentation_analysis.agents.core.context._json_reply import request_json_reply
from argumentation_analysis.agents.core.quality.passage import locate_quote
from argumentation_analysis.core.reading_window import gather_k_calls
from argumentation_analysis.services.llm_cache import LLMCacheMiss

OBJECTION_AIM_ENV_VAR = "ARGUMENTATION_OBJECTION_AIM"
OBJECTION_AIM_OFF = "off"
OBJECTION_AIM_ON = "on"
OBJECTION_AIM_VALUES = (OBJECTION_AIM_OFF, OBJECTION_AIM_ON)

SPEAKER = "speaker"
DEFENCE = "defence"
REPORTED = "reported"
OTHER = "other"
UNCLEAR = "unclear"
#: No verdict: the call failed or the answer could not be read. It is printed.
NOT_JUDGED = "not_judged"
_LETTERS = {"A": SPEAKER, "B": DEFENCE, "C": REPORTED, "D": OTHER, "E": UNCLEAR}
#: The answers that take an objection out of the print.
SET_ASIDE = frozenset({DEFENCE, REPORTED, OTHER})

#: A document this short is shown whole; a longer one only around the passage.
WHOLE_DOCUMENT_CAP = 6000
WINDOW = 3000

Call = Callable[[str], Awaitable[str]]
Span = Tuple[int, int]

QUESTION = """You are reading part of a speech, and one objection that was written about one passage of it.
The passage concerned is between ⟦ and ⟧ when it could be located.

Question: whom is the objection aimed at?
A = the speaker: it objects to something the speaker asserts, argues, implies or does in their own name.
B = it defends the speaker: it argues that a criticism or accusation made against the speaker's words does not hold.
C = a position the speaker only reports or quotes, in order to reject it or without taking it on.
D = something else that is not the speaker (for instance an analysis, or words that are not in the speech).
E = cannot tell.
Whether the objection is right, fair or strong does not matter: only whom it is aimed at.
Answer with only a JSON object: {"verdict": "A" or "B" or "C" or "D" or "E", "reason": "<one short sentence>"}"""


def parse_objection_aim_value(raw: str, *, env_var: str = OBJECTION_AIM_ENV_VAR) -> str:
    """The arm a raw value names; empty is the default (on), unknown raises."""
    value = (raw or "").strip().lower()
    if not value:
        return OBJECTION_AIM_ON
    if value not in OBJECTION_AIM_VALUES:
        raise ValueError(
            f"{env_var}={raw!r}: expected one of {', '.join(OBJECTION_AIM_VALUES)}"
        )
    return value


def objection_aim_from_env(env_var: str = OBJECTION_AIM_ENV_VAR) -> str:
    """The arm the environment names, read once at pipeline setup."""
    return parse_objection_aim_value(os.environ.get(env_var, ""), env_var=env_var)


def objection_aim_state_value(arm: str) -> str:
    """What the state records: empty under the control."""
    return arm if arm == OBJECTION_AIM_ON else ""


def _passage_candidates(
    source_quote: str, unit_text: str, target_text: str
) -> Iterator[str]:
    if source_quote:
        yield source_quote
    for text in (unit_text, target_text):
        text = re.sub(r"^\[(?:FALLACY:[^\]]*|quality=[^\]]*)\]\s*", "", text)
        quoted = re.search(r'\[quote:\s*"(.*)"\]\s*$', text, re.S)
        if quoted:
            yield quoted.group(1)
        if text:
            yield text


def passage_span(
    document: str, source_quote: str, unit_text: str, target_text: str
) -> Optional[Span]:
    """Where the objected passage is, or ``None``: the unit's recorded quote,
    else the quote its text carries, else that text itself."""
    for candidate in _passage_candidates(source_quote, unit_text, target_text):
        span = locate_quote(document, candidate)
        if span is not None:
            return (span[0], span[1])
    return None


def speech_context(document: str, span: Optional[Span]) -> str:
    """The speech the question is asked over, the passage marked."""
    if span is None:
        return document
    start, end = span
    marked = document[:start] + "⟦" + document[start:end] + "⟧" + document[end:]
    if len(document) <= WHOLE_DOCUMENT_CAP:
        return marked
    return marked[max(0, start - WINDOW) : end + 2 + WINDOW]


def build_objection_aim_prompt(
    document: str, span: Optional[Span], objection: str
) -> str:
    return (
        f"{QUESTION}\n\nSPEECH\n<<<\n{speech_context(document, span)}\n>>>\n\n"
        f"OBJECTION\n{objection}"
    )


async def ask_objection_aim(
    document: str, span: Optional[Span], objection: str, call: Call
) -> str:
    """One answer: whom the objection is aimed at, or ``not_judged``."""
    try:
        reply = await request_json_reply(
            call, build_objection_aim_prompt(document, span, objection)
        )
    except LLMCacheMiss:
        raise
    except Exception:
        return NOT_JUDGED
    if reply.status != "ok" or not isinstance(reply.payload, dict):
        return NOT_JUDGED
    letter = str(reply.payload.get("verdict", "")).strip().upper()
    return _LETTERS.get(letter, NOT_JUDGED)


async def annotate_objection_aims(
    counters: List[Any],
    unit_texts: Mapping[str, str],
    source_quotes: Mapping[str, str],
    document: str,
    call: Call,
) -> Dict[str, int]:
    """Stamp ``objection_aim`` on each counter with a text; return them counted."""
    if not document.strip():
        return {}
    asked = [
        counter
        for counter in counters
        if isinstance(counter, dict) and counter.get("counter_argument")
    ]

    async def _aim(counter: Dict[str, Any]) -> str:
        unit = str(counter.get("target_unit_id") or "")
        span = passage_span(
            document,
            source_quotes.get(unit, ""),
            unit_texts.get(unit, ""),
            str(counter.get("target_text") or counter.get("target_argument") or ""),
        )
        return await ask_objection_aim(
            document, span, str(counter["counter_argument"]), call
        )

    counts: Dict[str, int] = {}
    # A long document has up to sixty of them: a few at a time, in their order.
    for counter, aim in zip(asked, await gather_k_calls([_aim(c) for c in asked])):
        counter["objection_aim"] = aim
        counts[aim] = counts.get(aim, 0) + 1
    return counts


def is_set_aside(counter: Any) -> bool:
    """True when the record says this objection is not aimed at the speaker."""
    return isinstance(counter, Mapping) and counter.get("objection_aim") in SET_ASIDE


def printable_counters(counters: Any) -> Any:
    """The counter records the report may print; anything else passes through."""
    if not isinstance(counters, list) or not any(map(is_set_aside, counters)):
        return counters
    return [counter for counter in counters if not is_set_aside(counter)]


def set_aside_count(counters: Any) -> int:
    if not isinstance(counters, list):
        return 0
    return sum(map(is_set_aside, counters))
