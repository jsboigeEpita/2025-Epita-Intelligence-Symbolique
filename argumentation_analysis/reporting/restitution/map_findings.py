"""Place recorded findings on map movements without inventing their evidence.

Only exact, unambiguous source locations are used. Unplaceable records remain
counted separately; a movement without a finding is not thereby approved.
"""

import re
from typing import Any, Mapping

from argumentation_analysis.core.fallacy_attribution import (
    confidence_of,
    detector_confidence_note,
)

from .argument_map import ArgumentMap


def place_findings(
    state: Mapping[str, Any], document: str, argument_map: ArgumentMap
) -> dict[str, Any]:
    groups: list[dict[str, list[Any]]] = [
        {kind: [] for kind in ("units", "fallacies", "counters", "quality", "review")}
        for _ in argument_map.movements
    ]
    lost: dict[str, list[Any]] = {
        kind: [] for kind in ("units", "fallacies", "counters", "quality", "review")
    }
    provenance = state.get("argument_provenance")
    if provenance is None:
        provenance = {}
    if not isinstance(provenance, dict):
        raise ValueError("invalid argument provenance")

    def movement_at(offset: int, quote: str) -> int | None:
        if offset < 0 or not quote or document[offset : offset + len(quote)] != quote:
            return None
        middle = offset + len(quote) // 2
        return next(
            (
                i
                for i, movement in enumerate(argument_map.movements)
                if movement.start <= middle < movement.end
            ),
            None,
        )

    def unique_quote(quote: Any) -> int | None:
        if not isinstance(quote, str) or not quote or document.count(quote) != 1:
            return None
        return movement_at(document.index(quote), quote)

    def unit_of(unit: Any) -> int | None:
        if not isinstance(unit, str):
            return None
        record = provenance.get(unit)
        if not isinstance(record, dict):
            return None
        offset, quote = record.get("offset"), record.get("source_quote")
        if type(offset) is not int or not isinstance(quote, str):
            return None
        return movement_at(offset, quote)

    def add(kind: str, item: Any, index: int | None) -> None:
        (lost[kind] if index is None else groups[index][kind]).append(item)

    for unit in provenance:
        add("units", unit, unit_of(unit))
    coverage = state.get("analysis_coverage") or {}
    per_unit = (
        coverage.get("fallacy_per_argument") if isinstance(coverage, dict) else None
    )
    examined = per_unit.get("unit_ids") if isinstance(per_unit, dict) else None
    examined_set = (
        set(examined)
        if isinstance(examined, list) and all(isinstance(x, str) for x in examined)
        else None
    )
    fallacies = state.get("identified_fallacies")
    if fallacies is None:
        fallacies = {}
    if not isinstance(fallacies, dict):
        raise ValueError("invalid fallacy records")
    if isinstance(fallacies, dict):
        for item_id, item in fallacies.items():
            preserved = {"id": item_id, "record": item}
            if not isinstance(item, dict):
                add("fallacies", preserved, None)
                continue
            votes: dict[int, int] = {}
            for quote in re.findall(
                r'["“«]([^"”»]{12,300})["”»]', str(item.get("justification") or "")
            ):
                position = unique_quote(quote)
                if position is not None:
                    votes[position] = votes.get(position, 0) + 1
            index = min(votes, key=lambda x: (-votes[x], x)) if votes else None
            if index is None:
                index = unit_of(item.get("target_argument_id"))
            if index is None:
                index = unique_quote(item.get("problematic_quote"))
            add("fallacies", preserved, index)
    counters = state.get("counter_arguments")
    if counters is None:
        counters = []
    if not isinstance(counters, list):
        raise ValueError("invalid counter-argument records")
    if isinstance(counters, list):
        for item in counters:
            if not isinstance(item, dict):
                add("counters", item, None)
                continue
            index = unique_quote(item.get("original_argument"))
            if index is None:
                index = unit_of(item.get("target_arg_id"))
            add("counters", item, index)
    quality = state.get("argument_quality_scores")
    if quality is None:
        quality = {}
    if not isinstance(quality, dict):
        raise ValueError("invalid quality records")
    if isinstance(quality, dict):
        for unit, item in quality.items():
            add("quality", {"unit": unit, "record": item}, unit_of(unit))
    review = state.get("coverage_review")
    if review is None:
        review = {}
    if not isinstance(review, dict):
        raise ValueError("invalid coverage review")
    review_items = review.get("items")
    if review_items is not None and not isinstance(review_items, list):
        raise ValueError("invalid coverage review items")
    if isinstance(review_items, list):
        for item in review_items:
            index = None
            if (
                isinstance(item, dict)
                and type(item.get("offset")) is int
                and isinstance(item.get("quote"), str)
            ):
                index = movement_at(item["offset"], item["quote"])
            add("review", item, index)
    return {
        "groups": groups,
        "unplaced": lost,
        "examined": (
            [sum(unit in examined_set for unit in group["units"]) for group in groups]
            if examined_set is not None
            else None
        ),
    }


def finding_candidates(placement: Mapping[str, Any]) -> list[tuple[int, str]]:
    """Prioritised, verbatim recorded details; unmeasured detections stay counted."""
    fallacies: list[tuple[float, int, str]] = []
    others: list[tuple[int, str]] = []
    for index, group in enumerate(placement["groups"]):
        for wrapped in group["fallacies"]:
            record = wrapped["record"]
            if not isinstance(record, dict):
                continue
            confidence = confidence_of(record)
            justification = record.get("justification")
            if (
                confidence is None
                or confidence < 0.5
                or not isinstance(justification, str)
                or not justification.strip()
            ):
                continue
            attribution = str(record.get("move_author") or "non précisé")
            note = detector_confidence_note(confidence)
            label = str(record.get("type") or "type non renseigné")
            family = str(record.get("family") or "famille non renseignée")
            detail = f"Détection enregistrée — {label} ({family} ; {note} ; auteur : {attribution}) : {justification}"
            fallacies.append((-confidence, index, detail))
        for record in group["counters"]:
            if not isinstance(record, dict):
                continue
            validation = record.get("validation")
            content = record.get("counter_content")
            if (
                isinstance(validation, dict)
                and validation.get("is_valid_attack") is True
                and isinstance(content, str)
                and content.strip()
            ):
                others.append(
                    (
                        index,
                        f"Objection de l'analyse, déclarée recevable par son évaluateur : {content}",
                    )
                )
        for item in group["review"]:
            if not isinstance(item, dict):
                continue
            routed = item.get("routed")
            finding = routed.get("finding") if isinstance(routed, dict) else None
            message = finding.get("message") if isinstance(finding, dict) else None
            if (
                isinstance(routed, dict)
                and routed.get("status") == "answered"
                and isinstance(message, str)
                and message.strip()
            ):
                formula = finding.get("formula") if isinstance(finding, dict) else None
                suffix = (
                    f" — formule : `{formula}`"
                    if isinstance(formula, str) and formula
                    else ""
                )
                others.append(
                    (
                        index,
                        f"Réponse enregistrée de la revue de couverture : {message}{suffix}",
                    )
                )
        for item in group["quality"]:
            record = item.get("record") if isinstance(item, dict) else None
            score = record.get("overall") if isinstance(record, dict) else None
            if isinstance(score, (int, float)) and not isinstance(score, bool):
                others.append((index, f"Note de qualité enregistrée : {score}."))
    return [(index, text) for _, index, text in sorted(fallacies)] + others
