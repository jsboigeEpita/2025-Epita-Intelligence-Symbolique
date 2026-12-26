"""Select bracketed scene cues without asking a model to find them (#4031)."""

from __future__ import annotations

import json
import re
from collections import Counter
from typing import Any, Dict, List, Tuple

MAX_CUES = 12
_CUE = re.compile(r"\[[^\[\]\n]+\]|\([^()\n]+\)")
_TIMESTAMP = re.compile(r"\s*\d{1,2}:\d{2}(?::\d{2}(?:[.,]\d+)?)?\s*")
_AUDIENCE = re.compile(
    r"^(?:(?:the|le|la|l')\s*)?(?:audience|crowd|public|auditoire|foule)\b",
    re.IGNORECASE,
)
_REACTION = re.compile(
    r"(?:applause|applaudissements|laughter|rires|cheers|ovations)[.!…]*",
    re.IGNORECASE,
)
_CHARACTER = re.compile(
    r"^([A-Z][a-zà-öø-ÿ]+)\s+(?:enters|exits|raises|points|bows|"
    r"entre|sort|lève|montre|salue)\b"
)


def cue_author(inside: str) -> str:
    """Use only forms that identify an audience reaction or named character."""
    if _AUDIENCE.search(inside) or _REACTION.fullmatch(inside):
        return "audience"
    character = _CHARACTER.match(inside)
    if character and character.group(1).casefold() not in {
        "speaker",
        "orateur",
        "the",
        "le",
        "la",
    }:
        return "character"
    return ""


def select_cues(document: str) -> List[Dict[str, Any]]:
    """Select up to 12 exact spans: singletons first, then repeats, by offset.

    Consecutive identical reactions separated only by whitespace or punctuation
    count once. Explicit audience reactions and narrowly identified named
    stage actions fix the author; other forms stay undetermined.
    """
    found: List[Dict[str, Any]] = []
    previous_key = ""
    previous_end = -1
    occurrences: Counter[str] = Counter()
    for match in _CUE.finditer(document):
        quote = match.group()
        inside = quote[1:-1].strip()
        if _TIMESTAMP.fullmatch(inside):
            continue
        key = " ".join(inside.casefold().split())
        occurrences[key] += 1
        between = document[previous_end : match.start()] if previous_end >= 0 else ""
        if key == previous_key and not any(ch.isalnum() for ch in between):
            previous_end = match.end()
            continue
        found.append(
            {
                "offset": match.start(),
                "end": match.end(),
                "quote": quote,
                "author": cue_author(inside),
                "_key": key,
            }
        )
        previous_key, previous_end = key, match.end()
    selected = sorted(
        found, key=lambda item: (occurrences[str(item["_key"])] != 1, item["offset"])
    )[:MAX_CUES]
    selected.sort(key=lambda item: item["offset"])
    return [
        {key: value for key, value in item.items() if key != "_key"}
        for item in selected
    ]


