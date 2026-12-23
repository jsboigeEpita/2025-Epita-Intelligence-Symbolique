"""What the first act is handed: the document, not how we know it (#4126).

The first act is the page a reader opens on. Over six draws of the panel, 54
first acts of 54 said that the genre of the document was unknown, while the
record named it: the genre is written in the extractor's words, the table that
ties it to fallacy families in others, and an unmatched genre was told as a
missing one. The families the act then announced came from a second list, whose
names the rest of the report never uses, so nothing it announced could be
confirmed. Around them came one provenance label per player, the names of voting
rules and whole ballots.

Under this arm the four passages of the act stay and their matter changes:

- the fields the record leaves empty are not mentioned;
- the families are the ones the detectors found in this text, named as the
  second act names them, with the taxonomy's own definition;
- the players the text quotes or names keep a line; for the others, one
  sentence says that nobody checked their position in the text;
- the computed result is told as a result: who wins, who would gain by hiding a
  preference. The ballots and the names of the rules go to the folded appendix
  (:func:`strategic_ledger`).

Off by default (``ARGUMENTATION_FIRST_PAGE``), resolved once at pipeline setup
and carried by the state, like the arms around it.
"""

from __future__ import annotations

import os
from collections import Counter
from typing import Any, Dict, Iterable, List, Mapping, Optional, Tuple

from argumentation_analysis.agents.core.context import TEXT_BASIS
from argumentation_analysis.agents.core.context.arena_place import (
    ArenaPlaceCheck,
    apply_place_check,
)

from .fr_accord import accord

FIRST_PAGE_ENV_VAR = "ARGUMENTATION_FIRST_PAGE"
FIRST_PAGE_FULL = "full"
FIRST_PAGE_PLAIN = "plain"
FIRST_PAGE_VALUES = (FIRST_PAGE_FULL, FIRST_PAGE_PLAIN)

#: How many kinds of fallacy illustrate one family.
_KINDS = 2
_MOVES = 3
_QUOTE_CAP = 240
_READING_CAP = 400

#: The metadata a reader of the document has a use for; the record also holds
#: the corpus's own bookkeeping (rights, transcript source, role in a test).
_DOCUMENT_FIELDS = (
    "discourse_type",
    "genre",
    "title",
    "work",
    "author",
    "speaker",
    "date_or_year",
    "era",
    "year_bucket",
    "venue",
    "context",
    "event",
    "participants",
    "report_title",
)
_DATE_RANGES = ("era", "year_bucket")
#: « other » is the registry's word for « none of my categories ».
_NO_VALUE = frozenset({"", "unknown", "none", "null", "n/a", "other"})


# ---------------------------------------------------------------------------
# The arm
# ---------------------------------------------------------------------------


def parse_first_page_value(raw: str, *, env_var: str = FIRST_PAGE_ENV_VAR) -> str:
    """The arm a raw value names; empty is the control, unknown raises."""
    value = (raw or "").strip().lower()
    if not value:
        return FIRST_PAGE_FULL
    if value not in FIRST_PAGE_VALUES:
        raise ValueError(
            f"{env_var}={raw!r}: expected one of {', '.join(FIRST_PAGE_VALUES)}"
        )
    return value


def first_page_from_env(env_var: str = FIRST_PAGE_ENV_VAR) -> str:
    """The arm the environment names, read once at pipeline setup."""
    return parse_first_page_value(os.environ.get(env_var, ""), env_var=env_var)


def first_page_state_value(arm: str) -> str:
    """What the state records: empty under the control."""
    return arm if arm == FIRST_PAGE_PLAIN else ""


def first_page_armed(state: Any) -> bool:
    """Whether this state's first act is written from the plain matter."""
    return getattr(state, "first_page_armed", "") == FIRST_PAGE_PLAIN


# ---------------------------------------------------------------------------
# The document
# ---------------------------------------------------------------------------


