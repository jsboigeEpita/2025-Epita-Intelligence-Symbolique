"""Free replay of #4081: the central claims seated first, at the same seats.

    python scripts/panel/budget_priority_replay.py \\
        --states-dir <cycle>/states [--states-dir <cycle>/states ...] \\
        [--panel-file <panel.txt>] [--long-than 25] [--out <gitignored file>]

No model call, no network, no JVM. Every recorded state with MORE than
``--long-than`` extracted passages is replayed through the production seam
(``selection.budgeted_selection``), unarmed and armed, for each budgeted site
#4081 lists:

  seats/doc        the seats the site spends — the length of the record's own
                   ``unit_ids``, so the budget is the run's, never a constant
  today            the share of central claims the RECORDED selection examines
  off replay       the same share on the unarmed replay (its control beside)
  first: issue     the same share, one passage per claim given to
                   ``priority_unit_ids`` — the best STATING passage, the rule
                   the issue's table was measured with
  first: seat      the same share under the production arm: the priority set
                   IS ``central_claim_seats`` (#4064's best-overlap seat)
  seats left/doc   the seats a claims-first pick leaves to other passages
  largest stretch  the largest unseen stretch of text, unarmed then claims
                   first under the issue's rule (the issue's own figure); the
                   production arm's follows after ``/`` when it differs

A central claim is one located speaker move of the first reading (thesis,
mechanism, pillar — ``central_claim_records``). A claim is EXAMINED when a
passage of the selection STATES it, by #4079's one rule
(``unit_states_claim``, shared with the act reader): the overlap covers at
least half of the shorter extent. The denominator is the issue's: the claims
that have a stating passage at all.

**Control.** On every document and every site the unarmed replay must return
the recorded selection, or the line measures the replay and not the run: a
failure is printed and the exit code is 3. Ids are compared as sets — the
vote's record keeps the scorer's key order, the other sites' the text's.

**Where the production seat differs from the issue's rule, both figures are
printed** and the geometry block says why, document by document: a claim the
seat reaches that no passage states (seated by a bare overlap, never counted
as examined), and a seat that sits on a passage not stating its claim. The
method is not adjusted to fit the table.

Two rows of the issue's table are read and not replayed: the per-argument
fallacy descent (already aimed, #3395/#3511) and the argument graph's frame
(#4064's ``pillars`` arm is its lever). Their "today" is printed.

A document is labelled ``d<N>`` by panel position (``--panel-file``, else the
panel the first cycle recorded) or ``s<N>`` in file order without one. Exit
``2`` when no state was read, when the panel file cannot be read, or when no
document passes the threshold: a zero is not a measure. Privacy: labels,
counts and coverage figures — never a passage, never a quote, never a name.
"""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.panel import _common as c  # noqa: E402

EXIT_OK = 0
EXIT_NO_STATE = 2
EXIT_CONTROL_FAILED = 3

#: Every site #4081 lists, by its coverage record's key.
SITES: Tuple[str, ...] = (
    "quality",
    "atms",
    "counter",
    "jtms",
    "debate",
    "governance",
    "governance_vote",
    "nl_to_logic",
    "propositional_logic",
    "fol_reasoning",
    "stakes",
    "synthesis_args",
)

#: The vote selects nothing: its options are the keys of quality's scores, so
#: its armed line is quality's own selection at the vote's seat count.
VOTE = "governance_vote"

#: Rows of the issue's table this setting does not arm: read, never replayed.
UNARMED_ROWS: Tuple[Tuple[str, str], ...] = (
    ("fallacy_per_argument", "already aimed (#3395, #3511)"),
    ("af_family_frame", "not armed here: the pillars arm is its lever (#4064)"),
)

#: The keys a coverage record names its selection under, in read order (#2966
#: and the two older writers an instrument must still read).
ID_KEYS: Tuple[str, ...] = ("unit_ids", "sampled_unit_ids", "units_read")

ROLES = ("thesis", "mechanism", "pillar")


def _selection() -> Any:
    from argumentation_analysis.orchestration import selection as sel

    return sel


def recorded_ids(record: Any) -> Optional[List[str]]:
    """The unit ids a coverage record carries, or ``None`` when it names none."""
    if not isinstance(record, dict):
        return None
    for key in ID_KEYS:
        if isinstance(record.get(key), list):
            return [str(x) for x in record[key]]
    return None


