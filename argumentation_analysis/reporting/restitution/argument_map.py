"""Experimental document-argument map, built once and checked before rendering.

A checked quotation is evidence of location, not proof of the interpretation.
This module performs no network or disk access: the caller supplies the reader.
"""

import hashlib
from dataclasses import asdict, dataclass, replace
from typing import Any, Callable, Mapping

from .map_prompts import (
    DOCUMENT_PROMPT,
    WINDOW_PROMPT,
    require_document_size,
    require_prompt_size,
)


def _normalized(text: str) -> tuple[str, list[int]]:
    chars: list[str] = []
    offsets: list[int] = []
    for i, char in enumerate(text):
        lower = char.lower()
        if lower.isalnum():
            chars.append(lower)
            offsets.append(i)
    return "".join(chars), offsets


def _locate_full(document: str, quote: str) -> int | None:
    """Locate the entire normalized quotation, never only its prefix."""
    normalized, offsets = _normalized(document)
    query, _ = _normalized(quote)
    if len(query) < 12:
        return None
    position = normalized.find(query)
    return offsets[position] if position >= 0 else None


def _locate(document: str, quote: str) -> int | None:
    """Locate an opening anchor, allowing the reference's prefix fallback."""
    normalized, offsets = _normalized(document)
    query, _ = _normalized(quote)
    if len(query) < 12:
        return None
    position = normalized.find(query)
    if position < 0:
        position = normalized.find(query[:40])
    return offsets[position] if position >= 0 else None


def _reading(candidate: Mapping[str, Any], thesis: str | None = None) -> dict[str, Any]:
    """Translate the reference's JSON field names into the internal representation."""
    rows = candidate.get("mouvements")
    if not isinstance(rows, list):
        return dict(candidate)
    names = {
        "debut": "start_quote",
        "citation": "quote",
        "fait": "action",
        "these": "claim",
        "raisons": "reasons",
        "non_dit": "unstated",
        "sert": "supports",
        "repond_a": "responds_to",
    }
    mapped = []
    for row in rows:
        if not isinstance(row, dict):
            mapped.append(row)
            continue
        converted = {names.get(key, key): value for key, value in row.items()}
        if converted.get("claim") is None:
            converted["claim"] = ""
        mapped.append(converted)
    return {
        "thesis": candidate.get("these_d_ensemble") or thesis,
        "movements": mapped,
        "opening": candidate.get("ouverture"),
        "closing": candidate.get("cloture"),
    }


ROLES = frozenset(
    {
        "these_centrale",
        "pilier",
        "recit",
        "concession",
        "reponse_adversaire",
        "accusation",
        "exhortation",
        "autre",
    }
)


class InvalidMap(ValueError):
    """The proposed map cannot be anchored safely in the document."""


@dataclass(frozen=True)
class Movement:
    start: int
    end: int
    quote: str
    action: str
    claim: str
    reasons: tuple[str, ...]
    role: str = "autre"
    supports: int | None = None
    unstated: str | None = None
    responds_to: str | None = None
    start_quote: str = ""
    quote_at: int | None = None


@dataclass(frozen=True)
class ArgumentMap:
    thesis: str
    movements: tuple[Movement, ...]
    document_length: int
    opening: str | None = None
    closing: str | None = None


def produce_map(
    document: str, reader: Callable[[str], Mapping[str, Any]]
) -> ArgumentMap:
    """Read the entire document once; reject unanchored or unordered movements."""
    if not document.strip():
        raise InvalidMap("empty document")
    require_document_size(document)
    raw_text = document
    prompt = DOCUMENT_PROMPT.format(doc=raw_text)
    require_prompt_size(prompt)
    initial = verify_map(document, _reading(reader(prompt)))
    expanded: list[Movement] = []
    references: list[tuple[str, int | None]] = []
    original_positions: dict[int, int] = {}
    for original_index, movement in enumerate(initial.movements, 1):
        original_positions[original_index] = len(expanded) + 1
        if (movement.end - movement.start) / len(document) <= 0.15:
            expanded.append(movement)
            references.append(("original", movement.supports))
            continue
        current_chunk = document[movement.start : movement.end]
        lo, hi = (3, 8) if len(current_chunk) < 12000 else (4, 12)
        window_prompt = WINDOW_PROMPT.format(
            win=current_chunk, these=initial.thesis, lo=lo, hi=hi
        )
        require_prompt_size(window_prompt)
        refined = verify_map(
            current_chunk, _reading(reader(window_prompt), initial.thesis)
        )
        if len(refined.movements) < 2:
            raise InvalidMap("wide movement reread returned fewer than two movements")
        base = len(expanded)
        for item in refined.movements:
            expanded.append(
                replace(
                    item,
                    start=item.start + movement.start,
                    end=item.end + movement.start,
                    quote_at=(
                        item.quote_at + movement.start
                        if item.quote_at is not None
                        else None
                    ),
                )
            )
            references.append(
                ("local", base + item.supports)
                if item.supports is not None
                else ("original", movement.supports)
            )
    resolved = [
        replace(
            item,
            supports=(
                (value if kind == "local" else original_positions.get(value))
                if value is not None
                else None
            ),
        )
        for item, (kind, value) in zip(expanded, references)
    ]
    return replace(initial, movements=tuple(resolved))


