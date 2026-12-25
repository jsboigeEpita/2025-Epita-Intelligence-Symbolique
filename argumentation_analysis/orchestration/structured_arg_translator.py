"""Text→structured translator for bipolar/ABA formalisms (TR-1 #1419 / FP-17 #1236).

The structured-argumentation reasoners read formalism-specific artifacts from
the pipeline ``context`` — ``supports`` for bipolar argumentation, ``contraries``
for ABA. Until now nothing populated those keys from real text, so the five
structured formalisms ran on auto-shaped synthetic input and were honestly
labelled ``absent_no_translator`` by
:func:`state_writers._record_structured_arg_status`.

This module wires the FIRST translator: an LLM that, given the already-extracted
arguments + the source text, derives genuine **support** relations (bipolar) and
**assumption↔contrary** pairs (ABA) *from the text*. It is invoked lazily inside
``_invoke_bipolar`` / ``_invoke_aba`` (:mod:`invoke_callables`) only when no
genuine structured input was supplied by the caller — so a caller that already
provides real artifacts is never overridden.

Anti-théâtre HARD (#1019)
-------------------------
Relations returned by the LLM are **validated against the real argument
inventory**. The arguments are handed to the LLM as an enumerated list
(``arg1``..``argN``) and it must cite relations *by id*. Any relation that
references an id not in the inventory, or is otherwise malformed, is dropped.
If after validation nothing remains, the translator returns a
``TranslationResult`` whose ``cause`` discriminates *why* (the LLM ran and
found no genuine relations · no API key configured · the call raised) — never a
fabricated evaluation ("soustraire le gap, pas contourner le garde"). The
caller propagates ``cause`` into the context so
``_record_structured_arg_status`` labels the axis with its true status
(``no_genuine_relations`` / ``translator_unconfigured`` / ``translator_failed``)
instead of the #1236-era ``absent_no_translator`` catch-all (#1608). The
honest-absent gate itself is never modified: this module only feeds it genuine
input + a discriminated cause.

Privacy HARD
------------
LLM user content is the source text (whole up to a declared budget, #4059)
plus argument labels — never committed. Outputs (supports/contraries
referencing opaque arg labels) live in gitignored state artifacts.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from functools import partial
from typing import Any, Callable, Dict, List, Optional, Tuple

from argumentation_analysis.core.endpoint_compat import resolved_json_response_format
from argumentation_analysis.core.reading_window import (
    LLM_EXTRACTION_WINDOW,
    RELATION_TRANSLATOR_DOCUMENT_BUDGET,
    selected_text,
)

logger = logging.getLogger("UnifiedPipeline")


class TranslatorUnconfigured(RuntimeError):
    """No LLM API key configured (#1608).

    Distinct from a runtime failure: the translator could not even attempt
    the work. Raised inside ``_llm_extract_relations`` and caught by each
    translator, which labels the axis ``translator_unconfigured`` rather than
    collapsing onto ``absent_no_translator``.
    """


# Discriminated causes for a structured-arg translation (#1608). The four
# values map 1:1 to the four statuses the recorder emits — a translator must
# never silently return an empty result without one of them.
CAUSE_EVALUATED = "evaluated"
CAUSE_TRANSLATOR_FAILED = "translator_failed"
CAUSE_NO_GENUINE_RELATIONS = "no_genuine_relations"
CAUSE_TRANSLATOR_UNCONFIGURED = "translator_unconfigured"


@dataclass
class TranslationResult:
    """Outcome of a structured-arg translation, carrying the discriminated cause.

    Replaces the bare ``[]`` / ``{}`` return that collapsed four distinct
    causes (translator raised · translator ran and found nothing · no API key
    · empty inventory) onto a single ``absent_no_translator`` label. The
    caller propagates ``cause`` into the pipeline context so
    :func:`state_writers._record_structured_arg_status` can label the axis
    honestly — *fail loud, not fail hard* (#1597): the run still completes,
    but the reason it ran degraded is now visible and attributed to its true
    cause, not the #1236-era "no translator" story.
    """

    relations: Any  # list | dict — the validated relations (empty when none)
    cause: str  # one of the CAUSE_* constants above
    error: str = ""  # exception type name, only when cause == translator_failed
    # #4054 (asks 1-2) + #4059: the DENOMINATOR of the reply, not only its
    # survivors. Strictly additive; `None` only on an outcome that predates
    # the field (or an axis given no prompt counts). Populated by every
    # translator since #4059 (the prompt budget / frame counters), and by the
    # four relation-checking axes with pairs proposed / same_passage /
    # checked / kept / refused-by-label / unchecked. Counts only, never
    # document text.
    counts: Optional[Dict[str, Any]] = None


# #4059 — the frame's 40-passage cap, one shared constant with the AF family
# frame (`invoke_callables._AF_FRAME_NODE_BUDGET` imports this name). The
# prototype capped at 20 and cut each text at 140; both limits are gone.
_MAX_INVENTORY = 40


def _raw_count(data: object, key: str) -> int:
    """Count the items the LLM proposed under ``key``, tolerating any payload.

    Must be at least as tolerant as the ``_validate_*`` helpers (which return
    ``[]``/``{}`` on any non-list payload): a malformed LLM response (int/dict
    where a list is expected) must never raise here — ``len(non-sized)`` would
    crash the whole translation for the sake of a diagnostic.
    """
    if not isinstance(data, dict):
        return 0
    raw = data.get(key)
    return len(raw) if isinstance(raw, list) else 0


def _log_translation_yield(
    axis: str,
    data: object,
    raw_keys: Tuple[str, ...],
    kept: int,
    raw: Optional[int] = None,
    detail: str = "",
) -> None:
    """Record raw / kept / dropped for one translator call — UNCONDITIONALLY.

    ``CAUSE_NO_GENUINE_RELATIONS`` conflates two disjoint facts about a run:
    the model proposed **nothing**, or it proposed items that were **all
    dropped** at validation (unknown/fabricated ids → bare ``continue``). The
    cause is documented as a statement about the *source* (``state_writers``
    l.190) and fires identically in both cases, so downstream nobody can tell
    a silent model from a silent validator.

    #1649 answered exactly that question on the ASPIC axis, and only because an
    **unconditional** line carried the counts: an absence proves nothing when
    the only instrument is conditional on presence. This generalises that
    instrument to every axis. Emitting on every call (including the ``raw=0,
    kept=0`` case) is the whole point — a line that only prints when there is
    something to report cannot distinguish "nothing happened" from "the
    instrument was not reached".

    ``raw`` (#4054) overrides the key-count when the reply's shape is not one
    list per key — the per-passage supports reply nests its edges one level
    down. ``detail`` is appended verbatim (counts only, never text).

    Diagnostic only: never changes what the translator returns.
    """
    if raw is None:
        raw = sum(_raw_count(data, k) for k in raw_keys)
    logger.info(
        "%s translator yield (#1706): raw=%d kept=%d dropped=%d [keys: %s]. "
        "raw=0 ⇒ the model proposed none; raw>0 & kept=0 ⇒ every proposal was "
        "dropped at validation. Both report no_genuine_relations.%s",
        axis,
        raw,
        kept,
        raw - kept,
        "/".join(raw_keys),
        detail,
    )


def _build_inventory(
    arguments: List[str],
) -> Tuple[Dict[str, str], List[Dict[str, str]]]:
    """Enumerate the real arguments as ``{id: text}`` + the LLM-facing list.

    Skips empty/whitespace entries. Returns ``(arg_by_id, listed)`` where
    ``arg_by_id`` maps ``arg1``..``argN`` → canonical text and ``listed`` is the
    JSON-serializable ``[{"id": "arg1", "text": "..."}]`` handed to the LLM.
    """
    cleaned = [a.strip() for a in arguments if isinstance(a, str) and a.strip()]
    cleaned = cleaned[:_MAX_INVENTORY]
    arg_by_id: Dict[str, str] = {f"arg{i + 1}": text for i, text in enumerate(cleaned)}
    listed = [{"id": k, "text": v} for k, v in arg_by_id.items()]
    return arg_by_id, listed


# #4059 — reserved client-side key carrying the prompt's frame/document counts.
_PROMPT_STATS_KEY = "_prompt_stats"
_RELATION_LABELS: Tuple[str, ...] = (
    "reason",
    "reversed",
    "same",
    "topic",
    "against",
    "none",
)
_QUOTE_TAIL_RE = re.compile(r'\[quote: "(.*)"\]\s*$', re.DOTALL)
_MIN_SPAN_CHARS = 8  # the citation rule's own floor (#3375): one word is not a span
_SPAN_PREFIX_CHARS = 60


def _document_for_relation_prompt(input_text: str) -> Tuple[str, bool]:
    """#4059 ask 1 — the document the relation prompt reads, and whether cut.

    Whole up to ``RELATION_TRANSLATOR_DOCUMENT_BUDGET``; above it the old
    ``selected_text`` 3,000-char window selects as before and the caller
    records ``document_cut=True``.  The same string feeds the relation check.
    """
    document = input_text or ""
    if len(document) <= RELATION_TRANSLATOR_DOCUMENT_BUDGET:
        return document, False
    return (
        selected_text(document, LLM_EXTRACTION_WINDOW, "structured_arg_relations"),
        True,
    )


def _prompt_stats(
    input_text: str,
    arguments: List[str],
    arg_by_id: Dict[str, str],
    document_sent: str,
    document_cut: bool,
) -> Dict[str, Any]:
    """Counts-only record of what the relation prompt was given (#4059 ask 1)."""
    return {
        "document_chars": len(input_text or ""),
        "chars_sent": len(document_sent or ""),
        "document_cut": bool(document_cut),
        "frame_units": sum(1 for a in arguments if isinstance(a, str) and a.strip()),
        "units_offered": len(arg_by_id),
    }


def _base_translation_counts(
    input_text: str,
    arguments: List[str],
    arg_by_id: Dict[str, str],
    document_sent: str,
    document_cut: bool,
    data: Any,
) -> Dict[str, Any]:
    counts = _prompt_stats(
        input_text, arguments, arg_by_id, document_sent, document_cut
    )
    finish_reason = str(data.get(_FINISH_REASON_KEY)) if isinstance(data, dict) else ""
    counts["finish_reason"] = finish_reason or None
    counts["truncated"] = finish_reason == "length"
    return counts


def _record_relation_counts(
    counts: Dict[str, Any],
    pairs_proposed: int,
    same_passage: int,
    kept: int,
    checked: int,
    refused: Dict[str, int],
    unchecked: int,
) -> None:
    counts["pairs_proposed"] = pairs_proposed
    counts["same_passage"] = same_passage
    counts["pairs_checked"] = checked
    counts["pairs_kept"] = kept
    counts["refused_by_label"] = refused
    counts["pairs_unchecked"] = unchecked


def _label_span(
    label: Any,
    folded_document: str,
    offsets: List[int],
) -> Optional[Tuple[int, int]]:
    """The document span a unit's own text or ``[quote: "..."]`` tail names.

    Reuses the citation rule's fold (``quote_fidelity.folded_with_offsets`` /
    ``citation_fragments`` / ``normalise_for_citation``) — one fold, offsets
    carried to the document.  Unplaceable answers ``None``: an unplaceable
    unit is never treated as the same passage as another.
    """
    if not folded_document or not offsets:
        return None
    from argumentation_analysis.reporting.restitution.quote_fidelity import (
        citation_fragments,
        normalise_for_citation,
    )

    raw_label = str(label or "")
    candidates: List[str] = []
    match = _QUOTE_TAIL_RE.search(raw_label)
    if match:
        candidates.append(match.group(1))
    statement = _QUOTE_TAIL_RE.sub("", raw_label, count=1).strip()
    if statement:
        candidates.append(statement)
    if raw_label.strip() and raw_label.strip() not in candidates:
        candidates.append(raw_label.strip())

    last_offset = len(offsets) - 1
    for candidate in candidates:
        fragments = citation_fragments(candidate)
        if fragments and sum(len(f) for f in fragments) >= _MIN_SPAN_CHARS:
            cursor = 0
            first = -1
            last = -1
            complete = True
            for fragment in fragments:
                pos = folded_document.find(fragment, cursor)
                if pos < 0:
                    complete = False
                    break
                if first < 0:
                    first = pos
                last = pos + len(fragment)
                cursor = last
            if complete and first >= 0 and last > first:
                return offsets[first], offsets[min(last - 1, last_offset)] + 1
        flat = normalise_for_citation(candidate)
        if len(flat) < _MIN_SPAN_CHARS:
            continue
        needles = [flat]
        if len(flat) > _SPAN_PREFIX_CHARS:
            needles.append(flat[:_SPAN_PREFIX_CHARS])
        for needle in needles:
            pos = folded_document.find(needle)
            if pos >= 0:
                end = min(pos + len(needle) - 1, last_offset)
                return offsets[pos], offsets[end] + 1
    return None


def _unit_spans(
    document: str, units: Dict[str, str]
) -> Dict[str, Optional[Tuple[int, int]]]:
    from argumentation_analysis.reporting.restitution.quote_fidelity import (
        folded_with_offsets,
    )

    folded_document, offsets = folded_with_offsets(document or "")
    return {
        unit_id: _label_span(label, folded_document, offsets)
        for unit_id, label in units.items()
    }


def _spans_overlap(
    first: Optional[Tuple[int, int]], second: Optional[Tuple[int, int]]
) -> bool:
    """True when two placed spans overlap over at least half the shorter."""
    if first is None or second is None:
        return False
    start_a, end_a = first
    start_b, end_b = second
    shorter = min(end_a - start_a, end_b - start_b)
    if shorter <= 0:
        return False
    overlap = min(end_a, end_b) - max(start_a, start_b)
    return overlap * 2 >= shorter


def _same_passage_indices(
    document: str,
    units: Dict[str, str],
    pairs: List[Tuple[str, str]],
) -> List[int]:
    """Indices of pairs whose two units lie on overlapping spans (#4059 ask 2)."""
    if not pairs:
        return []
    spans = _unit_spans(document, units)
    same: List[int] = []
    for index, (source, target) in enumerate(pairs):
        if _spans_overlap(spans.get(source), spans.get(target)):
            same.append(index)
    return same


async def _check_relation_pairs(
    document: str,
    units: Dict[str, str],
    pairs: List[Tuple[str, str]],
    keep_label: str,
) -> List[Optional[str]]:
    """Test seam: the shared relation check (#4059 ask 3)."""
    from argumentation_analysis.orchestration.relation_check import (
        check_relation_pairs,
    )

    return await check_relation_pairs(document, units, pairs)


async def _run_relation_check(
    document: str,
    units: Dict[str, str],
    pairs: List[Tuple[str, str]],
    keep_label: str,
) -> Tuple[List[int], int, Dict[str, int], int]:
    """Check ``pairs``, returning kept indices + checked/refused/unchecked."""
    refused: Dict[str, int] = {label: 0 for label in _RELATION_LABELS}
    if not pairs:
        return [], 0, refused, 0
    try:
        labels = await _check_relation_pairs(document, units, pairs, keep_label)
    except Exception as exc:
        logger.warning(
            "Relation check failed (%s) — %d pair(s) left unchecked.",
            type(exc).__name__,
            len(pairs),
        )
        labels = []
    if not isinstance(labels, list):
        labels = []
    kept: List[int] = []
    checked = 0
    unchecked = 0
    for index in range(len(pairs)):
        label = labels[index] if index < len(labels) else None
        if isinstance(label, str):
            label = label.strip().lower()
        else:
            label = ""
        if label in _RELATION_LABELS:
            checked += 1
            if label == keep_label:
                kept.append(index)
            else:
                refused[label] += 1
        else:
            unchecked += 1
    return kept, checked, refused, unchecked


def _reply_truncated(data: Any) -> bool:
    return isinstance(data, dict) and str(data.get(_FINISH_REASON_KEY)) == "length"


def _empty_translation_outcome(
    data: Any,
    relations: Any,
    counts: Optional[Dict[str, Any]] = None,
    axis: str = "",
) -> TranslationResult:
    """Shared tail for an empty relation result (#4059 + coordinator items 2-3).

    A reply cut at the token cap (finish reason ``length``) is a translation
    failure, never an analytical absence.  One helper for every translator so
    the rule cannot drift between siblings.
    """
    if _reply_truncated(data):
        if axis:
            logger.warning(
                "%s reply TRUNCATED at the token cap (finish_reason=length) "
                "with no parseable relation — a translation failure, not an "
                "analytical absence (#4059).",
                axis,
            )
        return TranslationResult(
            relations=relations,
            cause=CAUSE_TRANSLATOR_FAILED,
            error="reply_truncated",
            counts=counts,
        )
    return TranslationResult(
        relations=relations, cause=CAUSE_NO_GENUINE_RELATIONS, counts=counts
    )


def _relation_check_failed(
    relations: Any, counts: Optional[Dict[str, Any]] = None
) -> TranslationResult:
    """#4059 ask 4 — no proposed pair could be checked: never a refusal."""
    return TranslationResult(
        relations=relations,
        cause=CAUSE_TRANSLATOR_FAILED,
        error="relation_check_failed",
        counts=counts,
    )


# #3096 — the wire form of each relation kind's reply contract. The prose
# ``shape`` strings in ``_llm_extract_relations`` remain the prompt's source of
# truth; these schemas are the SAME contract in strict ``json_schema`` form
# (every property required, ``additionalProperties: false`` throughout — the
# form Anthropic's OpenAI-compatible endpoint accepts, measured 20/10). The two
# live one screen apart so a shape change without its schema is visible.
def _rationale() -> Dict[str, Any]:
    return {"type": "string"}


_STRICT_REPLY_SCHEMAS: Dict[str, Tuple[str, Dict[str, Any]]] = {
    # #4054 ask 1 — one entry per inventory passage. The entry is keyed by the
    # TARGET (the passage asked about) and lists the SOURCES it rests on, so
    # an examined passage with no support is an entry with an empty
    # ``rests_on`` — distinguishable from a passage the reply never mentions.
    # Each edge carries the words of the text that show it (``quote``), which
    # the validator checks against the document (ask 2).
    "supports": (
        "structured_arg_supports",
        {
            "type": "object",
            "properties": {
                "passages": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "target": {"type": "string"},
                            "rests_on": {
                                "type": "array",
                                "items": {
                                    "type": "object",
                                    "properties": {
                                        "source": {"type": "string"},
                                        "quote": {"type": "string"},
                                    },
                                    "required": ["source", "quote"],
                                    "additionalProperties": False,
                                },
                            },
                        },
                        "required": ["target", "rests_on"],
                        "additionalProperties": False,
                    },
                }
            },
            "required": ["passages"],
            "additionalProperties": False,
        },
    ),
    "contraries": (
        "structured_arg_contraries",
        {
            "type": "object",
            "properties": {
                "contraries": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "assumption": {"type": "string"},
                            "contrary": {"type": "string"},
                            "rationale": _rationale(),
                        },
                        "required": ["assumption", "contrary", "rationale"],
                        "additionalProperties": False,
                    },
                }
            },
            "required": ["contraries"],
            "additionalProperties": False,
        },
    ),
    "aspic_rules": (
        "structured_arg_aspic_rules",
        {
            "type": "object",
            "properties": {
                "rules": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "premises": {"type": "array", "items": {"type": "string"}},
                            "conclusion": {"type": "string"},
                            "name": {"type": "string"},
                            "rationale": _rationale(),
                        },
                        "required": ["premises", "conclusion", "name", "rationale"],
                        "additionalProperties": False,
                    },
                },
                "contradictions": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "attacker": {"type": "string"},
                            "target": {"type": "string"},
                            "rationale": _rationale(),
                        },
                        "required": ["attacker", "target", "rationale"],
                        "additionalProperties": False,
                    },
                },
                "undercuts": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "attacker": {"type": "string"},
                            "target_rule": {"type": "string"},
                            "rationale": _rationale(),
                        },
                        "required": ["attacker", "target_rule", "rationale"],
                        "additionalProperties": False,
                    },
                },
            },
            "required": ["rules", "contradictions", "undercuts"],
            "additionalProperties": False,
        },
    ),
    "setaf_attacks": (
        "structured_arg_setaf_attacks",
        {
            "type": "object",
            "properties": {
                "attacks": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "attackers": {"type": "array", "items": {"type": "string"}},
                            "target": {"type": "string"},
                            "rationale": _rationale(),
                        },
                        "required": ["attackers", "target", "rationale"],
                        "additionalProperties": False,
                    },
                }
            },
            "required": ["attacks"],
            "additionalProperties": False,
        },
    ),
    "dung_attacks": (
        "structured_arg_dung_attacks",
        {
            "type": "object",
            "properties": {
                "attacks": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "source": {"type": "string"},
                            "target": {"type": "string"},
                            "rationale": _rationale(),
                        },
                        "required": ["source", "target", "rationale"],
                        "additionalProperties": False,
                    },
                }
            },
            "required": ["attacks"],
            "additionalProperties": False,
        },
    ),
    "weighted_attacks": (
        "structured_arg_weighted_attacks",
        {
            "type": "object",
            "properties": {
                "attacks": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "source": {"type": "string"},
                            "target": {"type": "string"},
                            "weight": {"type": "number"},
                            "rationale": _rationale(),
                        },
                        "required": ["source", "target", "weight", "rationale"],
                        "additionalProperties": False,
                    },
                }
            },
            "required": ["attacks"],
            "additionalProperties": False,
        },
    ),
    "delp_program": (
        "structured_arg_delp_program",
        {
            "type": "object",
            "properties": {
                "facts": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "predicate": {"type": "string"},
                            "args": {
                                "type": "array",
                                "items": {"type": "string"},
                            },
                            "source": {
                                "type": "array",
                                "items": {"type": "string"},
                            },
                            "rationale": _rationale(),
                        },
                        "required": ["predicate", "args", "source", "rationale"],
                        "additionalProperties": False,
                    },
                },
                "strict_rules": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "head": {"type": "string"},
                            "body": {
                                "type": "array",
                                "items": {"type": "string"},
                            },
                            "source": {
                                "type": "array",
                                "items": {"type": "string"},
                            },
                            "rationale": _rationale(),
                        },
                        "required": ["head", "body", "source", "rationale"],
                        "additionalProperties": False,
                    },
                },
                "defeasible_rules": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "head": {"type": "string"},
                            "body": {
                                "type": "array",
                                "items": {"type": "string"},
                            },
                            "source": {
                                "type": "array",
                                "items": {"type": "string"},
                            },
                            "rationale": _rationale(),
                        },
                        "required": ["head", "body", "source", "rationale"],
                        "additionalProperties": False,
                    },
                },
                "queries": {
                    "type": "array",
                    "items": {"type": "string"},
                },
            },
            "required": ["facts", "strict_rules", "defeasible_rules", "queries"],
            "additionalProperties": False,
        },
    ),
}


