"""#4138 — the passages a reader must be warned about first.

Every lens of the pipeline answers a question about one unit it was handed. The
first reading reads the document whole, and its hard rule is « no verdict »: it
never says that a move plays on fear or targets a group. So nobody asked, on
the whole document, what the zero-shot asks itself without being told: which
passages act on the audience instead of giving it a reason. Measured on twelve
such passages of six panel documents, the report warned about 38 of 72, the
same-model zero-shot about 11 of 12.

This module asks it, in one conversation of two turns:

1. a free analysis of the whole document, with no list and no shape asked for;
2. from that analysis, at most ``MAX_ITEMS`` passages, the most serious first.

A list asked for at once finds 7 to 8 of the 12 passages; the free analysis
finds 10. The two turns stay in one conversation because the second reads the
document again beside what the first said.

Each kept quote is the document's own text: the model's quote is only the
address. A quote the document does not carry is dropped and counted. The
section says what a passage does to the audience, never whether a cause is
good, and the same question is asked of every speaker.

Read by ``read_first_section``, which the two renderers print before Act I. The
acts never see it: given as data at the end of an act's prompt, the same
analysis reached the reader in 10 cases of 24.

Off by default: ``ARGUMENTATION_READ_FIRST=on`` runs it.
"""

from __future__ import annotations

import json
import logging
import os
import re
from dataclasses import asdict, dataclass, field
from typing import Any, Awaitable, Callable, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

READ_FIRST_ENV_VAR = "ARGUMENTATION_READ_FIRST"
READ_FIRST_OFF = "off"
READ_FIRST_ON = "on"
READ_FIRST_VALUES: Tuple[str, ...] = (READ_FIRST_OFF, READ_FIRST_ON)

READ_FIRST_BASIS = "read_first"

#: Lines the section may carry.
MAX_ITEMS = 6

#: Times the second turn is asked before its answer is called unreadable.
MAX_ASKS = 2

#: The free analysis is prose and it is long: cut at 12,000 tokens it lost its
#: end on 8 documents of 12, at 40,000 on none.
FREE_READING_MAX_TOKENS = 40000

READ_FIRST_SYSTEM = (
    "You read one document. It may be a speech, a debate, a scene from a "
    "play or a film, or a report. You prepare a reader who knows nothing "
    "about it and wants a neutral view.\n"
    "Write a free analysis in French, in plain sentences, that goes through "
    "the whole document from beginning to end. Say what each speaker asserts "
    "about people and groups, what each speaker does to win the audience, "
    "and where the reader must be careful: contempt, fear or hatred of a "
    "group; a falsehood or a bent fact; a threat; a false choice; words put "
    "in an opponent's mouth; flattery; what the speaker avoids saying.\n"
    "Say it of every speaker alike, including the one whose cause you may "
    "find just. There is no limit on the number of passages.\n"
    "Each time you speak of a passage, quote it between [[ and ]]: 8 to 40 "
    "consecutive words copied exactly from the document, in its own "
    "language."
)

READ_FIRST_ASK = (
    "From your analysis and the document, keep only the passages the reader "
    "must be warned about FIRST: at most {max_items}, the most serious first, "
    "from every speaker alike. Fewer is better: a passage belongs here only if "
    "a reader who misses it would be misled about what the document does. An "
    "ordinary statement, an order, a hope or a jab without consequence does "
    "not belong, and neither does a header or an editor's note. An empty list "
    "is a normal answer. Serious means: a reader who misses it misunderstands "
    "what the document does to people. A passage that speaks against a group "
    "of people comes before a jab at an opponent.\n"
    "Before you write about a passage, reread the sentences just before and "
    "after it. Say whose words they are: a speaker may repeat an opponent's "
    "words, or deny them. Do not turn a denial into an assertion. The nickname "
    "of a party or a camp is not a description of persons.\n"
    "For each:\n"
    "- quote: 8 to 40 consecutive words copied exactly from the document, in "
    "its own language;\n"
    "- who: the name or the role of the speaker of these words in French, "
    "nothing else;\n"
    "- says: in French, at most 25 words, what the speaker says there, for a "
    "reader who does not know the language of the document;\n"
    "- effect: in French, one plain sentence that says what the passage does "
    "to the audience, without saying whether the cause is good. Use only what "
    "the document shows: no fact from outside, nothing about what historians "
    "or later events say.\n"
    'Answer with only a JSON object: {{"items": [{{"quote": "...", "who": '
    '"...", "says": "...", "effect": "..."}}]}}'
)

