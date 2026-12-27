"""Experimental document-argument map, built once and checked before rendering.

A checked quotation is evidence of location, not proof of the interpretation.
This module performs no network or disk access: the caller supplies the reader.
"""

import hashlib
from dataclasses import asdict, dataclass, replace
from typing import Any, Callable, Mapping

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


@dataclass(frozen=True)
class ArgumentMap:
    thesis: str
    movements: tuple[Movement, ...]
    document_length: int


def produce_map(
    document: str, reader: Callable[[str], Mapping[str, Any]]
) -> ArgumentMap:
    """Read the entire document once; reject unanchored or unordered movements."""
    if not document.strip():
        raise InvalidMap("empty document")
    prompt = (
        "Read the whole document and map its argumentative movements in order. "
        "Describe what each passage does without judging it. Include the document's "
        "overall thesis. Return JSON with thesis and movements; each movement has "
        "start_quote (exact opening words), quote (exact supporting sentence), "
        "action, claim (empty if none), reasons (a list), role (one of "
        "these_centrale, pilier, recit, concession, reponse_adversaire, accusation, "
        "exhortation, autre), supports (one-based movement number or null), "
        "unstated (an implicit assumption or null), and responds_to (the opposing "
        "position answered or null).\nDOCUMENT:\n" + document
    )
    initial = verify_map(document, reader(prompt))
    expanded: list[Movement] = []
    references: list[tuple[str, int | None]] = []
    original_positions: dict[int, int] = {}
    for original_index, movement in enumerate(initial.movements, 1):
        original_positions[original_index] = len(expanded) + 1
        if (movement.end - movement.start) / len(document) <= 0.15:
            expanded.append(movement)
            references.append(("original", movement.supports))
            continue
        window = document[movement.start : movement.end]
        window_prompt = (
            "Map this excerpt of a longer document, in order, without judging. "
            "The overall thesis is: " + initial.thesis + ". Return JSON with thesis "
            "and at least two movements, each with start_quote, quote, action, "
            "claim, reasons, role and supports (one-based movement number in this "
            "excerpt or null), unstated and responds_to (string or null); "
            "quotations must be exact within the excerpt.\n"
            "EXCERPT:\n" + window
        )
        refined = verify_map(window, reader(window_prompt))
        if len(refined.movements) < 2:
            raise InvalidMap("wide movement reread returned fewer than two movements")
        base = len(expanded)
        for item in refined.movements:
            expanded.append(
                replace(
                    item,
                    start=item.start + movement.start,
                    end=item.end + movement.start,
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
    """Verify exact, unique anchors and quotes inside their movement's span."""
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
        if (
            not isinstance(anchor, str)
            or not anchor.strip()
            or document.count(anchor) != 1
        ):
            raise InvalidMap("opening anchor is absent or ambiguous")
        starts.append(document.index(anchor))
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
            or quote not in document[start:end]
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
            )
        )
    return ArgumentMap(thesis.strip(), tuple(movements), len(document))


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
            or quote not in document[start:end]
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
        if any(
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
            )
        )
        previous_end = end
    if previous_end != len(document):
        raise InvalidMap("incomplete saved movement bounds")
    return ArgumentMap(thesis, tuple(movements), len(document))


def render_map(
    argument_map: ArgumentMap,
    placement: Mapping[str, Any] | None = None,
    budget: int | None = None,
) -> str:
    """Render the checked interpretation without claiming semantic verification."""
    lines = ["## Carte de l'argumentation", "", argument_map.thesis, ""]
    wide = sum(
        (movement.end - movement.start) / argument_map.document_length > 0.15
        for movement in argument_map.movements
    )
    if wide:
        lines.extend(
            [
                f"_Limite : {wide} passage(s) représentent encore chacun plus de 15 % du document ; leur détail peut manquer._",
                "",
            ]
        )
    slots: list[int] = []
    for number, movement in enumerate(argument_map.movements, 1):
        lines.append(f"{number}. {movement.action}")
        if movement.role != "autre":
            lines.append(f"   - Rôle proposé : {movement.role.replace('_', ' ')}")
        if movement.supports is not None:
            lines.append(f"   - Contribue au mouvement {movement.supports}.")
        if movement.unstated:
            lines.append(f"   - Hypothèse implicite proposée : {movement.unstated}")
        if movement.responds_to:
            lines.append(
                f"   - Position à laquelle le texte répond : {movement.responds_to}"
            )
        if movement.claim.strip():
            lines.append(f"   - Ce que le passage soutient : {movement.claim}")
        for reason in movement.reasons:
            lines.append(f"   - Raison donnée : {reason}")
        lines.append(f"   - Passage : « {movement.quote} »")
        if placement is not None:
            group = placement["groups"][number - 1]
            examined = placement["examined"]
            lines.append(
                f"   - Enregistrés ici : {len(group['units'])} passage(s), {len(group['fallacies'])} détection(s), {len(group['counters'])} objection(s), {len(group['quality'])} évaluation(s) de qualité, {len(group['review'])} élément(s) de revue."
            )
            if examined is not None:
                lines.append(
                    f"   - Passages examinés pour les sophismes : {examined[number - 1]}."
                )
            lines.append(
                "   - Les nombres incluent les constats non détaillés et ne valent pas approbation du passage."
            )
        slots.append(len(lines))
    if placement is not None:
        lost = placement["unplaced"]
        lines.append(
            "\nConstats ou passages non situés : "
            + ", ".join(f"{kind}={len(items)}" for kind, items in lost.items())
            + "."
        )
    if placement is not None:
        from .map_findings import finding_candidates

        candidates = finding_candidates(placement)
        chosen: dict[int, list[str]] = {}
        length = len("\n".join(lines))
        for index, detail in candidates:
            addition = "   - " + detail
            if budget is None or length + 1 + len(addition) <= budget:
                chosen.setdefault(index, []).append(addition)
                length += 1 + len(addition)
        for index in sorted(chosen, reverse=True):
            lines[slots[index] : slots[index]] = chosen[index]
        if budget is not None and len("\n".join(lines)) > budget:
            lines.append("_La carte minimale dépasse le budget de longueur des actes._")
    return "\n".join(lines)