async def _llm_extract_relations(
    input_text: str, arguments: List[str], relation_kind: str
) -> Dict[str, Any]:
    """Call the LLM to extract ``relation_kind`` relations over the inventory.

    Mirrors the :func:`_invoke_fact_extraction` call shape (guarded completion,
    determinism params, JSON mode, ``_parse_json_from_llm``). Returns the parsed
    JSON dict (possibly empty). Raises on no-API-key / unrecoverable call failure
    so the caller can fall back to honest-absent.

    ``relation_kind`` is ``"supports"`` or ``"contraries"`` and drives the prompt
    + the expected JSON shape.

    #3096 — the JSON MODE is the one per-provider decision
    (:mod:`argumentation_analysis.core.endpoint_compat`): providers that reject
    ``json_object`` receive the reply contract as ``json_schema`` with
    ``strict: true`` (the same contract the prompt states in prose — the shapes
    below are their wire form); other providers keep ``json_object``, the mode
    every existing cassette was recorded with.
    """
    # Lazy import: invoke_callables imports this module lazily from the handlers,
    # so importing its helpers here is safe at call time (no module-load cycle).
    from argumentation_analysis.orchestration.invoke_callables import (
        _get_determinism_params,
        _get_openai_client,
        _guarded_chat_completion,
        _parse_json_from_llm,
    )

    arg_by_id, listed = _build_inventory(arguments)
    if not arg_by_id:
        logger.debug(
            "%s translator: empty argument inventory — nothing to relate.",
            relation_kind,
        )
        return {}
    frame_units = sum(1 for a in arguments if isinstance(a, str) and a.strip())

    client, model_id = _get_openai_client()
    if client is None:
        logger.info(
            "%s translator: no LLM API key configured — cannot translate.",
            relation_kind,
        )
        raise TranslatorUnconfigured("no LLM API key configured")

    inventory_json = json.dumps(listed, ensure_ascii=False)
    document_for_prompt, document_cut = _document_for_relation_prompt(input_text)

    if relation_kind == "supports":
        # #4054 ask 1 — the question is asked PER PASSAGE, not once per frame.
        # The old open question (« Identify SUPPORT relations between these
        # arguments ») let the model answer about five edges whatever the frame
        # size, and a passage it never looked at read exactly like a passage
        # with no support. One entry per inventory id gives the denominator.
        # Register of the neighbours below: short, no example taken from any
        # corpus, the « do NOT invent relations » guard stays in the closing
        # sentence shared by every kind.
        task = (
            "For EACH argument of the inventory, report the other inventory "
            "arguments it RESTS ON: a support is a pair (source, target) where "
            "the source argument *reinforces or entails* the target argument's "
            "conclusion. Give ONE entry per argument id, keyed by that "
            "argument as the target, even when it rests on nothing (empty "
            "rests_on). Each edge carries in `quote` the words of the source "
            "text that show it, copied exactly. Cite only ids present in the "
            "inventory; an argument never rests on itself."
        )
        shape = (
            '{"passages": [{"target": "argN", "rests_on": [{"source": "argM", '
            '"quote": "words of the text that show it"}]}]}'
        )
    elif relation_kind == "contraries":
        task = (
            "Identify ASSUMPTIONS and their CONTRARIES among these arguments: an "
            "assumption is a premise taken on faith (arguable), and its contrary "
            "is the sentence that would defeat it (often its negation). Only name "
            "assumptions present in the inventory (cite by id); the contrary is "
            "free-form text."
        )
        shape = (
            '{"contraries": [{"assumption": "argN", "contrary": "defeating sentence", '
            '"rationale": "one short sentence"}]}'
        )
    elif relation_kind == "aspic_rules":
        task = (
            "Identify DEFEASIBLE INFERENCE rules, CONTRADICTIONS, and UNDERCUTS "
            "among these arguments:\n"
            "- A RULE is (premises, conclusion) where the premise argument(s) "
            "defeasibly lead to — justify — the conclusion argument. Give each "
            "rule a short stable `name` so an undercut can reference it.\n"
            "- A CONTRADICTION is (attacker, target): the attacker argument "
            "gives a reason AGAINST the target argument (rebuts its conclusion "
            "or undermines its premise). Cite both by id.\n"
            "- An UNDERCUT is (attacker, target_rule): the attacker contests the "
            "RIGHT TO INFER of a rule you named above (not its premise or "
            "conclusion, but the inference itself). `target_rule` must be a name "
            "you gave to a rule in this same response.\n"
            "Cite every attacker/target/premise/conclusion by id present in the "
            "inventory. Report a relation ONLY when the text genuinely supports "
            "it — do NOT connect unrelated arguments."
        )
        shape = (
            '{"rules": [{"premises": ["argN"], "conclusion": "argM", '
            '"name": "rule_id", "rationale": "one short sentence"}], '
            '"contradictions": [{"attacker": "argN", "target": "argM", '
            '"rationale": "one short sentence"}], '
            '"undercuts": [{"attacker": "argN", "target_rule": "rule_id", '
            '"rationale": "one short sentence"}]}'
        )
    elif relation_kind == "setaf_attacks":
        task = (
            "Identify SET (collective) ATTACKS among these arguments: a SetAF "
            "attack is a SET of arguments that JOINTLY defeat a target argument "
            "— no single attacker defeats it alone, but together they do (a "
            "joint attack). Report an ordinary pairwise attack as a singleton "
            "attacker set. Cite every attacker AND the target by id; every id "
            "must be present in the inventory. Report an attack ONLY when the "
            "text genuinely presents the attackers as undermining the target — "
            "do NOT connect unrelated arguments."
        )
        shape = (
            '{"attacks": [{"attackers": ["argN"], "target": "argM", '
            '"rationale": "one short sentence"}]}'
        )
    elif relation_kind == "dung_attacks":
        task = (
            "Identify ATTACK relations among these arguments: an attack is a "
            "pair (source, target) where the source argument DEFEATS the target "
            "— it rebuts the target's conclusion or undermines a premise the "
            "target rests on. Cite source AND target by id; every id must be "
            "present in the inventory. The attacker must itself be one of the "
            "listed arguments: name the argument that carries the objection, "
            "never the name of a fallacy or of a counter-argument that is not "
            "in the list. Report an attack ONLY when the text genuinely "
            "presents the source as defeating the target — do NOT connect "
            "unrelated arguments."
        )
        shape = (
            '{"attacks": [{"source": "argN", "target": "argM", '
            '"rationale": "one short sentence"}]}'
        )
    elif relation_kind == "weighted_attacks":
        task = (
            "Identify WEIGHTED ATTACKS among these arguments: a weighted attack "
            "is a pair (source, target) where the source argument attacks the "
            "target, together with a WEIGHT in [0.0, 1.0] expressing how strongly "
            "the source defeats the target (1.0 = total defeat, 0.0 = negligible). "
            "Cite source AND target by id; every id must be present in the "
            "inventory. Report an attack ONLY when the text genuinely presents "
            "the source as undermining the target — do NOT connect unrelated "
            "arguments."
        )
        shape = (
            '{"attacks": [{"source": "argN", "target": "argM", "weight": 0.8, '
            '"rationale": "one short sentence"}]}'
        )
    elif relation_kind == "delp_program":
        # #3546 (asks 2-6): one producer derives the defeasible KB from the
        # run's own units. Atoms are OPAQUE snake_case identifiers (privacy:
        # the program is the surface #1702 scrubs — no source text rides in
        # an atom). ``source`` cites the inventory ids each entry rests on.
        task = (
            "Build a DEFEASIBLE LOGIC PROGRAM (DeLP) from these arguments:\n"
            "- FACTS: unconditional statements the text asserts (predicate "
            "over lowercase constants).\n"
            "- STRICT RULES: inferences that hold WITHOUT exception in the "
            "text (head <- body).\n"
            "- DEFEASIBLE RULES: inferences that hold USUALLY (head -< "
            "body) — the text's 'usually', 'as a rule', 'in general'.\n"
            "- QUERIES: the CONTESTED conclusion(s) — the literal(s) the "
            "defeasible rules pull in opposite directions.\n"
            "Predicates and constants: lowercase snake_case ASCII (letters, "
            "digits, underscore), no spaces. Variables: Uppercase first "
            "letter. Strong negation: '~' before the predicate. Cite in "
            "`source` the id(s) of the argument(s) each entry rests on; "
            "every id must be in the inventory. Report an entry ONLY when "
            "the text genuinely supports it."
        )
        shape = (
            '{"facts": [{"predicate": "city_funded", "args": ["annex"], '
            '"source": ["argN"], "rationale": "one short sentence"}], '
            '"strict_rules": [{"head": "city_funded(X)", "body": '
            '["heritage_zone(X)"], "source": ["argN"], "rationale": '
            '"one short sentence"}], '
            '"defeasible_rules": [{"head": "gets_permit(X)", "body": '
            '["city_funded(X)"], "source": ["argN"], "rationale": '
            '"one short sentence"}], '
            '"queries": ["gets_permit(annex)"]}'
        )
    else:
        raise ValueError(f"unknown relation_kind: {relation_kind!r}")

    system_content = (
        "You are an expert in formal argumentation theory. "
        + task
        + " If no genuine relations of this kind exist in the text, return an empty "
        "list — do NOT invent relations. "
        "Respond with ONLY a JSON object of this shape:\n" + shape
    )
    header = "Source text (excerpt):\n" if document_cut else "Source text (full):\n"
    user_content = (
        header
        + document_for_prompt
        + "\n\nArguments (id → text):\n"
        + inventory_json
        + "\n\nReturn the "
        + relation_kind
        + " JSON."
    )

    det_params = _get_determinism_params()
    llm_kwargs: Dict[str, Any] = dict(det_params)
    # #3096 — the ONE JSON-mode decision, per provider. ``json_object`` is a
    # measured 400 on Anthropic's OpenAI-compatible endpoint; there the reply
    # contract travels as ``json_schema`` with ``strict: true`` (the only
    # accepted form). On providers without a schema the decision returns None
    # and the key stays unset (prompt-only JSON).
    schema_name, reply_schema = _STRICT_REPLY_SCHEMAS[relation_kind]
    response_format, _base_url = resolved_json_response_format(
        schema_name, reply_schema
    )
    if response_format is not None:
        llm_kwargs["response_format"] = response_format
    # #3658 follow-up (R1203): an explicit cap - the DeLP/ASPIC phases that
    # call this translator stopped at claudish's 4096 ingress default on the
    # measured doc_J pass. The shared PHASE_MAX_TOKENS ceiling sizes thinking
    # plus the JSON; 0 omits the param. A model whose endpoint rejects the
    # max_tokens spelling keeps the existing 400-driven refusal below.
    from argumentation_analysis.orchestration.invoke_callables import (
        _PHASE_MAX_TOKENS,
    )

    if _PHASE_MAX_TOKENS and "max_tokens" not in llm_kwargs:
        llm_kwargs["max_tokens"] = _PHASE_MAX_TOKENS
    response = await _guarded_chat_completion(
        client,
        model=model_id,
        messages=[
            {"role": "system", "content": system_content},
            {"role": "user", "content": user_content},
        ],
        **llm_kwargs,
    )
    raw = response.choices[0].message.content or ""
    data = _parse_json_from_llm(raw)
    # #4054 ask D — a reply the cap cut short (finish reason ``length``) does
    # not parse as JSON, so before this line it read as « the model proposed
    # nothing » and the axis filed ``no_genuine_relations``: a statement about
    # the text made from a statement about the token budget. The reason rides
    # the parsed dict under a reserved key (client-side: the reply itself is
    # untouched, so strict-schema providers never see it); every validator
    # reads its own keys and ignores this one.
    finish = _reply_finish_reason(response)
    if finish and isinstance(data, dict):
        data[_FINISH_REASON_KEY] = finish
    if isinstance(data, dict):
        data[_PROMPT_STATS_KEY] = {
            "document_chars": len(input_text or ""),
            "chars_sent": len(document_for_prompt or ""),
            "document_cut": bool(document_cut),
            "frame_units": frame_units,
            "units_offered": len(arg_by_id),
        }
    return data


