# -*- coding: utf-8 -*-
"""The Dung verdict that bears on the central claim (#3560, queue item 288).

The panel measured a recorded formal result reaching the act text only when
the writer picks it up: on one document of the c27b draws, the Dung
acceptance result was credited by the judge in 4 to 5 passes out of 6, and
one draw out of four dropped it — the document's verdict moved with the
draw (State on #3560, 20/12). A verdict the state holds and the reader may
never see is not the reader's verdict.

So the sentence that carries it is WRITTEN BY THE CODE, after the writer —
the #3884 precedent (the named convergence), for the same reason: a consigne
the writer does not follow is not a rule.

**What it carries.** The verdict of the primary native Dung framework on the
passage that holds the document's central claim. The plain form of #4136:
the passage and what the analysis does with it, never the label (« arg_7 »,
« sémantique preferred », « extension acceptée »).

**What it does NOT carry.**

* a claim the graph does not decide (the passage is not a node of the
  graph): no verdict, no sentence — an honest absence is not a finding;
* a stand-off (``undec``): the graph does not settle the passage, and #3153
  forbids reading it as a rejection;
* a rejection whose attacking passage is not recorded in the document: the
  sentence would name one passage of two, and the missing one is never
  invented;
* the pillars: the central claim proper is the thesis (then the mechanism);
  the pillars are the document's supports, they are counted in the motif and
  not written in the act — an act that enumerates the document's supports is
  the enumeration the issue's « Not » excludes.

All ids are opaque (``arg_N``); only the document's own words reach the act.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence, Tuple

from argumentation_analysis.orchestration.selection import (
    anchored_units_for_named_moves,
    central_claim_seats,
    merged_population_units,
)

from .lens_convergence import in_guillemets, reads_clean, verbatim_anchor
from .native_dung import (
    grounded_labelling,
    select_primary_native,
    sourced_rejection_attacks,
)
from .readability_gate import ReadabilityGate
from .reader_vocabulary_check import check_reader_vocabulary

#: The roles the central claim proper is made of, in the order the act
#: names them. The claim is the FIRST of these that the graph settles.
CLAIM_ROLES = ("thesis", "mechanism", "pillar")

#: The role as the act's sentence names it.
ROLE_PHRASES = {
    "thesis": "la thèse",
    "mechanism": "le mécanisme",
    "pillar": "le pilier",
}

#: The heading of the closing paragraph, when no beat designates the passage.
DUNG_CLAIM_HEADING = "### Ce que l'analyse formelle dit de l'affirmation centrale"

#: The motif's key: the sentence rides the act, the motif is the audit
#: trace (counts only, never a passage) and is archived with the #2046
#: fabrication notes.
DUNG_CLAIM_MOTIF_KEY = "act2_dung_claim_verdict"


@dataclass(frozen=True)
class DungClaimVerdict:
    """One verdict of the primary Dung graph on a claim's passage.

    ``kind`` is ``retained`` (the graph keeps the passage: nothing it
    examines opposes it) or ``rejected`` (the graph settles against it, and
    an attacking passage is recorded). ``passage`` and ``opposing_passage``
    are the document's own words.
    """

    unit_id: str
    roles: Tuple[str, ...]
    kind: str
    passage: str
    opposing_passage: str = ""


def _population(state: Any) -> List[Any]:
    """The units the selector would see — the production population.

    ``merged_population_units`` plus the units the first reading's anchors
    supply, exactly as the per-argument pass assembles them: the central
    claim is seated on a unit of that population, and a unit outside it is
    not a unit the run examined.
    """
    try:
        merged = list(merged_population_units(state))
    except Exception:  # pragma: no cover - a state without units
        return []
    try:
        anchored = list(anchored_units_for_named_moves(state, merged))
    except Exception:  # pragma: no cover - a state without named moves
        anchored = []
    return merged + anchored


def _role_order(roles: Sequence[Dict[str, Any]]) -> int:
    """The rank of the claim's first role in the reading's own order."""
    for role in CLAIM_ROLES:
        for record in roles:
            if str(record.get("role") or "") == role:
                return CLAIM_ROLES.index(role)
    return len(CLAIM_ROLES)


def _role_phrase(roles: Sequence[Dict[str, Any]]) -> str:
    """The claim's roles as the sentence names them."""
    names: List[str] = []
    for role in CLAIM_ROLES:
        if any(str(record.get("role") or "") == role for record in roles):
            names.append(ROLE_PHRASES[role])
    if not names:
        return "l'affirmation centrale"
    if len(names) == 1:
        return names[0]
    return ", ".join(names[:-1]) + " et " + names[-1]


