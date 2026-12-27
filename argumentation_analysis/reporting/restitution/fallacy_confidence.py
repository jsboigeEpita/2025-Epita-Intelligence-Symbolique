"""Experimental fallacy-confidence arms (#4218)."""

import os
from typing import Any, Callable, List, Mapping, Optional, Sequence, TypeVar

from argumentation_analysis.core.fallacy_attribution import confidence_of

ENV_VAR = "ARGUMENTATION_FALLACY_CONFIDENCE"
T = TypeVar("T")


def parse_value(raw: str) -> str:
    value = (raw or "").strip().lower()
    if value in ("", "off"):
        return ""
    if value in ("order", "floor"):
        return value
    raise ValueError(f"{ENV_VAR}={value!r}: expected off, order, or floor")


def from_env() -> str:
    return parse_value(os.environ.get(ENV_VAR, ""))


def arm_of(state: Any) -> str:
    """Use the replay's effective arm when present, including its empty control."""
    if isinstance(state, Mapping):
        replay = state.get("fallacy_confidence_replay_arm")
        return (
            replay
            if replay is not None
            else (state.get("fallacy_confidence_armed", "") or "")
        )
    replay = getattr(state, "fallacy_confidence_replay_arm", None)
    return (
        replay
        if replay is not None
        else (getattr(state, "fallacy_confidence_armed", "") or "")
    )


def is_low(record: Any) -> bool:
    confidence = confidence_of(record)
    return confidence is not None and confidence < 0.7


def order_known(
    items: Sequence[T], confidence: Callable[[T], Optional[float]]
) -> List[T]:
    """Prioritise firm over low, leaving unmeasured entries in their slots."""
    known = [item for item in items if confidence(item) is not None]
    known.sort(key=lambda item: 0 if confidence(item) >= 0.7 else 1)  # type: ignore[operator]
    iterator = iter(known)
    return [next(iterator) if confidence(item) is not None else item for item in items]