#: Reserved key under which :func:`_llm_extract_relations` parks the reply's
#: finish reason on the parsed dict (never a key the model is asked for).
_FINISH_REASON_KEY = "_finish_reason"


def _reply_finish_reason(response: Any) -> Optional[str]:
    """``"stop"`` / ``"length"`` / … as the endpoint reports it, else ``None``.

    Reads the first choice's ``finish_reason`` the way #3658 does on the SK
    side (a str-enum comparing equal to its value). Tolerant of any response
    shape: an envelope that carries none answers ``None`` — unknown, never a
    guessed ``stop``.
    """
    try:
        reason = response.choices[0].finish_reason
    except (AttributeError, IndexError, KeyError, TypeError):
        return None
    return str(reason) if reason is not None else None


def _validate_supports_legacy(
    data: Dict[str, Any], arg_by_id: Dict[str, str]
) -> List[List[str]]:
    """Validate LLM support pairs against the real inventory.

    Drops any pair whose source/target id is unknown or equal (self-support is
    meaningless). Re-maps ids → canonical argument text so the bipolar framework
    connects real nodes. Dedup preserves first-seen order.

    This is the pre-#4054 contract, kept for the legacy flat-list shape only:
    it carries no per-passage denominator, so an unexamined passage and a
    passage with no support stay indistinguishable in it (#4054 counts).
    """
    raw = data.get("supports", []) if isinstance(data, dict) else []
    if not isinstance(raw, list):
        return []
    seen: set[Tuple[str, str]] = set()
    out: List[List[str]] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        src_id = str(item.get("source", "")).strip()
        tgt_id = str(item.get("target", "")).strip()
        if src_id not in arg_by_id or tgt_id not in arg_by_id:
            continue  # fabricated / malformed → dropped (anti-théâtre)
        if src_id == tgt_id:
            continue  # self-support is not a genuine relation
        src, tgt = arg_by_id[src_id], arg_by_id[tgt_id]
        key = (src, tgt)
        if key in seen:
            continue
        seen.add(key)
        out.append([src, tgt])
    return out


