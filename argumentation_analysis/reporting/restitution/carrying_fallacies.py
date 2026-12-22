"""Read which central claims the speaker's flagged passages state (#4079).

No model call and no JVM. The geometry is the state's own: unit extents come
from ``shared_state.unit_extent`` and central-claim numbering comes from
``orchestration.selection``; neither is reimplemented here. The French block
and evidence-line suffixes live here because both act writers consume them.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from .cited_units import truncate_at_boundary
from argumentation_analysis.core.shared_state import unit_extent
from argumentation_analysis.orchestration.selection import (
    central_claim_records,
    first_reading_absence,
    merged_population_units,
    speaker_target_unit_ids,
)

CARRYING_FALLACIES_OFF = "off"
CARRYING_FALLACIES_ON = "on"
CARRYING_FALLACIES_ENV_VAR = "ARGUMENTATION_CARRYING_FALLACIES"
CLAIM_READING_CAP = 180
CLAIM_ROLES = ("thesis", "mechanism", "pillar")

# The ordered fact and its two degenerate cases, one producer for both acts.
BLOCK_HEAD = "PROCÉDÉS ET AFFIRMATIONS CENTRALES — "
BLOCK_ALL = (
    BLOCK_HEAD + "tous les passages qui portent un procédé du locuteur énoncent une "
    "affirmation centrale (thèse, mécanisme ou pilier) : la ligne de chacun la "
    "nomme. Il n'y a donc aucune hiérarchie à établir entre les passages."
)
BLOCK_NONE = (
    BLOCK_HEAD + "aucun des passages qui portent un procédé du locuteur n'énonce "
    "d'affirmation centrale : aucune affirmation centrale n'a été lue dans ces "
    "passages. Il n'y a donc aucune hiérarchie à établir entre les passages."
)
BLOCK_MIXED_SINGULAR = (
    "d'abord le passage qui porte un procédé du locuteur et énonce une "
    "affirmation centrale (thèse, mécanisme ou pilier) : sa ligne la nomme."
)
BLOCK_MIXED_PLURAL = (
    "d'abord les passages qui portent un procédé du locuteur et énoncent une "
    "affirmation centrale (thèse, mécanisme ou pilier) : la ligne de chacun la "
    "nomme."
)
BLOCK_MIXED_INSTRUCTION = (
    "Consigne : traite d'abord ce premier groupe et dis en une phrase sur quoi "
    "repose l'argument dans ces passages. Le procédé porte sur le passage : ne "
    "conclus pas que l'affirmation centrale tombe avec lui."
)
BLOCK_MIXED_INSTRUCTION_ONE = (
    "Consigne : traite d'abord ce passage et dis en une phrase sur quoi repose "
    "l'argument. Le procédé porte sur le passage : ne conclus pas que "
    "l'affirmation centrale tombe avec lui."
)


def parse_carrying_fallacies_value(
    raw: str, env_var: str = CARRYING_FALLACIES_ENV_VAR
) -> str:
    """The switch's closed vocabulary; blank is off, an unknown value refuses.

    This is the parser half of the setup convention of
    ``parse_formal_priority_value``: production resolves it before the DAG,
    and the acts read the resolved value from the state, never the environment.
    """
    value = (raw or "").strip().lower()
    if not value or value == CARRYING_FALLACIES_OFF:
        return CARRYING_FALLACIES_OFF
    if value == CARRYING_FALLACIES_ON:
        return CARRYING_FALLACIES_ON
    raise ValueError(
        f"{env_var}={value!r} is not a recognised arm "
        "(arms: ['off', 'on']) — refusing to run an ambiguous arm "
        "of the paired draw"
    )


def carrying_fallacies_from_env(
    env_var: str = CARRYING_FALLACIES_ENV_VAR,
) -> str:
    """Read the switch once, at pipeline setup; never from an act."""
    return parse_carrying_fallacies_value(os.environ.get(env_var, ""), env_var=env_var)


def carrying_fallacies_state_value(arm: str) -> str:
    """The arm as the state names it: ``""`` is the control."""
    return "" if arm == CARRYING_FALLACIES_OFF else arm


def carrying_fallacies_armed(state: Any) -> bool:
    """Read the arm the setup recorded on the state, never an environment pin."""
    return (
        getattr(state, "carrying_fallacies_armed", CARRYING_FALLACIES_OFF)
        == CARRYING_FALLACIES_ON
    )


@dataclass(frozen=True)
class CarryingClaim:
    """One central claim of a flagged unit, including its recorded reading."""

    role: str
    index: int
    reading: str = ""


@dataclass(frozen=True)
class CarryingFallacyUnit:
    """A speaker-flagged unit and the claims it states by recorded overlap."""

    unit_id: str
    claims: Tuple[CarryingClaim, ...] = ()


@dataclass
class CarryingFallacyReading:
    """The real result, or why no result is available; never a model verdict."""

    reading_absence: Optional[str] = None
    flagged_units: Tuple[CarryingFallacyUnit, ...] = ()
    unlocated_claims: Tuple[Dict[str, Any], ...] = ()
    claims_by_unit: Dict[str, Tuple[CarryingClaim, ...]] = field(default_factory=dict)

    @property
    def status(self) -> str:
        if self.reading_absence is not None:
            return "no_first_reading"
        return "read" if self.flagged_units else "no_speaker_fallacy"

    @property
    def units_stating_claims(self) -> int:
        return sum(1 for unit in self.flagged_units if unit.claims)

    @property
    def role_counts(self) -> Dict[str, int]:
        return {
            role: sum(
                1
                for unit in self.flagged_units
                for claim in unit.claims
                if claim.role == role
            )
            for role in CLAIM_ROLES
        }

    @property
    def has_claim(self) -> Dict[str, bool]:
        return {unit.unit_id: bool(unit.claims) for unit in self.flagged_units}


def read_carrying_fallacies(state: Any) -> CarryingFallacyReading:
    """Join each speaker-flagged unit to every central claim it states.

    A claim is stated when the overlap covers at least half of the shorter of
    the unit's and the claim's extents. No valid claim offset means unlocated,
    never a guessed unit. An absent reading and a speaker-fallacy-free state
    are distinct results.
    """
    absence = first_reading_absence(state)
    if absence is not None:
        return CarryingFallacyReading(reading_absence=absence)
    population = merged_population_units(state)
    claims, unlocated = central_claim_records(state)
    located = [claim for claim in claims if claim["extent"] is not None]
    extents: Dict[str, Tuple[int, int]] = {}
    for unit in population:
        extent = unit_extent(unit, str(unit.text or ""))
        if extent is not None:
            extents[str(unit.unit_id)] = extent
    flagged: List[CarryingFallacyUnit] = []
    by_unit: Dict[str, Tuple[CarryingClaim, ...]] = {}
    for unit_id in sorted(speaker_target_unit_ids(state, population)):
        extent = extents.get(unit_id)
        found: List[CarryingClaim] = []
        if extent is not None:
            for claim in located:
                claim_start, claim_end = claim["extent"]
                overlap = min(extent[1], claim_end) - max(extent[0], claim_start)
                if overlap <= 0:
                    continue
                shorter = min(extent[1] - extent[0], claim_end - claim_start)
                if overlap * 2 >= shorter:
                    found.append(
                        CarryingClaim(
                            role=str(claim["role"]),
                            index=int(claim["index"]),
                            reading=str(claim["reading"] or ""),
                        )
                    )
        found.sort(key=lambda claim: (CLAIM_ROLES.index(claim.role), claim.index))
        by_unit[unit_id] = tuple(found)
        flagged.append(CarryingFallacyUnit(unit_id=unit_id, claims=tuple(found)))
    return CarryingFallacyReading(
        flagged_units=tuple(flagged),
        unlocated_claims=tuple(unlocated),
        claims_by_unit=by_unit,
    )


def bounded_claim_reading(claim: CarryingClaim) -> str:
    """The claim's own recorded reading, bounded and quotation-safe."""
    text = truncate_at_boundary(
        claim.reading or "lecture non enregistrée", CLAIM_READING_CAP
    )
    # One evidence line: a reading that carries a paragraph break must not
    # turn into a second line the writer could take for another instruction.
    return " ".join(text.split())


