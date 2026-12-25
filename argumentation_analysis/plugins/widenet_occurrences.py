"""Occurrence identity and the opt-in arm of the wide-net descent (#4066).

The default remains one branch per taxonomy PK. Quote locations use the
funnel's own locator, ``core.reading_window.locate_quote``; exact repeats are
enumerated so two raw items with the same words can address two passages.
"""

import hashlib
import os
import re
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

from argumentation_analysis.core.reading_window import locate_quote
from argumentation_analysis.reporting.restitution.quote_fidelity import (
    normalise_for_citation,
)

WIDENET_OCCURRENCES_ENV_VAR = "ARGUMENTATION_WIDENET_OCCURRENCES"
WIDENET_OCCURRENCES_OFF = "off"
WIDENET_OCCURRENCES_PER_QUOTE = "per_quote"
WIDENET_OCCURRENCE_FIELD = "widenet_occurrence_key"
_WIDENET_OCCURRENCE_ARMS = frozenset(
    {WIDENET_OCCURRENCES_OFF, WIDENET_OCCURRENCES_PER_QUOTE}
)


def parse_widenet_occurrences_value(
    raw: str, env_var: str = WIDENET_OCCURRENCES_ENV_VAR
) -> str:
    """Parse the two-arm switch; an unknown value refuses the run."""
    value = (raw or "").strip().lower()
    if not value:
        return WIDENET_OCCURRENCES_OFF
    if value in _WIDENET_OCCURRENCE_ARMS:
        return value
    raise ValueError(
        f"{env_var}={value!r} is not a recognised arm "
        f"(arms: {sorted(_WIDENET_OCCURRENCE_ARMS)}) — refusing to run an "
        "ambiguous arm of the paired draw"
    )


def widenet_occurrences_from_env(
    env_var: str = WIDENET_OCCURRENCES_ENV_VAR,
) -> str:
    """Read the arm once at construction or pipeline setup, never mid-branch."""
    return parse_widenet_occurrences_value(os.environ.get(env_var, ""), env_var=env_var)


def state_arm_value(arm: str) -> str:
    """The arm as a state or a result names it: ``""`` is the control.

    Empty is the arm flags' construction default (#3511, #3903): an empty
    value fills no state census and no construction baseline, and a control
    run keeps the snapshot it had before this arm existed.
    """
    return "" if arm == WIDENET_OCCURRENCES_OFF else arm


@dataclass(frozen=True)
class WideNetOccurrence:
    """A branch's evidence identity; no document text enters its serialised key."""

    pk: str
    quote: str
    start: int = -1
    end: int = -1
    chunk: int = 0

    @property
    def located(self) -> bool:
        return self.start >= 0

    @property
    def key(self) -> str:
        if self.located:
            return f"{self.pk}@{self.start}:{self.end}"
        digest = hashlib.sha256(
            _normalised_unlocated_quote(self.quote).encode("utf-8")
        ).hexdigest()
        return f"{self.pk}@unlocated:{digest}"


def _spans_overlap(a: WideNetOccurrence, b: WideNetOccurrence) -> bool:
    return a.located and b.located and a.start < b.end and b.start < a.end


def _normalised_unlocated_quote(quote: str) -> str:
    """One comparison fold, so two empty unlocated quotes mean one passage."""
    return normalise_for_citation(re.sub(r"\s+", " ", quote.strip())).casefold()


def exact_quote_spans(text: str, quote: str) -> List[Tuple[int, int]]:
    """Every exact non-overlapping match, strongest pass of the shared locator."""
    needle = quote.strip()
    if not text or not needle:
        return []
    spans: List[Tuple[int, int]] = []
    cursor = 0
    while True:
        start = text.find(needle, cursor)
        if start < 0:
            return spans
        end = start + len(needle)
        spans.append((start, end))
        cursor = start + max(1, len(needle))


def located_span(text: str, quote: str, repeat_index: int = 0) -> Tuple[int, int]:
    """The nth exact passage, or the shared locator's single fallback match."""
    spans = exact_quote_spans(text, quote)
    if spans:
        return spans[min(repeat_index, len(spans) - 1)]
    start = locate_quote(text, quote)
    return (start, start + len(quote.strip())) if start >= 0 else (-1, -1)