def _support_quote_found(quote: Any, input_text: str) -> bool:
    """Does the edge's quote occur in the document text? (the #4054 ask-2 rule)

    ONE existing check, not a sibling: the same normalisation the DeLP/restitution
    quotes are measured against — case, whitespace runs, typographic apostrophes
    and quotation marks folded, ``[…]`` read as an elision gap — through
    :func:`quote_fidelity.occurs_in_document`, and the same floor as the judge's
    own ``normalised_quote_in`` (a word or two is a keyword, not a citation).

    The text is the WHOLE ``input_text`` the phase received, NOT the excerpt the
    prompt showed the model: a passage beyond ``LLM_EXTRACTION_WINDOW`` still has
    its words in the document, and dropping a true edge because it quotes outside
    the window would re-cut the long documents this change exists to read.

    Imported lazily (the pattern this module already uses for the LLM client):
    the restitution package's ``__init__`` pulls the acts and the renderer, and
    the orchestration layer must not pay that import to validate a graph.
    """
    if not input_text:
        return False
    from argumentation_analysis.reporting.restitution.quote_fidelity import (
        normalised_quote_in,
    )

    return normalised_quote_in(input_text, quote)


def _collect_supports_per_passage(
    data: Dict[str, Any], arg_by_id: Dict[str, str], input_text: str = ""
) -> Tuple[
    List[Tuple[str, str, str]],
    Dict[str, Any],
    set[str],
    set[str],
]:
    """The #4054 per-passage reply down to validated candidate edges.

    Returns ``(candidates, counts, answered, supported)`` where each
    candidate is ``(source_id, target_id, quote)`` in first-seen order.
    ``same_passage`` and the relation check are applied by the caller
    (#4059), which owns the async check and the final survivor counts.
    """
    counts: Dict[str, Any] = {
        "reply_shape": "per_passage",
        "passages_asked": len(arg_by_id),
        "entries_in_reply": 0,
        "passages_examined": 0,
        "passages_not_examined": 0,
        "passages_with_support": 0,
        "passages_without_support": 0,
        "proposed_edges": 0,
        "kept_edges": 0,
        "dropped": {
            "unknown_id": 0,
            "self_support": 0,
            "quote_missing": 0,
            "quote_not_found": 0,
            "duplicate": 0,
            "same_passage": 0,
        },
    }
    raw = data.get("passages") if isinstance(data, dict) else None
    candidates: List[Tuple[str, str, str]] = []
    if not isinstance(raw, list):
        # No usable entry list: nothing was examined. Do NOT silently convert
        # this into "every passage has no support".
        counts["passages_not_examined"] = len(arg_by_id)
        return candidates, counts, set(), set()

    dropped = counts["dropped"]
    seen: set[Tuple[str, str]] = set()
    answered: set[str] = set()
    supported: set[str] = set()
    for entry in raw:
        if not isinstance(entry, dict):
            # A malformed entry in the middle of the list is skipped; the
            # entries after it are still read (coordinator witness, #4059).
            continue
        tgt_id = str(entry.get("target", "")).strip()
        if tgt_id not in arg_by_id:
            # An entry about a passage outside the inventory: not an answer
            # about anything we asked. Counted as a dropped edge below only if
            # it carries proposals; the entry itself is ignored (anti-théâtre).
            for _ in _rests_on_list(entry):
                counts["proposed_edges"] += 1
                dropped["unknown_id"] += 1
            continue
        answered.add(tgt_id)
        for proposal in _rests_on_list(entry):
            counts["proposed_edges"] += 1
            src_id = str(proposal.get("source", "")).strip()
            if src_id not in arg_by_id:
                dropped["unknown_id"] += 1
                continue
            if src_id == tgt_id:
                dropped["self_support"] += 1
                continue
            quote = proposal.get("quote")
            if not isinstance(quote, str) or not quote.strip():
                # No quote at all: the edge rests on the model's word alone.
                dropped["quote_missing"] += 1
                continue
            if not _support_quote_found(quote, input_text):
                dropped["quote_not_found"] += 1
                continue
            src, tgt = arg_by_id[src_id], arg_by_id[tgt_id]
            key = (src, tgt)
            if key in seen:
                dropped["duplicate"] += 1
                continue
            seen.add(key)
            candidates.append((src_id, tgt_id, quote))
            supported.add(tgt_id)

    counts["entries_in_reply"] = len(answered)
    counts["passages_examined"] = len(answered)
    counts["passages_not_examined"] = max(0, len(arg_by_id) - len(answered))
    counts["passages_with_support"] = len(supported)
    counts["passages_without_support"] = len(answered) - len(supported)
    counts["kept_edges"] = len(candidates)
    return candidates, counts, answered, supported


def _validate_supports_per_passage(
    data: Dict[str, Any], arg_by_id: Dict[str, str], input_text: str = ""
) -> Tuple[List[List[str]], Dict[str, Any]]:
    """#4054 per-passage validation without the #4059 relation check.

    Kept as the pre-check validator shape ``(relations, counts)``: the
    translator calls :func:`_collect_supports_per_passage` directly when it
    must apply same-passage and the shared check.
    """
    candidates, counts, _answered, _supported = _collect_supports_per_passage(
        data, arg_by_id, input_text
    )
    relations = [
        [arg_by_id[src_id], arg_by_id[tgt_id]] for src_id, tgt_id, _quote in candidates
    ]
    counts["kept_edges"] = len(relations)
    return relations, counts


def _rests_on_list(entry: Dict[str, Any]) -> List[Dict[str, Any]]:
    """The entry's proposals, only the well-formed dicts (tolerant, no raise)."""
    raw = entry.get("rests_on")
    if not isinstance(raw, list):
        return []
    return [p for p in raw if isinstance(p, dict)]


def _validate_contraries(
    data: Dict[str, Any], arg_by_id: Dict[str, str]
) -> Dict[str, str]:
    """Validate LLM assumption↔contrary pairs against the real inventory.

    Drops any pair whose assumption id is unknown. Re-maps the assumption id →
    canonical argument text. The contrary stays as the LLM's defeating sentence.
    Last-write-wins on duplicate assumptions.
    """
    raw = data.get("contraries", []) if isinstance(data, dict) else []
    if not isinstance(raw, list):
        return {}
    out: Dict[str, str] = {}
    for item in raw:
        if not isinstance(item, dict):
            continue
        asump_id = str(item.get("assumption", "")).strip()
        contrary = str(item.get("contrary", "")).strip()
        if asump_id not in arg_by_id or not contrary:
            continue  # fabricated / malformed → dropped (anti-théâtre)
        out[arg_by_id[asump_id]] = contrary
    return out


def _sanitize_rule_name(raw: Any) -> str:
    """Reduce a free-form rule name to a stable, collision-safe identifier.

    Rule names are Tweety ``Proposition`` names when negated (the undercut path,
    #1678) — they must be ``[A-Za-z0-9_]``. We prefix ``def_`` so a rule name
    never collides with an argument atom (``arg_*``) or a strict-rule head. The
    mapping is lossy by design: PL labels are opaque.
    """
    import re as _re

    cleaned = _re.sub(r"[^A-Za-z0-9_]+", "_", str(raw)).strip("_").lower()
    if not cleaned:
        return "def_rule"
    return f"def_{cleaned}"[:48]


def _validate_aspic_rules(
    data: Dict[str, Any],
    arg_by_id: Dict[str, str],
    atom_fn: Callable[[str], str],
) -> List[Dict[str, Any]]:
    """Validate LLM defeasible-rule proposals against the real inventory.

    A genuine defeasible rule links real arguments: the conclusion id **and every
    premise id** must be in the inventory (a rule citing any absent id is a
    fabricated relation → the whole rule is dropped, anti-théâtre #1019), and at
    least one premise must remain after removing any premise equal to the
    conclusion (a rule concluding one of its own premises is vacuous).

    Ids are mapped to canonical argument text, then to stable PL atoms via
    ``atom_fn`` — called with the member ONLY (#3064: the declared contract is
    ``Callable[[str], str]``; the ``arg`` prefix binding belongs to the callable
    — the default is ``_pl_atom`` bound to ``arg`` — never to the validators).
    All argument atoms share that prefix so that an argument
    used as a conclusion of one rule and as a premise of another maps to the SAME
    atom — genuine ASPIC+ rule chaining. Returns handler-shaped
    ``{head, body, name}`` dicts. Dedup on ``(head, frozenset(body))``.

    A caller-supplied ``name`` (#1678) is preserved (sanitized) so the LLM can
    target a rule by its own name in an undercut; otherwise a stable
    ``def_rule_N`` is assigned. Names are guaranteed unique.
    """
    raw = data.get("rules", []) if isinstance(data, dict) else []
    if not isinstance(raw, list):
        return []
    seen: set[Tuple[str, frozenset[str]]] = set()
    used_names: set[str] = set()
    out: List[Dict[str, Any]] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        premises = item.get("premises", [])
        if isinstance(premises, str):
            premises = [premises]
        if not isinstance(premises, list):
            continue
        concl_id = str(item.get("conclusion", "")).strip()
        prem_ids = [str(p).strip() for p in premises]
        # Every cited id must be real — a rule citing any unknown id is dropped
        # wholesale (never salvaged into a partly-fabricated rule).
        if concl_id not in arg_by_id:
            continue
        if not prem_ids or any(pid not in arg_by_id for pid in prem_ids):
            continue
        prem_ids = [pid for pid in prem_ids if pid != concl_id]
        if not prem_ids:
            continue  # only premise was the conclusion itself → vacuous
        head_atom = atom_fn(arg_by_id[concl_id])
        body_atoms: List[str] = []
        body_seen: set[str] = set()
        for pid in prem_ids:
            a = atom_fn(arg_by_id[pid])
            if a not in body_seen:
                body_seen.add(a)
                body_atoms.append(a)
        key = (head_atom, frozenset(body_atoms))
        if key in seen:
            continue
        seen.add(key)
        # #1678: preserve a caller-supplied name (sanitized + unique) so an
        # undercut can target it; else a stable positional name.
        name = _unique_rule_name(
            (
                _sanitize_rule_name(item.get("name"))
                if item.get("name")
                else f"def_rule_{len(out) + 1}"
            ),
            used_names,
        )
        used_names.add(name)
        out.append({"head": head_atom, "body": body_atoms, "name": name})
    return out