def verify_map(document: str, candidate: Mapping[str, Any]) -> ArgumentMap:
    """Locate normalized anchors and require ordered, contiguous movement spans."""
    thesis = candidate.get("thesis")
    rows = candidate.get("movements")
    if (
        not isinstance(thesis, str)
        or not thesis.strip()
        or not isinstance(rows, list)
        or not rows
    ):
        raise InvalidMap("missing thesis or movements")
    starts: list[int] = []
    for row in rows:
        if not isinstance(row, dict):
            raise InvalidMap("invalid movement")
        anchor = row.get("start_quote")
        position = _locate(document, anchor) if isinstance(anchor, str) else None
        if position is None:
            raise InvalidMap("opening anchor is absent")
        starts.append(position)
    if starts != sorted(set(starts)):
        raise InvalidMap("opening anchors are not strictly ordered")
    if document[: starts[0]].strip():
        raise InvalidMap("first movement does not cover document opening")
    starts[0] = 0
    movements: list[Movement] = []
    for index, row in enumerate(rows):
        start = starts[index]
        end = starts[index + 1] if index + 1 < len(starts) else len(document)
        quote, action, claim, reasons = (
            row.get(k) for k in ("quote", "action", "claim", "reasons")
        )
        if (
            not isinstance(quote, str)
            or not quote.strip()
            or _locate_full(document[start:end], quote) is None
        ):
            raise InvalidMap("supporting quote is absent from movement")
        if (
            not isinstance(action, str)
            or not action.strip()
            or not isinstance(claim, str)
        ):
            raise InvalidMap("invalid movement description")
        if not isinstance(reasons, list) or any(
            not isinstance(r, str) or not r.strip() for r in reasons
        ):
            raise InvalidMap("invalid reasons")
        role, supports = row.get("role", "autre"), row.get("supports")
        if (
            not isinstance(role, str)
            or role not in ROLES
            or (
                supports is not None
                and (type(supports) is not int or not 1 <= supports <= len(rows))
            )
        ):
            raise InvalidMap("invalid movement role or link")
        unstated, responds_to = row.get("unstated"), row.get("responds_to")
        if any(
            value is not None and not isinstance(value, str)
            for value in (unstated, responds_to)
        ):
            raise InvalidMap("invalid implicit assumption or opposing position")
        movements.append(
            Movement(
                start,
                end,
                quote,
                action,
                claim,
                tuple(reasons),
                role,
                supports,
                unstated,
                responds_to,
                row["start_quote"],
                _locate(document, quote),
            )
        )
    opening, closing = candidate.get("opening"), candidate.get("closing")
    if any(v is not None and not isinstance(v, str) for v in (opening, closing)):
        raise InvalidMap("invalid opening or closing")
    return ArgumentMap(
        thesis.strip(), tuple(movements), len(document), opening, closing
    )


def map_record(argument_map: ArgumentMap, document: str) -> dict[str, Any]:
    """Produce a JSON-compatible private record bound to its document."""
    return {
        "document_sha256": hashlib.sha256(document.encode("utf-8")).hexdigest(),
        "map": asdict(argument_map),
    }


