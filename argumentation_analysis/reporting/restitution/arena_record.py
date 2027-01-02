"""#3073 — the discursive arena as ONE record with its provenance, shared by Acts I and III.

The arena has two producers. ``state.source_metadata`` is the corpus side — the
run recorded it, so it is a documented fact; on the measured document the
metadata carries no arena key at all (its four keys all read ``unknown``).
``state.stakes_and_stakeholders["discursive_arena"]`` is the stakes extractor's
reading of the text — an LLM inference.

Acte I printed the inference under a block headed ``DONNÉES VERIFIÉES DANS LE
STATE`` (the writer then repeated "verified", as instructed), while Acte III —
reading ``source_metadata`` only — told the reader the source documents neither
the speaker nor the arena type. One fact, two containers, and the inferred one
mislabelled.

This module resolves the two producers into a single record and renders the one
line both acts quote, so they agree **by construction**: same value, same
provenance tag, from a single formatter. A documented arena beats an inferred
one; an arena recorded as ``unknown`` documents nothing; nothing anywhere →
said absent, never invented.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Dict, List, Optional

if TYPE_CHECKING:
    from argumentation_analysis.agents.core.context.arena_place import ArenaPlaceCheck

# Provenance classes. The labels the prompts render come from these, so the two
# acts cannot drift into two contracts.
PROVENANCE_METADATA = "source_metadata"
PROVENANCE_INFERRED = "inferred_from_text"

# The metadata keys that document an arena. ``venue`` is the political
# vocabulary's own field — ``stakes_extractor`` reads Speaker/venue/topic/era,
# and the #2845 witness builds its arena from ``venue``; ``arena`` and
# ``discursive_arena`` are the generic spellings.
_ARENA_METADATA_KEYS = ("arena", "discursive_arena", "venue")

# Values that look like a field but document nothing: the measured document's
# ``source_metadata`` carries four keys, all reading ``unknown`` — none of them
# documents the arena, and a reader must not be told it does.
_NOT_DOCUMENTED = frozenset(
    {
        "",
        "unknown",
        "inconnu",
        "inconnue",
        "n/a",
        "na",
        "none",
        "null",
        "nan",
        "-",
        "—",
        "non renseigné",
        "non renseignée",
        "not documented",
        "undocumented",
    }
)

# Same cap as the acts' ``_META_CAP``: the record is quoted by both acts, so it
# is truncated once, here, and the two prompts cannot diverge on its extent.
ARENA_CAP = 160

_LABEL_METADATA = "métadonnée enregistrée"
# #3556 — the writers copy this label into the report, so it names no stage of
# ours: seven texts of ten told the reader about « l'extracteur d'enjeux ».
_LABEL_INFERRED = "INFÉRÉE du texte"


@dataclass
class ArenaRecord:
    """The arena with its provenance — the single container Acts I and III read.

    ``source_key`` names where the value came from (``source_metadata.venue``,
    ``discursive_arena``); empty on an absent record.
    """

    value: str = ""
    provenance: str = ""  # PROVENANCE_METADATA | PROVENANCE_INFERRED | ""
    source_key: str = ""
    # #3989 — the confrontation's record, when it ran against THIS arena. The
    # check is the state's, and a documented arena (#3073) is not confronted:
    # the corpus record is stated as recorded.
    place_check: Optional[ArenaPlaceCheck] = None
    # #3556 — the document's own words for this arena, when the check located
    # them: the value is then the document's, no longer an inference.
    document_quote: str = ""


def checked_quotes(state: Any, key: str) -> List[Dict[str, Any]]:
    """#3556 — the entries of the document check that carry a located passage.

    Act I runs the check and leaves it on the state; both shared records read
    it here, so every section that quotes a record quotes the same answer.
    Before, Act I alone read it: on one panel document the other three sections
    went on calling « never verified » a name the document prints.
    """
    check = getattr(state, "speaker_party_check", None)
    if not isinstance(check, dict) or check.get("status") != "ok":
        return []
    entries = check.get(key)
    if not isinstance(entries, list):
        return []
    return [e for e in entries if isinstance(e, dict) and e.get("quote")]


def _cap(text: str) -> str:
    return text if len(text) <= ARENA_CAP else text[: ARENA_CAP - 6].rstrip() + " […]"


def _documents(value: Any) -> bool:
    text = str(value or "").strip()
    return bool(text) and text.lower() not in _NOT_DOCUMENTED


#: #3390 — arena values that name a play or fiction, with their match kind:
#: ``prefix`` markers name a family (théâtre/théâtral, theater/theatrical)
#: and match a word START; every other marker is a full word. The markers are
#: kept narrow on purpose — "dialogue" alone also names a debate, and a false
#: fiction line would exempt a real speaker's moves from their author.
#:
#: #3390/R1141 — matching is on WORD boundaries, not substrings: "roman"
#: must not fire on "romantique", nor "drama" on "dramatique". A hyphen
#: counts as part of the word (French compounds): "Nouvelle-Orléans" is one
#: word, so its "nouvelle" is a place name, not the genre.
_FICTION_ARENA_MARKERS = (
    ("pièce", "word"),
    ("théât", "prefix"),
    ("theatr", "prefix"),
    ("fiction", "word"),
    ("fictif", "word"),
    ("fictive", "word"),
    ("roman", "word"),
    ("nouvelle", "word"),
    ("novel", "word"),
    ("play", "word"),
    ("drama", "word"),
)


def _marker_pattern(marker: str, kind: str) -> "re.Pattern[str]":
    """Compile one marker with its boundaries.

    ``[\\w-]`` (letters, digits, underscore, hyphen) is the word class on
    BOTH sides: a marker only matches as a word of its own — ``_``-joined
    compounds included (#2012's letter-boundary lesson, applied here).
    """
    left = r"(?<![\w-])"
    right = "" if kind == "prefix" else r"(?![\w-])"
    return re.compile(f"{left}{re.escape(marker)}{right}")


_FICTION_ARENA_PATTERNS = tuple(
    _marker_pattern(marker, kind) for marker, kind in _FICTION_ARENA_MARKERS
)


def is_fiction_arena(record: ArenaRecord) -> bool:
    """#3390 — True when the arena value names a play or a work of fiction.

    Matched on the arena VALUE (metadata or inference alike — either way the
    run read the document as fiction), case-insensitively, on the markers
    above at word boundaries. The consumer states the consequence once: the
    analysis concludes on the characters' reasoning, never on the author's
    assertions.
    """
    value = record.value.lower()
    return any(pattern.search(value) for pattern in _FICTION_ARENA_PATTERNS)


def build_arena_record(state: Any) -> ArenaRecord:
    """Resolve the state's two arena producers into one record (no LLM).

    Metadata first: when the corpus documents the arena, that is the record —
    the producer's own note travels in ``source_key``. Otherwise the stakes
    extractor's reading is the record, labelled as the inference it is.
    """
    metadata = getattr(state, "source_metadata", {}) or {}
    if isinstance(metadata, dict):
        for key in _ARENA_METADATA_KEYS:
            value = str(metadata.get(key, "") or "").strip()
            if _documents(value):
                return ArenaRecord(
                    value=_cap(value),
                    provenance=PROVENANCE_METADATA,
                    source_key=f"source_metadata.{key}",
                )
    stakes = getattr(state, "stakes_and_stakeholders", {}) or {}
    if isinstance(stakes, dict):
        value = str(stakes.get("discursive_arena", "") or "").strip()
        # The extractor writes « unknown » when it reads none: that documents
        # nothing, on this side as on the metadata's.
        if _documents(value):
            # #3989 — the extractor's reading is confronted with the document
            # before it is stated: a place the document does not contain is
            # replaced by the one the document states. The record carries the
            # check, so the line below can say which place it is speaking of.
            # Defer the agents package import until this module is initialized;
            # synthesis also imports this record during agents.core startup.
            from argumentation_analysis.agents.core.context.arena_place import (
                apply_place_check,
                confront_state_places,
            )

            check = confront_state_places(state)
            arena = _cap(apply_place_check(value, check))
            return ArenaRecord(
                value=arena,
                provenance=PROVENANCE_INFERRED,
                source_key="discursive_arena",
                place_check=check,
                document_quote=next(
                    (
                        entry["quote"]
                        for entry in checked_quotes(state, "occasion")
                        if entry.get("name") == arena
                    ),
                    "",
                ),
            )
    return ArenaRecord()


def arena_naming_clause(record: ArenaRecord) -> str:
    """What Act I is told to do with the arena line, for THIS record (#3556).

    The caution belongs to an inferred arena. Given to every record, it made
    the opening call « inferred » an occasion the line above it quoted from the
    document: on five panel documents of six the act said both at once.
    """
    if record.document_quote:
        return (
            "une arène « dite par le document lui-même »\n"
            "  s'énonce comme un fait du document, sans réserve."
        )
    return (
        "une arène INFÉRÉE du texte\n"
        "  s'écrit comme ce que le texte laisse lire (« le texte se présente\n"
        "  comme … »)."
    )


def format_arena_line(record: ArenaRecord) -> str:
    """The ONE line both acts render — same value, same tag, by construction."""
    if not record.value:
        return (
            "Arène discursive : (non renseignée — ni en métadonnée, ni inférée "
            "du texte)"
        )
    if record.provenance == PROVENANCE_METADATA:
        # #3311 — the writer reads the provenance CLASS (enregistrée vs
        # inférée), never the internal dotted path that carried it;
        # ``source_key`` stays on the record for tests and debugging.
        return f"Arène discursive : {record.value} " f"(provenance : {_LABEL_METADATA})"
    if record.document_quote:
        line = (
            f"Arène discursive : {record.value} "
            f"(dite par le document lui-même : « {record.document_quote} »)"
        )
    else:
        line = f"Arène discursive : {record.value} (provenance : {_LABEL_INFERRED})"
    check = record.place_check
    if check is not None and check.contradicted:
        # #3989 — the confrontation is stated, and the place the document does
        # NOT hold is NOT named: the line the writer reads carries the
        # document's place and nothing else (the rejected name stays in the
        # state's record, where the run's consumers read it).
        line += (
            " ; Lieu CONFRONTÉ (contrôle déterministe) : le document situe "
            f"lui-même la prise de parole à {check.document_place} — "
            f"« {check.document_quote} » (position {check.document_offset}) : "
            "l'arène nommait un lieu que le document ne contient pas, il est "
            "remplacé par celui du document. Le document fait foi sur le lieu."
        )
    return line