def _unique_rule_name(base: str, used: set[str]) -> str:
    """Return ``base`` made unique against ``used`` (suffix _2, _3, …)."""
    if base not in used:
        return base
    i = 2
    while f"{base}_{i}" in used:
        i += 1
    return f"{base}_{i}"


def _validate_aspic_contradictions(
    data: Dict[str, Any],
    arg_by_id: Dict[str, str],
    atom_fn: Callable[[str], str],
    used_names: set[str],
) -> List[Dict[str, Any]]:
    """Validate LLM contradiction proposals into negated-head defeasible rules.

    #1678: a contradiction ``{attacker, target}`` says *the attacker argument
    provides a reason against the target argument*. It is rendered as a
    defeasible rule whose conclusion is ``Negation(atome(target))`` and whose
    body is ``[atome(attacker)]``. The handler qualifies the scope (rebut if the
    negated atom is a conclusion elsewhere, undermine if it is a premise)
    structurally — never from keywords.

    Both ids must be in the inventory; any absent id drops the whole relation
    (anti-théâtre #1019). A self-contradiction (attacker == target) is vacuous
    and dropped.
    """
    raw = data.get("contradictions", []) if isinstance(data, dict) else []
    if not isinstance(raw, list):
        return []
    out: List[Dict[str, Any]] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        atk_id = str(item.get("attacker", "")).strip()
        tgt_id = str(item.get("target", "")).strip()
        if atk_id not in arg_by_id or tgt_id not in arg_by_id:
            continue  # fabricated id → dropped
        if atk_id == tgt_id:
            continue  # self-contradiction → vacuous
        head_atom = atom_fn(arg_by_id[tgt_id])
        body_atom = atom_fn(arg_by_id[atk_id])
        name = _unique_rule_name("def_con", used_names)
        used_names.add(name)
        out.append(
            {
                "head": head_atom,
                "body": [body_atom],
                "name": name,
                "head_negated": True,
            }
        )
    return out


def _validate_aspic_undercuts(
    data: Dict[str, Any],
    arg_by_id: Dict[str, str],
    atom_fn: Callable[[str], str],
    valid_rule_names: set[str],
    used_names: set[str],
) -> List[Dict[str, Any]]:
    """Validate LLM undercut proposals into negated-rule-name defeasible rules.

    #1678: an undercut ``{attacker, target_rule}`` contests the RIGHT TO INFER
    of a rule (the asymmetric attack unique to ASPIC+). It is rendered as a
    defeasible rule whose conclusion is ``Negation(Proposition(target_rule))``
    and whose body is ``[atome(attacker)]``. ``target_rule`` must be the name of
    a rule the LLM itself supplied and that survived validation (sanitized
    identically on both sides so the match is exact); any other name drops the
    relation (anti-théâtre #1019).
    """
    raw = data.get("undercuts", []) if isinstance(data, dict) else []
    if not isinstance(raw, list):
        return []
    out: List[Dict[str, Any]] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        atk_id = str(item.get("attacker", "")).strip()
        tgt_rule = str(item.get("target_rule", "")).strip()
        if atk_id not in arg_by_id:
            continue
        # The target must be a rule the LLM named AND that survived validation.
        # Sanitize identically to _validate_aspic_rules so the names match.
        sanitized = _sanitize_rule_name(tgt_rule) if tgt_rule else ""
        if not sanitized or sanitized not in valid_rule_names:
            continue  # references a rule that does not exist → dropped
        body_atom = atom_fn(arg_by_id[atk_id])
        name = _unique_rule_name("def_unc", used_names)
        used_names.add(name)
        out.append(
            {
                "head": sanitized,
                "body": [body_atom],
                "name": name,
                "head_negated": True,
            }
        )
    return out


def _validate_setaf_attacks(
    data: Dict[str, Any], arg_by_id: Dict[str, str]
) -> List[Dict[str, Any]]:
    """Validate LLM SetAF joint-attack proposals against the real inventory.

    A SetAF (Set Argumentation Framework) attack is collective: a SET of
    arguments jointly attacks a target. The target id AND every attacker id must
    be in the inventory — a joint-attack citing any absent id is dropped
    wholesale (never salvaged into a partly-fabricated attack, anti-théâtre
    #1019). The target is removed from the attacker set (self-attack is
    vacuous), and the attack is dropped if no attacker remains. Ids are re-mapped
    to canonical argument text so the framework connects real nodes. Returns
    handler-shaped ``{attackers, target}`` dicts. Dedup on
    ``(frozenset(attackers), target)``.
    """
    raw = data.get("attacks", []) if isinstance(data, dict) else []
    if not isinstance(raw, list):
        return []
    seen: set[Tuple[frozenset[str], str]] = set()
    out: List[Dict[str, Any]] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        attackers = item.get("attackers", [])
        if isinstance(attackers, str):
            attackers = [attackers]
        if not isinstance(attackers, list):
            continue
        tgt_id = str(item.get("target", "")).strip()
        atk_ids = [str(a).strip() for a in attackers]
        # Target and every attacker must be real — any unknown id drops the
        # whole joint-attack (never a partly-fabricated attacker set).
        if tgt_id not in arg_by_id:
            continue
        if not atk_ids or any(aid not in arg_by_id for aid in atk_ids):
            continue
        atk_ids = [aid for aid in atk_ids if aid != tgt_id]
        if not atk_ids:
            continue  # only attacker was the target itself → vacuous self-attack
        # Dedup attacker ids within the set (preserve first-seen order).
        uniq_ids: List[str] = []
        id_seen: set[str] = set()
        for aid in atk_ids:
            if aid not in id_seen:
                id_seen.add(aid)
                uniq_ids.append(aid)
        atk_texts = [arg_by_id[aid] for aid in uniq_ids]
        tgt_text = arg_by_id[tgt_id]
        key = (frozenset(atk_texts), tgt_text)
        if key in seen:
            continue
        seen.add(key)
        out.append({"attackers": atk_texts, "target": tgt_text})
    return out


def _validate_dung_attacks(
    data: Dict[str, Any], arg_by_id: Dict[str, str]
) -> List[List[str]]:
    """Validate LLM pairwise attack proposals against the real inventory (#1698).

    A Dung attack is the degenerate SetAF case — a single attacker and a target
    — so this is :func:`_validate_setaf_attacks` with an attacker set of size
    one, returning the ``[source, target]`` pair shape the Dung-family handlers
    consume (identical to what ``_generate_attacks_from_args`` returned).

    Both endpoints must be inventory members. That is the whole point of #1698:
    the producer this replaces minted ``fallacy_{i}_{label}`` and ``CA: {text}``
    sources, neither of which is ever a node of the frame, so every edge landed
    outside the graph and nothing could ever be rejected. Here an edge naming
    any unknown id is dropped (anti-théâtre #1019) — never salvaged by promoting
    the attacker to a node, which would make it an unattacked argument that
    always wins.

    Self-attacks are dropped (not a genuine relation between two arguments).
    Ids are re-mapped to canonical argument text so the frame connects real
    nodes. Dedup on ``(source, target)``; direction is preserved, never
    symmetrised — ``a`` attacking ``b`` does not make ``b`` attack ``a``.
    """
    raw = data.get("attacks", []) if isinstance(data, dict) else []
    if not isinstance(raw, list):
        return []
    seen: set[Tuple[str, str]] = set()
    out: List[List[str]] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        src_id = str(item.get("source", "")).strip()
        tgt_id = str(item.get("target", "")).strip()
        if src_id not in arg_by_id or tgt_id not in arg_by_id:
            continue  # fabricated / malformed → dropped (anti-théâtre #1019)
        if src_id == tgt_id:
            continue  # self-attack is not a genuine relation
        src, tgt = arg_by_id[src_id], arg_by_id[tgt_id]
        key = (src, tgt)
        if key in seen:
            continue
        seen.add(key)
        out.append([src, tgt])
    return out


def _validate_weighted_attacks(
    data: Dict[str, Any], arg_by_id: Dict[str, str]
) -> List[Tuple[str, str, float]]:
    """Validate LLM weighted-attack proposals against the real inventory.

    A weighted attack is a ``(source, target, weight)`` triple: the source and
    target ids must both be in the inventory and distinct (self-attack is not
    genuine), and the weight must be a number in ``[0, 1]``. A triple citing any
    unknown id is dropped (anti-théâtre #1019); a non-numeric weight is dropped
    (no fabricated confidence). Weights outside ``[0, 1]`` are CLAMPED — the
    attack relation is genuine, only the magnitude needs sanitising to the valid
    range. Ids are re-mapped to canonical argument text. Returns
    ``(source_text, target_text, weight)`` tuples. Dedup on ``(source, target)``
    keeps the first weight seen.
    """
    raw = data.get("attacks", []) if isinstance(data, dict) else []
    if not isinstance(raw, list):
        return []
    seen: set[Tuple[str, str]] = set()
    out: List[Tuple[str, str, float]] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        src_id = str(item.get("source", "")).strip()
        tgt_id = str(item.get("target", "")).strip()
        if src_id not in arg_by_id or tgt_id not in arg_by_id:
            continue  # fabricated / malformed → dropped (anti-théâtre)
        if src_id == tgt_id:
            continue  # self-attack is not a genuine relation
        try:
            w = float(item.get("weight", 0.5))
        except (TypeError, ValueError):
            continue  # non-numeric weight → dropped (no fabricated confidence)
        # Clamp to the valid [0, 1] range — the relation is genuine, the
        # magnitude is sanitised rather than invented or discarded.
        w = max(0.0, min(1.0, w))
        src, tgt = arg_by_id[src_id], arg_by_id[tgt_id]
        key = (src, tgt)
        if key in seen:
            continue
        seen.add(key)
        out.append((src, tgt, w))
    return out


