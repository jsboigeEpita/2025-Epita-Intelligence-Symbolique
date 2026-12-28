"""Does the document reply to this objection? (#4176, step 2)

The report puts objections to the speaker. An objection the document answers
two pages later is a false reproach, and nothing in the record said so. For
the six best-scored objections of a run, one call each asks whether the
document says something in reply. The same question for every speaker, and it
never asks who is right.

One call per objection, the document first and the question last: the form
measured on #4176 (48 replies right of 53, read by hand), and the one a
prefix cache serves. A reply is kept only when its quote is found in the
document; the stored quote is the document's own words, never the model's
copy.

Off by default: ``ARGUMENTATION_DOCUMENT_REPLY=on`` runs it.
"""

from __future__ import annotations

import os
from typing import Any, Awaitable, Callable, Dict, List, Mapping, Tuple

from argumentation_analysis.agents.core.context._json_reply import request_json_reply
from argumentation_analysis.agents.core.counter_argument.objection_aim import (
    is_set_aside,
)
from argumentation_analysis.agents.core.quality.passage import locate_quote
from argumentation_analysis.services.llm_cache import LLMCacheMiss

DOCUMENT_REPLY_ENV_VAR = "ARGUMENTATION_DOCUMENT_REPLY"
DOCUMENT_REPLY_OFF = "off"
DOCUMENT_REPLY_ON = "on"
DOCUMENT_REPLY_VALUES = (DOCUMENT_REPLY_OFF, DOCUMENT_REPLY_ON)

#: Objections asked about per run, best score first.
DOCUMENT_REPLY_BUDGET = 6

ANSWERED = "answered"
UNANSWERED = "unanswered"
#: No verdict: the call failed, the answer could not be read, or its quote is
#: not in the document. Nothing is printed for it.
NOT_JUDGED = "not_judged"

#: How much of a quoted reply a writer receives.
REPLY_QUOTE_CAP = 300

Call = Callable[[str], Awaitable[str]]


def parse_document_reply_value(
    raw: str, *, env_var: str = DOCUMENT_REPLY_ENV_VAR
) -> str:
    """The arm a raw value names; empty is the control, unknown raises."""
    value = (raw or "").strip().lower()
    if not value:
        return DOCUMENT_REPLY_OFF
    if value not in DOCUMENT_REPLY_VALUES:
        raise ValueError(
            f"{env_var}={raw!r}: expected one of {', '.join(DOCUMENT_REPLY_VALUES)}"
        )
    return value


def document_reply_from_env(env_var: str = DOCUMENT_REPLY_ENV_VAR) -> str:
    """The arm the environment names, read once at pipeline setup."""
    return parse_document_reply_value(os.environ.get(env_var, ""), env_var=env_var)


def document_reply_state_value(arm: str) -> str:
    """What the state records: empty under the control."""
    return arm if arm == DOCUMENT_REPLY_ON else ""


def build_document_reply_prompt(document: str, passage: str, objection: str) -> str:
    """The document first, the question last."""
    return (
        f"DOCUMENT\n<<<\n{document}\n>>>\n\n"
        f"PASSAGE OBJECTED TO\n«{passage}»\n\n"
        f"OBJECTION\n{objection}\n\n"
        "QUESTION\n"
        "Does the DOCUMENT itself say something in reply to this objection, "
        "anywhere: a reason, a fact, a figure, a precedent, a concession? "
        "Whether that reply is right or strong does not matter, only whether "
        "the document says something to the objection. Repeating the claim "
        "objected to is not a reply.\n"
        "Answer with only a JSON object, either "
        '{"reply": "answered", "quote": "<the words of the document that reply, '
        'copied exactly, one or two sentences>"} or {"reply": "unanswered"}'
    )


