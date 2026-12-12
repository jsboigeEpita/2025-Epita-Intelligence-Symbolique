"""#3989 — the arena's place, confronted with the document (#3555's sibling).

Measured on a recorded panel state: the stakes extractor read the arena as a
rally in a city the document never names (0 occurrence — the city belongs to
another address of the same campaign). The reading then travelled: the
audience stakeholder was named after that city, the strategist built a player
on it and dated the speech there, and Acts I and III stated the arena under
the #3073 line.

The confrontation is mechanical, as the historian's: it reads the document
text, never a model's judgement. It leans on the document being POSITIVE —
it must state its own venue deictically (``_document_venue_statements``, the
reader #3555 measured) — and on the arena naming a place in a venue
position. The outcome has two values, and the state records it beside the
arena:

* ``confirmed`` — every place the arena names is in the document: nothing
  changes, in the prompts as in the state beyond the record;
* ``contradicted`` — the arena names a place the document does not contain
  while stating its own venue: the document's place is the one stated, in the
  arena and wherever its reading had carried the other.

What it does NOT do — each limit measured or reasoned, none guessed:

* **A document that states no venue changes nothing.** The literal reading —
  "a place the document does not contain is not stated" — would withdraw true
  venues the document simply does not repeat: on the 120 recorded panel
  states, two documents' arenas name the place of the address on most cycles
  while neither text states its venue deictically. There is no third outcome.
* **The place is read in the arena value only.** The audience's name and the
  strategist's players are where the reading travels, so they are where the
  document's place is substituted — never an identification source: on the
  recorded states an audience named after the place of the rally also reads
  ``Debate audience`` and ``Vast audience``, whose first word is not a place.
* **A documented arena is not confronted.** ``source_metadata`` is the corpus
  record, not the extractor's reading; the acts state it as recorded (#3073).
* **No party is rewritten.** The audience's name carries the document's place
  (an audience sits where the speech is given); a party named after the
  place — an institution, a newspaper — is left as it is.
* **Not covered, and named:** a venue written under a preposition the reader
  does not list (``de``, ``of``, ``en``: ``de`` governs an author as readily
  as a place); a single capitalised word set off by commas, which can be an
  adjective as well as a place (none measured on a venue-stating document);
  the date a strategist's role attaches to the wrong address (the historian's
  dating check, #3479, reads the historian's situation only).
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Dict, List, Optional, Tuple

from argumentation_analysis.agents.core.context.historian import (
    _CAP_RUN,
    _document_venue_statements,
    _names_share,
)

#: The check ran and nothing the arena names is absent from the document.
PLACE_CONFIRMED = "confirmed"
#: The check ran and the arena names a place the document does not contain,
#: while the document states its own venue: that venue is the place stated.
PLACE_CONTRADICTED = "contradicted"

#: Where the run's record lives: beside the arena, in the stakes' own mapping
#: — and, like ``historical_context.place``, only when the check ran.
ARENA_PLACE_CHECK_KEY = "arena_place_check"

# --- where an arena names a place ---------------------------------------------

#: The prepositions that place the speech itself: ``rally in X``, ``broadcast
#: from X``, ``statement at X``, ``prononcé à X``, ``devant au …``. The
#: prepositions a document states a REGION or an AUTHOR under (``de``, ``of``,
#: ``en``, ``dans``) are not here, for the reasons the module says.
_VENUE_PREPOSITIONS = ("in", "at", "from", "à", "au", "aux")
_VENUE_ARTICLES = ("the", "la", "le", "les")

#: A venue position ENDS where the value stops naming the place — a comma, a
#: parenthesis, a semicolon or the end of the value. ``statement in the Hall
#: of Deputies`` therefore names nothing (the run ``Hall`` runs into ``of``):
#: a missed reading, never a false one. The same end-marker reads the bare
#: apposition — ``debate, Clairbourg, Viennois (1858)``, ``address (81st
#: session, Port-Réal)``, ``statement (Palais)`` — which the recorded arena
#: values use as often as the preposition.
_AT_DELIMITER = r"(?=\s*(?:[(),;]|\Z))"

_PREPOSITIONAL_RE = re.compile(
    rf"(?<![\w'’\-–—])(?:{'|'.join(_VENUE_PREPOSITIONS)})"
    rf"(?:\s+(?:{'|'.join(_VENUE_ARTICLES)}))?"
    rf"\s+(?P<name>{_CAP_RUN}){_AT_DELIMITER}"
)
_APPOSITION_RE = re.compile(rf"[(),;]\s*(?P<name>{_CAP_RUN}){_AT_DELIMITER}")

_WORD_RE = re.compile(r"[^\W_]+", re.UNICODE)
_RUN_SPLIT_RE = re.compile(r"[\s'’\-–—.]+")

#: An audience, as the extractor's controlled vocabulary names it.
_AUDIENCE_ROLE = "audience"
#: … and as a name or a free role says it. Word boundaries on both sides:
#: ``publiciste`` and ``publication`` do not say ``public``.
_AUDIENCE_NAME_RE = re.compile(
    r"(?<!\w)(?:audience|auditoire|auditeurs?|auditrices?|électorat|electorate|"
    r"électeurs?|electors?|voters?|listeners?|crowd|foule|public|"
    r"spectators?|spectateurs?|citizens?|citoyens?|foule|assemblée|"
    r"assembly|nation|peuple|people)(?!\w)"
)

_PROSE_FIELDS = ("role", "interests", "stance")


def _fold(token: str) -> str:
    """Lowercase, diacritics stripped: ``Montréal`` meets ``Montreal``."""
    decomposed = unicodedata.normalize("NFKD", token)
    return "".join(
        char for char in decomposed if not unicodedata.combining(char)
    ).lower()


def _is_abbreviation(token: str) -> bool:
    """A short run of capitals names an organisation, not a place (``RFI``,
    ``UN``, the ``U`` and ``S`` of ``U.S.``)."""
    letters = [char for char in token if char.isalpha()]
    return (
        bool(letters) and len(letters) <= 4 and all(char.isupper() for char in letters)
    )


def _name_tokens(run: str) -> List[str]:
    """The name tokens of a run: hyphens, apostrophes and dots separate them
    (``Clairbourg-Montreval`` gives two), digits count for none."""
    return [
        chunk
        for chunk in _RUN_SPLIT_RE.split(run)
        if chunk and any(char.isalpha() for char in chunk)
    ]


def read_arena_places(arena: str) -> List[str]:
    """The place names the arena value writes in a venue position, in reading
    order, each once. Empty when the arena names no place: nothing to check."""
    if not arena:
        return []
    found: List[str] = []
    for pattern in (_PREPOSITIONAL_RE, _APPOSITION_RE):
        for match in pattern.finditer(arena):
            run = match.group("name").strip()
            tokens = [
                token for token in _name_tokens(run) if not _is_abbreviation(token)
            ]
            if tokens and run not in found:
                found.append(run)
    return found


@dataclass(frozen=True)
class ArenaPlaceCheck:
    """The outcome of the confrontation — what the run records and the acts
    read. Built by :func:`confront_arena_place`; ``None`` is the check that
    did not run."""

    status: str = ""  # PLACE_CONFIRMED | PLACE_CONTRADICTED
    #: The arena's runs the document does not contain, as written.
    places: Tuple[str, ...] = ()
    #: The arena's runs the document holds.
    contained: Tuple[str, ...] = ()
    #: The document's own venue: its first deictic statement.
    document_place: str = ""
    document_quote: str = ""
    document_offset: int = -1
    statements: int = 0

    @property
    def contradicted(self) -> bool:
        return self.status == PLACE_CONTRADICTED

    def to_state(self) -> Dict[str, Any]:
        """The record written beside the arena — the historian's ``place``
        shape (``document`` = name, quote, offset, statements)."""
        payload: Dict[str, Any] = {
            "status": self.status,
            "document": {
                "name": self.document_place,
                "quote": self.document_quote,
                "offset": self.document_offset,
                "statements": self.statements,
            },
        }
        if self.contradicted:
            payload["places"] = list(self.places)
        else:
            payload["contained"] = list(self.contained)
        return payload


@lru_cache(maxsize=32)
def _place_pattern(place: str) -> "re.Pattern[str]":
    """A run matched as whole words, its tokens joined by any whitespace. A
    hyphen or an apostrophe on either side is part of a longer word
    (``Clairbourgeois`` is not ``Clairbourg``) and the run is left alone."""
    joined = r"\s+".join(re.escape(token) for token in place.split())
    return re.compile(rf"(?<![\w'’\-–—]){joined}(?![\w'’\-–—])")


def apply_place_check(text: str, check: Optional[ArenaPlaceCheck]) -> str:
    """State the document's place where ``text`` writes one the document does
    not contain. Anything else comes back as it went in — the same object
    when there is nothing to change."""
    if not check or not check.contradicted or not text:
        return text

    def _replace(_match: "re.Match[str]") -> str:
        return check.document_place

    out = text
    for place in check.places:
        out = _place_pattern(place).sub(_replace, out)
    return out


def confront_arena_place(raw_text: str, arena: str) -> Optional[ArenaPlaceCheck]:
    """Confront the arena's places with the document. No LLM, no gazetteer.

    Returns ``None`` — the check did not run, nothing changes — when the arena
    names no place or when the document states no venue. The whole
    ``raw_text`` is read, never an excerpt: the venue statement is exactly
    what a reading window can leave out (#3555 measured both of a document's
    statements outside the historian's window).

    A run is in the document when ANY of its name tokens is — containment is
    the test the issue states, and reading a run by its weakest token can only
    miss a refutation, never invent one.
    """
    runs = read_arena_places(arena)
    if not runs:
        return None
    text = raw_text or ""
    statements = _document_venue_statements(text)
    if not statements:
        return None
    vocabulary = {_fold(word) for word in _WORD_RE.findall(text)}
    venue_names = [str(entry["name"]) for entry in statements]
    absent: List[str] = []
    contained: List[str] = []
    for run in runs:
        tokens = [token for token in _name_tokens(run) if not _is_abbreviation(token)]
        held = any(
            _fold(token) in vocabulary
            or any(_names_share(token, venue) for venue in venue_names)
            for token in tokens
        )
        (contained if held else absent).append(run)
    first = statements[0]
    return ArenaPlaceCheck(
        status=PLACE_CONTRADICTED if absent else PLACE_CONFIRMED,
        places=tuple(absent),
        contained=tuple(contained),
        document_place=str(first["name"]),
        document_quote=str(first["quote"]),
        document_offset=int(first["offset"]),
        statements=len(statements),
    )


# --- the state ------------------------------------------------------------------


def _field(state: Any, key: str) -> Any:
    if isinstance(state, dict):
        return state.get(key)
    return getattr(state, key, None)


def confront_state_places(state: Any) -> Optional[ArenaPlaceCheck]:
    """The check for a state: its whole ``raw_text`` against the arena the
    stakes extractor read. A pure function of the state, so a state recorded
    before this check existed is confronted at read time all the same."""
    stakes = _field(state, "stakes_and_stakeholders")
    if not isinstance(stakes, dict):
        return None
    arena = str(stakes.get("discursive_arena", "") or "").strip()
    if not arena:
        return None
    return confront_arena_place(str(_field(state, "raw_text") or ""), arena)


def is_audience(entry: Any) -> bool:
    """Is this stakeholder or player the audience? By the extractor's
    ``audience`` role, or by an audience word in its name or its role."""
    if not isinstance(entry, dict):
        return False
    role = str(entry.get("role", "") or "")
    if role.strip().lower() == _AUDIENCE_ROLE:
        return True
    return bool(_AUDIENCE_NAME_RE.search(f"{entry.get('name', '') or ''} {role}"))


def confronted_stakeholders(
    stakes: Any, check: Optional[ArenaPlaceCheck]
) -> List[Dict[str, Any]]:
    """The stakeholders as the acts state them: when the check contradicted
    the arena's place, the audience's name and prose carry the document's. A
    new list — the state keeps the reading as the extractor wrote it. A party
    that is not the audience is left alone: the rule replaces the place of the
    speech, it rewrites no institution. Non-dict entries are dropped here, as
    every reader of the list drops them."""
    if not isinstance(stakes, dict):
        return []
    holders = stakes.get("stakeholders")
    if not isinstance(holders, list):
        return []
    out: List[Dict[str, Any]] = []
    for holder in holders:
        if not isinstance(holder, dict):
            continue
        if check is not None and check.contradicted and is_audience(holder):
            holder = {
                **holder,
                "name": apply_place_check(str(holder.get("name", "") or ""), check),
                "role": apply_place_check(str(holder.get("role", "") or ""), check),
                "stance": apply_place_check(str(holder.get("stance", "") or ""), check),
            }
        out.append(holder)
    return out


def confronted_strategic_read(read: Any, check: Optional[ArenaPlaceCheck]) -> Any:
    """The strategist's read as Act I states it: when the check contradicted
    the arena's place, the audience player's name and every player's prose
    carry the document's place. A new mapping — the state keeps the read as
    the strategist wrote it, and no quote is touched: a quote is the
    document's words, and the contradicted place is not in the document.
    """
    if not isinstance(read, dict) or check is None or not check.contradicted:
        return read
    out: Dict[str, Any] = dict(read)
    players = read.get("players")
    if isinstance(players, list):
        corrected_players: List[Any] = []
        for player in players:
            if not isinstance(player, dict):
                corrected_players.append(player)
                continue
            corrected = dict(player)
            if is_audience(player):
                corrected["name"] = apply_place_check(
                    str(player.get("name", "") or ""), check
                )
            for key in _PROSE_FIELDS:
                if isinstance(player.get(key), str):
                    corrected[key] = apply_place_check(player[key], check)
            corrected_players.append(corrected)
        out["players"] = corrected_players
    if isinstance(read.get("reading"), str):
        out["reading"] = apply_place_check(read["reading"], check)
    options = read.get("options")
    if isinstance(options, list):
        out["options"] = [
            apply_place_check(option, check) if isinstance(option, str) else option
            for option in options
        ]
    return out
