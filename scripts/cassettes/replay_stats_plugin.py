"""Pytest plugin: capture llm_cache counters for the replay lane (#1603).

Active only when ``REPLAY_GATE=1`` (explicit mode — a plain run is
untouched). At session start it resets the ``llm_cache`` counters so the
dump reflects THIS session only; at session finish it writes the counters
to ``REPLAY_STATS_OUT`` (JSON, default ``.cache/replay_stats.json``).

Mid-session resets are neutralized (measured on the first CI replay run
``32057140447``: the cache's own unit tests reset/flip the counters, so a
naive session-finish dump reported ``hit=0 miss_replay=1`` while the log
carried dozens of misses — the tail after the last reset, not the session).
The plugin wraps ``reset_cache_stats`` to accumulate the pre-reset values
into a session total first; tests still observe zeros after their reset
(unchanged outcome), the lane's dump survives. Observer-only, same
principle as the record-mode pass-through.

Child processes are read too (#3766). These counters live in one process,
and band tests run the real CLI in child interpreters: what a child counted
stayed in it, and a band that said ``miss_replay=1`` had missed more raised
in its children. At session start the plugin creates an events directory
and exports its absolute path with the session pid (``REPLAY_CHILD_EVENTS_DIR``,
``REPLAY_SESSION_PID``). Every process under the session that is not the
session itself appends each outcome it counts to its own file there
(``llm_cache.CacheStats.count``), as it is counted — a child that is killed
or crashes keeps what it already reported. At session finish the plugin
adds those files to the top-level counters and keeps the children's share in
a ``children`` block; a line it cannot read is counted
(``malformed_lines``), never dropped in silence. The session writes no event
file: its counters are read directly. Both variables leave the environment
at session finish.

The enforcement lives in ``replay_gate_check.py``, a separate CLI step in
the lane workflow. A ``pytest_sessionfinish`` hook cannot reliably fail
the session's exit status, and embedding the check where it cannot fire
would make the gate look armed when it is not (family #1556: 0 propre is
indistinguishable from 0 débranché).

Load with::

    pytest ... -p scripts.cassettes.replay_stats_plugin
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

_SESSION_TOTALS: dict[str, int] = {
    "hit": 0,
    "miss_record": 0,
    "miss_replay": 0,
    "live": 0,
}

# #2320: same accumulation problem as the counters, same fix — the miss KEY
# PREFIXES must survive mid-session resets too, or the gate can only say "31
# missing", never "these 31". Order preserved, one entry per miss.
_SESSION_MISS_KEYS: list[str] = []

# #3766 — read by ``llm_cache`` in every process under the session.
_CHILD_EVENTS_DIR_ENV = "REPLAY_CHILD_EVENTS_DIR"
_SESSION_PID_ENV = "REPLAY_SESSION_PID"
# One directory per session, under a gitignored root, never deleted: the
# merged figures live in the stats file, the per-child files stay readable.
_CHILD_EVENTS_ROOT_ENV = "REPLAY_CHILD_EVENTS_ROOT"
_child_events_dir: Optional[Path] = None
_env_before: Dict[str, Optional[str]] = {}


def _accumulate(stats: dict[str, int]) -> None:
    import argumentation_analysis.services.llm_cache as llm_cache

    for key in _SESSION_TOTALS:
        _SESSION_TOTALS[key] += int(stats.get(key, 0))
    _SESSION_MISS_KEYS.extend(llm_cache.get_cache_miss_keys())


def _parse_event(line: str) -> Tuple[str, Optional[str]]:
    """One child event: ``[counter]`` or ``[counter, key prefix]``."""
    event = json.loads(line)
    if not isinstance(event, list) or not event or event[0] not in _SESSION_TOTALS:
        raise ValueError(f"not a band event: {line[:80]!r}")
    key = event[1] if len(event) > 1 else None
    if key is not None and not isinstance(key, str):
        raise ValueError(f"not a key prefix: {line[:80]!r}")
    return event[0], key


def _read_child_events(directory: Optional[Path]) -> Dict[str, Any]:
    """What the band's children counted, read from the files they wrote."""
    children: Dict[str, Any] = {
        "reporting": 0,
        "malformed_lines": 0,
        "miss_keys": [],
    }
    for counter in _SESSION_TOTALS:
        children[counter] = 0
    if directory is None:
        return children
    for path in sorted(directory.glob("*.jsonl")):
        reported = False
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                counter, key = _parse_event(line)
            except (ValueError, TypeError):
                children["malformed_lines"] += 1
                continue
            children[counter] += 1
            reported = True
            if key is not None:
                children["miss_keys"].append(key)
        if reported:
            children["reporting"] += 1
    return children


