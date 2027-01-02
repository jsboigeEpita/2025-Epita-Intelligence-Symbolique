#!/usr/bin/env python3
"""#3545 (item 109) — the free replay of Acte III's DeLP coverage block.

Reads recorded states, builds the Acte III evidence twice — once with the
DeLP coverage projector, once with it removed — and prints, per document, how
many DeLP rule lines the prompt states the FOL coverage of, and the prompt's
growth in characters. No LLM call, no JVM, no network; counts and opaque
labels only.

Since #4322 the coverage goes to the annex and no longer to the writer: the
expected answer is ``stated=0 growth=0``. Any other figure says the block is
back in the prompt.

What "before" means, exactly
----------------------------
Before is the same code with ONE projector missing: the collector is wrapped
to drop the coverage finding, so the salience ranking inside
``build_act3_evidence`` is computed on the same population the branch would
have computed before this projector existed. The growth measured here is
therefore the whole effect of enabling the projector (its block, and whatever
its absence changed in the ranking) — not the width of one line. A reader that
only wanted the block's width can read the ``stated`` count.

Labels are ``_common.doc_labels`` (#3910): ``d<N>`` is the document's
position in the panel file when ``--panel-file`` is given or the cycle
recorded one, ``s<N>`` the alphabetical order of the state files otherwise.
The ``labels:`` line names the panel file, and one that cannot be read is
refused (exit ``2``). A label maps to no document outside this seat.

Usage::

    python scripts/panel/act3_delp_coverage_replay.py <states-dir> [<states-dir> ...]         [--panel-file <panel.txt>]

Exit codes: ``0`` the replay ran; ``2`` no state file was loaded — which is no
measure at all, not a zero — or the panel file could not be read.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any, Dict, List, Mapping, Tuple

if str(Path(__file__).resolve().parents[2]) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from argumentation_analysis.orchestration.delp_derivation import (  # noqa: E402
    KIND_RULE,
    read_delp_record,
)
from argumentation_analysis.reporting.restitution import (  # noqa: E402
    act3_conclusion_plugin as plugin,
)

# The loader is the census's own (#2353): one definition of "which files are
# states", so two replays over one directory never disagree on the panel.
from scripts.panel import _common  # noqa: E402
from scripts.panel.delp_derivation_census import load_named_states  # noqa: E402

EXIT_OK, EXIT_NO_STATES = 0, 2

#: The collector as the module defines it. Captured once: the "before" world
#: installs :func:`_without` under the module name, and a collector that read
#: the module name would call itself until the stack fell over.
_ORIGINAL_COLLECTOR = plugin._collect_structured_arg_findings


def _without(state: Any) -> List[Any]:
    """The collector's findings minus the DeLP coverage one."""
    return [
        finding
        for finding in _ORIGINAL_COLLECTOR(state)
        if finding.label != plugin._DELP_COVERAGE_LABEL
    ]