def dung_claim_verdicts(state: Any) -> List[DungClaimVerdict]:
    """The Dung verdicts that bear on the document's central claims.

    Ordered as the reading orders the claims — the thesis, then the
    mechanism, then the pillars — and only the claims the graph settles.
    The passages are the document's own words, located in the document's
    text: a passage the document does not carry gets no verdict here.
    """
    population = _population(state)
    if not population:
        return []
    try:
        seats, _missing, _named = central_claim_seats(state, population)
    except Exception:  # pragma: no cover - a state the seats cannot read
        return []
    if not seats:
        return []
    frameworks = getattr(state, "dung_frameworks", {}) or {}
    primary = select_primary_native(frameworks)
    if primary is None:
        return []
    labelling = grounded_labelling(primary)
    if labelling is None:
        return []
    attacks = sourced_rejection_attacks(state)
    document = str(getattr(state, "raw_text", "") or "")
    provenance = getattr(state, "argument_provenance", {}) or {}
    if not isinstance(provenance, dict):
        provenance = {}

    ordered = sorted(
        seats.items(),
        key=lambda item: (_role_order(item[1]), str(item[0])),
    )
    verdicts: List[DungClaimVerdict] = []
    for unit_id, roles in ordered:
        position = labelling.get(str(unit_id))
        if position not in ("in", "out"):
            # A stand-off is not a verdict (#3153) and an absent node is
            # not one either.
            continue
        role_tuple = tuple(
            str(record.get("role") or "")
            for record in roles
            if str(record.get("role") or "") in ROLE_PHRASES
        )
        if position == "in":
            entry = provenance.get(str(unit_id))
            quote = (
                str(entry.get("source_quote") or "") if isinstance(entry, dict) else ""
            )
            if not quote.strip() or quote not in document:
                continue
            verdicts.append(
                DungClaimVerdict(
                    unit_id=str(unit_id),
                    roles=role_tuple,
                    kind="retained",
                    passage=quote,
                )
            )
            continue
        attack = attacks.get(str(unit_id))
        if not attack:
            # The rejection without its attacking passage cannot be shown.
            continue
        _attacker, attacker_quote, _semantics, target_quote = attack
        verdicts.append(
            DungClaimVerdict(
                unit_id=str(unit_id),
                roles=role_tuple,
                kind="rejected",
                passage=target_quote,
                opposing_passage=attacker_quote,
            )
        )
    return verdicts


def render_dung_claim_sentence(verdict: DungClaimVerdict) -> str:
    """The sentence that carries the verdict — the passage, never the label.

    #4136's plain form: the reader is told what the analysis does with two
    passages, not which semantics decided it.
    """
    role = _role_phrase([{"role": role} for role in verdict.roles])
    if verdict.kind == "rejected":
        return (
            f"L'analyse met en opposition le passage qui porte {role}, "
            f"{in_guillemets(verdict.passage)}, et le passage "
            f"{in_guillemets(verdict.opposing_passage)} : elle écarte le premier."
        )
    return (
        f"L'analyse retient le passage qui porte {role}, "
        f"{in_guillemets(verdict.passage)} : parmi les passages qu'elle "
        "examine, aucun ne s'y oppose."
    )


def _closing(text: str, sentence: str) -> str:
    """The act with the sentence in one closing paragraph of its own."""
    head = text.rstrip("\n")
    return f"{head}\n\n{DUNG_CLAIM_HEADING}\n\n{sentence}"