def _state_ns(state: Dict[str, Any], arm: Optional[str] = None) -> Any:
    """A recorded state as the selection seam reads it; ``arm`` overrides the
    resolved arm, written as the state names it (``""`` is the control; a
    recorded state of an earlier cycle carries no such field at all)."""

    class NS(SimpleNamespace):
        def record_analysis_coverage(self, *a: Any, **k: Any) -> None:
            return None  # a replay records nothing

    if arm is None:
        return NS(**state)
    return NS(
        **{
            **state,
            "budget_priority_armed": _selection().budget_priority_state_value(arm),
        }
    )


def claims_of(ns: Any, units: Sequence[Any]) -> List[Dict[str, Any]]:
    """Each central claim with the passages that STATE it (#4079's one rule).

    ``best`` is the issue's "one passage per claim": the largest overlap per
    unit character, ties to the smallest id. Opaque payload only — roles,
    ranks and unit ids; no text and no offset leaves here.
    """
    sel = _selection()
    from argumentation_analysis.core.shared_state import unit_extent

    extents = {}
    for unit in units:
        extent = unit_extent(unit, str(unit.text or ""))
        if extent is not None:
            extents[str(unit.unit_id)] = extent
    records, _unlocated = sel.central_claim_records(ns)
    claims: List[Dict[str, Any]] = []
    for claim in records:
        span = claim["extent"]
        stating: List[Tuple[float, str]] = []
        if span is not None:
            for unit_id, extent in extents.items():
                if sel.unit_states_claim(extent, span):
                    overlap = min(extent[1], span[1]) - max(extent[0], span[0])
                    stating.append((-(overlap / (extent[1] - extent[0] + 1)), unit_id))
        claims.append(
            {
                "role": claim["role"],
                "index": claim["index"],
                "stating": {unit_id for _key, unit_id in stating},
                "best": min(stating)[1] if stating else None,
            }
        )
    return claims


def document_line(label: str, cycle: str, state: Dict[str, Any]) -> Dict[str, Any]:
    """One long document: both arms of every site, against its own record."""
    sel = _selection()
    ns = _state_ns(state)
    units = sel.merged_population_units(ns)
    text_length = sel.state_text_length(ns)
    claims = claims_of(ns, units)
    examinable = [claim for claim in claims if claim["stating"]]
    stating_sets = [claim["stating"] for claim in examinable]
    best_stating = frozenset(claim["best"] for claim in examinable)
    seats, _missing, named = sel.central_claim_seats(ns, units)
    seat_units = frozenset(seats)
    by_key = {(claim["role"], claim["index"]): claim for claim in claims}
    seats_not_stating: List[Tuple[str, int]] = []
    for unit_id, seated in seats.items():
        for seated_claim in seated:
            key = (seated_claim["role"], seated_claim["index"])
            if key in by_key and unit_id not in by_key[key]["stating"]:
                seats_not_stating.append(key)
    roles = Counter(claim["role"] for claim in claims)

    def examined(chosen: Set[str]) -> int:
        return sum(1 for stating in stating_sets if chosen & stating)

    line: Dict[str, Any] = {
        "label": label,
        "cycle": cycle,
        "units": len(units),
        "claims_named": named,
        "claims_examinable": len(examinable),
        "claims_seated": sum(len(seated) for seated in seats.values()),
        "seat_units": len(seat_units),
        "seats_not_stating": sorted(seats_not_stating),
        "roles": {role: roles.get(role, 0) for role in ROLES},
        "sites": {},
        "unarmed": {},
    }
    coverage = getattr(ns, "analysis_coverage", None) or {}
    for site in SITES:
        ids = recorded_ids(coverage.get(site))
        if not ids:
            continue
        n = len(ids)
        off = sel.budgeted_selection(_state_ns(state, "off"), units, n)
        on = sel.budgeted_selection(_state_ns(state, "central_claims"), units, n)
        issue = sel.select_for_budget(
            units, n, text_length=text_length, priority_unit_ids=best_stating
        )
        off_ids = {str(u.unit_id) for u in off.selected}
        on_ids = {str(u.unit_id) for u in on.selected}
        issue_ids = {str(u.unit_id) for u in issue.selected}
        line["sites"][site] = {
            "seats": n,
            "today": examined(set(ids)),
            "off": examined(off_ids),
            "control": off_ids == set(ids),
            "on": examined(on_ids),
            "issue": examined(issue_ids),
            "on_left": len(on_ids - seat_units),
            "issue_left": len(issue_ids - best_stating),
            "on_taken": on.priority_taken,
            "off_stretch": off.largest_uncovered_stretch,
            "issue_stretch": issue.largest_uncovered_stretch,
            "on_stretch": on.largest_uncovered_stretch,
            "off_bands": f"{off.bands_covered}/{off.bands_total}",
            "issue_bands": f"{issue.bands_covered}/{issue.bands_total}",
            "on_bands": f"{on.bands_covered}/{on.bands_total}",
        }
    for site, _why in UNARMED_ROWS:
        ids = recorded_ids(coverage.get(site))
        if ids:
            line["unarmed"][site] = {"seats": len(ids), "today": examined(set(ids))}
    return line


