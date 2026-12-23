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

* **fidelity** — the recorded act must carry what the contract appended to it
  (the section, the count line of an act recorded before #4115) as today's
  contract recognises it, or have nothing to carry. Otherwise the replay does
  not start from the act the reader received, and the row says so;
* the findings handed over, how many are uncounted, carried and refused
  (per class);
* the statements of the uncounted findings that stand in the act, before and
  after, and the document-lens pairs they form. A finding stands there by its
  statement or by the shorter form it gives the reader (#4115). « Before » is
  an exact search in the recorded act: a lexical reading, where 0 says that no
  act quotes a statement verbatim — nothing about treatment (64b's probes were
  classed an unproven instrument). « After » holds by construction: the
  section copies what it carries;
* the act's length and its §4 gate verdict, before and after;
* the annex (item 108): how many findings it prints — read on the rendered
  fold, which must print exactly what the act does not print whole: the
  refused, and the full form of what the act carries shorter — and how many
  stand there without a surface (the finding's exact line, under its frame's
  title).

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
    act3_prose_of,
    annex_findings_of,
    apply_act3_render_contract,
    read_act3_render_contract,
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
    #: The annex (item 108): findings it must hold, findings printed, the
    #: fold's size, and findings whose line the annex does not hold.
    to_annex: int = 0
    annexed: int = 0
    annex_chars: int = 0
    without_surface: int = 0
    annex_consistent: bool = True


def _flat(text: str) -> str:
    return " ".join(text.split())


def _printed_forms(finding: Any) -> Tuple[str, ...]:
    """The wordings by which a finding can stand in an act: its statement,
    and the shorter form it gives the reader when it has one (#4115)."""
    shorter = _one_line(str(getattr(finding, "reader_statement", None) or ""))
    return tuple(form for form in (_one_line(finding.statement), shorter) if form)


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
    prose = act3_prose_of(recorded, evidence)
    reading = read_act3_render_contract(prose, evidence)
    after, _motif = apply_act3_render_contract(recorded, evidence)
    if not reading.silent:
        fidelity = COUNTED_BY_THE_WRITER
    elif prose != recorded or after == recorded:
        fidelity = FIDELITY_OK
    else:
        fidelity = FIDELITY_FAILED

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
    carried_texts = {text for _name, text in carried}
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
        forms = _printed_forms(finding)
        row.statements_before += int(any(form in flat_before for form in forms))
        row.statements_after += int(any(form in flat_after for form in forms))
        per_lens = row.per_lens.setdefault(finding.capability, [0, 0, 0])
        stands = any(form in carried_texts for form in forms)
        per_lens[0] += 1
        per_lens[1] += int(stands)
        per_lens[2] += int(not stands)
    row.pairs_before = len(
        {
            finding.capability
            for finding in uncounted
            if any(form in flat_before for form in _printed_forms(finding))
        }
    )
    row.pairs_after = len(
        {
            finding.capability
            for finding in uncounted
            if any(form in flat_after for form in _printed_forms(finding))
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
        UNCOUNTED_SECTION_HEADING + section != render_act3_uncounted_section(carried)
    ):
        row.section_consistent = False

    # The annex (item 108), read on its rendered text. Three controls: the
    # fold prints exactly as many findings as the act does not print whole (no
    # dump), one title per frame, and every one of them has its line — under
    # its frame's title, with its class, verbatim.
    outside = annex_findings_of(recorded, evidence)
    annex = render_refused_annex(outside)
    printed, titles = _annex_counts(annex)
    row.to_annex = len(outside)
    row.annexed = printed
    row.annex_chars = len(annex)
    row.without_surface = sum(1 for item in outside if not _has_surface(annex, item))
    if printed != len(outside) or titles != len({item.frame for item in outside}):
        row.annex_consistent = False
    if bool(outside) != bool(annex):
        row.annex_consistent = False
    return row


def _growth(before: int, after: int) -> str:
    """The change of length, signed: an act can shrink (#4115)."""
    return f" ({100 * (after - before) / before:+.0f}%)"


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
        growth = _growth(row.chars_before, row.chars_after)
    band_before, reasons_before, band_after, reasons_after = row.verdict
    return (
        f"{row.label} | fidelity {row.fidelity} | uncounted {row.uncounted} | "
        f"carried {row.carried} ({carried or 'none'}) | "
        f"refused {refused} ({refused_detail or 'none'}) | "
        f"annex {row.annexed} (sans surface {row.without_surface}) | "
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
    growth = _growth(before, after) if before else ""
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
        f"findings printed in the annex: "
        f"{sum(row.annexed for row in living)} of "
        f"{sum(row.to_annex for row in living)} | "
        f"without a surface: {sum(row.without_surface for row in living)} | "
        f"annex chars: {sum(row.annex_chars for row in living)}",
        f"statements in the act: {sum(row.statements_before for row in living)} -> "
        f"{sum(row.statements_after for row in living)}",
        f"document-lens pairs with a statement in the act: "
        f"{sum(row.pairs_before for row in living)}/{pairs} -> "
        f"{sum(row.pairs_after for row in living)}/{pairs}",
        f"act chars: {before} -> {after} ({after - before:+d}){growth}",
        f"gate verdict changed on {sum(1 for row in living if row.verdict_changed)} "
        f"act(s) of {len(living)} | bands before -> after: "
        + (" ; ".join(f"{name} : {n}" for name, n in sorted(bands.items())) or "none"),
        "sections inconsistent with their reading: "
        f"{sum(1 for row in living if not row.section_consistent)}",
        "annexes inconsistent with what the act leaves out: "
        f"{sum(1 for row in living if not row.annex_consistent)}",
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
