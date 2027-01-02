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
    if not isinstance(findings, dict) or not findings:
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
    for sequence, (fid, finding) in enumerate(findings.items()):
        if not isinstance(finding, dict):
            continue
        placement = placements.get(fid)
        movement = placement[0] if placement else -1
        detailed = placement[1] if placement else id(finding) in unplaced_shown
        target = provenance.get(finding.get("target_argument_id"))
        target = target if isinstance(target, dict) else {}
        position, passage = -1, ""
        for candidate in (finding.get("problematic_quote"), target.get("source_quote")):
            if not isinstance(candidate, str) or not candidate.strip():
                continue
            at = doc.find(candidate)
            if at >= 0:
                position, passage = at, candidate
                break
        where = (
            f"mouvement {movement + 1}" if movement >= 0 else "emplacement non établi"
        )
        name = _reader_text(finding.get("type")) or "type non renseigné"
        author = _reader_text(whose_move(finding))
        label = f"- **{name}**" + (f" ({author})" if author else "")
        if detailed:
            label += f" — raison présentée dans la carte ({where})."
        else:
            reason = _reader_text(
                head_sentences(
                    reader_fallacy_reason(finding.get("justification")), REASON_CAP
                )
            )
            label += f" — {reason}" if reason else " — raison non enregistrée."
        verdict = outcomes.get(finding.get("target_argument_id"))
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
            lines += ["Passage exact non retrouvé dans le texte.", ""]
        lines += entries + [""]
    lines.append("</details>")
    return "\n".join(lines) + "\n"
