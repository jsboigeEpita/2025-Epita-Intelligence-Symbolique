"""The journal of a panel draw's pipeline runs (#4111).

``pipeline.json`` records one draw: the identity fixed at its first launch and
a ``runs`` list with one entry per launch. A resume reads it, closes a run whose
writer died before the run was recorded, and runs only the documents the cycle
does not hold. Whether a writer is still alive is not decided here: the caller
takes the writer lock first (``scripts/dataset/writer_lock.py``).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence

#: How a run whose final record never came is closed.
WRITER_GONE = "writer gone"

#: What a draw with a cut or repeated document says next to its spend.
NOT_IN_SUM = (
    "a document cut in the middle by a stop or a crash, or run again, was paid "
    "and is not in this sum"
)


def new_run(
    at_start: Mapping[str, Any],
    started: str,
    started_ts: float,
    output_root: Path,
    log: Path,
    planned: Sequence[str],
) -> Dict[str, Any]:
    """The entry written before a launch; its end fields are filled after it."""
    return {
        "started": started,
        "started_ts": started_ts,
        "head": at_start["head"],
        "dirty": at_start.get("dirty"),
        "head_after": None,
        "rc": None,
        "stopped": None,
        "output_root": str(output_root),
        "log": str(log),
        "planned": list(planned),
        "documents": [],
    }


def resume_refusal(
    record: Mapping[str, Any], changed: Sequence[str], dirty_now: bool
) -> Optional[str]:
    """Why the draw cannot be resumed, or ``None``. ``changed`` names what
    differs from the identity recorded at the first launch."""
    runs = record.get("runs")
    if (
        not isinstance(runs, list)
        or not runs
        or not all(isinstance(run, dict) for run in runs)
    ):
        return "the pipeline record holds no runs"
    if changed:
        return f"changed since the first run: {', '.join(changed)}"
    if dirty_now or any(run.get("dirty") for run in runs):
        return (
            "tracked files differ from the commit: the documents would not all "
            "run the same code"
        )
    head = record.get("head")
    if any(
        run.get("head") != head or run.get("head_after") not in (head, None)
        for run in runs
    ):
        return "HEAD moved during an earlier run"
    return None


def cut_run(runs: Sequence[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """The last run, when its end was never recorded."""
    last = runs[-1]
    if last.get("rc") is None and not last.get("stopped"):
        return last
    return None


def not_yet_attributed(
    kept: Sequence[str], earlier_runs: Sequence[Mapping[str, Any]]
) -> List[str]:
    """The kept documents no earlier run is credited with."""
    done = {doc for run in earlier_runs for doc in run.get("documents") or []}
    return [doc for doc in kept if doc not in done]