def restore_map(document: str, record: Mapping[str, Any]) -> ArgumentMap:
    """Validate a serialized map again before rendering it."""
    if (
        record.get("document_sha256")
        != hashlib.sha256(document.encode("utf-8")).hexdigest()
    ):
        raise InvalidMap("saved map does not match document")
    payload = record.get("map")
    if not isinstance(payload, dict) or payload.get("document_length") != len(document):
        raise InvalidMap("invalid saved map")
    thesis, rows = payload.get("thesis"), payload.get("movements")
    if (
        not isinstance(thesis, str)
        or not thesis.strip()
        or not isinstance(rows, list)
        or not rows
    ):
        raise InvalidMap("invalid saved map")
    movements: list[Movement] = []
    previous_end = 0
    for row in rows:
        if not isinstance(row, dict):
            raise InvalidMap("invalid saved movement")
        start, end = row.get("start"), row.get("end")
        quote, action, claim, reasons = (
            row.get(k) for k in ("quote", "action", "claim", "reasons")
        )
        if (
            type(start) is not int
            or type(end) is not int
            or start != previous_end
            or not start < end <= len(document)
        ):
            raise InvalidMap("invalid saved movement bounds")
        if (
            not isinstance(quote, str)
            or not quote.strip()
            or _locate_full(document[start:end], quote) is None
            or not isinstance(action, str)
            or not action.strip()
            or not isinstance(claim, str)
            or not isinstance(reasons, list)
            or any(not isinstance(r, str) or not r.strip() for r in reasons)
        ):
            raise InvalidMap("invalid saved movement content")
        role, supports = row.get("role"), row.get("supports")
        if (
            not isinstance(role, str)
            or role not in ROLES
            or (
                supports is not None
                and (type(supports) is not int or not 1 <= supports <= len(rows))
            )
        ):
            raise InvalidMap("invalid saved role or link")
        unstated, responds_to = row.get("unstated"), row.get("responds_to")
        start_quote = row.get("start_quote", "")
        quote_at = row.get("quote_at")
        if quote_at is not None and (
            type(quote_at) is not int or not 0 <= quote_at < len(document)
        ):
            raise InvalidMap("invalid saved quotation location")
        if not isinstance(start_quote, str) or any(
            value is not None and not isinstance(value, str)
            for value in (unstated, responds_to)
        ):
            raise InvalidMap("invalid saved implicit assumption or opposing position")
        movements.append(
            Movement(
                start,
                end,
                quote,
                action,
                claim,
                tuple(reasons),
                role,
                supports,
                unstated,
                responds_to,
                start_quote,
                quote_at,
            )
        )
        previous_end = end
    if previous_end != len(document):
        raise InvalidMap("incomplete saved movement bounds")
    opening, closing = payload.get("opening"), payload.get("closing")
    if any(v is not None and not isinstance(v, str) for v in (opening, closing)):
        raise InvalidMap("invalid saved opening or closing")
    return ArgumentMap(thesis, tuple(movements), len(document), opening, closing)


