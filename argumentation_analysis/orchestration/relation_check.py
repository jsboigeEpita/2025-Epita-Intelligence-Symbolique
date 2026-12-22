"""#4059 — one shared relation check for proposed structured-argument pairs.

The seven formal relation translators used to hand their proposals directly
to the handlers: a model asked to find an attack returned attacks, even when
its own rationale said the source *supported* the target, and a support could
join a passage to its own restatement. The repair asks a second question on
each proposed pair, with the document in view, and keeps only the answer the
graph's relation calls for:

* supports keep ``reason``;
* pairwise attacks (Dung, weighted, ASPIC+ contradictions) keep ``against``.

The check never flips a direction: ``reversed`` is refused and counted, not
turned into an edge.  A call that fails, is cut at the token cap, or omits a
pair's number leaves that pair UNCHECKED — never silently refused.  The
caller decides the cause from the returned labels and the counts.

Wire shape: same call furniture as
:func:`structured_arg_translator._llm_extract_relations` (guarded completion,
determinism params, strict schema through
:func:`endpoint_compat.resolved_json_response_format`, the shared phase token
cap).  The system prompt and user layout are the measured pair-check prompt
from the #4059 probe, verbatim.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from argumentation_analysis.core.endpoint_compat import resolved_json_response_format

logger = logging.getLogger("UnifiedPipeline")

#: The six labels the checker may answer, in the prompt's order.
RELATION_LABELS: Tuple[str, ...] = (
    "reason",
    "reversed",
    "same",
    "topic",
    "against",
    "none",
)

#: #4059 — batches of 20 pairs per call (the probe's prompt layout, batched).
BATCH_SIZE = 20

RELATION_CHECK_SCHEMA_NAME = "structured_arg_relation_check"

RELATION_CHECK_SCHEMA: Dict[str, Any] = {
    "type": "object",
    "properties": {
        "pairs": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "n": {"type": "integer"},
                    "rel": {"type": "string", "enum": list(RELATION_LABELS)},
                    "why": {"type": "string"},
                },
                "required": ["n", "rel", "why"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["pairs"],
    "additionalProperties": False,
}

#: Verbatim system prompt of the measured #4059 pair check.
SYSTEM = (
    "You read a document, then a numbered list of pairs of statements drawn from it, (A) and (B). For each pair say how A "
    "relates to B in this document:\n"
    "- reason: the document gives A as a reason, a cause, a piece of evidence or a premise for B, or A plainly makes B "
    "more believable in the argument the document builds;\n"
    "- reversed: it is B that is given as a reason for A, not A for B;\n"
    "- same: A and B say the same thing in other words;\n"
    "- topic: they share a subject or stand near each other, but neither is a reason for the other;\n"
    "- against: A counts against B;\n"
    "- none: they have nothing to do with each other.\n"
    "Be strict: two statements of one speaker on one subject are 'topic' unless one really bears on the other. Do not "
    'judge whether the document is right. Answer with only a JSON object: {"pairs": [{"n": number, "rel": '
    '"reason|reversed|same|topic|against|none", "why": "at most 15 words"}]}. Every number appears once.'
)


def _ask(
    document: str, units: Mapping[str, str], batch: Sequence[Tuple[str, str]]
) -> str:
    """The measured user layout: the document, then numbered (A)/(B) pairs."""
    pairs = "\n".join(
        f"{n}. (A) {units[src]}\n   (B) {units[tgt]}"
        for n, (src, tgt) in enumerate(batch, 1)
    )
    return "DOCUMENT\n<<<\n" + document + "\n>>>\n\nPAIRS\n" + pairs


def _finish_reason(response: Any) -> Optional[str]:
    try:
        reason = response.choices[0].finish_reason
    except (AttributeError, IndexError, KeyError, TypeError):
        return None
    return str(reason) if reason is not None else None


def _parse_labels(raw: str, batch_size: int) -> List[Optional[str]]:
    """Map the model's numbered answers to one valid label per batch slot."""
    from argumentation_analysis.orchestration.invoke_callables import (
        _parse_json_from_llm,
    )

    answers: List[Optional[str]] = [None] * batch_size
    data = _parse_json_from_llm(raw)
    if not isinstance(data, dict):
        return answers
    items = data.get("pairs")
    if not isinstance(items, list):
        return answers
    for item in items:
        if not isinstance(item, dict):
            continue
        n = item.get("n")
        if isinstance(n, bool):
            continue
        try:
            index = int(n) - 1
        except (TypeError, ValueError):
            continue
        if index < 0 or index >= batch_size or answers[index] is not None:
            continue
        rel = item.get("rel")
        if not isinstance(rel, str):
            continue
        rel = rel.strip().lower()
        if rel in RELATION_LABELS:
            answers[index] = rel
    return answers


async def check_relation_pairs(
    document: str,
    units: Mapping[str, str],
    pairs: Sequence[Tuple[str, str]],
) -> List[Optional[str]]:
    """Check ``pairs`` of unit ids against ``document``.

    Returns one answer per proposed pair: one of :data:`RELATION_LABELS`, or
    ``None`` when the pair was not checked (call failed, reply cut, number
    absent, malformed answer, or a unit id missing from ``units``).  Batches
    of :data:`BATCH_SIZE` pairs; a failed batch never erases another batch's
    answers.
    """
    from argumentation_analysis.orchestration.invoke_callables import (
        _PHASE_MAX_TOKENS,
        _get_determinism_params,
        _get_openai_client,
        _guarded_chat_completion,
    )

    out: List[Optional[str]] = [None] * len(pairs)
    pending = [
        (index, src, tgt)
        for index, (src, tgt) in enumerate(pairs)
        if src in units and tgt in units
    ]
    if not pending:
        return out

    client, model_id = _get_openai_client()
    if client is None:
        return out

    for start in range(0, len(pending), BATCH_SIZE):
        chunk = pending[start : start + BATCH_SIZE]
        batch = [(src, tgt) for _index, src, tgt in chunk]
        user_content = _ask(document or "", units, batch)
        llm_kwargs: Dict[str, Any] = dict(_get_determinism_params())
        response_format, _base_url = resolved_json_response_format(
            RELATION_CHECK_SCHEMA_NAME, RELATION_CHECK_SCHEMA
        )
        if response_format is not None:
            llm_kwargs["response_format"] = response_format
        if _PHASE_MAX_TOKENS and "max_tokens" not in llm_kwargs:
            llm_kwargs["max_tokens"] = _PHASE_MAX_TOKENS
        try:
            response = await _guarded_chat_completion(
                client,
                model=model_id,
                messages=[
                    {"role": "system", "content": SYSTEM},
                    {"role": "user", "content": user_content},
                ],
                **llm_kwargs,
            )
        except Exception as exc:  # a failed call leaves every pair unchecked
            logger.warning(
                "Relation check call failed (%s) — %d pair(s) left unchecked.",
                type(exc).__name__,
                len(chunk),
            )
            continue
        if _finish_reason(response) == "length":
            # A cut reply is not an answer: leave the whole batch unchecked.
            continue
        try:
            raw = response.choices[0].message.content or ""
        except (AttributeError, IndexError, KeyError, TypeError):
            raw = ""
        labels = _parse_labels(raw, len(chunk))
        for (index, _src, _tgt), label in zip(chunk, labels):
            out[index] = label
    return out


__all__ = [
    "BATCH_SIZE",
    "RELATION_LABELS",
    "RELATION_CHECK_SCHEMA_NAME",
    "RELATION_CHECK_SCHEMA",
    "SYSTEM",
    "check_relation_pairs",
]
