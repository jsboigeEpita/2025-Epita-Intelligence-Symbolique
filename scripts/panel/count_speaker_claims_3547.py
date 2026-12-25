"""#3547 — count the panel documents that hold two speakers with a claim each.

The JTMS has said nothing of its own on 45 states (coordinator, R1304). The
question that would give it something to say needs two speakers per document:
« which claims fall if the other speaker's denial is granted? ». The count
comes first: how many panel documents have two speakers with at least one
quoted central claim each.

This instrument answers that count, on recorded states, offline and free. It
reads TWO attributions and never mixes them:

- **the record's attribution** — what the pipeline itself ties to a speaker:
  the document's ``source_metadata.speaker`` and any person field carried by a
  central claim. This is the attribution a reader could be shown.
- **the text's attribution** — what the document's own text shows: a speaker
  label on its own line (``NAME.`` in a play, ``NAME:`` in a transcript),
  counted only when the label occurs at least twice, and the central claim
  attributed to the nearest preceding label.

A document qualifies when TWO distinct speakers each hold at least one
LOCATED central claim (a claim with a quote and an offset in the text — an
unlocated claim states no passage and is not quoted).

Usage (the label mapping stays in the invocation, the output carries it)::

    python scripts/panel/count_speaker_claims_3547.py \
        --pair d0=<path/to/state_full_….json> … [--threshold 3]

Privacy: prints counts and booleans only, under the label it is given — no
document passage, no speaker name, no quote.
"""

from __future__ import annotations

import argparse
import bisect
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

if __package__ in (None, ""):  # pragma: no cover - script entry point
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

#: The central claims are the production's own: the speaker's thesis,
#: mechanism and pillars, read through ``central_claim_records``.
CENTRAL_ROLES = ("thesis", "mechanism", "pillar")

#: The fields a central claim would carry if the record attributed it to a
#: person. None of them is written today (measured: 0 of 51 claims on the
#: recorded states) — the instrument counts them, it does not assume them.
PERSON_FIELDS = ("speaker", "speaker_name", "speaker_id", "author", "attributed_to")

#: A speaker label: a line that carries a name and nothing else (the play's
#: ``NAME.``), or a name at the head of the line followed by a colon (the
#: transcript's ``NAME: …``).
_LABEL_ALONE = re.compile(
    r"^(?P<name>[A-Z][A-ZÉÈÊÀÂÎÔÛÇ0-9'\-]{1,30}"
    r"(?:\s+[A-Z][A-ZÉÈÊÀÂÎÔÛÇ0-9'\-]{1,30}){0,2})\s*\.?\s*$"
)
_LABEL_PREFIX = re.compile(
    r"^(?P<name>[A-Z][A-ZÉÈÊÀÂÎÔÛÇ0-9'\-]{1,30}"
    r"(?:\s+[A-Z][A-ZÉÈÊÀÂÎÔÛÇ0-9'\-]{1,30}){0,2})\s*:"
)

#: Headings that are not a voice: a scene title is not a speaker.
_NOT_A_VOICE = re.compile(
    r"^(?:ACT|SCENE|CHAPTER|CHAPITRE|PART|BOOK|LIVRE|PROLOGUE|PREFACE|"
    r"EPILOGUE|INTERLUDE|APPENDIX|INDEX|TABLE|ANNEXE|CONCLUSION|"
    r"THE\s+END|END)\b"
    r"|^[IVXLCDM]+$"
)

#: A label counts as a voice only when it occurs at least twice: a heading
#: that occurs once cannot be told from a name.
MIN_LABEL_OCCURRENCES = 2


@dataclass(frozen=True)
class SpeakerClaimReading:
    """One document's counts. No passage, no name, no quote."""

    label: str
    claims: int
    claims_unlocated: int
    claims_with_recorded_speaker: int
    record_speakers: int
    record_speakers_with_claim: int
    text_voices: int
    text_voices_with_claim: int
    qualifies_record: bool
    qualifies_text: bool


def _state_dict(state: Any) -> Dict[str, Any]:
    return state if isinstance(state, dict) else dict(state)