def document_fields(metadata: Mapping[str, Any]) -> Dict[str, Any]:
    """The recorded fields that hold a value and speak of the document.

    A recorded date makes the corpus's two date ranges redundant.
    """
    fields = {
        key: value
        for key, value in (metadata or {}).items()
        if key in _DOCUMENT_FIELDS
        and str(value if value is not None else "").strip().lower() not in _NO_VALUE
    }
    if "date_or_year" in fields:
        fields = {k: v for k, v in fields.items() if k not in _DATE_RANGES}
    return fields


# ---------------------------------------------------------------------------
# The families found in this text
# ---------------------------------------------------------------------------


def _family_lines(fallacies: Iterable[Any]) -> List[str]:
    from argumentation_analysis.utils.taxonomy_loader import (
        generic_fallacy_name,
        taxonomy_definition,
    )

    kinds: Dict[str, Counter] = {}
    for fallacy in fallacies:
        name = generic_fallacy_name(fallacy.type, fallacy.taxonomy_path)
        kinds.setdefault(fallacy.family, Counter())[name] += 1
    lines = []
    for family, names in sorted(
        kinds.items(), key=lambda item: (-sum(item[1].values()), item[0])
    ):
        total = sum(names.values())
        shown = ", ".join(name for name, _ in names.most_common(_KINDS))
        line = f"  - {family} : {accord(total, 'passage', 'passages')} ({shown})"
        meaning = taxonomy_definition(family, None)
        lines.append(f"{line} — définition : « {meaning} »" if meaning else line)
    return lines


def found_families_block(state: Any) -> str:
    """The families the detectors found, as the second act will name them.

    Read from the second act's own evidence, so the first page never announces
    a family the report does not come back to. The moves of a quoted party or
    of a character are named apart: they are not the speaker's.
    """
    from .act2_narrative_plugin import build_act2_evidence

    evidence = build_act2_evidence(state)
    own = [
        fallacy
        for movement in evidence.movements
        for argument in movement.arguments
        for fallacy in argument.fallacies
    ]
    others = list(evidence.reported_fallacies) + list(evidence.other_voice_fallacies)
    blocks = []
    if own:
        blocks.append("\n".join(_family_lines(own)))
    if others:
        blocks.append(
            "  Dans les paroles que le document rapporte ou prête à d'autres voix :\n"
            + "\n".join(_family_lines(others))
        )
    return "\n".join(blocks)


# ---------------------------------------------------------------------------
# The strategic reading
# ---------------------------------------------------------------------------


def _cut(text: Any, cap: int) -> str:
    value = str(text or "").strip()
    return value if len(value) <= cap else value[:cap].rstrip() + " […]"


