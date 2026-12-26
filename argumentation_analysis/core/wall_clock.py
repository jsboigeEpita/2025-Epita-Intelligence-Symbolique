"""One factor for every time limit that surrounds a model call.

The pipeline's limits (phase budgets, per-call caps, walk and check limits)
were set on hosted models that write one to two hundred tokens a second. A
model served on the seat writes about 35, behind a few slots shared by every
phase: under the same limits its phases are cut, and a cut phase reads like a
missing analysis. The limits keep their proportions, so one factor moves them
together instead of a dozen values re-tuned by hand.

``LLM_WALL_CLOCK_SCALE`` unset, blank or ``1``: every limit is what it was.
"""

import math
import os
from typing import TypeVar

WALL_CLOCK_SCALE_ENV = "LLM_WALL_CLOCK_SCALE"

_Seconds = TypeVar("_Seconds", int, float)


def wall_clock_scale() -> float:
    """The declared factor; a value that is not a finite number above 0 raises.

    Read at each use, never at import: the checkout's ``.env`` may be loaded
    after the modules that hold the limits.
    """
    raw = (os.environ.get(WALL_CLOCK_SCALE_ENV) or "").strip()
    if not raw:
        return 1.0
    try:
        value = float(raw)
    except ValueError:
        value = math.nan
    if not (math.isfinite(value) and value > 0):
        raise ValueError(
            f"{WALL_CLOCK_SCALE_ENV}={raw!r} is not a finite number above 0; "
            "unset it to keep the limits as they are"
        )
    return value


def scaled(seconds: _Seconds) -> _Seconds:
    """``seconds`` under the declared factor; untouched, type included, at 1."""
    factor = wall_clock_scale()
    return seconds if factor == 1.0 else seconds * factor  # type: ignore[return-value]
