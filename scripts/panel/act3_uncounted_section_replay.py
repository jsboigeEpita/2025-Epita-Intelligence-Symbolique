"""Free replay of the Act III section on a recorded panel cycle (#3560).

The section that carries an uncounted formal finding is deterministic, so
what it does to acts recorded before it existed is measured without a model
call: the contract is applied again to each recorded act, with the evidence
its own state carries. This is item 103's « rendered pairs before and
after », on the c23a states.

Per document — labelled ``d<N>`` by position, never an identifier:

* **fidelity** — the recorded act must end with the count line the contract
  renders today. Otherwise the replay does not start from the act the reader
  received, and the row says so;
* the findings handed over, how many are uncounted, carried and refused
  (per class);
* the statements of the uncounted findings that stand in the act, before and
  after, and the document-lens pairs they form. « Before » is an exact
  statement search in the recorded prose: a lexical reading, where 0 says
  that no act quotes a statement verbatim — nothing about treatment (64b's
  probes were classed an unproven instrument). « After » holds by
  construction: the section copies what it carries;
* the act's length and its §4 gate verdict, before and after.

Exit code ``2`` when no act was loaded: a zero is not a measure.

Privacy: counts, lens names and verdict bands — never a statement.

Usage: python scripts/panel/act3_uncounted_section_replay.py <cycle>/states
"""

from __future__ import annotations

import hashlib
import subprocess
import sys
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.panel._common import docs_in, load_state  # noqa: E402

from argumentation_analysis.reporting.restitution.act3_conclusion_plugin import (  # noqa: E402
    build_act3_evidence,
)
from argumentation_analysis.reporting.restitution.act3_render_contract import (  # noqa: E402
    UNCOUNTED_SECTION_HEADING,
    _one_line,
    apply_act3_render_contract,
    read_act3_render_contract,
    render_act3_count_line,
    render_act3_uncounted_section,
    uncounted_section_reading,
)
from argumentation_analysis.reporting.restitution.readability_gate import (  # noqa: E402
    ReadabilityGate,
)

#: What the fidelity control read on one recorded act.
NO_ACT = "no act"
COUNTED_BY_THE_WRITER = "counted by the writer"
FIDELITY_OK = "ok"
FIDELITY_FAILED = "FAILED"

_FIDELITY_VALUES = (FIDELITY_OK, COUNTED_BY_THE_WRITER, FIDELITY_FAILED, NO_ACT)


@dataclass
class Row:
    """What the replay read on one recorded act."""

    label: str
    fidelity: str
    uncounted: int = 0
    carried: int = 0
    refused: Dict[str, int] = field(default_factory=dict)
    #: lens -> (uncounted, carried, refused)
    per_lens: Dict[str, List[int]] = field(default_factory=dict)
    statements_before: int = 0
    statements_after: int = 0
    pairs: int = 0
    pairs_before: int = 0
    pairs_after: int = 0
    chars_before: int = 0
    chars_after: int = 0
    verdict: Tuple[str, str, str, str] = ("", "", "", "")
    verdict_changed: bool = False
    section_consistent: bool = True


def _flat(text: str) -> str:
    return " ".join(text.split())


def replay_one(raw: Dict[str, Any], label: str) -> Row:
    """Replay the section on one recorded act."""
    recorded = str(raw.get("act3_conclusion") or "")
    if not recorded.strip():
        return Row(label=label, fidelity=NO_ACT, chars_before=len(recorded))
    evidence = build_act3_evidence(SimpleNamespace(**raw))
    reading = read_act3_render_contract(recorded, evidence)
    line = render_act3_count_line(reading)
    if not line:
        fidelity = COUNTED_BY_THE_WRITER
    elif recorded.endswith("\n" + line):
        fidelity = FIDELITY_OK
    else:
        fidelity = FIDELITY_FAILED

    after, _motif = apply_act3_render_contract(recorded, evidence)
    carried, refused = uncounted_section_reading(reading, evidence, recorded)
    silent = {lens.capability for lens in reading.silent}
    uncounted = [
        finding
        for finding in evidence.structured_findings
        if finding.capability in silent and finding.statement
    ]

    flat_before = _flat(recorded)
    flat_after = _flat(after)
    carried_statements = {statement for _name, statement in carried}
    row = Row(
        label=label,
        fidelity=fidelity,
        uncounted=len(uncounted),
        carried=len(carried),
        refused=dict(refused),
        pairs=len({finding.capability for finding in uncounted}),
        chars_before=len(recorded),
        chars_after=len(after),
    )
    for finding in uncounted:
        statement = _one_line(finding.statement)
        row.statements_before += int(statement in flat_before)
        row.statements_after += int(statement in flat_after)
        per_lens = row.per_lens.setdefault(finding.capability, [0, 0, 0])
        per_lens[0] += 1
        per_lens[1] += int(statement in carried_statements)
        per_lens[2] += int(statement not in carried_statements)
    row.pairs_before = len(
        {
            finding.capability
            for finding in uncounted
            if _one_line(finding.statement) in flat_before
        }
    )
    row.pairs_after = len(
        {
            finding.capability
            for finding in uncounted
            if _one_line(finding.statement) in flat_after
        }
    )

    gate = ReadabilityGate()
    before_verdict = gate.check_body(recorded)
    after_verdict = gate.check_body(after)
    row.verdict = (
        before_verdict.band,
        str(len(before_verdict.reasons)),
        after_verdict.band,
        str(len(after_verdict.reasons)),
    )
    row.verdict_changed = before_verdict != after_verdict

    head, separator, section = after.partition(UNCOUNTED_SECTION_HEADING)
    if carried and not separator:
        row.section_consistent = False
    elif separator and (
        UNCOUNTED_SECTION_HEADING + section
        != render_act3_uncounted_section(carried, refused)
    ):
        row.section_consistent = False
    return row