async def translate_to_bipolar_supports(
    input_text: str, arguments: List[str]
) -> TranslationResult:
    """Derive genuine bipolar support relations from the text + arguments.

    Returns a ``TranslationResult`` whose ``relations`` is a list of
    ``[source, target]`` pairs (canonical argument texts), validated against
    the real inventory. The ``cause`` discriminates why the axis is absent
    when ``relations`` is empty: ``no_genuine_relations`` (ran, found none —
    an analytical result), ``translator_unconfigured`` (no API key), or
    ``translator_failed`` (the call raised — ``error`` carries the type).
    Anti-théâtre #1019 / #1608: the caller labels the axis from ``cause``,
    never fabricating supports.

    #4054 (asks 1, 2, D, E) — three additions over the pre-#4054 contract,
    every one additive for a reader that only knows ``relations``/``cause``:

    - The reply is asked PER PASSAGE and ``counts`` carries the denominator
      (asked / examined / with support / not examined, plus the dropped edges
      per reason). A passage with no entry is never counted as « no support ».
    - Each edge must quote the words of the text that show it; an edge whose
      quote is absent from the document is dropped and counted (ask 2).
    - A reply cut at the token cap (finish reason ``length``) is never an
      analytical absence. When nothing parseable came back it yields
      ``translator_failed`` with ``error="reply_truncated"``; when some
      entries did parse, their quote-verified edges are kept and ``counts``
      carries ``truncated=True`` plus the passages the cut left unexamined
      (ask D).
    - A legacy ``{"supports": [...]}`` reply (an old cassette, another model)
      is ACCEPTED as an unquoted legacy reply, with the examined count
      UNKNOWN (ask E) — the old shape cannot say which passages were looked
      at, and inventing a denominator for it would be the #1019 defect.
    """
    arg_by_id, _ = _build_inventory(arguments)
    if not arg_by_id:
        return TranslationResult(relations=[], cause=CAUSE_NO_GENUINE_RELATIONS)
    try:
        data = await _llm_extract_relations(input_text, arguments, "supports")
    except TranslatorUnconfigured:
        return TranslationResult(relations=[], cause=CAUSE_TRANSLATOR_UNCONFIGURED)
    except Exception as e:  # network / parse / budget — never fatal to the run
        logger.warning(
            "Bipolar supports translator failed (%s) — staying absent.",
            type(e).__name__,
        )
        return TranslationResult(
            relations=[], cause=CAUSE_TRANSLATOR_FAILED, error=type(e).__name__
        )

    finish_reason = str(data.get(_FINISH_REASON_KEY)) if isinstance(data, dict) else ""
    truncated = finish_reason == "length"
    document_for_prompt, document_cut = _document_for_relation_prompt(input_text)

    if isinstance(data, dict) and isinstance(data.get("passages"), list):
        # New shape: the denominator exists.
        candidates, counts, _answered, _supported = _collect_supports_per_passage(
            data, arg_by_id, input_text
        )
        counts.update(
            _base_translation_counts(
                input_text,
                arguments,
                arg_by_id,
                document_for_prompt,
                document_cut,
                data,
            )
        )
        candidate_pairs = [(src_id, tgt_id) for src_id, tgt_id, _ in candidates]
        same_indices = set(
            _same_passage_indices(input_text, arg_by_id, candidate_pairs)
        )
        survivors = [
            candidate
            for index, candidate in enumerate(candidates)
            if index not in same_indices
        ]
        same_count = len(candidates) - len(survivors)
        counts["dropped"]["same_passage"] = same_count
        pairs_to_check = [(src_id, tgt_id) for src_id, tgt_id, _ in survivors]
        kept_indices, checked, refused, unchecked = await _run_relation_check(
            document_for_prompt, arg_by_id, pairs_to_check, "reason"
        )
        supports = [
            [arg_by_id[survivors[index][0]], arg_by_id[survivors[index][1]]]
            for index in kept_indices
        ]
        supported_targets = {survivors[index][1] for index in kept_indices}
        counts["kept_edges"] = len(supports)
        counts["passages_with_support"] = len(supported_targets)
        counts["passages_without_support"] = max(
            0, counts["passages_examined"] - len(supported_targets)
        )
        _record_relation_counts(
            counts,
            len(candidates),
            same_count,
            len(supports),
            checked,
            refused,
            unchecked,
        )
        dropped_detail = ", ".join(
            f"{k}={v}" for k, v in counts["dropped"].items() if v
        )
        _log_translation_yield(
            "Bipolar",
            data,
            ("passages",),
            len(supports),
            raw=counts["proposed_edges"],
            detail=(
                f" #4054 examined={counts['passages_examined']}/"
                f"{counts['passages_asked']} with_support="
                f"{counts['passages_with_support']} not_examined="
                f"{counts['passages_not_examined']} dropped_by_reason="
                f"{{{dropped_detail}}} relation_check="
                f"proposed={len(candidates)} same_passage={same_count} "
                f"checked={checked} kept={len(supports)} "
                f"refused={refused} unchecked={unchecked}"
            ),
        )
        if truncated:
            # Ask D. The entries that parsed carry quote-verified edges, so
            # they are kept — but the frame was NOT answered as a whole, and
            # the recorded counts say so (``truncated``, ``finish_reason``,
            # the passages the cut left unexamined). Never a clean « no
            # support »: that label is read downstream as a fact about the text.
            logger.warning(
                "Bipolar supports reply TRUNCATED at the token cap "
                "(finish_reason=length): %d of %d passages answered, %d edge(s) "
                "kept. The frame was not answered whole (#4054 D).",
                counts["passages_examined"],
                counts["passages_asked"],
                len(supports),
            )
        if supports:
            logger.info(
                "Bipolar translator: derived %d genuine support relation(s) "
                "from text (%d of %d passages examined).",
                len(supports),
                counts["passages_examined"],
                counts["passages_asked"],
            )
            return TranslationResult(
                relations=supports, cause=CAUSE_EVALUATED, counts=counts
            )
        if truncated and counts["passages_not_examined"] > 0:
            # Coordinator item 2: a cut reply with zero kept edges and
            # passages never examined is a translation failure, not « no
            # support ». The shared helper emits translator_failed /
            # reply_truncated when the finish reason is length.
            return _empty_translation_outcome(data, [], counts, axis="Bipolar supports")
        if unchecked > 0:
            return _relation_check_failed([], counts)
        return _empty_translation_outcome(data, [], counts, axis="Bipolar supports")

    # Legacy shape (ask E): read it as before, examined count UNKNOWN.
    supports_before = _validate_supports_legacy(data, arg_by_id)
    id_by_text = {text: uid for uid, text in arg_by_id.items()}
    legacy_pairs = [
        (id_by_text.get(src, src), id_by_text.get(tgt, tgt))
        for src, tgt in supports_before
    ]
    same_indices = set(_same_passage_indices(input_text, arg_by_id, legacy_pairs))
    survivor_indices = [
        index for index in range(len(legacy_pairs)) if index not in same_indices
    ]
    survivor_pairs = [legacy_pairs[index] for index in survivor_indices]
    kept_indices, checked, refused, unchecked = await _run_relation_check(
        document_for_prompt, arg_by_id, survivor_pairs, "reason"
    )
    supports = [
        [
            arg_by_id[legacy_pairs[survivor_indices[index]][0]],
            arg_by_id[legacy_pairs[survivor_indices[index]][1]],
        ]
        for index in kept_indices
    ]
    same_count = len(legacy_pairs) - len(survivor_pairs)
    _log_translation_yield("Bipolar", data, ("supports",), len(supports))
    has_flat_key = isinstance(data, dict) and "supports" in data
    counts = {
        # ``legacy_flat`` = the old shape was actually answered (its examined
        # count is unknowable — the shape carries no per-passage entries).
        # ``none_parsed`` = nothing usable came back (an unparseable body, a
        # reply under another key): NOTHING was examined, which is a measured
        # 0, not an unknown — conflating the two is exactly what ask 1 ends.
        "reply_shape": "legacy_flat" if has_flat_key else "none_parsed",
        "passages_asked": len(arg_by_id),
        "entries_in_reply": None,
        "passages_examined": None if has_flat_key else 0,
        "passages_not_examined": None if has_flat_key else len(arg_by_id),
        "passages_with_support": None,
        "passages_without_support": None,
        "proposed_edges": _raw_count(data, "supports"),
        "kept_edges": len(supports),
        "dropped": None,
        "finish_reason": finish_reason or None,
        "truncated": truncated,
    }
    counts.update(
        _base_translation_counts(
            input_text,
            arguments,
            arg_by_id,
            document_for_prompt,
            document_cut,
            data,
        )
    )
    _record_relation_counts(
        counts,
        len(supports_before),
        same_count,
        len(supports),
        checked,
        refused,
        unchecked,
    )
    if truncated and not supports:
        # Ask D: a reply cut before any parseable entry reached us. Before
        # #4054 this read « the model proposed none » and the axis filed
        # ``no_genuine_relations`` — a statement about the text made from a
        # statement about the token budget.
        return _empty_translation_outcome(data, [], counts, axis="Bipolar supports")
    if supports:
        logger.info(
            "Bipolar translator: derived %d genuine support relation(s) from "
            "text (%s).",
            len(supports),
            "legacy unquoted reply, examined count unknown",
        )
        return TranslationResult(
            relations=supports, cause=CAUSE_EVALUATED, counts=counts
        )
    if unchecked > 0:
        return _relation_check_failed([], counts)
    return _empty_translation_outcome(data, [], counts, axis="Bipolar supports")


async def translate_to_aba_contraries(
    input_text: str, arguments: List[str]
) -> TranslationResult:
    """Derive genuine ABA assumption↔contrary pairs from the text + arguments.

    Returns a ``TranslationResult`` whose ``relations`` is an
    ``{assumption_text: contrary_sentence}`` dict validated against the real
    inventory. See :func:`translate_to_bipolar_supports` for the ``cause``
    contract (#1608).
    """
    arg_by_id, _ = _build_inventory(arguments)
    if not arg_by_id:
        return TranslationResult(relations={}, cause=CAUSE_NO_GENUINE_RELATIONS)
    try:
        data = await _llm_extract_relations(input_text, arguments, "contraries")
    except TranslatorUnconfigured:
        return TranslationResult(relations={}, cause=CAUSE_TRANSLATOR_UNCONFIGURED)
    except Exception as e:  # network / parse / budget — never fatal to the run
        logger.warning(
            "ABA contraries translator failed (%s) — staying absent.",
            type(e).__name__,
        )
        return TranslationResult(
            relations={}, cause=CAUSE_TRANSLATOR_FAILED, error=type(e).__name__
        )
    contraries = _validate_contraries(data, arg_by_id)
    document_for_prompt, document_cut = _document_for_relation_prompt(input_text)
    counts = _base_translation_counts(
        input_text,
        arguments,
        arg_by_id,
        document_for_prompt,
        document_cut,
        data,
    )
    _record_relation_counts(
        counts, 0, 0, 0, 0, {label: 0 for label in _RELATION_LABELS}, 0
    )
    _log_translation_yield("ABA", data, ("contraries",), len(contraries))
    if contraries:
        logger.info(
            "ABA translator: derived %d genuine contrary pair(s) from text.",
            len(contraries),
        )
        return TranslationResult(
            relations=contraries, cause=CAUSE_EVALUATED, counts=counts
        )
    return _empty_translation_outcome(data, {}, counts, axis="ABA contraries")


