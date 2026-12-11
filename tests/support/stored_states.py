"""The one anchor for the recorded campaign states (#3867).

Every witness that reads a stored state resolves it from the repository root
found HERE, never from a count of ``".."``. A file four or five levels below
the root counts differently, and one wrong count climbs above the root: the
glob then matches nothing on every seat, the witness skips, and the skip reads
like "this seat has no states" instead of "this witness cannot see any seat's
states".

``REPO_ROOT`` is found by walking up to the directory that holds
``pytest.ini`` — one anchor, not a depth. Recorded-state and panel locations
are constants here so no witness builds its own path.
"""

from pathlib import Path
from typing import Union

PathLike = Union[str, Path]


def _repository_root() -> Path:
    """The nearest ancestor of this file that holds ``pytest.ini``."""
    for parent in Path(__file__).resolve().parents:
        if (parent / "pytest.ini").is_file():
            return parent
    raise RuntimeError(
        "no pytest.ini above tests/support/stored_states.py: the repository "
        "root cannot be anchored, so stored-state witnesses must not run"
    )


REPO_ROOT = _repository_root()
_RESULTS = REPO_ROOT / "argumentation_analysis" / "evaluation" / "results"

#: The campaign that carries one state per document (gitignored, real corpus).
CAMPAIGN_STATES = _RESULTS / "campaign_2841_lecture" / "04_annexes" / "states"
#: The offline replay state for the detection-confidence scale.
REAL_STATE = _RESULTS / "real_analysis" / "real_A_pipeline_state.json"
#: The stored state the units-index witness reads (seat-specific file name).
FULL_JUDGMENT_STATE = _RESULTS / "full_judgment" / "judge_A_po2023_state.json"
#: Recorded panel cycles and the panel definition (gitignored).
PANEL_CYCLES = _RESULTS / "panel_cycles"
PANEL_V1 = _RESULTS / "panel_v1"


def inside_repository(path: PathLike) -> bool:
    """True when ``path`` resolves to a location inside the repository root."""
    try:
        Path(path).resolve().relative_to(REPO_ROOT)
    except ValueError:
        return False
    return True
