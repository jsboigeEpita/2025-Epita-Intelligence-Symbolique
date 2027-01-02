"""What the report's writers receive of the debate (#4431).

Acts II and III read the same exchanges: each one reaches them with the
passage it is about. One home for the two acts.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, List, Mapping

from argumentation_analysis.core.document_voices import EXCHANGE, unit_mentions
from argumentation_analysis.core.fallacy_attribution import (
    REPORTED_POSITION_QUALIFIER,
    reported_position_qualifier,
)

from .cited_units import (
    CITED_UNIT_TEXT_CAP,
    OWN_SENTENCE_CAP,
    truncate_at_boundary,
    unit_statement_and_quote,
)


@dataclass(frozen=True)
class DebateExchange:
    """One exchange of the debate, on one argument of the document.

    ``passage`` is the document's own words, or the argument as we state it
    when its unit quotes nothing; it is empty when the debate named no
    argument. ``voices`` names who answers whom in a passage several voices
    share (#4435); a passage of one voice gets its mention with the prompt's
    other quotations (``say_who_speaks``).
    """

    point: str
    rebuttal: str
    passage: str = ""
    reported: bool = False
    voices: str = ""


def collect_debate(state: Any, limit: int) -> List[DebateExchange]:
    """The first ``limit`` exchanges the debate wrote; an empty one is left out."""
    texts = getattr(state, "identified_arguments", None)
    texts = texts if isinstance(texts, Mapping) else {}
    mentions = unit_mentions(state)
    out: List[DebateExchange] = []
    for transcript in getattr(state, "debate_transcripts", None) or ():
        if not isinstance(transcript, Mapping):
            continue
        for exchange in transcript.get("exchanges") or ():
            if not isinstance(exchange, Mapping):
                continue
            point, rebuttal = (
                truncate_at_boundary(exchange.get(key) or "", OWN_SENTENCE_CAP)
                for key in ("point", "rebuttal")
            )
            if not point and not rebuttal:
                continue
            unit_id = str(exchange.get("argument_id") or "")
            statement, quoted = unit_statement_and_quote(texts.get(unit_id))
            passage = " ".join((quoted or statement).split())
            mention = mentions.get(unit_id, "")
            out.append(
                DebateExchange(
                    point=point,
                    rebuttal=rebuttal,
                    passage=truncate_at_boundary(passage, CITED_UNIT_TEXT_CAP),
                    reported=bool(reported_position_qualifier(state, unit_id)),
                    voices=mention if EXCHANGE in mention else "",
                )
            )
            if len(out) >= limit:
                return out
    return out


def debate_line(number: int, exchange: DebateExchange) -> str:
    """One exchange as a line of a writer's prompt."""
    head = f"  - DÉBAT (échange {number})"
    if exchange.passage:
        head += f", sur le passage « {exchange.passage} »"
        if exchange.voices:
            head += f" {exchange.voices}"
        if exchange.reported:
            head += f" {REPORTED_POSITION_QUALIFIER}"
    parts = [
        f"{said} « {reply} »"
        for said, reply in (
            ("défense", exchange.point),
            ("objection", exchange.rebuttal),
        )
        if reply
    ]
    return f"{head} : {' / '.join(parts)}."