def central_claims(state: Any) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """The document's central claims, through the production's own reader.

    Returns ``(located, unlocated)``. A claim is located when it carries an
    offset and a quote: an unlocated claim states no passage, so it is not a
    QUOTED central claim and cannot be attributed to a speaker.
    """
    from argumentation_analysis.orchestration.selection import central_claim_records

    records, _unlocated = central_claim_records(state)
    located = [c for c in records if c.get("extent") is not None]
    unlocated = [c for c in records if c.get("extent") is None]
    return located, unlocated


def record_speakers(state: Any) -> int:
    """The distinct speakers the record names for the document.

    Today: the document's ``source_metadata.speaker`` — one per document. A
    central claim carries no speaker, so no claim can be attributed to
    anybody but the document itself.
    """
    data = _state_dict(state)
    metadata = data.get("source_metadata") or {}
    names = set()
    if isinstance(metadata, dict):
        speaker = metadata.get("speaker")
        if isinstance(speaker, str) and speaker.strip():
            names.add(speaker.strip())
    return len(names)


def record_attribution(state: Any) -> Tuple[int, int]:
    """The record's own attribution: ``(speakers holding a claim, claims with one)``.

    The document's speaker holds every central claim of the document — they
    are the speaker's own claims (#4079). A claim that carries a person field
    of its own adds that person. The number of distinct speakers holding at
    least one claim is what the reader could be shown.
    """
    from argumentation_analysis.agents.core.reading import speaker_moves

    data = _state_dict(state)
    metadata = data.get("source_metadata") or {}
    speakers = set()
    if isinstance(metadata, dict):
        speaker = metadata.get("speaker")
        if isinstance(speaker, str) and speaker.strip():
            speakers.add(speaker.strip())
    with_claim = 0
    for move in speaker_moves(data):
        if str(move.get("slot") or "") not in CENTRAL_ROLES:
            continue
        for field in PERSON_FIELDS:
            value = move.get(field)
            if isinstance(value, str) and value.strip():
                speakers.add(value.strip())
                with_claim += 1
                break
    return len(speakers), with_claim


def text_label_offsets(text: str) -> List[Tuple[int, str]]:
    """Every speaker LABEL the text shows, with its offsets.

    A label is a line carrying a name and nothing else. A heading (a scene
    title) is not a label.
    """
    if not isinstance(text, str) or not text:
        return []
    found: List[Tuple[int, str]] = []
    position = 0
    for line in text.splitlines(keepends=True):
        stripped = line.strip()
        match = _LABEL_ALONE.match(stripped) if stripped else None
        if match is None and stripped:
            match = _LABEL_PREFIX.match(stripped)
        if match:
            name = match.group("name").strip()
            if name and not _NOT_A_VOICE.match(name):
                found.append((position, name))
        position += len(line)
    return found


def text_voice_offsets(text: str) -> List[Tuple[int, str]]:
    """The speaker VOICES the text shows, with their offsets.

    A label occurring once cannot be told from a heading, so it is not a
    voice: only a label seen at least twice is.
    """
    found = text_label_offsets(text)
    counts: Dict[str, int] = {}
    for _, name in found:
        counts[name] = counts.get(name, 0) + 1
    return [
        (offset, name)
        for offset, name in found
        if counts[name] >= MIN_LABEL_OCCURRENCES
    ]


def attribute_claims(
    claims: List[Dict[str, Any]], voices: List[Tuple[int, str]]
) -> Dict[str, int]:
    """How many located claims each text voice holds.

    The claim is attributed to the nearest PRECEDING label: in a transcript or
    a play, the label introduces the passage that follows it.
    """
    if not voices:
        return {}
    ordered = sorted(voices)
    offsets = [offset for offset, _ in ordered]
    per_voice: Dict[str, int] = {}

    for claim in claims:
        extent = claim.get("extent")
        if not isinstance(extent, (tuple, list)) or len(extent) != 2:
            continue
        index = bisect.bisect_right(offsets, int(extent[0])) - 1
        if index < 0:
            continue
        name = ordered[index][1]
        per_voice[name] = per_voice.get(name, 0) + 1
    return per_voice