def _pct(part: int, whole: int) -> str:
    return f"{100 * part / whole:.0f}%" if whole else "—"


def _mean_percent(values: Sequence[Optional[float]]) -> Optional[float]:
    """Each document's fraction rounded to the per cent, then averaged — the
    convention the issue's table was written in."""
    rounded = [float(round(100 * v)) for v in values if v is not None]
    return sum(rounded) / len(rounded) if rounded else None


def _pc(value: Optional[float]) -> str:
    return f"{value:.0f}%" if value is not None else "—"


def _stretch(rows: List[Dict[str, Any]]) -> str:
    """Unarmed -> claims first under the issue's rule; the production arm's
    figure follows after ``/`` where it gives another value."""
    off = _mean_percent([row["off_stretch"] for row in rows])
    issue = _mean_percent([row["issue_stretch"] for row in rows])
    on = _mean_percent([row["on_stretch"] for row in rows])
    text = f"{_pc(off)} -> {_pc(issue)}"
    if _pc(on) != _pc(issue):  # compared as printed: what the reader sees
        text += f" / {_pc(on)}"
    return text


def _bands(rows: List[Dict[str, Any]], arm: str) -> Dict[str, int]:
    return dict(Counter(row[f"{arm}_bands"] for row in rows))


def render(
    lines: List[Dict[str, Any]], long_than: int, read: int
) -> Tuple[List[str], int]:
    """The issue's table, both figures where they differ, and the control.

    Returns the lines and the number of control failures.
    """
    out: List[str] = []
    named = sum(line["claims_named"] for line in lines)
    examinable = sum(line["claims_examinable"] for line in lines)
    out.append(
        f"documents: {len(lines)} with more than {long_than} passages "
        f"({read} state files read) | central claims named by the reading: "
        f"{named} | with a stating passage: {examinable} (the issue's denominator)"
    )
    out.append(
        "site | seats/doc | today | off replay | first: issue rule "
        "| first: production seat | seats left/doc | largest unseen stretch "
        "| control (off replay == record)"
    )
    failures = 0
    for site in SITES + tuple(name for name, _why in UNARMED_ROWS):
        rows = [line["sites"][site] for line in lines if site in line["sites"]]
        unarmed = [line["unarmed"][site] for line in lines if site in line["unarmed"]]
        if rows:
            docs = len(rows)
            base = sum(
                line["claims_examinable"] for line in lines if site in line["sites"]
            )
            seats = sum(row["seats"] for row in rows) / docs
            out.append(
                f"{site} | {seats:.1f} | "
                f"{_pct(sum(row['today'] for row in rows), base)} | "
                f"{_pct(sum(row['off'] for row in rows), base)} | "
                f"{_pct(sum(row['issue'] for row in rows), base)} | "
                f"{_pct(sum(row['on'] for row in rows), base)}"
                f"{' (through quality)' if site == VOTE else ''} | "
                f"{_left(rows)} | {_stretch(rows)} | "
                f"{sum(1 for row in rows if row['control'])}/{docs}"
            )
            failures += sum(1 for row in rows if not row["control"])
        elif unarmed:
            why = dict(UNARMED_ROWS)[site]
            base = sum(
                line["claims_examinable"] for line in lines if site in line["unarmed"]
            )
            out.append(
                f"{site} | {sum(row['seats'] for row in unarmed) / len(unarmed):.1f} "
                f"| {_pct(sum(row['today'] for row in unarmed), base)} | — | — | — "
                f"| — | — | {why}"
            )
        else:
            out.append(f"{site} | no recorded selection on any long document")
    out.append("")
    out.append(
        "'seats left/doc' reads <issue rule> / <production seat> where the two "
        "differ (the issue's table rounds this column to the unit); the stretch "
        "reads unarmed -> claims first under the issue's rule, then the "
        "production arm's after '/': each is the mean of the documents' own, "
        "every one rounded to the per cent."
    )
    out.append("bands unarmed -> claims first (documents per value):")
    for site in SITES:
        rows = [line["sites"][site] for line in lines if site in line["sites"]]
        if rows:
            text = f"  {site}: {_bands(rows, 'off')} -> {_bands(rows, 'issue')}"
            if _bands(rows, "on") != _bands(rows, "issue"):
                text += f" / seat {_bands(rows, 'on')}"
            out.append(text)
    out.append("")
    out.append(
        "geometry — where the production seat differs from the issue's rule "
        "(both figures above; the method is not adjusted):"
    )
    notes = 0
    for line in lines:
        if line["claims_seated"] > line["claims_examinable"]:
            notes += 1
            out.append(
                f"  {line['cycle']} {line['label']}: {line['claims_seated']} claims "
                f"seated, {line['claims_examinable']} with a stating passage — a "
                "claim seated on a bare overlap is never counted as examined"
            )
        for role, index in line["seats_not_stating"]:
            notes += 1
            out.append(
                f"  {line['cycle']} {line['label']}: the seat of a {role} claim "
                f"(rank {index}) is a passage that does not state it — one seat "
                "spent, that claim not examined"
            )
    if not notes:
        out.append("  none: the two rules seat the same passages on these documents")
    return out, failures


