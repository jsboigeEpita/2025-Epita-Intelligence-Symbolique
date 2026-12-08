#!/usr/bin/env python3
"""#3560 (item 103) — the free census of the formal findings the writer did not count.

Reads recorded states, makes no LLM call, prints counts and the repository's
own frame labels only. Label: ``_common.doc_labels`` (#3910) — ``d<N>`` is the document's position in the panel file when ``--panel-file`` is given or the cycle recorded one, ``s<N>`` sorted state-file order otherwise. The ``labels:`` line names the
panel file; one that cannot be read is refused, exit ``2``. The label maps
to no document outside this seat. The output opens
with its provenance (#2353): which code, which command, how many states — so
that two replays from two seats can be compared, or seen not to compare.

**What it measures.** The Act III prompt hands the writer every structured
finding; the render contract (:mod:`act3_render_contract`) reads the writer's
counted sentence back. This census reads the same contract and counts:

- the findings the prompt handed over, per frame;
- the frames the writer **counted** and the ones it did not;
- the length the act would carry if the uncounted findings' statements were
  carried with it (the wording of the sentence excluded);
- how much of that text is corpus the statement quotes.

**What it does NOT measure.** Whether a prose renders a finding. No lexical
measure of « rendered » is proven on this channel (64b's probes read 0 of 10
and were classed an unproven instrument), so the by-eye reading stays the
authority. The presence printed here is a presence, not a rendering.

It is not the prompt-side census (``scripts/audit/reach_census.py`` asks
whether the prompt carries a capability at all): this one asks what the
writer did with the findings the prompt already carried.

Usage::

    python scripts/panel/act3_uncounted_findings_census.py <states-dir> [<states-dir> ...]

Exit codes: ``0`` the census was read; ``2`` no state file was loaded — which
is not a zero, it is no measure at all.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List, Mapping, Sequence, Tuple

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.panel._common import (  # noqa: E402
    docs_in,
    labelled,
    labels_note,
    resolve_panel,
    load_state,
    render_provenance,
)

from argumentation_analysis.reporting.restitution.act3_conclusion_plugin import (  # noqa: E402
    build_act3_evidence,
)
from argumentation_analysis.reporting.restitution.act3_render_contract import (  # noqa: E402
    read_act3_render_contract,
)

EXIT_OK, EXIT_NO_STATES = 0, 2

#: A statement quotes the corpus it analyses; this counts the quoted share.
QUOTED = re.compile(r"«[^»]*»")


def measure(raw: Mapping[str, Any]) -> Dict[str, Any]:
    """What one recorded state says about its uncounted formal findings.

    Counts only — no statement, no quote, no corpus text leaves this function.
    """
    narrative = str(raw.get("act3_conclusion") or "")
    evidence = build_act3_evidence(SimpleNamespace(**raw))
    reading = read_act3_render_contract(narrative, evidence)
    uncounted = {lens.capability for lens in reading.silent}
    wrong_total = {lens.capability for lens in reading.wrong_total}
    findings = list(evidence.structured_findings)
    carried = [f for f in findings if f.capability in uncounted]
    statement_chars = sum(len(f.statement) for f in carried)
    quoted_chars = sum(len(m) for f in carried for m in QUOTED.findall(f.statement))
    quote_groups = sum(len(QUOTED.findall(f.statement)) for f in carried)
    present = sum(1 for f in carried if f.statement and f.statement in narrative)
    return {
        "has_act": bool(narrative),
        "act_chars": len(narrative),
        "findings": len(findings),
        "frames": len({f.capability for f in findings}),
        "uncounted_frames": len(uncounted),
        "wrong_total_frames": len(wrong_total),
        "uncounted_findings": len(carried),
        "statement_chars": statement_chars,
        "quoted_chars": quoted_chars,
        "quote_groups": quote_groups,
        "present_in_act": present,
        "frame_pairs": {f.capability for f in findings},
        "frames_per_pair": {
            capability: sum(1 for f in findings if f.capability == capability)
            for capability in {f.capability for f in findings}
        },
    }


def per_state(measures: Mapping[str, Any], label: str) -> str:
    """One line per state: counts only."""
    if not measures["has_act"]:
        return (
            f"{label}: no Act III recorded "
            f"(findings={measures['findings']} frames={measures['frames']})"
        )
    return (
        f"{label}: act_chars={measures['act_chars']} "
        f"findings={measures['findings']} frames={measures['frames']} "
        f"uncounted_frames={measures['uncounted_frames']} "
        f"wrong_total_frames={measures['wrong_total_frames']} "
        f"uncounted_findings={measures['uncounted_findings']} "
        f"statement_chars={measures['statement_chars']} "
        f"quoted_chars={measures['quoted_chars']} "
        f"quote_groups={measures['quote_groups']} "
        f"statement_present_in_act={measures['present_in_act']}"
    )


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
    shown: List[str] = list(sys.argv[1:]) if argv is None else list(argv)
    missing = [str(path) for path in directories if not path.is_dir()]
    if missing:
        print("not a directory: " + ", ".join(missing))
        return EXIT_NO_STATES

    try:
        panel, panel_file = resolve_panel(directories[0], args.panel_file)
    except ValueError as exc:
        print(f"panel file refused: {exc}")
        return EXIT_NO_STATES
    named: List[Tuple[str, Dict[str, Any]]] = []
    for directory in directories:
        for doc in docs_in(directory):
            raw = load_state(directory, doc)
            if not isinstance(raw, dict):
                continue
            named.append((doc, measure(raw)))
    measured = [payload for _doc, payload in named]

    print(
        render_provenance(
            Path(__file__).resolve(),
            shown,
            directories=directories,
            loaded=len(measured),
        )
    )
    print(labels_note(panel_file))
    if not measured:
        print("no state file loaded - this is not a zero, it is no measure")
        return EXIT_NO_STATES

    for label, _doc, one in labelled(named, panel):
        print(per_state(one, label))

    living = [one for one in measured if one["has_act"]]
    findings = sum(one["findings"] for one in measured)
    uncounted = sum(one["uncounted_findings"] for one in measured)
    statement_chars = sum(one["statement_chars"] for one in measured)
    quoted_chars = sum(one["quoted_chars"] for one in measured)
    quote_groups = sum(one["quote_groups"] for one in measured)
    present = sum(one["present_in_act"] for one in measured)
    act_chars = sum(one["act_chars"] for one in measured)
    pairs: Dict[str, int] = {}
    for one in measured:
        for capability, count in one["frames_per_pair"].items():
            pairs[capability] = pairs.get(capability, 0) + count

    print("TOTAL")
    print(f"states: {len(measured)} (with a living Act III: {len(living)})")
    print(f"findings handed over: {findings}")
    print(f"findings under an uncounted frame: {uncounted}")
    print(
        "findings whose statement is already in the act "
        "(presence, not a measure of rendering): "
        f"{present}"
    )
    print(
        f"statement chars to carry: {statement_chars} "
        f"(corpus quoted: {quoted_chars}, {quote_groups} quote groups)"
    )
    print(
        f"act chars: {act_chars} -> {act_chars + statement_chars} "
        f"(+{100 * statement_chars // max(1, act_chars)}%, "
        "the wording of the sentence excluded)"
    )
    print("per frame (act, frame) pairs:")
    for capability, count in sorted(pairs.items(), key=lambda kv: (-kv[1], kv[0])):
        print(f"  {capability}: {count}")
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