def _whole_passage_anchor(passage: str, document: str) -> str:
    """The passage itself as the anchor, when it is short enough and the
    document carries it whole.

    ``verbatim_anchor`` needs a stretch long enough to be worth cutting; a
    passage of five words gets nothing from it, and the reader still has
    to be told which passage the verdict bears on. The passage is printed
    only when the document carries it exact and both of its ends fall on a
    word edge — the same rule the anchor applies, without the cut.
    """
    text = passage.strip()
    if not text or len(text) > 240:
        return ""
    at = document.find(text)
    if at < 0 or document.find(text, at + 1) >= 0:
        # Not the document's words, or the document carries it twice: the
        # passage is then not designated, and the motif counts it.
        return ""
    before = document[at - 1] if at else " "
    after = document[at + len(text) : at + len(text) + 1] or " "
    if before.isalnum() or after.isalnum():
        return ""
    return text


def apply_dung_claim_sentences(narrative: str, state: Any) -> Tuple[str, str]:
    """Write the central claim's Dung verdict into the woven act.

    ``(narrative, motif)``. Called on the prose the reader receives, after
    the render contract and the convergence sentences: the count line
    measures the writer's treatment, and the sentence that states a verdict
    comes after it.

    The sentence enters only where the reading guards let it: clean on its
    own, and the act with it reads as it did without (same band, same
    reasons, same reader vocabulary). A sentence the guards refuse is
    counted in the motif and not written — the act never gains a line the
    act's own gate would refuse.

    Twice is once: a sentence already in the act is left where it is.
    Deterministic, no model call.
    """
    verdicts = dung_claim_verdicts(state)
    if not verdicts:
        return narrative, ""
    central = next(
        (verdict for verdict in verdicts if "thesis" in verdict.roles),
        verdicts[0],
    )
    carried = 1
    counted = len(verdicts)
    sentence = render_dung_claim_sentence(central)
    document = str(getattr(state, "raw_text", "") or "")
    anchor = verbatim_anchor(
        central.passage,
        document,
        admit=lambda printed: reads_clean(
            sentence.replace(in_guillemets(central.passage), in_guillemets(printed))
        ),
    )
    if not anchor:
        whole = _whole_passage_anchor(central.passage, document)
        if whole and reads_clean(
            sentence.replace(in_guillemets(central.passage), in_guillemets(whole))
        ):
            anchor = whole
    if not anchor:
        return narrative, (
            f"{counted} verdict(s) de l'affirmation centrale, 0 écrit : "
            "le passage du document n'a pas pu être cité tel quel."
        )
    printed = sentence.replace(in_guillemets(central.passage), in_guillemets(anchor))
    if printed in narrative:
        return narrative, (
            f"{counted} verdict(s) de l'affirmation centrale, 1 déjà présente "
            "(écrite deux fois, une seule fois)."
        )
    gate = ReadabilityGate()
    verdict_band = gate.check_body(narrative)
    vocabulary = check_reader_vocabulary(narrative)
    placed = _in_the_beat(narrative, printed, anchor)
    if placed is None:
        placed = _closing(narrative, printed)
    if (
        gate.check_body(placed) == verdict_band
        and check_reader_vocabulary(placed) == vocabulary
    ):
        return placed, (
            f"{counted} verdict(s) de l'affirmation centrale, {carried} écrit "
            f"({central.kind}) ; {counted - carried} compte(s) sans phrase."
        )
    return narrative, (
        f"{counted} verdict(s) de l'affirmation centrale, 0 écrit : les "
        "gardes de lecture refusent la phrase (l'acte doit se lire comme "
        "avant)."
    )


def _in_the_beat(text: str, sentence: str, anchor: str) -> Optional[str]:
    """The act with ``sentence`` closing the beat that designates the
    passage — or ``None`` when no beat does.

    The convergence's own rule (#3884): a beat designates the passage when
    it repeats four consecutive words of it. Anything looser would tie the
    verdict to a paragraph that speaks of another passage.
    """
    from .lens_convergence import _in_the_beat as _beat

    return _beat(text, sentence, anchor)