def _release_band_env() -> None:
    global _child_events_dir
    for name, value in _env_before.items():
        if value is None:
            os.environ.pop(name, None)
        else:
            os.environ[name] = value
    _env_before.clear()
    _child_events_dir = None


def pytest_sessionstart(session: Any) -> None:
    global _child_events_dir
    if os.getenv("REPLAY_GATE") != "1":
        return
    import argumentation_analysis.services.llm_cache as llm_cache

    llm_cache.reset_cache_stats()
    _orig_reset = llm_cache.reset_cache_stats

    def accumulating_reset() -> None:
        _accumulate(llm_cache.get_cache_stats())
        _orig_reset()

    llm_cache.reset_cache_stats = accumulating_reset

    # #3766 — children inherit these two variables.
    _child_events_dir = (
        Path(os.getenv(_CHILD_EVENTS_ROOT_ENV, ".cache/replay_child_events")).resolve()
        / f"{os.getpid()}-{time.time_ns()}"
    )
    _child_events_dir.mkdir(parents=True, exist_ok=False)
    for name, value in (
        (_CHILD_EVENTS_DIR_ENV, str(_child_events_dir)),
        (_SESSION_PID_ENV, str(os.getpid())),
    ):
        _env_before[name] = os.environ.get(name)
        os.environ[name] = value


def pytest_sessionfinish(session: Any, exitstatus: Any) -> None:
    if os.getenv("REPLAY_GATE") != "1":
        return
    import argumentation_analysis.services.llm_cache as llm_cache

    _accumulate(llm_cache.get_cache_stats())
    try:
        children = _read_child_events(_child_events_dir)
    finally:
        _release_band_env()
    # Four counters and then two blocks that are not counters.
    stats: Dict[str, Any] = dict(_SESSION_TOTALS)
    for counter in _SESSION_TOTALS:
        stats[counter] += children[counter]
    # (prefix, raised in a child process) — the session's first, in order.
    keys: List[Tuple[str, bool]] = [(prefix, False) for prefix in _SESSION_MISS_KEYS]
    keys += [(prefix, True) for prefix in children["miss_keys"]]
    stats["miss_keys"] = [prefix for prefix, _ in keys]
    stats["children"] = children
    out = Path(os.getenv("REPLAY_STATS_OUT", ".cache/replay_stats.json"))
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(stats, indent=2), encoding="utf-8")
    # Loud one-line summary so the lane log carries the verdict even before
    # the gate check step runs.
    print(
        f"\n[replay-stats] live={stats['live']} hit={stats['hit']} "
        f"miss_record={stats['miss_record']} miss_replay={stats['miss_replay']}"
    )
    if children["reporting"] or children["malformed_lines"]:
        print(
            f"[replay-stats] of which {children['reporting']} child process(es): "
            f"live={children['live']} hit={children['hit']} "
            f"miss_record={children['miss_record']} "
            f"miss_replay={children['miss_replay']}"
            + (
                f"; {children['malformed_lines']} unreadable event line(s)"
                if children["malformed_lines"]
                else ""
            )
        )
    if keys:
        # Gate-side echo: pytest captures the raisers' own logs on green
        # tests, so this is the ONLY place a green-looking run betrays its
        # misses in the raw log (#2320).
        for prefix, in_child in keys[:20]:
            print(
                f"[replay-stats] miss_replay key={prefix}"
                + (" (child process)" if in_child else "")
            )
        if len(keys) > 20:
            print(
                f"[replay-stats] ... {len(keys) - 20} more "
                "(full list in the stats json)"
            )