async def ask_document_reply(
    document: str, passage: str, objection: str, call: Call
) -> Dict[str, Any]:
    """One verdict: ``state``, and the quote and its span when answered."""
    try:
        reply = await request_json_reply(
            call, build_document_reply_prompt(document, passage, objection)
        )
    except LLMCacheMiss:
        raise
    except Exception as exc:
        return {"state": NOT_JUDGED, "reason": f"llm_error: {type(exc).__name__}"}
    if reply.status != "ok":
        return {"state": NOT_JUDGED, "reason": reply.status}
    payload = reply.payload if isinstance(reply.payload, dict) else {}
    verdict = str(payload.get("reply", "")).strip().lower()
    if verdict == UNANSWERED:
        return {"state": UNANSWERED}
    if verdict != ANSWERED:
        return {"state": NOT_JUDGED, "reason": "unknown_verdict"}
    span = locate_quote(document, str(payload.get("quote") or ""))
    if span is None:
        return {"state": NOT_JUDGED, "reason": "quote_not_found"}
    return {
        "state": ANSWERED,
        "quote": document[span[0] : span[1]],
        "span": [span[0], span[1]],
    }


def _overall_score(counter: Mapping[str, Any]) -> float:
    evaluation = counter.get("evaluation")
    if isinstance(evaluation, Mapping):
        score = evaluation.get("overall_score")
        if isinstance(score, (int, float)):
            return float(score)
    return 0.0


def select_objections(
    counters: List[Any],
    passages: Mapping[str, str],
    budget: int = DOCUMENT_REPLY_BUDGET,
) -> List[Tuple[Dict[str, Any], str]]:
    """The best-scored counters whose passage is known, with that passage."""
    eligible = [
        (counter, passages[str(counter.get("target_unit_id"))])
        for counter in counters
        if isinstance(counter, dict)
        and counter.get("counter_argument")
        and not is_set_aside(counter)
        and passages.get(str(counter.get("target_unit_id") or ""))
    ]
    eligible.sort(key=lambda pair: _overall_score(pair[0]), reverse=True)
    return eligible[:budget]


async def annotate_document_replies(
    counters: List[Any],
    passages: Mapping[str, str],
    document: str,
    call: Call,
    budget: int = DOCUMENT_REPLY_BUDGET,
) -> Dict[str, int]:
    """Stamp the verdicts on the selected counters; return them counted.

    The calls go one after the other: they share the document, and the first
    one leaves it in the cache for the next.
    """
    if not document.strip():
        return {}
    counts = {ANSWERED: 0, UNANSWERED: 0, NOT_JUDGED: 0}
    for counter, passage in select_objections(counters, passages, budget):
        verdict = await ask_document_reply(
            document, passage, str(counter["counter_argument"]), call
        )
        counts[verdict["state"]] += 1
        counter.update(reply_fields(verdict))
    return counts


def reply_fields(verdict: Mapping[str, Any]) -> Dict[str, Any]:
    """The verdict as the flat keys of a counter record.

    Flat so that the export's sanitizer drops the quote by its key.
    """
    fields = {"document_reply": verdict["state"]}
    if verdict.get("quote"):
        fields["document_reply_quote"] = verdict["quote"]
        fields["document_reply_span"] = verdict["span"]
    if verdict.get("reason"):
        fields["document_reply_reason"] = verdict["reason"]
    return fields


def reply_note(counter: Mapping[str, Any]) -> str:
    """What a writer is told about a counter, in one of two forms, or nothing."""
    state = counter.get("document_reply")
    if state == UNANSWERED:
        return "Dans le texte : aucune réponse à cette objection."
    quote = " ".join(str(counter.get("document_reply_quote") or "").split())
    if state != ANSWERED or not quote:
        return ""
    if len(quote) > REPLY_QUOTE_CAP:
        quote = quote[:REPLY_QUOTE_CAP].rsplit(" ", 1)[0] + " […]"
    return (
        "Dans le texte, quelque chose y répond (sans juger si la réponse tient) : "
        f"« {quote} »."
    )