def occurrences_for_pool(
    argument_text: str,
    candidate_pks: Sequence[str],
    first_quotes: Dict[str, str],
    raw_by_pk: Dict[str, List[Dict[str, Any]]],
) -> List[WideNetOccurrence]:
    """All first occurrences in plan order, then the further occurrences."""
    occurrences: List[WideNetOccurrence] = []
    for pk in candidate_pks:
        entries = raw_by_pk.get(pk) or []
        if not entries:
            quote = first_quotes.get(pk, "")
            start, end = located_span(argument_text, quote)
            entries = [
                {
                    "chunk_index": 0,
                    "located_start": start,
                    "located_end": end,
                    "quote": quote,
                }
            ]
        for item in entries:
            quote = str(item.get("quote") or "")
            candidate = WideNetOccurrence(
                pk,
                quote,
                int(item.get("located_start", -1)),
                int(item.get("located_end", -1)),
                int(item.get("chunk_index", 0)),
            )
            duplicate = False
            for incumbent in occurrences:
                if incumbent.pk != pk:
                    continue
                if _spans_overlap(incumbent, candidate):
                    duplicate = True
                    break
                if (
                    not incumbent.located
                    and not candidate.located
                    and _normalised_unlocated_quote(incumbent.quote)
                    == _normalised_unlocated_quote(candidate.quote)
                ):
                    duplicate = True
                    break
            item["occurrence_kept"] = not duplicate
            item["occurrence_key"] = candidate.key
            if not duplicate:
                occurrences.append(candidate)
    ordered: List[WideNetOccurrence] = []
    remaining = list(occurrences)
    for pk in candidate_pks:
        matching = [occ for occ in remaining if occ.pk == pk]
        if matching:
            ordered.append(matching[0])
            remaining.remove(matching[0])
    ordered.extend(remaining)
    return ordered


def passage_record(start: int, end: int) -> Union[str, Dict[str, int]]:
    """A passage by its offsets alone: the record never carries a quote."""
    if start < 0 or end < 0:
        return "not located"
    return {"start": start, "end": end}


def cap_occurrences(
    occurrences: Sequence[WideNetOccurrence],
    raw_by_pk: Dict[str, List[Dict[str, Any]]],
    first_chunk: Dict[str, int],
    cap: int,
) -> Tuple[List[WideNetOccurrence], Dict[str, int], List[Dict[str, Any]]]:
    """Apply the wide-net cap to the arm's pool; today's branches go last.

    The pool lists every first occurrence before any further one, so the cap
    removes further occurrences first. ``first_chunk`` is the pooling's own
    table, already restricted to the PKs the wide net named: the returned
    ``dropped_by_cap`` therefore carries exactly the PKs the cap left without
    any branch (the control's meaning), each with the chunk it first appeared
    in — a PK absent from that table is not invented. The third return names
    the cut occurrences by offsets alone, never by quote. A raw item the cap
    cut is marked not kept, so the record files it with what pooling lost; a
    duplicate already marked not kept stays so, whatever its key matches.
    """
    kept = list(occurrences[:cap])
    kept_keys = {occ.key for occ in kept}
    for items in raw_by_pk.values():
        for item in items:
            if item.get("occurrence_kept"):
                item["occurrence_kept"] = item.get("occurrence_key") in kept_keys
    first_key: Dict[str, str] = {}
    for occ in occurrences:
        first_key.setdefault(occ.pk, occ.key)
    dropped_by_cap = {
        pk: first_chunk[pk]
        for pk, key in first_key.items()
        if key not in kept_keys and pk in first_chunk
    }
    return (
        kept,
        dropped_by_cap,
        [
            {"pk": occ.pk, "located": passage_record(occ.start, occ.end)}
            for occ in occurrences[cap:]
        ],
    )


def occurrence_from_key(key: Any) -> Optional[WideNetOccurrence]:
    """Reconstruct the comparable identity carried by a serialised detection."""
    if not isinstance(key, str):
        return None
    pk, separator, address = key.partition("@")
    if not separator:
        return None
    if address.startswith("unlocated:"):
        return WideNetOccurrence(pk, "")
    span = address.split(":", 1)
    if len(span) != 2:
        return None
    try:
        start, end = int(span[0]), int(span[1])
    except ValueError:
        return None
    return WideNetOccurrence(pk, "", start, end)


def occurrence_matches(current: Any, confirmed: Any) -> bool:
    """Under the arm, supersession applies only to the same occurrence."""
    if current is None or confirmed is None:
        return True
    if current == confirmed:
        return True
    a, b = occurrence_from_key(current), occurrence_from_key(confirmed)
    if a is None or b is None:
        return False
    return a.located and b.located and _spans_overlap(a, b)


def fallacy_occurrence_key(fallacy: Dict[str, Any]) -> Optional[str]:
    value = fallacy.get(WIDENET_OCCURRENCE_FIELD)
    return value if isinstance(value, str) and value else None


def merge_identity(fallacy: Dict[str, Any]) -> Tuple[str, str]:
    """PK-only today; (PK, occurrence) only for detections carrying the arm."""
    pk = str(fallacy.get("taxonomy_pk") or fallacy.get("fallacy_type") or "")
    return pk, fallacy_occurrence_key(fallacy) or ""
