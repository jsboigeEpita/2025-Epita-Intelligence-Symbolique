"""Say where in the document each argument sits, to both act writers (#4090).

Acts II and III wrote « the text opens on… » about claims found in the middle
of the document: nothing they received held a position they could use. The
anchors were already in the state. This module turns them into the reader's
unit (a share of the document) and keeps the two ends of the text in the
bounded sequence. No model call, no source text: ids, integers and fixed words.

Off by default: with the setting off, no caller changes a character.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from .text_sequence import TextSequence, TraceMove, collect_text_sequence
from argumentation_analysis.orchestration.selection import (
    SelectableUnit,
    select_for_budget,
)

TEXT_PLACE_OFF = "off"
TEXT_PLACE_ON = "on"
TEXT_PLACE_ENV_VAR = "ARGUMENTATION_TEXT_PLACE"

FIRST_MOVE_NOTE = "premier coup ancré du texte"
LAST_MOVE_NOTE = "dernier coup ancré du texte"

MOVEMENTS_ORDER_NOTE = (
    "Les mouvements regroupent les arguments par procédé relevé : l'ordre dans "
    "lequel ils viennent ici n'est pas celui du texte."
)
PLACE_NOTE = "La place notée à côté d'un argument dit où il se trouve dans le texte."
ACT3_HEADING = "[PLACE DANS LE TEXTE — les deux bouts du document]"


def parse_text_place_value(raw: str, env_var: str = TEXT_PLACE_ENV_VAR) -> str:
    """The switch's closed vocabulary; blank is off, an unknown value refuses."""
    value = (raw or "").strip().lower()
    if not value or value == TEXT_PLACE_OFF:
        return TEXT_PLACE_OFF
    if value == TEXT_PLACE_ON:
        return TEXT_PLACE_ON
    raise ValueError(
        f"{env_var}={value!r} is not a recognised arm "
        "(arms: ['off', 'on']) — refusing to run an ambiguous arm "
        "of the paired draw"
    )


def text_place_from_env(env_var: str = TEXT_PLACE_ENV_VAR) -> str:
    """Read the switch once, at pipeline setup; never from an act."""
    return parse_text_place_value(os.environ.get(env_var, ""), env_var=env_var)


def text_place_state_value(arm: str) -> str:
    """The arm as the state names it: ``""`` is the control."""
    return "" if arm == TEXT_PLACE_OFF else arm


def text_place_armed(state: Any) -> bool:
    """Read the arm the setup recorded on the state, never an environment pin."""
    return getattr(state, "text_place_armed", TEXT_PLACE_OFF) == TEXT_PLACE_ON


@dataclass(frozen=True)
class TextPlaces:
    """Where the anchored arguments and moves sit, in one document."""

    source_length: int = 0
    offsets: Dict[str, int] = field(default_factory=dict)
    sequence: Optional[TextSequence] = None

    def phrase(self, offset: int) -> str:
        """« à 19 % du texte »; empty when the document's length is unknown."""
        if self.source_length <= 0 or not 0 <= offset < self.source_length:
            return ""
        percent = 100 * offset // self.source_length
        return "au début du texte" if percent == 0 else f"à {percent} % du texte"

    def suffix(self, unit_id: str) -> str:
        """The note beside one argument; no anchor, no place."""
        offset = self.offsets.get(unit_id)
        phrase = "" if offset is None else self.phrase(offset)
        return f" ({phrase})" if phrase else ""


def read_text_places(state: Any) -> TextPlaces:
    """The positions the state holds: each argument's anchor, and the moves."""
    provenance = getattr(state, "argument_provenance", None)
    offsets: Dict[str, int] = {}
    if isinstance(provenance, dict):
        for unit_id, entry in provenance.items():
            offset = entry.get("offset") if isinstance(entry, dict) else None
            if isinstance(offset, int) and not isinstance(offset, bool):
                offsets[str(unit_id)] = offset
    return TextPlaces(
        source_length=len(getattr(state, "raw_text", "") or ""),
        offsets=offsets,
        sequence=collect_text_sequence(state),
    )


def text_places_for_act(state: Any) -> Optional[TextPlaces]:
    """The positions only under the armed state; ``None`` keeps main."""
    return read_text_places(state) if text_place_armed(state) else None


def movements_order_block(places: Optional[TextPlaces]) -> str:
    """What the order of the movements is, said above them; empty under off."""
    if places is None:
        return ""
    located = any(places.suffix(unit_id) for unit_id in places.offsets)
    return MOVEMENTS_ORDER_NOTE + (f" {PLACE_NOTE}" if located else "") + "\n\n"


def moves_with_both_ends(
    moves: Tuple[TraceMove, ...], cap: int, text_length: Optional[int]
) -> List[TraceMove]:
    """At most ``cap`` moves in text order, the first and the last included.

    The seats between the two ends go through the same selection as before, so
    the block still spans the document at an unchanged budget.
    """
    if len(moves) <= cap:
        return list(moves)
    inner = moves[1:-1]
    selection = select_for_budget(
        [
            SelectableUnit(unit_id=f"move_{i}", text="", offset=m.offset)
            for i, m in enumerate(inner)
        ],
        cap - 2,
        text_length=text_length,
    )
    chosen = {unit.unit_id for unit in selection.selected}
    kept = [m for i, m in enumerate(inner) if f"move_{i}" in chosen]
    return [moves[0], *kept, moves[-1]]


def move_note(places: TextPlaces, move: TraceMove, rank: int, total: int) -> str:
    """The parenthesis of one sequence line: its place, and which end it is.

    ``rank`` counts from 1 among the ``total`` moves shown, whose two ends are
    the text's own (``moves_with_both_ends``).
    """
    parts = [places.phrase(move.offset)]
    if rank == 1:
        parts.append(FIRST_MOVE_NOTE)
    elif rank == total:
        parts.append(LAST_MOVE_NOTE)
    note = ", ".join(part for part in parts if part)
    return f" ({note})" if note else ""


def ends_block(places: Optional[TextPlaces]) -> str:
    """Act III's two lines: which argument the text opens on, and ends on.

    A side whose move names no argument is left out: an anonymous « the text
    opens on something » is not a fact the writer can use.
    """
    if places is None or places.sequence is None:
        return ""
    moves = places.sequence.moves
    ends = [(FIRST_MOVE_NOTE, moves[0])]
    if len(moves) > 1:
        ends.append((LAST_MOVE_NOTE, moves[-1]))
    lines = []
    for note, move in ends:
        phrase = places.phrase(move.offset)
        if move.arg_ref in places.offsets and phrase:
            lines.append(f"  - {note} : {move.arg_ref}, {phrase}")
    return "\n".join([ACT3_HEADING, *lines]) + "\n\n" if lines else ""