def _git(root: Path, *args: str) -> str | None:
    """One read-only git query; ``None`` when git is absent or the query fails."""
    import subprocess

    try:
        done = subprocess.run(
            ["git", "-C", str(root), *args],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.strip() if done.returncode == 0 else None


def _checkout(root: Path) -> Tuple[str, str]:
    """``(head, dirty)`` of the checkout rooted AT ``root`` — never of the repo
    that merely encloses it.

    ``git -C <dir> rev-parse HEAD`` climbs to the enclosing repository when
    ``<dir>`` is not a worktree top-level, so an instrument extracted into a
    scratch directory under another checkout would print that checkout's HEAD
    and status (cross-review of #3871, measured). The header (#2353) names the
    commit of the code that RAN: a root that is not its own top-level reports
    ``unknown`` rather than borrowing a stranger's HEAD.
    """
    top = _git(root, "rev-parse", "--show-toplevel")
    if top is None or Path(top).resolve() != root.resolve():
        return "unknown", "unknown"
    head = _git(root, "rev-parse", "--short", "HEAD") or "unknown"
    status = _git(root, "status", "--porcelain")
    dirty = "unknown" if status is None else ("true" if status else "false")
    return head, dirty


def provenance(argv: List[str], directories: List[Path], loaded: int) -> str:
    """The #2353 header: which code, which command, how many states.

    Nothing here is corpus-derived: a path, two shas, two counts. The digests
    are cut to twelve characters. The model-call count is stated because the
    replay makes none, not because a counter measured it.
    """
    import hashlib

    root = Path(__file__).resolve().parents[2]
    instrument = Path(__file__).resolve()
    try:
        name = instrument.relative_to(root).as_posix()
    except ValueError:  # pragma: no cover — the instrument outside a checkout
        name = str(instrument)
    head, dirty = _checkout(root)
    digest = hashlib.sha256(instrument.read_bytes()).hexdigest()[:12]
    return (
        f"provenance: python {name} {' '.join(argv)} | "
        f"head={head} | dirty={dirty} | instrument_sha256={digest} "
        f"| states dirs={len(directories)} | state files loaded={loaded} "
        "| model calls: 0 (the replay makes none)"
    )


def _prompt(plugin_collector: Any, state: Any) -> str:
    """The Acte III prompt with the collector the caller chose installed."""
    original = plugin._collect_structured_arg_findings
    plugin._collect_structured_arg_findings = plugin_collector
    try:
        evidence = plugin.build_act3_evidence(state)
        return plugin.build_act3_prompt(evidence)
    finally:
        plugin._collect_structured_arg_findings = original


def _stated(prompt: str, label: str | None = None) -> int:
    """The rule lines the prompt states a coverage for, on the coverage label's line.

    ``label`` exists for the witness: the block is found by the words the
    projector wrote, and a test that could only pass with the production
    label in the plugin would pin nothing.
    """
    marker = plugin._DELP_COVERAGE_LABEL if label is None else label
    line = next((row for row in prompt.splitlines() if marker in row), "")
    return line.count("(règle stricte)") + line.count("(règle défaisable)")


def measure(raw: Mapping[str, Any]) -> Dict[str, int]:
    """One document: its rule lines, how many the prompt states, the growth."""
    from types import SimpleNamespace

    state = SimpleNamespace(**dict(raw))
    rules = [d for d in read_delp_record(raw).derivations if d.kind == KIND_RULE]
    before = _prompt(_without, state)
    after = _prompt(_ORIGINAL_COLLECTOR, state)
    return {
        "rule_lines": len(rules),
        "stated": _stated(after),
        "stated_before": _stated(before),
        "prompt_before": len(before),
        "prompt_after": len(after),
        "growth": len(after) - len(before),
    }


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("states", nargs="+", help="directories of recorded states")
    parser.add_argument(
        "--panel-file",
        type=Path,
        default=None,
        help="the panel's ids, one per line: a label is then the panel position (d<N>)",
    )
    args = parser.parse_args(argv)
    directories = [Path(item) for item in args.states]
    shown = list(sys.argv[1:]) if argv is None else list(argv)

    missing = [str(path) for path in directories if not path.is_dir()]
    if missing:
        print("not a directory: " + ", ".join(missing))
        return EXIT_NO_STATES
    try:
        panel, panel_file = _common.resolve_panel(directories[0], args.panel_file)
    except ValueError as exc:
        print(f"panel file refused: {exc}")
        return EXIT_NO_STATES
    loaded = list(load_named_states(directories))
    print(provenance(shown, directories, len(loaded)))
    print(_common.labels_note(panel_file))
    if not loaded:
        print("no state file loaded - this is not a zero, it is no measure")
        return EXIT_NO_STATES

    totals = {
        "rule_lines": 0,
        "stated": 0,
        "stated_before": 0,
        "prompt_before": 0,
        "prompt_after": 0,
        "growth": 0,
    }
    for label, _doc, raw in _common.labelled(loaded, panel):
        counts = measure(raw)
        legend = " ".join(f"{key}={value}" for key, value in counts.items())
        print(f"{label}: {legend}")
        for key in totals:
            totals[key] += counts[key]
    legend = " ".join(f"{key}={value}" for key, value in totals.items())
    print("TOTAL " + legend)
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