def render_row(row: Row) -> str:
    """One line per act — counts, lens names and bands only."""
    carried = ", ".join(
        name for name, counts in sorted(row.per_lens.items()) if counts[1]
    )
    refused = sum(row.refused.values())
    refused_detail = " ; ".join(
        f"{name} : {n}" for name, n in sorted(row.refused.items())
    )
    growth = ""
    if row.chars_before:
        growth = (
            f" (+{100 * (row.chars_after - row.chars_before) // row.chars_before}%)"
        )
    band_before, reasons_before, band_after, reasons_after = row.verdict
    return (
        f"{row.label} | fidelity {row.fidelity} | uncounted {row.uncounted} | "
        f"carried {row.carried} ({carried or 'none'}) | "
        f"refused {refused} ({refused_detail or 'none'}) | "
        f"statements in the act {row.statements_before} -> {row.statements_after} | "
        f"pairs {row.pairs_before}/{row.pairs} -> {row.pairs_after}/{row.pairs} | "
        f"act {row.chars_before} -> {row.chars_after}{growth} | "
        f"gate {band_before}/{reasons_before} -> {band_after}/{reasons_after}"
        f"{'' if row.section_consistent else ' | SECTION INCONSISTENT'}"
    )


def summarise(rows: List[Row]) -> List[str]:
    """The sums over the living acts, and the per-lens table."""
    living = [row for row in rows if row.fidelity != NO_ACT]
    refused: Counter[str] = Counter()
    per_lens: Dict[str, List[int]] = {}
    for row in living:
        refused.update(row.refused)
        for name, counts in row.per_lens.items():
            merged = per_lens.setdefault(name, [0, 0, 0])
            for rank in range(3):
                merged[rank] += counts[rank]
    pairs = sum(row.pairs for row in living)
    before = sum(row.chars_before for row in living)
    after = sum(row.chars_after for row in living)
    growth = f" (+{100 * (after - before) // before}%)" if before else ""
    bands = Counter(f"{row.verdict[0]} -> {row.verdict[2]}" for row in living)
    return [
        f"acts read: {len(living)} of {len(rows)} states | fidelity: "
        + " ; ".join(
            f"{name} {sum(1 for row in living if row.fidelity == name)}"
            for name in _FIDELITY_VALUES
            if name != NO_ACT
        ),
        f"uncounted findings: {sum(row.uncounted for row in living)} | "
        f"carried {sum(row.carried for row in living)} | refused {sum(refused.values())}"
        + (
            " ("
            + " ; ".join(f"{name} : {n}" for name, n in sorted(refused.items()))
            + ")"
            if refused
            else ""
        ),
        f"statements in the act: {sum(row.statements_before for row in living)} -> "
        f"{sum(row.statements_after for row in living)}",
        f"document-lens pairs with a statement in the act: "
        f"{sum(row.pairs_before for row in living)}/{pairs} -> "
        f"{sum(row.pairs_after for row in living)}/{pairs}",
        f"act chars: {before} -> {after} (+{after - before}{growth})",
        f"gate verdict changed on {sum(1 for row in living if row.verdict_changed)} "
        f"act(s) of {len(living)} | bands before -> after: "
        + (" ; ".join(f"{name} : {n}" for name, n in sorted(bands.items())) or "none"),
        "sections inconsistent with their reading: "
        f"{sum(1 for row in living if not row.section_consistent)}",
        "per lens — uncounted | carried | refused: "
        + (
            " ; ".join(
                f"{name} {counts[0]} | {counts[1]} | {counts[2]}"
                for name, counts in sorted(per_lens.items())
            )
            or "none"
        ),
    ]


def _git(*args: str) -> Optional[str]:
    """One read-only git query, ``None`` when git is absent or fails."""
    try:
        done = subprocess.run(
            ["git", "-C", str(ROOT), *args],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.strip() if done.returncode == 0 else None


def _provenance(states: Path, loaded: int) -> str:
    """The header a render convention asks of a report a pull request quotes
    (#2353): which code, which command, how many states. A path, two shas,
    two counts — nothing corpus-derived; the digest is cut to twelve
    characters, as a fingerprint is quoted on an indexed surface."""
    status = _git("status", "--porcelain")
    dirty = "unknown" if status is None else ("true" if status else "false")
    digest = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()[:12]
    return (
        f"provenance: python scripts/panel/{Path(__file__).name} {states} | "
        f"head={_git('rev-parse', '--short', 'HEAD') or 'unknown'} | "
        f"dirty={dirty} | instrument_sha256={digest} | "
        f"states dirs={int(states.is_dir())} | state files loaded={loaded} | "
        f"model calls: 0 (the replay makes none)"
    )


def main(argv: Optional[List[str]] = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) != 1:
        print(
            "usage: python scripts/panel/act3_uncounted_section_replay.py <cycle>/states"
        )
        return 2
    states = Path(args[0])
    if not states.is_dir():
        print(_provenance(states, 0))
        print(f"not a directory: {states} — nothing was measured")
        return 2
    docs = docs_in(states)
    print(_provenance(states, len(docs)))
    rows = [
        replay_one(load_state(states, doc), f"d{index}")
        for index, doc in enumerate(docs)
    ]
    for row in rows:
        print(render_row(row))
    for line in summarise(rows):
        print(line)
    if not any(row.fidelity != NO_ACT for row in rows):
        print("no act was loaded: this is not a measure")
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
