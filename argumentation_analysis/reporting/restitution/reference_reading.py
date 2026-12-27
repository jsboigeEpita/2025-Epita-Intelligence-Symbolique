"""Read and retain the reference's movement records without inventing locations."""

from typing import Any, Callable, Mapping

from .map_locations import _locate, _normalized
from .map_prompts import (
    DOCUMENT_PROMPT,
    WINDOW_PROMPT,
    require_document_size,
    require_prompt_size,
)


def _reference_fields(
    candidate: Mapping[str, Any], thesis: Any = None
) -> dict[str, Any]:
    """Accept the French reference schema; retain the old internal schema on replay."""
    if not isinstance(candidate, dict):
        raise ValueError("reference reader returned a non-object")
    if "mouvements" in candidate:
        return dict(candidate)
    names = {
        "start_quote": "debut",
        "quote": "citation",
        "action": "fait",
        "claim": "these",
        "reasons": "raisons",
        "unstated": "non_dit",
        "supports": "sert",
        "responds_to": "repond_a",
    }
    rows = candidate.get("movements")
    return {
        "these_d_ensemble": candidate.get("thesis") or thesis,
        "mouvements": (
            [
                (
                    {names.get(k, k): v for k, v in row.items()}
                    if isinstance(row, dict)
                    else row
                )
                for row in rows
            ]
            if isinstance(rows, list)
            else rows
        ),
    }


def _read(
    reader: Callable[[str], Mapping[str, Any]],
    prompt: str,
    thesis: Any = None,
    minimum: int = 1,
) -> dict[str, Any]:
    require_prompt_size(prompt)
    for _ in range(2):
        try:
            candidate = _reference_fields(reader(prompt), thesis)
            rows = candidate.get("mouvements")
            if (
                isinstance(rows, list)
                and len(rows) >= minimum
                and all(isinstance(row, dict) for row in rows)
            ):
                return candidate
        except Exception:
            pass
    raise ValueError("reference reader returned no usable movements after two attempts")


def _locate_window(document: str, quote: str, lo: int, hi: int) -> int | None:
    normalized, offsets = _normalized(document)
    query, _ = _normalized(quote)
    if len(query) < 12:
        return None
    for probe in (query, query[:40]):
        position = normalized.find(probe)
        while position >= 0:
            if lo <= offsets[position] < hi:
                return offsets[position]
            position = normalized.find(probe, position + 1)
    return None


def read_reference(
    document: str, reader: Callable[[str], Mapping[str, Any]]
) -> dict[str, Any]:
    """Read whole text once and re-read each >15% located window once.

    As in the measured reader, a missing or repeated anchor is recorded, not
    invented or rejected. No network or filesystem operations occur here.
    """
    if not isinstance(document, str) or not document.strip():
        raise ValueError("a non-empty document is required")
    require_document_size(document)
    raw_text = document
    reading = _read(reader, DOCUMENT_PROMPT.format(doc=raw_text))
    for row in reading["mouvements"]:
        row["start"] = _locate(document, str(row.get("debut") or ""))
        row["quote_at"] = _locate(document, str(row.get("citation") or ""))
    movements = reading["mouvements"]
    located = [
        (i, m["start"]) for i, m in enumerate(movements) if m["start"] is not None
    ]
    windows = [
        (i, a, nxt[1])
        for (i, a), nxt in zip(located, located[1:] + [(None, len(document))])
        if (nxt[1] - a) / len(document) > 0.15
    ]
    if not windows:
        meta = reading.get("_meta")
        if not isinstance(meta, dict):
            meta = {}
        reading["_meta"] = dict(meta, windows=[], windows_read=0, windows_failed=0)
        return reading
    replacements = {}
    for i, a, b in windows:
        current_chunk = document[a:b]
        lo, hi = (3, 8) if len(current_chunk) < 12000 else (4, 12)
        prompt = WINDOW_PROMPT.format(
            win=current_chunk, these=reading.get("these_d_ensemble") or "", lo=lo, hi=hi
        )
        require_prompt_size(prompt)
        try:
            sub = _read(reader, prompt, reading.get("these_d_ensemble"), minimum=2)[
                "mouvements"
            ]
        except ValueError:
            continue
        for row in sub:
            row["start"] = _locate_window(document, str(row.get("debut") or ""), a, b)
            row["quote_at"] = _locate_window(
                document, str(row.get("citation") or ""), a, b
            )
            row["window"] = [a, b]
        replacements[i] = sub
    result: list[dict[str, Any]] = []
    newpos: dict[int, int] = {}
    for i, original in enumerate(movements):
        newpos[i + 1] = len(result) + 1
        if i in replacements:
            sub = replacements[i]
            sub[0]["start"] = original["start"]
            base = len(result)
            for row in sub:
                local = row.get("sert")
                row["sert_local"] = local
                row["sert"] = (
                    ("L", base + local)
                    if isinstance(local, int) and 1 <= local <= len(sub)
                    else ("O", original.get("sert"))
                )
            result.extend(sub)
        else:
            row = dict(original)
            row["sert"] = ("O", row.get("sert"))
            result.append(row)
    for row in result:
        kind, value = row["sert"]
        row["sert"] = (
            value
            if kind == "L"
            else (newpos.get(value) if isinstance(value, int) else None)
        )
    reading["mouvements"] = result
    meta = reading.get("_meta")
    if not isinstance(meta, dict):
        meta = {}
    reading["_meta"] = dict(
        meta,
        windows=[[a, b] for _, a, b in windows],
        windows_read=len(replacements),
        windows_failed=len(windows) - len(replacements),
    )
    return reading