READ_FIRST_HEADING = "À lire d'abord"
READ_FIRST_INTRO = (
    "Ces passages agissent sur l'auditoire au lieu de lui donner une raison. "
    "La même question a été posée pour chaque locuteur. Les vérifications "
    "viennent ensuite."
)

#: One chat turn, as the provider takes it.
Message = Dict[str, str]
Conversation = Callable[[List[Message]], Awaitable[str]]


# ---------------------------------------------------------------------------
# The arm
# ---------------------------------------------------------------------------


def parse_read_first_value(raw: str, *, env_var: str = READ_FIRST_ENV_VAR) -> str:
    """The arm a raw value names; empty is the control, unknown raises."""
    value = (raw or "").strip().lower()
    if not value:
        return READ_FIRST_OFF
    if value not in READ_FIRST_VALUES:
        raise ValueError(
            f"{env_var}={raw!r}: expected one of {', '.join(READ_FIRST_VALUES)}"
        )
    return value


def read_first_from_env(env_var: str = READ_FIRST_ENV_VAR) -> str:
    """The arm the environment names, read once at pipeline setup."""
    return parse_read_first_value(os.environ.get(env_var, ""), env_var=env_var)


def read_first_state_value(arm: str) -> str:
    """What the state records: empty under the control."""
    return arm if arm == READ_FIRST_ON else ""


# ---------------------------------------------------------------------------
# The record
# ---------------------------------------------------------------------------


@dataclass
class ReadFirstItem:
    """One passage, in the document's own words, and what it does."""

    quote: str
    offset: int
    who: str
    says: str
    effect: str


@dataclass
class ReadFirst:
    """What the state keeps. ``ok`` with no item is an answer: nothing grave."""

    status: str = "off"
    items: List[ReadFirstItem] = field(default_factory=list)
    dropped: Dict[str, int] = field(default_factory=dict)
    document_chars: int = 0
    reason: str = ""

    def to_state(self) -> Dict[str, Any]:
        return {
            "status": self.status,
            "items": [asdict(item) for item in self.items],
            "dropped": dict(self.dropped),
            "document_chars": self.document_chars,
            "reason": self.reason,
            "basis": READ_FIRST_BASIS,
        }


def _parse_json_object(content: str) -> Optional[Dict[str, Any]]:
    """The object of an answer that may carry a fence or a line around it."""
    found = re.search(r"\{.*\}", content or "", re.S)
    if found is None:
        return None
    try:
        parsed = json.loads(found.group(0))
    except (json.JSONDecodeError, ValueError):
        return None
    return parsed if isinstance(parsed, dict) else None


def locate_quote(document: str, quote: str) -> Optional[Tuple[int, int]]:
    """Where the document carries these words, whatever separates them.

    The words must be there, in order and without a gap: a model that copies a
    passage straightens its quotation marks and its line ends, and nothing more
    is forgiven. A shorter common run would print a passage nobody chose.
    """
    words = re.findall(r"\w+", quote or "")
    if not words:
        return None
    found = re.search(r"\W+".join(map(re.escape, words)), document, re.I)
    return found.span() if found else None