def _left(rows: List[Dict[str, Any]]) -> str:
    docs = len(rows)
    on = f"{sum(row['on_left'] for row in rows) / docs:.1f}"
    issue = f"{sum(row['issue_left'] for row in rows) / docs:.1f}"
    if on == issue:  # compared as printed: what the reader sees
        return on
    return f"{issue} / {on}"


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__.split("\n\n", 1)[0],
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--states-dir",
        type=Path,
        action="append",
        required=True,
        help="a cycle's states directory; repeat to pool cycles",
    )
    parser.add_argument(
        "--panel-file",
        type=Path,
        default=None,
        help="the panel's ids, one per line: a label is then the panel position (d<N>)",
    )
    parser.add_argument(
        "--long-than",
        type=int,
        default=25,
        help="the passage count a document must exceed (the issue's: 25)",
    )
    parser.add_argument("--out", type=Path, default=None, help="a gitignored file")
    args = parser.parse_args(argv)
    invoked = list(sys.argv[1:] if argv is None else argv)

    try:
        panel, panel_path = c.resolve_panel(args.states_dir[0], args.panel_file)
    except ValueError as exc:
        print(f"panel file refused: {exc}")
        return EXIT_NO_STATE
    labels = c.doc_labels(panel or c.docs_in(args.states_dir[0]), panel)
    lines: List[Dict[str, Any]] = []
    skipped: List[str] = []
    read = 0
    for states_dir in args.states_dir:
        cycle = Path(states_dir).parent.name
        for doc in panel or c.docs_in(states_dir):
            if not c.state_path(states_dir, doc).exists():
                skipped.append(cycle)
                continue
            read += 1
            state = c.load_state(states_dir, doc)
            units = _selection().merged_population_units(_state_ns(state))
            if len(units) <= args.long_than:
                continue
            lines.append(document_line(labels.get(doc, doc), cycle, state))

    header = [
        c.render_provenance(
            Path(__file__), invoked, directories=args.states_dir, loaded=read
        ),
        c.labels_note(panel_path),
    ]
    body: List[str] = []
    if skipped:
        body.append(
            f"{len(skipped)} panel document(s) without a recorded state — skipped "
            f"({', '.join(sorted(set(skipped)))})"
        )
    if not read or not lines:
        print("\n".join(header + body))
        print(
            f"no state {'read' if not read else 'above the threshold'}: {read} state "
            f"files read, {len(lines)} with more than {args.long_than} passages — "
            "a zero is not a measure"
        )
        return EXIT_NO_STATE
    rendered, failures = render(lines, args.long_than, read)
    if failures:
        rendered.append(
            f"CONTROL FAILED on {failures} document-site pair(s): the unarmed "
            "replay does not return the recorded selection — those lines measure "
            "the replay, not the run"
        )
    report = header + body + rendered
    print("\n".join(report))
    if args.out is not None:
        c.ensure_gitignored(args.out)
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text("\n".join(report) + "\n", encoding="utf-8")
    return EXIT_CONTROL_FAILED if failures else EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