async def translate_to_aspic_rules(
    input_text: str,
    arguments: List[str],
    atomizer: Optional[Callable[[str], str]] = None,
) -> TranslationResult:
    """Derive genuine ASPIC+ defeasible inference rules from the text + arguments.

    Returns a ``TranslationResult`` whose ``relations`` is a list of
    handler-shaped ``{head, body, name}`` rule dicts with PL-atom
    heads/bodies, validated against the real inventory. See
    :func:`translate_to_bipolar_supports` for the ``cause`` contract (#1608).

    ``atomizer`` maps an inventory member to its PL atom — injectable so the
    caller can mint unit ids as atoms (#3014: a member's atom is its ``arg_N``
    when the population minted one). Defaults to ``_pl_atom`` bound to the
    ``arg`` prefix (slug + hash). It is called with the member only — the
    prefix binding belongs to the callable, never to the validators (#3064).

    Only **defeasible** rules are derived: natural-language argumentation is
    defeasible, and strict rules / preference orderings are not reliably
    extractable from prose (they stay auto-shaped, honestly not a genuine strict
    layer). Feeding genuine defeasible rules is sufficient to flip the
    honest-absent gate to ``evaluated`` — ``_STRUCTURED_ARG_INPUT_KEYS[
    'aspic_plus_reasoning']`` accepts ``defeasible_rules``. The gate itself is
    never modified.
    """
    arg_by_id, _ = _build_inventory(arguments)
    if not arg_by_id:
        return TranslationResult(relations=[], cause=CAUSE_NO_GENUINE_RELATIONS)
    try:
        data = await _llm_extract_relations(input_text, arguments, "aspic_rules")
    except TranslatorUnconfigured:
        return TranslationResult(relations=[], cause=CAUSE_TRANSLATOR_UNCONFIGURED)
    except Exception as e:  # network / parse / budget — never fatal to the run
        logger.warning(
            "ASPIC+ rules translator failed (%s) — staying absent.",
            type(e).__name__,
        )
        return TranslationResult(
            relations=[], cause=CAUSE_TRANSLATOR_FAILED, error=type(e).__name__
        )
    # _pl_atom lives in invoke_callables (lazy import — no module-load cycle).
    from argumentation_analysis.orchestration.invoke_callables import _pl_atom

    # #3064: the declared contract is Callable[[str], str] — the validators
    # call the atomizer with the member only. The default keeps producing the
    # very same atoms as before (slug + hash under ``arg``) by binding the
    # prefix HERE instead of passing it at each validator call site.
    _atoms = atomizer if atomizer is not None else partial(_pl_atom, prefix="arg")
    rules = _validate_aspic_rules(data, arg_by_id, _atoms)
    # #1678: the contradictions + undercuts channels. Contradictions render as
    # negated-head rules (rebut/undermine, qualified structurally by the
    # handler); undercuts render as negated-rule-name rules. Undercuts may only
    # target rules that survived validation (ids/names validated identically),
    # so they run AFTER rules. All three share the used-names namespace.
    used_names = {r["name"] for r in rules}
    document_for_prompt, document_cut = _document_for_relation_prompt(input_text)
    counts = _base_translation_counts(
        input_text,
        arguments,
        arg_by_id,
        document_for_prompt,
        document_cut,
        data,
    )
    # #4059 ask 3: ASPIC+ contradictions are pairwise attacks and go through
    # the shared relation check; rules and undercuts are not checked here.
    raw_contradictions = (
        data.get("contradictions", []) if isinstance(data, dict) else []
    )
    valid_contradictions: List[Tuple[Dict[str, Any], str, str]] = []
    contradiction_pairs: List[Tuple[str, str]] = []
    if isinstance(raw_contradictions, list):
        for item in raw_contradictions:
            if not isinstance(item, dict):
                continue
            atk_id = str(item.get("attacker", "")).strip()
            tgt_id = str(item.get("target", "")).strip()
            if atk_id not in arg_by_id or tgt_id not in arg_by_id:
                continue
            if atk_id == tgt_id:
                continue
            valid_contradictions.append((item, atk_id, tgt_id))
            contradiction_pairs.append((atk_id, tgt_id))
    kept_contradictions, checked_c, refused_c, unchecked_c = await _run_relation_check(
        document_for_prompt, arg_by_id, contradiction_pairs, "against"
    )
    filtered_contradiction_data = dict(data) if isinstance(data, dict) else {}
    filtered_contradiction_data["contradictions"] = [
        valid_contradictions[index][0] for index in kept_contradictions
    ]
    contradictions = _validate_aspic_contradictions(
        filtered_contradiction_data, arg_by_id, _atoms, used_names
    )
    _record_relation_counts(
        counts,
        len(contradiction_pairs),
        0,
        len(contradictions),
        checked_c,
        refused_c,
        unchecked_c,
    )
    undercuts = _validate_aspic_undercuts(
        data, arg_by_id, _atoms, set(used_names), used_names
    )

    # #1649 diagnostics (coord R783): on real corpus the handler emits 0 attack
    # even though this translator ran (status "evaluated", axioms_count>0 ⇒
    # #1679 leaf-atom derivation fired). The axis is alive end-to-end but
    # produces no attack because no ``head_negated`` rule reaches the handler.
    # This counter distinguishes the two remaining hypotheses WITHOUT further
    # code — a corpus run's log answers it:
    #   - raw>0, kept=0  ⇒ the LLM DID emit contradictions/undercuts, all
    #     SILENTLY DROPPED at validation (fabricated id / self / non-existent
    #     rule → bare ``continue`` in _validate_aspic_*).
    #   - raw=0          ⇒ the LLM emitted NONE (a prompt/LLM question, not
    #     plumbing).
    # Surfaced as a warning so it is visible even when base rules make
    # ``relations`` non-empty and the info log below hides the drop. The count
    # tolerates any payload shape — see :func:`_raw_count` (hoisted to module
    # level in #1706 so every axis gets the same instrument).
    _raw_contradictions = _raw_count(data, "contradictions")
    _raw_undercuts = _raw_count(data, "undercuts")
    if _raw_contradictions or _raw_undercuts:
        logger.warning(
            "ASPIC+ #1649 diagnostics: LLM proposed %d contradiction(s) "
            "(kept %d, dropped %d) and %d undercut(s) (kept %d, dropped %d). "
            "Drops = fabricated/self ids or non-existent rule names "
            "(anti-#1019 validation). If kept==0, no head_negated rule reaches "
            "the handler ⇒ 0 attack.",
            _raw_contradictions,
            len(contradictions),
            _raw_contradictions - len(contradictions),
            _raw_undercuts,
            len(undercuts),
            _raw_undercuts - len(undercuts),
        )
    relations = rules + contradictions + undercuts
    # The ASPIC info log below is conditional on ``relations`` being non-empty:
    # its coverage on the #1649 runs was accidental (base rules happened to be
    # non-empty). The unconditional line is the one that makes an absence
    # readable.
    _log_translation_yield(
        "ASPIC+", data, ("rules", "contradictions", "undercuts"), len(relations)
    )
    if relations:
        logger.info(
            "ASPIC+ translator: derived %d rule(s) (%d base, %d contradiction(s), "
            "%d undercut(s)) from text.",
            len(relations),
            len(rules),
            len(contradictions),
            len(undercuts),
        )
        return TranslationResult(
            relations=relations, cause=CAUSE_EVALUATED, counts=counts
        )
    if unchecked_c > 0:
        return _relation_check_failed([], counts)
    return _empty_translation_outcome(data, [], counts, axis="ASPIC+ rules")


async def translate_to_setaf_attacks(
    input_text: str, arguments: List[str]
) -> TranslationResult:
    """Derive genuine SetAF joint attacks from the text + arguments.

    Returns a ``TranslationResult`` whose ``relations`` is a list of
    handler-shaped ``{attackers, target}`` joint-attack dicts (canonical
    argument texts), validated against the real inventory. See
    :func:`translate_to_bipolar_supports` for the ``cause`` contract (#1608).
    The gate ``_STRUCTURED_ARG_INPUT_KEYS['setaf_reasoning']`` accepts
    ``set_attacks``; the gate itself is never modified.
    """
    arg_by_id, _ = _build_inventory(arguments)
    if not arg_by_id:
        return TranslationResult(relations=[], cause=CAUSE_NO_GENUINE_RELATIONS)
    try:
        data = await _llm_extract_relations(input_text, arguments, "setaf_attacks")
    except TranslatorUnconfigured:
        return TranslationResult(relations=[], cause=CAUSE_TRANSLATOR_UNCONFIGURED)
    except Exception as e:  # network / parse / budget — never fatal to the run
        logger.warning(
            "SetAF attacks translator failed (%s) — staying absent.",
            type(e).__name__,
        )
        return TranslationResult(
            relations=[], cause=CAUSE_TRANSLATOR_FAILED, error=type(e).__name__
        )
    attacks = _validate_setaf_attacks(data, arg_by_id)
    document_for_prompt, document_cut = _document_for_relation_prompt(input_text)
    counts = _base_translation_counts(
        input_text,
        arguments,
        arg_by_id,
        document_for_prompt,
        document_cut,
        data,
    )
    _record_relation_counts(
        counts, 0, 0, 0, 0, {label: 0 for label in _RELATION_LABELS}, 0
    )
    _log_translation_yield("SetAF", data, ("attacks",), len(attacks))
    if attacks:
        # #1647: this line used to say "derived %d genuine joint attack(s)" for
        # a count that includes singleton attacker sets — the instrument named
        # *joint* a property nothing in the path tested. Report the split
        # instead; the singleton count is what a reader needs to see.
        collective = sum(
            1
            for a in attacks
            if isinstance(a.get("attackers"), list) and len(a["attackers"]) >= 2
        )
        logger.info(
            "SetAF translator: derived %d attack(s) from text (%d singleton, "
            "%d collective).",
            len(attacks),
            len(attacks) - collective,
            collective,
        )
        return TranslationResult(
            relations=attacks, cause=CAUSE_EVALUATED, counts=counts
        )
    return _empty_translation_outcome(data, [], counts, axis="SetAF attacks")


async def translate_to_weighted_attacks(
    input_text: str, arguments: List[str]
) -> TranslationResult:
    """Derive genuine weighted attacks from the text + arguments.

    Returns a ``TranslationResult`` whose ``relations`` is a list of
    ``(source, target, weight)`` triples (canonical argument texts, weight
    clamped to ``[0, 1]``), validated against the real inventory. See
    :func:`translate_to_bipolar_supports` for the ``cause`` contract (#1608).
    The gate ``_STRUCTURED_ARG_INPUT_KEYS['weighted_argumentation']`` accepts
    ``weighted_attacks``; the gate itself is never modified.
    """
    arg_by_id, _ = _build_inventory(arguments)
    if not arg_by_id:
        return TranslationResult(relations=[], cause=CAUSE_NO_GENUINE_RELATIONS)
    try:
        data = await _llm_extract_relations(input_text, arguments, "weighted_attacks")
    except TranslatorUnconfigured:
        return TranslationResult(relations=[], cause=CAUSE_TRANSLATOR_UNCONFIGURED)
    except Exception as e:  # network / parse / budget — never fatal to the run
        logger.warning(
            "Weighted attacks translator failed (%s) — staying absent.",
            type(e).__name__,
        )
        return TranslationResult(
            relations=[], cause=CAUSE_TRANSLATOR_FAILED, error=type(e).__name__
        )
    attacks = _validate_weighted_attacks(data, arg_by_id)
    document_for_prompt, document_cut = _document_for_relation_prompt(input_text)
    counts = _base_translation_counts(
        input_text,
        arguments,
        arg_by_id,
        document_for_prompt,
        document_cut,
        data,
    )
    id_by_text = {text: uid for uid, text in arg_by_id.items()}
    attack_pairs = [
        (id_by_text.get(src, ""), id_by_text.get(tgt, ""))
        for src, tgt, _weight in attacks
    ]
    kept_indices, checked, refused, unchecked = await _run_relation_check(
        document_for_prompt, arg_by_id, attack_pairs, "against"
    )
    attacks = [attacks[index] for index in kept_indices]
    _record_relation_counts(
        counts,
        len(attack_pairs),
        0,
        len(attacks),
        checked,
        refused,
        unchecked,
    )
    _log_translation_yield("Weighted", data, ("attacks",), len(attacks))
    if attacks:
        logger.info(
            "Weighted translator: derived %d genuine weighted attack(s) from text.",
            len(attacks),
        )
        return TranslationResult(
            relations=attacks, cause=CAUSE_EVALUATED, counts=counts
        )
    if unchecked > 0:
        return _relation_check_failed([], counts)
    return _empty_translation_outcome(data, [], counts, axis="Weighted attacks")


