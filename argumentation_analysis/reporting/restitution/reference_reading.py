"""Read and retain the reference's movement records without inventing locations."""

import logging
import os
from typing import Any, Callable, Mapping, Optional

from .map_locations import _locate, _normalized
from .map_prompts import (
    DOCUMENT_PROMPT,
    WINDOW_PROMPT,
    require_document_size,
    require_prompt_size,
)

logger = logging.getLogger(__name__)

#: #4203 (item 329) — the card is the default arm: with ``on``, the pipeline
#: builds the reader on its own route. ``off`` keeps the report of the day,
#: byte for byte.
ARGUMENT_MAP_ENV_VAR = "ARGUMENTATION_ARGUMENT_MAP"
ARGUMENT_MAP_VALUES = ("off", "on")

#: The arm an unset setting names (#4203, item 329). ``off`` is the control:
#: it is the only way to get the report the code produced before the card.
DEFAULT_ARGUMENT_MAP = "on"


def parse_argument_map_value(raw: str, *, env_var: str = ARGUMENT_MAP_ENV_VAR) -> str:
    """The arm a raw value names; empty is the default arm, unknown raises."""
    value = (raw or "").strip().lower()
    if not value:
        return DEFAULT_ARGUMENT_MAP
    if value not in ARGUMENT_MAP_VALUES:
        raise ValueError(
            f"{env_var}={raw!r}: expected one of {', '.join(ARGUMENT_MAP_VALUES)}"
        )
    return value


def argument_map_from_env(env_var: str = ARGUMENT_MAP_ENV_VAR) -> str:
    """The arm the environment names, read once at pipeline setup."""
    return parse_argument_map_value(os.environ.get(env_var, ""), env_var=env_var)


class UnusableAnswer(ValueError):
    """The model answered with nothing to read; the message never quotes it."""


class NoRoute(RuntimeError):
    """No LLM route is configured for the card; the message names no text."""


def _cause(exc: Exception) -> str:
    """Name a failed attempt without its message, which may carry the text."""
    if isinstance(exc, UnusableAnswer):
        return str(exc)
    status = getattr(exc, "status_code", None)
    name = type(exc).__name__
    return f"{name} (HTTP {status})" if isinstance(status, int) else name


def failure_cause(exc: Exception) -> str:
    """Name a failed reading's cause, never the text it may carry.

    A reader's exception may quote the passage it was building, so the cause
    is named by its type — and, for a refused reading, by the last cause the
    reader itself recorded (a type and a status, never a passage).
    """
    message = str(exc)
    marker = "(last cause: "
    if marker in message:
        cause = message.rsplit(marker, 1)[1]
        # The message closes with the marker's own parenthesis; the cause may
        # carry its own ("Refused (HTTP 401)"), so only one is taken off.
        if cause.endswith(")"):
            cause = cause[:-1]
        cause = cause.strip()
        if cause:
            return cause
    if isinstance(exc, NoRoute):
        return "no LLM route is configured"
    return _cause(exc)


def _read(
    reader: Callable[[str], Mapping[str, Any]],
    prompt: str,
    minimum: int = 1,
) -> dict[str, Any]:
    require_prompt_size(prompt)
    cause = ""
    for _ in range(2):
        try:
            candidate = reader(prompt)
            rows = candidate.get("mouvements") if isinstance(candidate, dict) else None
            if (
                isinstance(rows, list)
                and len(rows) >= minimum
                and all(isinstance(row, dict) for row in rows)
            ):
                return dict(candidate)
            cause = f"fewer than {minimum} readable movement(s) in the answer"
        except Exception as exc:  # noqa: BLE001 — a second attempt, then refusal
            logger.warning("argument map reading attempt failed: %s", exc)
            cause = _cause(exc)
    raise ValueError(
        "reference reader returned no usable movements after two attempts "
        f"(last cause: {cause})"
    )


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
    document: str,
    reader: Callable[[str], Mapping[str, Any]],
    window_reader: Optional[Callable[[str], Mapping[str, Any]]] = None,
) -> dict[str, Any]:
    """Read whole text once and re-read each >15% located window once.

    As in the measured reader, a missing or repeated anchor is recorded, not
    invented or rejected. No network or filesystem operations occur here.
    ``window_reader`` reads the windows when its output limit differs.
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
            sub = _read(window_reader or reader, prompt, minimum=2)["mouvements"]
        except ValueError as exc:
            logger.warning("argument map window not re-read: %s", exc)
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
