"""Verify speaker and party labels against the document (#3556).

A located quotation establishes only that the model supplied a passage in the
document, not that its semantic classification is correct.

On by default since 2026-12-31: drawn with the check, none of the ten reports
of c30 calls a speaker, a character or a place unverified while the document
names it. c29b, drawn without it, had about 25 such sentences on nine documents;
other repairs separate the two cycles, so the fall is not this check's alone.
``ARGUMENTATION_SPEAKER_PARTY_CHECK=off`` is the control.
"""

from __future__ import annotations

import json
import os
from typing import Any, Awaitable, Callable, Dict, List, Optional

from ._json_reply import request_json_reply
from .blind_spot_check import _Document

CHECK_ENV_VAR = "ARGUMENTATION_SPEAKER_PARTY_CHECK"


def parse_check_value(value: str) -> str:
    """The arm a raw value names: blank is the default (``on``), ``off`` is the
    control and resolves to the empty string the state keeps for it. An
    unknown value raises before a run."""
    normalized = value.strip().lower()
    if normalized == "off":
        return ""
    if normalized in ("", "on"):
        return "on"
    raise ValueError(f"{CHECK_ENV_VAR}: expected 'on' or 'off', got {value!r}")


def check_from_env() -> str:
    return parse_check_value(os.environ.get(CHECK_ENV_VAR, ""))


CHECK_MAX_TOKENS = 12000
#: The calls one document costs when the check runs: :func:`check_document` asks once.
MAX_CALLS = 1
CHECK_PROMPT = """You have just read a whole document. Search it again to answer four questions. Every passage you give is copied character for character from the document, in its own language, one sentence at most, at least three words unless it is a heading.

1. speaker. For each PERSON listed below, does the document itself show that this person is the one who speaks? Only four things show it: a heading that gives the speech to this person, this person's name in front of the words, the speaker giving their own name, or someone introducing or addressing the speaker by name. Give the passage, or null.
2. parties. For each PARTY listed below, does the document itself name or designate this very party, in any language or wording? Give the passage, and in 'words' the exact words of this passage that name or designate the party. A passage where the party only speaks or acts without being named does not count: choose another passage, or answer null. Do not judge the position or the interests of the party.
3. names. For each NAME listed below: is it, in this document, 'character' (a character of a play, a film or a story, whose author is someone else), 'speaker' (the person who speaks in their own name), or 'other'? Give the passage that shows it best: the cast list, the name in front of the words, a stage direction.
4. occasion. For each OCCASION listed below (where or in what setting the words are given), does the document itself say it, in any language or wording: a title, a stage direction, an introduction, the speaker naming the assembly, the meeting or the medium? Give the passage, or null when it can only be guessed from the content.

Answer with only a JSON object: {"occasion": [{"n": 1, "quote": "..."}], "names": [{"n": 1, "is": "character|speaker|other", "quote": "..."}], "speaker": [{"n": 1, "quote": "..."}], "parties": [{"n": 1, "quote": "...", "words": "..."}]}"""


def verified_entries(
    document: str,
    payload: Any,
    key: str,
    count: int,
    locator: Optional[_Document] = None,
) -> List[Dict[str, Any]]:
    """Keep uniquely numbered entries with passages located in the document.

    Party designations must also be exact substrings of their quoted passage.
    Ambiguous duplicate numbers are rejected rather than resolved by order.
    """
    entries = payload.get(key) if isinstance(payload, dict) else None
    if not isinstance(entries, list):
        return []
    groups: Dict[int, List[Dict[str, Any]]] = {}
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        n = entry.get("n")
        if isinstance(n, bool) or not isinstance(n, int) or not 1 <= n <= count:
            continue
        groups.setdefault(n, []).append(entry)
    verified: List[Dict[str, Any]] = []
    locator = locator or _Document(document)
    for n, group in groups.items():
        if len(group) != 1:
            continue
        entry = group[0]
        offered_quote = entry.get("quote")
        span = locator.span(offered_quote)
        if span is None:
            continue
        quote = (
            offered_quote
            if isinstance(offered_quote, str) and offered_quote in document
            else document[span[0] : span[1]]
        )
        if key == "parties":
            words = entry.get("words")
            if not isinstance(words, str) or not words.strip() or words not in quote:
                continue
        if key == "names" and entry.get("is") not in {"character", "speaker", "other"}:
            continue
        allowed = {"n", "quote"}
        if key == "parties":
            allowed.add("words")
        if key == "names":
            allowed.add("is")
        verified.append({**{field: entry[field] for field in allowed}, "quote": quote})
    return verified


def candidates(state: Any) -> Dict[str, List[Dict[str, str]]]:
    """Gather both producer lists without merging their identities."""
    from argumentation_analysis.reporting.restitution.arena_record import (
        PROVENANCE_INFERRED,
        build_arena_record,
    )
    from argumentation_analysis.reporting.restitution.speaker_record import (
        build_speaker_record,
    )

    speaker = build_speaker_record(state)
    persons = (
        [{"name": speaker.value}]
        if speaker.value and speaker.provenance == PROVENANCE_INFERRED
        else []
    )
    names = [{"name": voice.value} for voice in speaker.other_voices]
    arena = build_arena_record(state)
    occasion = (
        [{"name": arena.value}]
        if arena.value and arena.provenance == PROVENANCE_INFERRED
        else []
    )
    parties: List[Dict[str, str]] = []
    for source, field in (
        ("stakeholders", "stakes_and_stakeholders"),
        ("players", "strategic_read"),
    ):
        container = getattr(state, field, None)
        values = container.get(source, []) if isinstance(container, dict) else []
        if not isinstance(values, list):
            continue
        for index, value in enumerate(values):
            if not isinstance(value, dict) or not str(value.get("name") or "").strip():
                continue
            parties.append(
                {
                    "source": source,
                    "index": str(index),
                    "name": str(value["name"]),
                    "role": str(value.get("role") or ""),
                }
            )
    return {
        "speaker": persons,
        "names": names,
        "parties": parties,
        "occasion": occasion,
    }


async def check_document(
    state: Any, llm: Optional[Callable[[str], Awaitable[str]]]
) -> Dict[str, Any]:
    """Make at most one call and preserve only located, numbered answers."""
    items = candidates(state)
    document = getattr(state, "raw_text", "")
    if not isinstance(document, str) or not document.strip():
        return {"status": "no_document"}
    if llm is None:
        return {"status": "no_llm"}
    if not any(items.values()):
        return {"status": "no_candidates"}
    lists = {
        key: [{"n": n, **entry} for n, entry in enumerate(values, 1)]
        for key, values in items.items()
    }
    prompt = f"{document}\n\n{CHECK_PROMPT}\n\n{json.dumps(lists, ensure_ascii=False)}"
    try:
        reply = await request_json_reply(llm, prompt, attempts=1)
    except Exception:
        return {"status": "llm_error"}
    if reply.status != "ok":
        return {"status": reply.status}
    if not isinstance(reply.payload, dict):
        return {"status": "parse_error"}
    result: Dict[str, Any] = {"status": "ok"}
    unlocated: Dict[str, List[Dict[str, str]]] = {}
    locator = _Document(document)
    for key, values in items.items():
        entries = verified_entries(document, reply.payload, key, len(values), locator)
        result[key] = [{**values[entry["n"] - 1], **entry} for entry in entries]
        located_numbers = {entry["n"] for entry in entries}
        unlocated[key] = [
            value
            for number, value in enumerate(values, 1)
            if number not in located_numbers
        ]
    result["unlocated"] = unlocated
    return result