def read_document(label: str, state: Any) -> SpeakerClaimReading:
    """Read one document's speaker attribution, both ways."""
    data = _state_dict(state)
    located, unlocated = central_claims(data)
    voices = text_voice_offsets(data.get("raw_text") or "")
    per_voice = attribute_claims(located, voices)
    voices_with_claim = len(per_voice)

    # The record's attribution: a speaker the record names, holding a claim.
    speakers_with_claim, claims_with_speaker = record_attribution(data)
    recorded = record_speakers(data)

    return SpeakerClaimReading(
        label=label,
        claims=len(located),
        claims_unlocated=len(unlocated),
        claims_with_recorded_speaker=claims_with_speaker,
        record_speakers=recorded,
        record_speakers_with_claim=speakers_with_claim,
        text_voices=len({name for _, name in voices}),
        text_voices_with_claim=voices_with_claim,
        qualifies_record=speakers_with_claim >= 2,
        qualifies_text=voices_with_claim >= 2,
    )


def read_states(pairs: List[str]) -> List[SpeakerClaimReading]:
    """Read every ``LABEL=PATH`` pair, in the order given."""
    readings: List[SpeakerClaimReading] = []
    for pair in pairs:
        label, _, raw_path = pair.partition("=")
        state = json.loads(Path(raw_path).read_text(encoding="utf-8"))
        readings.append(read_document(label, state))
    return readings


def render(readings: List[SpeakerClaimReading], threshold: int) -> None:
    """The table: per document, then the panel's totals."""
    print(
        "doc | claims (located) | unlocated | claims with a recorded speaker | "
        "record speakers | record speakers holding a claim | text voices | "
        "text voices holding a claim | two speakers (record) | two speakers (text)"
    )
    for reading in readings:
        print(
            f"{reading.label} | {reading.claims} | {reading.claims_unlocated} | "
            f"{reading.claims_with_recorded_speaker} | {reading.record_speakers} | "
            f"{reading.record_speakers_with_claim} | "
            f"{reading.text_voices} | {reading.text_voices_with_claim} | "
            f"{'yes' if reading.qualifies_record else 'no'} | "
            f"{'yes' if reading.qualifies_text else 'no'}"
        )
    record_docs = sum(1 for r in readings if r.qualifies_record)
    text_docs = sum(1 for r in readings if r.qualifies_text)
    print(
        f"TOTAL | documents={len(readings)} | two speakers with a claim each: "
        f"record={record_docs} | text={text_docs} | threshold={threshold}"
    )
    for name, count in (("record", record_docs), ("text", text_docs)):
        verdict = "at or above" if count >= threshold else "below"
        print(
            f"{name}: {count} of {len(readings)} documents — {verdict} the threshold of {threshold}"
        )


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Count the panel documents that hold two speakers with a claim each."
    )
    parser.add_argument(
        "--pair",
        action="append",
        default=[],
        metavar="LABEL=STATE_JSON",
        help="an opaque label and the recorded state's path",
    )
    parser.add_argument(
        "--threshold",
        type=int,
        default=3,
        help="the number of documents at which the question is worth writing",
    )
    parser.add_argument(
        "--json", action="store_true", help="emit one JSON object per document"
    )
    args = parser.parse_args(argv)

    if not args.pair:
        parser.error("at least one --pair LABEL=STATE_JSON is required")

    readings = read_states(args.pair)
    if args.json:
        for reading in readings:
            print(
                json.dumps(
                    {
                        "label": reading.label,
                        "claims": reading.claims,
                        "claims_unlocated": reading.claims_unlocated,
                        "claims_with_recorded_speaker": reading.claims_with_recorded_speaker,
                        "record_speakers": reading.record_speakers,
                        "record_speakers_with_claim": reading.record_speakers_with_claim,
                        "text_voices": reading.text_voices,
                        "text_voices_with_claim": reading.text_voices_with_claim,
                        "qualifies_record": reading.qualifies_record,
                        "qualifies_text": reading.qualifies_text,
                    },
                    ensure_ascii=False,
                )
            )
    else:
        render(readings, args.threshold)
    return 0


if __name__ == "__main__":
    sys.exit(main())