def classify_document_cues(document: str) -> Dict[str, Any]:
    """Classify located cues without sampling or making a model request.

    This is the document-level selector; wiring and panel calibration are
    separate from its synthetic witnesses. Counts reflect printed annotations,
    including repeated annotations, rather than collapsed consecutive runs.
    """
    reaction_words = {
        "laughter": re.compile(r"\b(?:laugh(?:ter|s|ing)?|rires?|rire)\b", re.I),
        "approval": re.compile(
            r"\b(?:applause|applauds?|applaudissements?|cheer(?:s|ing)?|ovations?)\b",
            re.I,
        ),
        "calls": re.compile(r"\b(?:cries|shouts?|calls?|cris|crie(?:nt)?)\b", re.I),
    }
    gestures: List[Dict[str, Any]] = []
    reactions: List[Dict[str, Any]] = []
    counts = {kind: 0 for kind in reaction_words}
    for match in _CUE.finditer(document):
        quote = match.group()
        inside = quote[1:-1].strip()
        if _TIMESTAMP.fullmatch(inside.rstrip("\\").rstrip()):
            continue
        if re.search(r"(?:https?://|www\.)", inside, re.I):
            continue
        if re.match(
            r"(?:editor(?:'s)?\s+note|note\s+de\s+la\s+rédaction)\s*:", inside, re.I
        ):
            continue
        kinds = [
            kind for kind, pattern in reaction_words.items() if pattern.search(inside)
        ]
        if re.match(
            r"(?:an?\s+)?(?:audience\s+member|voice\s+from\s+the\s+(?:audience|crowd)|voice)\s*:",
            inside,
            re.I,
        ):
            if "calls" not in kinds:
                kinds.append("calls")
        speaker_action = re.match(
            r"(?:the\s+speaker|l['’]orateur|le\s+locuteur)\b", inside, re.I
        )
        audience = bool(kinds and not speaker_action)
        before = document[: match.start()].rstrip()
        if not audience and before and before[-1] not in ".!?…":
            continue
        item = {
            "offset": match.start(),
            "end": match.end(),
            "quote": quote,
            "author": "audience" if audience else cue_author(inside),
            "acted": bool(speaker_action),
        }
        if audience:
            for kind in kinds:
                counts[kind] += 1
            reactions.append(item)
        else:
            gestures.append(item)
    # A document that prints one reaction of the hall also prints its bare calls
    # ("[No!]"), without a word that says so. There, a cue that names no actor is
    # a call. A cue that names the speaker or a character stays a gesture.
    if reactions:
        calls = [item for item in gestures if not (item["author"] or item["acted"])]
        gestures = [item for item in gestures if item["author"] or item["acted"]]
        for item in calls:
            item["author"] = "audience"
        counts["calls"] += len(calls)
        reactions = sorted(reactions + calls, key=lambda item: item["offset"])
    for item in gestures + reactions:
        del item["acted"]
    examples = []
    if reactions:
        for index in dict.fromkeys((0, len(reactions) // 2, len(reactions) - 1)):
            examples.append(reactions[index])
    return {
        "gesture_count": len(gestures),
        "gestures": gestures if len(gestures) <= MAX_CUES else [],
        "audience": {
            "author": "audience",
            "count": len(reactions),
            "kinds": counts,
            "examples": examples,
        },
    }


def fit_cues_to_windows(
    document: str,
    readings: List[str],
    spans: List[Tuple[int, int]],
    cues: List[Dict[str, Any]],
) -> Tuple[List[str], List[Tuple[int, int]]]:
    """Cover every selected cue, adding a local window when necessary."""
    adjusted_readings: List[str] = []
    adjusted_spans: List[Tuple[int, int]] = []
    for reading, (lo, hi) in zip(readings, spans):
        end = max([hi] + [c["end"] for c in cues if lo <= c["offset"] < hi < c["end"]])
        adjusted_readings.append(reading + document[hi:end])
        adjusted_spans.append((lo, end))
    for cue in cues:
        if any(lo <= cue["offset"] and cue["end"] <= hi for lo, hi in adjusted_spans):
            continue
        lo = max(0, cue["offset"] - 100)
        hi = min(len(document), cue["end"] + 100)
        adjusted_readings.append(document[lo:hi])
        adjusted_spans.append((lo, hi))
    return adjusted_readings, adjusted_spans


def window_prompt(
    base: str, cues: List[Dict[str, Any]], reading: str = "", window_offset: int = 0
) -> str:
    """Leave cue-free requests byte-identical to the ordinary extraction."""
    if not cues:
        return base
    numbered = []
    for i, cue in enumerate(cues, 1):
        lo, hi = cue["offset"] - window_offset, cue["end"] - window_offset
        context = reading[max(0, lo - 100) : min(len(reading), hi + 100)]
        numbered.append(
            {"n": i, "offset": cue["offset"], "quote": cue["quote"], "context": context}
        )
    return (
        base + "\nFor the following scene cues, read each in its surrounding text. "
        "Add a 'nonverbal_moves' array to the JSON, with one entry per cue: "
        '{"n": 1, "staged_claim": "... or none", '
        '"function": "...", "move_author": '
        '"speaker|reported|character|audience|editorial"}. '
        "Use none when a cue has no persuasive function; applause that only "
        "approves the preceding sentence is none. Do not turn spoken "
        "interjections into non-verbal moves. Cues: "
        + json.dumps(numbered, ensure_ascii=False)
    )


def interpreted_moves(payload: Any, cues: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Accept only uniquely numbered cue readings; source and fixed author are code-owned."""
    from argumentation_analysis.core.fallacy_attribution import MOVE_AUTHORS

    entries = payload.get("nonverbal_moves") if isinstance(payload, dict) else None
    if not isinstance(entries, list):
        return []
    numbered: Dict[int, List[Dict[str, Any]]] = {}
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        n = entry.get("n")
        if isinstance(n, bool) or not isinstance(n, int) or not 1 <= n <= len(cues):
            continue
        numbered.setdefault(n, []).append(entry)
    result: List[Dict[str, Any]] = []
    for n, group in numbered.items():
        if len(group) != 1:
            continue
        entry, cue = group[0], cues[n - 1]
        claim, function = entry.get("staged_claim"), entry.get("function")
        if (
            not isinstance(claim, str)
            or not claim.strip()
            or claim.strip().casefold() == "none"
        ):
            continue
        if (
            not isinstance(function, str)
            or not function.strip()
            or function.strip().casefold() == "none"
        ):
            continue
        author = cue.get("author") or entry.get("move_author")
        if not isinstance(author, str) or author not in MOVE_AUTHORS:
            continue
        result.append(
            {
                "text": function.strip(),
                "source_quote": cue["quote"],
                "source_offset": cue["offset"],
                "move_type": "non_verbal",
                "staged_claim": claim.strip(),
                "move_author": author,
            }
        )
    return result
