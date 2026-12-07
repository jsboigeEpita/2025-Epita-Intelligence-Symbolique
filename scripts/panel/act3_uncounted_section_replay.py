"""Free replay of the Act III section on a recorded panel cycle (#3560).

The section that carries an uncounted formal finding is deterministic, so
what it does to acts recorded before it existed is measured without a model
call: the contract is applied again to each recorded act, with the evidence
its own state carries. This is item 103's « rendered pairs before and
after », on the c23a states.

Per document — labelled by ``_common.doc_labels`` (#3910): ``d<N>`` is the
document's position in the panel file when ``--panel-file`` is given or the
cycle recorded one, ``s<N>`` sorted file order otherwise, never an
identifier. The ``labels:`` line names the panel file, and one that cannot
be read refuses the run (exit ``2``):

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
* the act's length and its §4 gate verdict, before and after;
* the annex (item 108): how many refused findings it prints — read on the
  rendered fold, which must print exactly what the act's note counts — how
  many stand there without a surface (the finding's exact line, under its
  frame's title), and how many annexes no note of the act points to.

Exit code ``2`` when no act was loaded: a zero is not a measure.

Privacy: counts, lens names and verdict bands — never a statement.

Usage: python scripts/panel/act3_uncounted_section_replay.py <cycle>/states
"""

from __future__ import annotations

import sys
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.panel._common import (  # noqa: E402
    doc_labels,
    docs_in,
    labels_note,
    load_state,
    render_provenance,
    resolve_panel,
)

from argumentation_analysis.reporting.restitution.act3_conclusion_plugin import (  # noqa: E402
    build_act3_evidence,
)
from argumentation_analysis.reporting.restitution.act3_refused_annex import (  # noqa: E402
    render_refused_annex,
)
from argumentation_analysis.reporting.restitution.act3_render_contract import (  # noqa: E402
    UNCOUNTED_SECTION_HEADING,
    RefusedFinding,
    _one_line,
    apply_act3_render_contract,
    read_act3_refusal_note,
    read_act3_render_contract,
    render_act3_count_line,
    render_act3_uncounted_section,
    uncounted_section_plan,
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
    #: The annex (item 108): findings printed, the fold's size, and findings
    #: whose line the annex does not hold. ``note_left`` is what the act's
    #: note counts (``-1``: the act carries no note); ``unpointed``: refused
    #: findings, and no note of the act to point at their annex.
    annexed: int = 0
    annex_chars: int = 0
    without_surface: int = 0
    annex_consistent: bool = True
    note_left: int = -1
    unpointed: bool = False


def _flat(text: str) -> str:
    return " ".join(text.split())


def _annex_line(item: RefusedFinding) -> str:
    """The line the annex prints for a refused finding — read, not assumed."""
    return f"- *({item.klass})* — {item.statement}"


def _has_surface(annex: str, item: RefusedFinding) -> bool:
    """Whether the annex prints the finding under its frame's title: its
    exact line, after that title and before the next frame begins."""
    lines = annex.splitlines()
    title = f"#### {item.frame}"
    at = lines.index(title) if title in lines else -1
    if at < 0:
        return False
    following = len(lines)
    for rank in range(at + 1, len(lines)):
        if lines[rank].startswith("#### "):
            following = rank
            break
    return _annex_line(item) in lines[at + 1 : following]


def _annex_counts(annex: str) -> Tuple[int, int]:
    """What the rendered annex holds, read on its text: its finding lines
    and its frame titles."""
    lines = annex.splitlines()
    return (
        sum(1 for line in lines if line.startswith("- *(")),
        sum(1 for line in lines if line.startswith("#### ")),
    )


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
    # One plan feeds the act's section and the annex: the carried statements
    # and the refused findings are read together, never from two readings.
    carried, items = uncounted_section_plan(recorded, evidence)
    refused = dict(Counter(item.klass for item in items))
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

    # The annex (item 108), read on its rendered text. Four controls: the
    # fold prints exactly as many findings as the act's note counts (no
    # dump), one title per frame, every refused finding has its line — under
    # its frame's title, with its class, verbatim — and the act says where
    # they live. A note can be absent only when the section stayed out
    # (nothing carried): said, not repaired — the act does not change.
    annex = render_refused_annex(items)
    printed, titles = _annex_counts(annex)
    row.annexed = printed
    row.annex_chars = len(annex)
    row.without_surface = sum(1 for item in items if not _has_surface(annex, item))
    note = read_act3_refusal_note(after)
    row.note_left = note[0] if note else -1
    row.unpointed = bool(items) and note is None
    if printed != len(items) or titles != len({item.frame for item in items}):
        row.annex_consistent = False
    if note is not None and note[0] != len(items):
        row.annex_consistent = False
    if bool(items) != bool(annex):
        row.annex_consistent = False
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
        f"annex {row.annexed} (sans surface {row.without_surface}"
        f"{', sans note' if row.unpointed else ''}) | "
        f"statements in the act {row.statements_before} -> {row.statements_after} | "
        f"pairs {row.pairs_before}/{row.pairs} -> {row.pairs_after}/{row.pairs} | "
        f"act {row.chars_before} -> {row.chars_after}{growth} | "
        f"gate {band_before}/{reasons_before} -> {band_after}/{reasons_after}"
        f"{'' if row.section_consistent else ' | SECTION INCONSISTENT'}"
        f"{'' if row.annex_consistent else ' | ANNEX INCONSISTENT'}"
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
        f"refused findings printed in the annex: "
        f"{sum(row.annexed for row in living)} of {sum(refused.values())} | "
        f"without a surface: {sum(row.without_surface for row in living)} | "
        f"annex chars: {sum(row.annex_chars for row in living)}",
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
        "annexes inconsistent with what the act counts: "
        f"{sum(1 for row in living if not row.annex_consistent)}",
        "annexes no note of the act points to: "
        f"{sum(1 for row in living if row.unpointed)}",
        "per lens — uncounted | carried | refused: "
        + (
            " ; ".join(
                f"{name} {counts[0]} | {counts[1]} | {counts[2]}"
                for name, counts in sorted(per_lens.items())
            )
            or "none"
        ),
    ]


def main(argv: Optional[List[str]] = None) -> int:
    raw_args = list(sys.argv[1:] if argv is None else argv)
    args: List[str] = []
    panel_file: Optional[Path] = None
    index = 0
    while index < len(raw_args):
        item = raw_args[index]
        if item == "--panel-file" and index + 1 < len(raw_args):
            panel_file = Path(raw_args[index + 1])
            index += 2
        else:
            args.append(item)
            index += 1
    if len(args) != 1:
        print(
            "usage: python scripts/panel/act3_uncounted_section_replay.py <cycle>/states "
            "[--panel-file <panel.txt>]"
        )
        return 2
    states = Path(args[0])
    try:
        panel, panel_path = resolve_panel(states, panel_file)
    except ValueError as exc:
        print(f"panel file refused: {exc}")
        return 2
    docs = docs_in(states) if states.is_dir() else []
    labels = doc_labels(docs, panel)
    print(
        render_provenance(
            Path(__file__).resolve(),
            args,
            directories=[states] if states.is_dir() else [],
            loaded=len(docs),
        )
    )
    print(labels_note(panel_path))
    if not states.is_dir():
        print(f"not a directory: {states} — nothing was measured")
        return 2
    rows = [replay_one(load_state(states, doc), labels[doc]) for doc in docs]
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