def _is_offset(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _players(
    read: Mapping[str, Any], check: Optional[ArenaPlaceCheck]
) -> Tuple[List[str], List[str]]:
    """The players the text quotes or names, then the names of the others."""
    known, others = [], []
    for player in read.get("players") or []:
        if not isinstance(player, dict):
            continue
        name = apply_place_check(str(player.get("name") or ""), check).strip()
        if not name:
            continue
        qualifiers = ", ".join(
            value
            for key in ("role", "stance")
            if (value := apply_place_check(str(player.get(key) or ""), check).strip())
        )
        label = f"{name} ({qualifiers})" if qualifiers else name
        quote = _cut(player.get("quote"), _QUOTE_CAP)
        if player.get("basis") == TEXT_BASIS and quote:
            known.append(f"    - {label} — le texte dit : « {quote} »")
        elif _is_offset(player.get("named_offset")):
            naming = _cut(player.get("naming_sentence"), _QUOTE_CAP)
            known.append(
                f"    - {label} — le texte nomme cette partie"
                + (f" : « {naming} »" if naming else "")
            )
        else:
            others.append(label)
    return known, others


def _result_lines(
    game: Mapping[str, Any], check: Optional[ArenaPlaceCheck]
) -> List[str]:
    """Who wins and who would gain by hiding a preference, in plain words.

    Only what the engine computed. The rule that counts first is the one that
    compares the options two by two; when counting by ranks names another
    winner, the reader learns that the outcome depends on the count.
    """

    def said(value: Any) -> str:
        return apply_place_check(str(value if value is not None else ""), check)

    lines: List[str] = []
    winner = game.get("winner")
    borda = game.get("borda") if isinstance(game.get("borda"), dict) else {}
    by_ranks = borda.get("winner")
    if winner:
        completed = ", ".join(sorted(said(n) for n in game.get("completed") or {}))
        lines.append(
            f"  - L'option qui l'emporte est « {said(winner)} »."
            + (
                f" Les préférences de {completed} ont été complétées par l'analyse."
                if completed
                else ""
            )
        )
        if by_ranks and by_ranks != winner:
            lines.append(
                "  - Ce résultat dépend de la façon de compter : une autre donne "
                f"« {said(by_ranks)} »."
            )
    elif game.get("status"):
        lines.append(
            "  - Aucune option ne l'emporte sur toutes les autres"
            + (
                f" ; en comptant par rangs, « {said(by_ranks)} » arrive en tête."
                if by_ranks
                else "."
            )
        )
    moves: List[str] = []
    for source in (game, borda):
        for pivot in source.get("single_player") or []:
            moves.append(
                f"  - {said(pivot.get('player'))} gagnerait à cacher sa préférence : "
                f"« {said(pivot.get('winner'))} », qui lui convient mieux, "
                "l'emporterait."
            )
        for pair in source.get("coalitions") or []:
            names = " et ".join(said(name) for name in pair.get("players") or [])
            moves.append(
                f"  - {names} gagneraient à s'entendre : « {said(pair.get('winner'))} », "
                "qui leur convient mieux, l'emporterait."
            )
    if not moves and game.get("status") in ("ok", "ok_completed"):
        moves.append(
            "  - Aucune partie, seule ou à deux, n'a été trouvée qui gagnerait à "
            "cacher sa préférence."
        )
    return lines + list(dict.fromkeys(moves))[:_MOVES]


def strategic_block(
    read: Optional[Mapping[str, Any]], check: Optional[ArenaPlaceCheck] = None
) -> str:
    """The strategist's reading and the computed result, for the reader."""
    read = read or {}
    lines: List[str] = []
    reading = _cut(
        apply_place_check(str(read.get("reading") or ""), check), _READING_CAP
    )
    if reading:
        lines.append(f"  Lecture : {reading}")
    known, others = _players(read, check)
    if known:
        lines.append("  Parties que le texte cite ou nomme :\n" + "\n".join(known))
    if others:
        lines.append(
            "  Autres parties, situées par ce que l'on sait par ailleurs ; leur "
            "position n'a pas été vérifiée dans le texte : " + " ; ".join(others)
        )
    options = [
        apply_place_check(str(option), check)
        for option in read.get("options") or []
        if str(option)
    ]
    if options:
        lines.append("  Options : " + " | ".join(options))
    result = _result_lines(read.get("game") or {}, check)
    if result:
        lines.append(
            "  Résultat calculé sur les préférences prêtées à chaque partie :\n"
            + "\n".join(result)
        )
    return "\n".join(lines) or (
        "  (aucune lecture stratégique sur ce document ; n'en produis pas une)"
    )


#: What the control's block tells the writer to do: no reader of the appendix.
_WRITER_ORDERS = (
    " (ne le cite PAS entre guillemets)",
    " (ne le cite PAS comme sa position)",
    ", ne la présente pas comme telle",
    " ; ne conclus pas à la non-manipulabilité aux points",
)


def strategic_ledger(state: Any) -> List[str]:
    """The rules, the ballots and each player's basis, for the folded appendix.

    The control prints them in the first act's matter; under this arm this is
    their only place in the report.
    """
    if not first_page_armed(state):
        return []
    read = getattr(state, "strategic_read", None)
    if not isinstance(read, dict) or not read:
        return []
    from argumentation_analysis.agents.core.context.arena_place import (
        confront_state_places,
        confronted_strategic_read,
    )

    from .act1_framing_plugin import _format_strategic_block

    check = confront_state_places(state)
    block = _format_strategic_block(confronted_strategic_read(read, check) or {}, check)
    for order in _WRITER_ORDERS:
        block = block.replace(order, "")
    return [f"Lecture stratégique — {line.strip(' -')}" for line in block.splitlines()]