def claim_sentence(claim: CarryingClaim) -> str:
    """Name the role and the claim's own reading, not its number or unit id."""
    role = {
        "thesis": "la thèse",
        "mechanism": "le mécanisme",
        "pillar": "un pilier",
    }[claim.role]
    return f"Ce passage énonce {role} : « {bounded_claim_reading(claim)} »."


def claim_suffix(claims: Tuple[CarryingClaim, ...]) -> str:
    """The exact addition to one Act II/III procédé line when armed.

    A dash separates it from the line's own text, which may or may not end
    with punctuation; the suffix is empty when the passage states no claim.
    """
    if not claims:
        return ""
    return " — " + " ".join(claim_sentence(claim) for claim in claims)


def carrying_fallacies_for_act(state: Any) -> Optional[CarryingFallacyReading]:
    """The reader's result only under the armed state; ``None`` keeps main."""
    return read_carrying_fallacies(state) if carrying_fallacies_armed(state) else None


def ordered_fact(reading: CarryingFallacyReading) -> str:
    """The ordered fact, or one of its two no-hierarchy cases, in plain French."""
    total = len(reading.flagged_units)
    carrying = reading.units_stating_claims
    if reading.reading_absence is not None or total == 0:
        return ""
    if carrying == total:
        return BLOCK_ALL
    if carrying == 0:
        return BLOCK_NONE
    others = total - carrying
    first = BLOCK_MIXED_SINGULAR if carrying == 1 else BLOCK_MIXED_PLURAL
    instruction = (
        BLOCK_MIXED_INSTRUCTION_ONE if carrying == 1 else BLOCK_MIXED_INSTRUCTION
    )
    if others == 1:
        rest = (
            f"Ensuite {others} autre passage porte un procédé du locuteur ; "
            "aucune affirmation centrale n'a été lue dans ce passage."
        )
    else:
        rest = (
            f"Ensuite {others} autres passages portent un procédé du locuteur ; "
            "pour chacun, aucune affirmation centrale n'a été lue dans ce passage."
        )
    return f"{BLOCK_HEAD}{first} {rest}\n{instruction}"


def carrying_fallacies_block(reading: Optional[CarryingFallacyReading]) -> str:
    """The one block both acts insert; empty under off and under no result."""
    if reading is None:
        return ""
    fact = ordered_fact(reading)
    return fact + "\n\n" if fact else ""