def render_map(
    argument_map: ArgumentMap,
    placement: Mapping[str, Any] | None = None,
    budget: int | None = None,
) -> str:
    """Render the checked interpretation without claiming semantic verification."""
    from .map_findings import finding_candidates

    movements = argument_map.movements
    narrative = {"recit", "autre"}
    role_order = (
        "these_centrale",
        "pilier",
        "exhortation",
        "accusation",
        "reponse_adversaire",
        "concession",
        "recit",
        "autre",
    )
    indices = sorted(
        range(len(movements)), key=lambda i: (role_order.index(movements[i].role), i)
    )
    # Candidates are atomic budget units, in the reference's priority order.
    candidates: list[tuple[int, str, str]] = []
    finding_ids: dict[int, int] = {}
    details: list[dict[str, Any]] = (
        finding_candidates(placement)
        if placement is not None
        else [
            {"fallacies": [], "review": [], "types": "", "objection": "", "quality": ""}
            for _ in movements
        ]
    )
    argumentative = [i for i in indices if movements[i].role not in narrative]
    narrative_indices = [i for i in indices if movements[i].role in narrative]
    for i in argumentative:
        candidates.append((i, "action", movements[i].action))
        if details[i]["fallacies"]:
            if "fallacy_indices" in details[i]:
                finding_ids[len(candidates)] = details[i]["fallacy_indices"][0]
            candidates.append((i, "finding", details[i]["fallacies"][0][1]))
    for i in indices:
        if movements[i].responds_to:
            candidates.append(
                (
                    i,
                    "response",
                    f"Position à laquelle le texte répond : {movements[i].responds_to}",
                )
            )
    narrative_top = sorted(
        (details[i]["fallacies"][0][0], i)
        for i in narrative_indices
        if details[i]["fallacies"]
    )
    for _, i in narrative_top:
        if "fallacy_indices" in details[i]:
            finding_ids[len(candidates)] = details[i]["fallacy_indices"][0]
        candidates.append((i, "finding", details[i]["fallacies"][0][1]))
    for i in indices:
        for detail in details[i]["review"]:
            candidates.append((i, "review", detail))
    for i in narrative_indices:
        candidates.append((i, "action", movements[i].action))
    for kind in ("types", "claim", "objection", "unstated"):
        for i in indices:
            m = movements[i]
            text = {
                "types": details[i]["types"],
                "claim": (
                    f"Ce que le passage soutient : {m.claim}" if m.claim.strip() else ""
                ),
                "objection": details[i]["objection"],
                "unstated": (
                    f"Hypothèse implicite proposée : {m.unstated}" if m.unstated else ""
                ),
            }[kind]
            if text:
                candidates.append((i, kind, text))
    additional = sorted(
        (score, i, rank, text)
        for i in range(len(movements))
        for rank, (score, text) in enumerate(details[i]["fallacies"])
        if rank >= 1
    )
    for _, i, rank, text in additional:
        if "fallacy_indices" in details[i]:
            finding_ids[len(candidates)] = details[i]["fallacy_indices"][rank]
        candidates.append((i, "finding", text))
    for i in indices:
        candidates.append((i, "quote", f"Passage : « {movements[i].quote} »"))
    for i in indices:
        if movements[i].reasons:
            candidates.append(
                (i, "reason", "Raisons données : " + "; ".join(movements[i].reasons))
            )
    for i in indices:
        if details[i]["quality"]:
            candidates.append((i, "quality", details[i]["quality"]))

    def compose(chosen: set[int], collapse: bool) -> str:
        lines = ["## Carte de l'argumentation", "", argument_map.thesis, ""]
        wide = sum(
            (m.end - m.start) / argument_map.document_length > 0.15 for m in movements
        )
        if wide:
            lines.extend(
                [
                    f"_Limite : {wide} passage(s) représentent encore chacun plus de 15 % du document ; leur détail peut manquer._",
                    "",
                ]
            )
        touched = {candidates[j][0] for j in chosen}
        i = 0
        while i < len(movements):
            m = movements[i]
            end = i
            if (
                collapse
                and m.role in narrative
                and i not in touched
                and m.supports is None
            ):
                while (
                    end + 1 < len(movements)
                    and movements[end + 1].role in narrative
                    and end + 1 not in touched
                    and movements[end + 1].supports is None
                ):
                    end += 1
            if end > i:
                lines.append(
                    f"{i + 1} à {end + 1}. Mouvements de récit ou de transition regroupés."
                )
            else:
                lines.append(
                    f"{i + 1}. Mouvement — rôle proposé : {m.role.replace('_', ' ')}"
                )
                if m.supports is not None:
                    lines.append(f"   - Contribue au mouvement {m.supports}.")
                for j, (index, kind, text) in enumerate(candidates):
                    if index == i and j in chosen:
                        if kind == "types" and "type_entries" in details[i]:
                            detailed = {
                                finding_ids[n]
                                for n in chosen
                                if n in finding_ids and candidates[n][0] == i
                            }
                            remaining = [
                                entry
                                for n, entry in enumerate(details[i]["type_entries"])
                                if entry and n not in detailed
                            ]
                            text = (
                                "Types enregistrés : " + "; ".join(remaining)
                                if remaining
                                else ""
                            )
                        if text:
                            lines.append(f"   - {text}")
            if placement is not None:
                groups = placement["groups"][i : end + 1]
                counts = {
                    kind: sum(len(g[kind]) for g in groups)
                    for kind in ("units", "fallacies", "counters", "quality", "review")
                }
                lines.append(
                    f"   - Enregistrés ici : {counts['units']} passage(s), {counts['fallacies']} détection(s), {counts['counters']} objection(s), {counts['quality']} évaluation(s) de qualité, {counts['review']} élément(s) de revue."
                )
                examined = placement["examined"]
                if examined is not None:
                    lines.append(
                        f"   - Passages examinés pour les sophismes : {sum(examined[i:end + 1])}."
                    )
                lines.append(
                    "   - Les nombres incluent les constats non détaillés et ne valent pas approbation du passage."
                )
            i = end + 1
        if placement is not None:
            lines.append(
                "\nConstats ou passages non situés : "
                + ", ".join(
                    f"{kind}={len(items)}"
                    for kind, items in placement["unplaced"].items()
                )
                + "."
            )
        return "\n".join(lines)

    def greedy(collapse: bool, order: list[int]) -> set[int]:
        chosen: set[int] = set()
        for j in order:
            trial = chosen | {j}
            if budget is None or len(compose(trial, collapse)) <= budget:
                chosen = trial
        return chosen

    order = list(range(len(candidates)))
    selected = greedy(False, order)
    collapse = any(
        kind == "action" and movements[i].role not in narrative and j not in selected
        for j, (i, kind, _) in enumerate(candidates)
    )
    if collapse:
        order.sort(key=lambda j: movements[candidates[j][0]].role in narrative)
        selected = greedy(True, order)
    result = compose(selected, collapse)
    if budget is not None and len(result) > budget:
        result += "\n_La carte minimale dépasse le budget de longueur des actes._"
    return result