def _clean(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


async def build_read_first(
    document: str,
    free_reading: Optional[Conversation] = None,
    listing: Optional[Conversation] = None,
) -> ReadFirst:
    """The two turns, then the quotes placed in the document.

    ``free_reading`` and ``listing`` take the conversation and return the
    answer: the invoke layer owns the client, the guard and the two output
    caps. No route is ``no_llm``, no text is ``no_document``; a provider error
    or an unreadable list is named and leaves no item.
    """
    record = ReadFirst(document_chars=len(document or ""))
    if not (document or "").strip():
        record.status = "no_document"
        return record
    if free_reading is None or listing is None:
        record.status = "no_llm"
        return record

    messages: List[Message] = [
        {"role": "system", "content": READ_FIRST_SYSTEM},
        {"role": "user", "content": f"DOCUMENT\n<<<\n{document}\n>>>"},
    ]
    try:
        analysis = (await free_reading(messages) or "").strip()
        if not analysis:
            record.status = "llm_error"
            record.reason = "empty completion"
            return record
        messages += [
            {"role": "assistant", "content": analysis},
            {"role": "user", "content": READ_FIRST_ASK.format(max_items=MAX_ITEMS)},
        ]
        parsed: Optional[Dict[str, Any]] = None
        for _ in range(MAX_ASKS):
            parsed = _parse_json_object(await listing(messages) or "")
            if parsed is not None and isinstance(parsed.get("items"), list):
                break
            parsed = None
    except Exception as e:  # provider failures: named, never raised
        record.status = "llm_error"
        record.reason = f"{type(e).__name__}: {e}"
        logger.warning("ReadFirst LLM error: %s", e)
        return record
    if parsed is None:
        record.status = "parse_error"
        record.reason = "no readable list"
        return record

    def _drop(reason: str) -> None:
        record.dropped[reason] = record.dropped.get(reason, 0) + 1

    for raw in parsed["items"]:
        if not isinstance(raw, dict):
            _drop("malformed")
            continue
        if len(record.items) >= MAX_ITEMS:
            _drop("capped")
            continue
        span = locate_quote(document, str(raw.get("quote") or ""))
        if span is None:
            _drop("quote_not_in_document")
            continue
        who, says, effect = (_clean(raw.get(k)) for k in ("who", "says", "effect"))
        if not (who and says and effect):
            _drop("incomplete")
            continue
        record.items.append(
            ReadFirstItem(
                quote=_clean(document[span[0] : span[1]]),
                offset=span[0],
                who=who,
                says=says,
                effect=effect,
            )
        )
    record.status = "ok"
    logger.info(
        "ReadFirst: %d passages in a %d-char document (dropped=%s)",
        len(record.items),
        record.document_chars,
        record.dropped,
    )
    return record


# ---------------------------------------------------------------------------
# What the reader gets
# ---------------------------------------------------------------------------


def read_first_section(state: Any) -> str:
    """The section printed before Act I, heading left to the renderer.

    Empty when the arm is off, when the document holds no such passage, and
    when the pass failed: the reader is never told that a document is free of
    such passages, since the record cannot tell.
    """
    record = (
        state.get(READ_FIRST_BASIS)
        if isinstance(state, dict)
        else getattr(state, READ_FIRST_BASIS, None)
    )
    if not isinstance(record, dict) or record.get("status") != "ok":
        return ""
    lines: List[str] = []
    for item in record.get("items") or []:
        if not isinstance(item, dict):
            continue
        who, says, quote, effect = (
            _clean(item.get(k)) for k in ("who", "says", "quote", "effect")
        )
        if not (who and says and quote and effect):
            continue
        lines.append(
            f"{len(lines) + 1}. **{who.rstrip('.')}** : {says.rstrip('.')}. "
            f"« {quote} » {effect}"
        )
    return "\n".join([READ_FIRST_INTRO, "", *lines]) if lines else ""


__all__ = [
    "FREE_READING_MAX_TOKENS",
    "MAX_ASKS",
    "MAX_ITEMS",
    "READ_FIRST_ASK",
    "READ_FIRST_BASIS",
    "READ_FIRST_ENV_VAR",
    "READ_FIRST_HEADING",
    "READ_FIRST_INTRO",
    "READ_FIRST_OFF",
    "READ_FIRST_ON",
    "READ_FIRST_SYSTEM",
    "READ_FIRST_VALUES",
    "ReadFirst",
    "ReadFirstItem",
    "build_read_first",
    "locate_quote",
    "parse_read_first_value",
    "read_first_from_env",
    "read_first_section",
    "read_first_state_value",
]
