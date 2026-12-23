"""Which units Act II's prompt lists (#4117).

On a long document most units were never handed to a detector: their entry
holds their text and nothing else. The control arm (``all``) lists every one
of them. ``found`` leaves out the never-examined units on which no reader
recorded anything and says how many they are, once. A unit another block names
(first reading, text sequence, convergence) keeps its line in the legend.

No model call and no JVM. The switch follows the convention of
``carrying_fallacies``: resolved once at pipeline setup, read from the state.
"""

from __future__ import annotations

import os
from typing import Any

ACT2_UNITS_ALL = "all"
ACT2_UNITS_FOUND = "found"
ACT2_UNITS_ENV_VAR = "ARGUMENTATION_ACT2_UNITS"


def parse_act2_units_value(raw: str, env_var: str = ACT2_UNITS_ENV_VAR) -> str:
    """The switch's closed vocabulary; blank is ``all``, an unknown value refuses."""
    value = (raw or "").strip().lower()
    if not value or value == ACT2_UNITS_ALL:
        return ACT2_UNITS_ALL
    if value == ACT2_UNITS_FOUND:
        return ACT2_UNITS_FOUND
    raise ValueError(
        f"{env_var}={value!r} is not a recognised arm "
        f"(arms: {[ACT2_UNITS_ALL, ACT2_UNITS_FOUND]}) — refusing to run an "
        "ambiguous arm of the paired draw"
    )


def act2_units_from_env(env_var: str = ACT2_UNITS_ENV_VAR) -> str:
    """Read the switch once, at pipeline setup; never from an act."""
    return parse_act2_units_value(os.environ.get(env_var, ""), env_var=env_var)


def act2_units_state_value(arm: str) -> str:
    """The arm as the state names it: ``""`` is the control."""
    return "" if arm == ACT2_UNITS_ALL else arm


def only_units_with_findings(state: Any) -> bool:
    """Read the arm the setup recorded on the state, never the environment."""
    return getattr(state, "act2_units_armed", "") == ACT2_UNITS_FOUND


def carries_a_finding(unit: Any) -> bool:
    """Whether any reader recorded something on this unit (``ArgEvidence``).

    An examination that came back clean is a finding (#3558), and so is the
    document's own statement that the passage is not established (#3590).
    """
    return bool(
        unit.fallacies
        or unit.counter_args
        or unit.coverage_lines
        or unit.coverage_procedes
        or unit.dung_rejected
        or unit.indeterminate
        or unit.quality_available
        or unit.per_argument_retained is not None
    )


__all__ = [
    "ACT2_UNITS_ALL",
    "ACT2_UNITS_ENV_VAR",
    "ACT2_UNITS_FOUND",
    "act2_units_from_env",
    "act2_units_state_value",
    "carries_a_finding",
    "only_units_with_findings",
    "parse_act2_units_value",
]
