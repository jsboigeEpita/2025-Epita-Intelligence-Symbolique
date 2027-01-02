"""Reader-facing inventory of recorded fallacies, without model calls."""

import html
import re
from typing import Any

from .reference_map import (
    REASON_CAP,
    UNPLACED,
    Candidate,
    Record,
    conf_key,
    head_sentences,
    one_line,
    reader_fallacy_reason,
    review_fallacies,
    whose_move,
)

_INTERNAL_ID = re.compile(r"\b(?:arg|reading|warned)_\w+\b", re.IGNORECASE)


def _reader_text(value: Any) -> str:
    text = _INTERNAL_ID.sub("un passage", one_line(value))
    return html.escape(text, quote=False)


def render_fallacy_annex(
    state: Record,
    movements: list[Record],
    unplaced: Record,
    selected: set[Candidate],
) -> str:
    """List each recorded finding once, referring to details actually on the map.

    Quotes are displayed only when the complete string occurs in the document;
    unknown positions are not inferred from the finding's language.
    """
    findings = state.get("identified_fallacies") or {}
    findings = findings if isinstance(findings, dict) else {}
    review = state.get("coverage_review") or {}
    review = review if isinstance(review, dict) else {}
    review_items = review.get("items") or []
    review_items = review_items if isinstance(review_items, list) else []
    records: list[tuple[Any, Any, Any]] = [
        (fid, finding, None) for fid, finding in findings.items()
    ]
    for item in review_items:
        if isinstance(item, dict):
            records.extend((None, finding, item) for finding in review_fallacies(item))
    if not records:
        return ""
    doc = state.get("raw_text")
    doc = doc if isinstance(doc, str) else ""
    provenance = state.get("argument_provenance") or {}
    provenance = provenance if isinstance(provenance, dict) else {}
    coverage = state.get("analysis_coverage") or {}
    coverage = coverage if isinstance(coverage, dict) else {}
    per_argument = coverage.get("fallacy_per_argument") or {}
    per_argument = per_argument if isinstance(per_argument, dict) else {}
    outcomes = per_argument.get("per_unit_outcomes") or {}
    outcomes = outcomes if isinstance(outcomes, dict) else {}

    # IDs identify placed records even if two records have identical contents.
    placements: dict[Any, tuple[int, bool]] = {}
    for index, movement_record in enumerate(movements):
        for rank, finding in enumerate(
            sorted(movement_record["fallacies"], key=conf_key)
        ):
            if "id" in finding:
                placements[finding["id"]] = (index, ("fal", index, rank) in selected)
    unplaced_shown = {
        id(finding)
        for rank, finding in enumerate(
            sorted(unplaced.get("fallacy") or [], key=conf_key)
        )
        if (UNPLACED, 0, rank) in selected
    }

    grouped: dict[tuple[int, str, int, int], list[str]] = {}
    for sequence, (fid, finding, review_item) in enumerate(records):
        if not isinstance(finding, dict):
            continue
        placement = placements.get(fid) if review_item is None else None
        movement = placement[0] if placement else -1
        detailed = placement[1] if placement else id(finding) in unplaced_shown
        target_id = finding.get("target_argument_id")
        target = provenance.get(target_id) if isinstance(target_id, str) else None
        target = target if isinstance(target, dict) else {}
        position, passage = -1, ""
        review_quote = review_item.get("quote") if review_item else None
        for candidate in (
            review_quote,
            finding.get("problematic_quote"),
            target.get("source_quote"),
        ):
            if not isinstance(candidate, str) or not candidate.strip():
                continue
            offset = review_item.get("offset") if review_item else target.get("offset")
            source = review_quote if review_item else target.get("source_quote")
            at = -1
            if (
                isinstance(offset, int)
                and not isinstance(offset, bool)
                and offset >= 0
                and isinstance(source, str)
                and source
                and doc.startswith(source, offset)
            ):
                local = source.find(candidate)
                if local >= 0 and local == source.rfind(candidate):
                    at = offset + local
            if at < 0:
                first = doc.find(candidate)
                if first >= 0 and first == doc.rfind(candidate):
                    at = first
            if at >= 0:
                position, passage = at, candidate
                break
        if review_item is not None:
            offset = review_item.get("offset")
            if isinstance(offset, int) and not isinstance(offset, bool):
                midpoint = offset + len(str(review_quote or "")) // 2
                possible = []
                last_start = -1
                for i, record in enumerate(movements):
                    start = record.get("start")
                    if (
                        isinstance(start, int)
                        and not isinstance(start, bool)
                        and start > last_start
                    ):
                        last_start = start
                        if start <= midpoint:
                            possible.append(i)
                if possible:
                    index = possible[-1]
                    matches = [
                        rank
                        for rank, record in enumerate(
                            sorted(movements[index]["fallacies"], key=conf_key)
                        )
                        if "id" not in record and record == finding
                    ]
                    if len(matches) == 1:
                        movement = index
                        detailed = ("fal", index, matches[0]) in selected
        where = (
            f"mouvement {movement + 1}" if movement >= 0 else "emplacement non établi"
        )
        name = _reader_text(finding.get("type")) or "type non renseigné"
        author = _reader_text(whose_move(finding))
        label = f"- **{name}**" + (f" ({author})" if author else "")
        reason = _reader_text(
            head_sentences(
                reader_fallacy_reason(finding.get("justification")), REASON_CAP
            )
        )
        if detailed and reason:
            label += (
                f" — raison présentée dans la carte (classement de la carte : {where})."
            )
        else:
            label += f" — {reason}" if reason else " — raison non enregistrée."
        verdict = outcomes.get(target_id) if isinstance(target_id, str) else None
        if isinstance(verdict, int) and not isinstance(verdict, bool) and verdict == 0:
            label += " Une autre lecture de ce passage n'a retenu aucun procédé."
        # The map may place a finding from a different cue than this quotation.
        # Label the quotation by its own position, not the map's inference.
        passage_movement = -1
        if position >= 0:
            last_start = -1
            for index, movement_record in enumerate(movements):
                start = movement_record.get("start")
                if (
                    isinstance(start, int)
                    and not isinstance(start, bool)
                    and start > last_start
                ):
                    last_start = start
                    if start <= position:
                        passage_movement = index
        elif movement >= 0:
            passage_movement = movement
        # Unknown passages must not be joined merely because both lack a quote.
        key = (position, passage, passage_movement, 0 if passage else sequence)
        grouped.setdefault(key, []).append(label)

    if not grouped:
        return ""
    lines = [
        "<details>",
        "<summary>Sophismes relevés, passage par passage</summary>",
        "",
    ]
    for (position, passage, movement, _), entries in sorted(
        grouped.items(), key=lambda item: (item[0][0] < 0, item[0][0], item[0][2])
    ):
        where = (
            f"Mouvement {movement + 1}" if movement >= 0 else "Emplacement non établi"
        )
        lines += [f"**{where}**", ""]
        if passage:
            lines += [f"> « {_reader_text(passage)} »", ""]
        else:
            lines += ["Passage exact non retrouvé ou emplacement ambigu.", ""]
        lines += entries + [""]
    lines.append("</details>")
    return "\n".join(lines) + "\n"