async def translate_to_dung_attacks(
    input_text: str, arguments: List[str]
) -> TranslationResult:
    """Derive genuine pairwise attacks from the text + arguments (#1698).

    The sixth sibling of this family, and the one that feeds the **central**
    Dung frame — the one whose extensions back every "this argument does not
    survive" statement in a conclusion.

    Returns a ``TranslationResult`` whose ``relations`` is a list of
    ``[source, target]`` pairs of canonical argument texts, validated against
    the real inventory. See :func:`translate_to_bipolar_supports` for the
    ``cause`` contract (#1608).

    Unlike its five siblings this axis has **no** honest-absent gate entry —
    ``_STRUCTURED_ARG_INPUT_KEYS`` covers the five structured formalisms only,
    and #1698 does not touch it. The cause is still propagated into the
    pipeline context by the caller, so an empty attack graph carries *why* it
    is empty instead of being indistinguishable from "no attacks in the text".
    """
    arg_by_id, _ = _build_inventory(arguments)
    if not arg_by_id:
        return TranslationResult(relations=[], cause=CAUSE_NO_GENUINE_RELATIONS)
    try:
        data = await _llm_extract_relations(input_text, arguments, "dung_attacks")
    except TranslatorUnconfigured:
        return TranslationResult(relations=[], cause=CAUSE_TRANSLATOR_UNCONFIGURED)
    except Exception as e:  # network / parse / budget — never fatal to the run
        logger.warning(
            "Dung attacks translator failed (%s) — staying absent.",
            type(e).__name__,
        )
        return TranslationResult(
            relations=[], cause=CAUSE_TRANSLATOR_FAILED, error=type(e).__name__
        )
    attacks = _validate_dung_attacks(data, arg_by_id)
    document_for_prompt, document_cut = _document_for_relation_prompt(input_text)
    counts = _base_translation_counts(
        input_text,
        arguments,
        arg_by_id,
        document_for_prompt,
        document_cut,
        data,
    )
    id_by_text = {text: uid for uid, text in arg_by_id.items()}
    attack_pairs = [
        (id_by_text.get(src, ""), id_by_text.get(tgt, "")) for src, tgt in attacks
    ]
    kept_indices, checked, refused, unchecked = await _run_relation_check(
        document_for_prompt, arg_by_id, attack_pairs, "against"
    )
    attacks = [attacks[index] for index in kept_indices]
    _record_relation_counts(
        counts,
        len(attack_pairs),
        0,
        len(attacks),
        checked,
        refused,
        unchecked,
    )
    _log_translation_yield("Dung", data, ("attacks",), len(attacks))
    if attacks:
        logger.info(
            "Dung translator: derived %d genuine attack(s) from text — both "
            "endpoints are inventory members by construction (#1698).",
            len(attacks),
        )
        return TranslationResult(
            relations=attacks, cause=CAUSE_EVALUATED, counts=counts
        )
    if unchecked > 0:
        return _relation_check_failed([], counts)
    return _empty_translation_outcome(data, [], counts, axis="Dung attacks")


# --- #3546: the DeLP program producer (asks 2-6) ---

#: A DeLP literal over opaque snake_case predicates and constants:
#: ``~?predicate(term, ...)`` where a term is an Uppercase variable or a
#: lowercase constant. Atoms are opaque identifiers — no source text rides
#: in an atom (privacy: the program is a surface #1702 scrubs).
_DELP_LITERAL_RE = re.compile(
    r"^(~?)([a-z][a-z0-9_]*)\(\s*([A-Za-z0-9_]+(?:\s*,\s*[A-Za-z0-9_]+)*)\s*\)$"
)
_DELP_TERM_SPLIT_RE = re.compile(r"\s*,\s*")


def _delp_literal_is_valid(literal: Any) -> bool:
    """One DeLP literal, syntactically whole — never prose (#1215)."""
    if not isinstance(literal, str) or not literal.strip():
        return False
    m = _DELP_LITERAL_RE.match(literal.strip())
    if m is None:
        return False
    terms = _DELP_TERM_SPLIT_RE.split(m.group(3))
    return all(t and (t[0].isupper() or t[0].islower()) for t in terms)


def _delp_fact_line(entry: Any) -> Optional[str]:
    """``{"predicate", "args"}`` → ``predicate(a, b).`` — None if malformed."""
    if not isinstance(entry, dict):
        return None
    predicate = entry.get("predicate")
    args = entry.get("args")
    if not isinstance(predicate, str) or not isinstance(args, list) or not args:
        return None
    literal = f"{predicate}({', '.join(str(a) for a in args)})"
    return f"{literal}." if _delp_literal_is_valid(literal) else None


def _delp_rule_line(entry: Any, arrow: str) -> Optional[str]:
    """``{"head", "body"}`` → ``head arrow body1, body2.`` — None if malformed."""
    if not isinstance(entry, dict):
        return None
    head = entry.get("head")
    body = entry.get("body")
    if not isinstance(head, str) or not isinstance(body, list) or not body:
        return None
    if not _delp_literal_is_valid(head):
        return None
    body_lits = [b for b in body if isinstance(b, str)]
    if len(body_lits) != len(body) or not all(
        _delp_literal_is_valid(b) for b in body_lits
    ):
        return None
    return f"{head.strip()} {arrow} {', '.join(b.strip() for b in body_lits)}."


def _delp_sources_valid(entry: Any, arg_by_id: Dict[str, str]) -> bool:
    """Every cited source id must be a real inventory member."""
    if not isinstance(entry, dict):
        return False
    source = entry.get("source", [])
    if not isinstance(source, list):
        return False
    return all(isinstance(s, str) and s in arg_by_id for s in source)


def _delp_entry_sources(entry: Any) -> List[str]:
    """The inventory ids an entry cites — the join a reader cannot rebuild.

    The reply already carries them (the validator checks them against the
    inventory); until #3545 they were consumed and dropped, so the join
    between a program line and the unit it came from existed nowhere (#3545
    item 94: the pair→unit count was not readable on the recorded states).
    The ids are positional (``arg1..argN`` over the extract phase's
    arguments) — no source text rides them.
    """
    source = entry.get("source", []) if isinstance(entry, dict) else []
    if not isinstance(source, list):
        return []
    return [s for s in source if isinstance(s, str)]


def _validate_delp_program(data: Any, arg_by_id: Dict[str, str]) -> Dict[str, Any]:
    """Filter the LLM's reply down to a whole, syntactically valid program.

    Returns ``{"program_text": str, "queries": [str], "sources": [[str]]}`` —
    empty dict when nothing valid remains. Every line of ``program_text`` is
    a DeLP fact or rule (``fact.`` / ``head <- body.`` / ``head -< body.``);
    every query is a whole literal. An entry with a dangling source id is
    dropped, not repaired (#1215: prose is never parsed as DeLP — and a
    fabricated citation is not a program the run's units support).

    ``sources`` carries, for each line of ``program_text`` and in the order
    of the lines, the inventory ids that line was derived from (#3545): the
    join from a program line to the unit it cites is otherwise lost, and
    with it the count of pairs a state actually supports.
    """
    if not isinstance(data, dict):
        return {}
    facts, strict, defeasible = [], [], []
    fact_sources, strict_sources, defeasible_sources = [], [], []
    for entry in data.get("facts", []) or []:
        if not _delp_sources_valid(entry, arg_by_id):
            continue
        line = _delp_fact_line(entry)
        if line:
            facts.append(line)
            fact_sources.append(_delp_entry_sources(entry))
    for entry in data.get("strict_rules", []) or []:
        if not _delp_sources_valid(entry, arg_by_id):
            continue
        line = _delp_rule_line(entry, "<-")
        if line:
            strict.append(line)
            strict_sources.append(_delp_entry_sources(entry))
    for entry in data.get("defeasible_rules", []) or []:
        if not _delp_sources_valid(entry, arg_by_id):
            continue
        line = _delp_rule_line(entry, "-<")
        if line:
            defeasible.append(line)
            defeasible_sources.append(_delp_entry_sources(entry))
    queries = [
        q.strip()
        for q in data.get("queries", []) or []
        if isinstance(q, str) and _delp_literal_is_valid(q)
    ]
    return {
        "program_text": "\n".join(facts + strict + defeasible),
        "queries": queries,
        "defeasible_count": len(defeasible),
        # One list per program line, in the order of the lines.
        "sources": fact_sources + strict_sources + defeasible_sources,
    }


async def translate_to_delp_program(
    input_text: str, arguments: List[str]
) -> TranslationResult:
    """Derive a DeLP program (facts, strict rules, defeasible rules) + the
    contested queries from the text + arguments (#3546, asks 2-6).

    Returns a ``TranslationResult`` whose ``relations`` is
    ``{"program_text": str, "queries": [str], "sources": [[str]]}`` — the
    whole program, every line syntactically valid DeLP, atoms opaque (no
    source text in an atom, #1702), and per line the inventory ids it was
    derived from (#3545). A program with no defeasible rule or no query
    cannot produce a verdict, so it is not a program:
    ``CAUSE_NO_GENUINE_RELATIONS``.

    #1215 stands: the DOCUMENT's prose is never handed to the DeLP parser —
    only this validated, atom-opaque program is.
    """
    arg_by_id, _ = _build_inventory(arguments)
    if not arg_by_id:
        return TranslationResult(relations={}, cause=CAUSE_NO_GENUINE_RELATIONS)
    try:
        data = await _llm_extract_relations(input_text, arguments, "delp_program")
    except TranslatorUnconfigured:
        return TranslationResult(relations={}, cause=CAUSE_TRANSLATOR_UNCONFIGURED)
    except Exception as e:  # network / parse / budget — never fatal to the run
        logger.warning(
            "DeLP program translator failed (%s) — staying absent.",
            type(e).__name__,
        )
        return TranslationResult(
            relations={}, cause=CAUSE_TRANSLATOR_FAILED, error=type(e).__name__
        )
    program = _validate_delp_program(data, arg_by_id)
    document_for_prompt, document_cut = _document_for_relation_prompt(input_text)
    counts = _base_translation_counts(
        input_text,
        arguments,
        arg_by_id,
        document_for_prompt,
        document_cut,
        data,
    )
    _record_relation_counts(
        counts, 0, 0, 0, 0, {label: 0 for label in _RELATION_LABELS}, 0
    )
    _log_translation_yield(
        "DeLP",
        data,
        ("facts", "strict_rules", "defeasible_rules"),
        program.get("defeasible_count", 0),
    )
    if program.get("defeasible_count") and program.get("queries"):
        logger.info(
            "DeLP translator: derived a %d-line program with %d contested "
            "query(ies) from text.",
            len(program["program_text"].splitlines()),
            len(program["queries"]),
        )
        return TranslationResult(
            relations=program, cause=CAUSE_EVALUATED, counts=counts
        )
    return _empty_translation_outcome(data, {}, counts, axis="DeLP program")


__all__ = [
    "translate_to_bipolar_supports",
    "translate_to_aba_contraries",
    "translate_to_aspic_rules",
    "translate_to_setaf_attacks",
    "translate_to_weighted_attacks",
    "translate_to_dung_attacks",
    "translate_to_delp_program",
    "TranslationResult",
    "TranslatorUnconfigured",
    "CAUSE_EVALUATED",
    "CAUSE_TRANSLATOR_FAILED",
    "CAUSE_NO_GENUINE_RELATIONS",
    "CAUSE_TRANSLATOR_UNCONFIGURED",
    "_build_inventory",
    "_validate_supports_legacy",
    "_validate_contraries",
    "_validate_aspic_rules",
    "_validate_aspic_contradictions",
    "_validate_aspic_undercuts",
    "_sanitize_rule_name",
    "_unique_rule_name",
    "_validate_setaf_attacks",
    "_validate_weighted_attacks",
    "_validate_dung_attacks",
    "_validate_delp_program",
]
