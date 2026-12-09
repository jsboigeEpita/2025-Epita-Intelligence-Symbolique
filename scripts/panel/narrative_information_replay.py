#!/usr/bin/env python3
"""#3890 — the narrative-information replay: do the three acts keep the trace's arc?

    python scripts/panel/narrative_information_replay.py \\
        --states-dir argumentation_analysis/evaluation/results/panel_cycles/c23b/states \\
        --states-dir argumentation_analysis/evaluation/results/panel_cycles/c25/states \\
        --panel-file argumentation_analysis/evaluation/results/panel_v1/panel.txt

Free replay over recorded states: no model call, no network, no JVM. It feeds
CoursIA's narrative-information measure (:mod:`scripts.panel.
narrative_information`, same definition and names) with this project's atoms —
the state's findings, never a regex over a prose:

  thesis        the first reading's ``thesis`` move
  mechanism     the first reading's ``mechanism`` move
  pillar        the first reading's ``pillar`` moves
  articulation  the bipolar framework's articulation points (the graph's pillars)
  unit          the units the per-argument pass examined
  defeat        a retained fallacy that names its target unit (the document
                passage where it strikes)

**The trace's support order** (the source list): thesis, then the mechanism,
then the pillars (the reading's named ones, then the graph's articulation
points), then the units, then what defeats them. Within a tier the state's own
recorded order — the moves list, the ``analysis_trace`` extraction rank, the
fallacy key order — then the document offset, then the id. One passage can
carry two findings (a move and the unit it strikes): they are two atoms.

**The restitution's order**: each atom's first appearance in act1 → act3. An
atom is carried by an act when the act holds a « quote » whose document span
overlaps the atom's, or a six-word run of the atom's evidence passage — the
rule :mod:`scripts.panel.trace_items` already applies to a judge's passage.
The position is the anchor's character offset in that act.

**Before any number is read**, per document, two controls must hold. The
positive one: the same findings read forward score 1.0 and the same list
reversed scores strictly lower (the order term reads order, the coverage term
reads coverage). Strictly lower, not 0.0: CoursIA's order term is a normalised
Levenshtein, which reaches 0 on a reversal only when every swap costs a full
edit — its own witness is four single-token atoms. The negative one: the acts'
paragraphs shuffled within each act leave the carried set — hence the coverage
— unchanged. A failed control prints no score and the run exits 3.

The acts-reversed figure (act1 ↔ act3) is printed beside each score as a
READING, not asserted: on the twenty recorded panel states it rose on 8
documents, fell on 5 and tied on 7. Reversing the acts is not the analogue of
CoursIA's witness, because the restitution is a subsequence of the source in
act-sized blocks — a levelled edit distance can shrink when blocks swap. The
control that reads order is the source reversal above; the acts-reversed
reading measures the record, not the instrument.

**What it does not measure.** Whether a passage renders a finding: no lexical
measure of « rendered » is proven on this channel (64b's probes read 0 of 10
and were classed an unproven instrument). The coverage printed here is the
presence of the atoms' evidence, not a rendering; the by-eye reading stays the
authority. Counter-arguments are not atoms: the record keeps their target's
text, not its id (``target_unresolved_reason``), so no document span can be
attributed to them — the row counts them out and says so.

A document with no atom prints ``no measure`` — never a 1.0: an empty source
covers everything by CoursIA's rule, and zero is not a measurement. Labels:
``_common.doc_labels`` (#3910); the ``labels:`` line names the panel file, and
an unreadable one is refused. The output holds ids, kinds and numbers, never
corpus text, and ``--out`` refuses a path git would track.
"""

from __future__ import annotations

import argparse
import json
import random
import re
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Set, Tuple

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.panel import _common as c  # noqa: E402
from scripts.panel import credit_items as _credit  # noqa: E402
from scripts.panel import narrative_information as ni  # noqa: E402

EXIT_OK, EXIT_NO_STATES, EXIT_CONTROLS = 0, 2, 3

THESIS = "thesis"
MECHANISM = "mechanism"
PILLAR = "pillar"
ARTICULATION = "articulation"
UNIT = "unit"
DEFEAT = "defeat"
KINDS = (THESIS, MECHANISM, PILLAR, ARTICULATION, UNIT, DEFEAT)

#: The support tiers: what bears the thesis first, what defeats it last.
TIER = {THESIS: 0, MECHANISM: 1, PILLAR: 2, ARTICULATION: 2, UNIT: 3, DEFEAT: 4}
#: Inside a tier that holds two kinds: the reading's named pillars first.
SUB = {THESIS: 0, MECHANISM: 0, PILLAR: 0, ARTICULATION: 1, UNIT: 0, DEFEAT: 0}

#: A quote an act carries; shorter insets (« … », « art ») anchor nothing.
QUOTE = re.compile(r"«([^»]{8,})»")
#: The carrying run — the rule ``trace_items`` applies to a judge's passage.
RUN_WORDS = 6
_UNIT_ID = re.compile(r"\barg_\d+\b")


@dataclass(frozen=True)
class Atom:
    """One finding of the record, and the document passage it rests on."""

    atom_id: str
    kind: str
    span: Optional[c.Span]
    evidence: str
    order: int

    @property
    def tier(self) -> int:
        return TIER[self.kind]


# ---------------------------------------------------------------------------
# The atoms
# ---------------------------------------------------------------------------


def _move_span(
    raw: str,
    norm: str,
    idx: Sequence[int],
    move: Mapping[str, Any],
    quote: str,
) -> Optional[c.Span]:
    offset = move.get("offset")
    if (
        isinstance(offset, int)
        and not isinstance(offset, bool)
        and 0 <= offset < len(raw)
    ):
        return (offset, min(len(raw), offset + len(quote)))
    return c.locate(norm, idx, quote)


def _unit_span(
    raw: str,
    norm: str,
    idx: Sequence[int],
    offset: Any,
    text: str,
    quote: Any,
) -> Optional[c.Span]:
    """Where a unit's evidence sits in the document.

    The recorded offset is trusted only when the document there begins with
    the unit's own text — a ``kb_heuristic`` unit quotes the document, an
    ``llm_extract`` unit states it and its ``source_quote`` is the document's.
    The quote, then the unit's first thirty words, are the fallbacks.
    """
    if (
        isinstance(offset, int)
        and not isinstance(offset, bool)
        and 0 <= offset < len(raw)
    ):
        head = " ".join(c.normalized(text)[0].split()[:8])
        window = c.normalized(raw[offset : offset + 2 * len(text)])[0].strip()
        if head and window.startswith(head[: max(12, len(head) - 2)]):
            return (offset, min(len(raw), offset + len(text)))
    if isinstance(quote, str) and quote.strip():
        span = c.locate(norm, idx, quote)
        if span is not None:
            return span
    return c.locate(norm, idx, " ".join(text.split()[:30]))


def _unit_evidence(
    state: Dict[str, Any], raw: str
) -> Dict[str, Tuple[Optional[c.Span], str]]:
    """Each unit's evidence passage and its span, from the record itself."""
    units = state.get("identified_arguments") or {}
    provenance = state.get("argument_provenance") or {}
    norm, idx = c.normalized(raw)
    out: Dict[str, Tuple[Optional[c.Span], str]] = {}
    for unit_id, text in units.items():
        if (
            not isinstance(unit_id, str)
            or not isinstance(text, str)
            or not text.strip()
        ):
            continue
        record = provenance.get(unit_id)
        record = record if isinstance(record, dict) else {}
        quote = record.get("source_quote")
        evidence = quote if isinstance(quote, str) and quote.strip() else text
        span = _unit_span(raw, norm, idx, record.get("offset"), text, quote)
        out[unit_id] = (span, evidence)
    return out


def _trace_ranks(state: Dict[str, Any]) -> Dict[str, int]:
    """When the trace first names each unit — the extraction order."""
    ranks: Dict[str, int] = {}
    for position, step in enumerate(state.get("analysis_trace") or []):
        if not isinstance(step, dict):
            continue
        for field in ("summary", "reacts_to"):
            for match in _UNIT_ID.finditer(str(step.get(field) or "")):
                ranks.setdefault(match.group(0), position)
    return ranks


def atoms_of(state: Dict[str, Any]) -> Tuple[List[Atom], Dict[str, int]]:
    """The recorded findings as atoms, and the records left without a span."""
    raw = state.get("raw_text") or ""
    if not isinstance(raw, str):
        raw = ""
    norm, idx = c.normalized(raw)
    evidence = _unit_evidence(state, raw)
    ranks = _trace_ranks(state)
    units = state.get("identified_arguments") or {}
    atoms: List[Atom] = []
    unpositioned: Counter[str] = Counter()
    seen: Set[str] = set()

    def add(atom: Atom) -> None:
        if atom.atom_id not in seen:
            seen.add(atom.atom_id)
            atoms.append(atom)

    moves = (state.get("defining_moves") or {}).get("moves") or []
    for position, move in enumerate(moves):
        if not isinstance(move, dict):
            continue
        slot, kind = str(move.get("slot") or ""), str(move.get("kind") or "")
        if THESIS in (slot, kind):
            move_kind = THESIS
        elif slot == MECHANISM:
            move_kind = MECHANISM
        elif slot == PILLAR:
            move_kind = PILLAR
        else:
            continue
        quote = move.get("quote")
        if not isinstance(quote, str) or not quote.strip():
            continue
        span = _move_span(raw, norm, idx, move, quote)
        if span is None:
            unpositioned[move_kind] += 1
            continue
        add(Atom(f"move_{position + 1}", move_kind, span, quote, position))

    record = (state.get("analysis_coverage") or {}).get("fallacy_per_argument") or {}
    unit_ids = record.get("unit_ids")
    if not unit_ids:
        unit_ids = list((record.get("per_unit_outcomes") or {}).keys())
    for unit_id in unit_ids:
        if not isinstance(unit_id, str):
            continue
        span, text = evidence.get(unit_id, (None, ""))
        if span is None:
            unpositioned[UNIT] += 1
            continue
        add(Atom(f"unit:{unit_id}", UNIT, span, text, ranks.get(unit_id, len(ranks))))

    for frame in state.get("bipolar_results") or []:
        if not isinstance(frame, dict):
            continue
        for unit_id in frame.get("articulation_points") or []:
            if not isinstance(unit_id, str):
                continue
            span, text = evidence.get(unit_id, (None, ""))
            if span is None:
                unpositioned[ARTICULATION] += 1
                continue
            add(
                Atom(
                    f"articulation:{unit_id}",
                    ARTICULATION,
                    span,
                    text,
                    ranks.get(unit_id, len(ranks)),
                )
            )

    fallacies = state.get("identified_fallacies") or {}
    for position, (fallacy_id, fallacy) in enumerate(sorted(fallacies.items())):
        if not isinstance(fallacy, dict):
            continue
        target = fallacy.get("target_argument_id")
        if not isinstance(target, str) or target not in units:
            continue
        quote = fallacy.get("problematic_quote")
        if not isinstance(quote, str) or not quote.strip():
            unpositioned[DEFEAT] += 1
            continue
        span = c.locate(norm, idx, quote)
        if span is None:
            unpositioned[DEFEAT] += 1
            continue
        add(Atom(f"defeat:{fallacy_id}", DEFEAT, span, quote, position))

    return atoms, dict(unpositioned)


def _support_key(atom: Atom) -> Tuple[int, int, int, int, str]:
    return (
        atom.tier,
        SUB[atom.kind],
        atom.order,
        atom.span[0] if atom.span else 0,
        atom.atom_id,
    )


def support_order(atoms: Sequence[Atom]) -> List[str]:
    """The findings in the trace's support order (the source list)."""
    return [atom.atom_id for atom in sorted(atoms, key=_support_key)]


# ---------------------------------------------------------------------------
# The restitution
# ---------------------------------------------------------------------------


def act_texts(state: Dict[str, Any]) -> Dict[str, str]:
    """The three act texts — ``credit_items.act_texts``, one answer per question."""
    return _credit.act_texts(state)


def document_stream(state: Dict[str, Any]) -> Tuple[str, List[int]]:
    """The document, normalised, with the index back into its raw characters."""
    return c.normalized(state.get("raw_text") or "")


def _act_indexes(
    acts: Mapping[str, str], doc_norm: str, doc_idx: Sequence[int]
) -> List[Tuple[str, List[int], Set[str], List[Tuple[int, c.Span]]]]:
    """Per act: its normalised stream, its index, its six-word runs, and each
    « quote » with the position it starts at and the document span it names."""
    out: List[Tuple[str, List[int], Set[str], List[Tuple[int, c.Span]]]] = []
    for name in c.ACTS:
        text = acts.get(name, "")
        norm, idx = c.normalized(text)
        quotes: List[Tuple[int, c.Span]] = []
        for match in QUOTE.finditer(text):
            span = c.locate(doc_norm, doc_idx, match.group(1))
            if span is not None:
                quotes.append((match.start(), span))
        out.append((norm, idx, c.word_runs(text, RUN_WORDS), quotes))
    return out


def carried_positions(
    atoms: Sequence[Atom],
    acts: Mapping[str, str],
    doc_norm: str,
    doc_idx: Sequence[int],
) -> Dict[str, Tuple[int, int]]:
    """``atom id -> (act index, character offset in that act)`` of its first anchor."""
    per_act = _act_indexes(acts, doc_norm, doc_idx)
    positions: Dict[str, Tuple[int, int]] = {}
    for atom in atoms:
        runs = c.word_runs(atom.evidence, RUN_WORDS) if atom.evidence else set()
        best: Optional[Tuple[int, int]] = None
        for act_index, (norm, idx, act_runs, quotes) in enumerate(per_act):
            found: List[int] = []
            if atom.span is not None:
                for start, span in quotes:
                    if c.overlaps(span, atom.span):
                        found.append(start)
            for run in runs & act_runs:
                place = norm.find(run)
                if place >= 0:
                    found.append(idx[place])
            if found and (best is None or (act_index, min(found)) < best):
                best = (act_index, min(found))
        if best is not None:
            positions[atom.atom_id] = best
    return positions


def restitution_order(
    source: Sequence[str], positions: Mapping[str, Tuple[int, int]]
) -> List[str]:
    """The carried atoms, by first appearance; equal positions keep source order."""
    rank = {atom_id: index for index, atom_id in enumerate(source)}
    return sorted(
        (atom_id for atom_id in source if atom_id in positions),
        key=lambda atom_id: (
            positions[atom_id][0],
            positions[atom_id][1],
            rank[atom_id],
        ),
    )


def shuffle_within_acts(
    acts: Mapping[str, str], seed: int = c.DEFAULT_SEED
) -> Dict[str, str]:
    """The same acts with each act's paragraphs permuted — the negative control."""
    rng = random.Random(seed)
    out: Dict[str, str] = {}
    for name in c.ACTS:
        paragraphs = acts.get(name, "").split("\n\n")
        rng.shuffle(paragraphs)
        out[name] = "\n\n".join(paragraphs)
    return out


def _acts_reversed(acts: Mapping[str, str]) -> Dict[str, str]:
    first, second, third = c.ACTS
    return {
        first: acts.get(third, ""),
        second: acts.get(second, ""),
        third: acts.get(first, ""),
    }


# ---------------------------------------------------------------------------
# The controls
# ---------------------------------------------------------------------------


def controls(state: Dict[str, Any], seed: int = c.DEFAULT_SEED) -> Dict[str, Any]:
    """The two controls that must hold before a score is read."""
    atoms, _ = atoms_of(state)
    source = support_order(atoms)
    acts = act_texts(state)
    doc_norm, doc_idx = document_stream(state)
    positions = carried_positions(atoms, acts, doc_norm, doc_idx)
    forward = ni.coverage_score(source, restitution_order(source, positions))

    failures: List[str] = []
    identity = ni.composite_preservation_score(source, source) if source else 0.0
    reversed_score = 0.0
    if source and identity != 1.0:
        failures.append("positive_identity")
    if len(source) >= 2:
        reversed_score = ni.composite_preservation_score(source, list(reversed(source)))
        # The positive control is « reversed reads lower », not « reversed
        # reads 0 »: CoursIA's order term is a normalised Levenshtein, which
        # reaches 0 on a reversal (time two) only when every swap costs a full
        # edit — the port keeps the definition, so the control has to hold the
        # weaker, honest property.
        if not reversed_score < identity:
            failures.append("positive_reversed")

    shuffled = shuffle_within_acts(acts, seed)
    shuffled_positions = carried_positions(atoms, shuffled, doc_norm, doc_idx)
    shuffled_coverage = ni.coverage_score(
        source, restitution_order(source, shuffled_positions)
    )
    if shuffled_coverage != forward:
        failures.append("negative_coverage")
    if set(shuffled_positions) != set(positions):
        failures.append("negative_carried_set")

    return {
        "positive_identity": identity,
        "positive_reversed": reversed_score,
        "forward_coverage": forward,
        "negative_shuffled_coverage": shuffled_coverage,
        "ok": not failures,
        "failures": failures,
    }


# ---------------------------------------------------------------------------
# One document
# ---------------------------------------------------------------------------


def document_row(
    state: Dict[str, Any], label: str, seed: int = c.DEFAULT_SEED
) -> Dict[str, Any]:
    """One document's reading: the atoms, the measure, the reading, the controls."""
    atoms, unpositioned = atoms_of(state)
    source = support_order(atoms)
    row: Dict[str, Any] = {
        "label": label,
        "measure": "read" if source else "none",
        "n_atoms": len(atoms),
        "kinds": dict(Counter(atom.kind for atom in atoms)),
        "unpositioned": unpositioned,
    }
    if not source:
        row.update(n_source=0, n_restitution=0, n_carried=0, reason="no atom recorded")
        return row

    acts = act_texts(state)
    doc_norm, doc_idx = document_stream(state)
    positions = carried_positions(atoms, acts, doc_norm, doc_idx)
    restitution = restitution_order(source, positions)
    report = ni.measure_preservation(label, source, restitution)
    carried = Counter(atom.kind for atom in atoms if atom.atom_id in positions)
    row.update(
        n_source=report.n_source,
        n_restitution=report.n_restitution,
        n_carried=len(restitution),
        carried_kinds=dict(carried),
        coverage=report.coverage,
        order_preservation=report.order_preservation,
        score=report.order_score,
        infonce_lower_bound=report.infonce_lower_bound,
        verdict=report.verdict,
    )

    reversed_positions = carried_positions(
        atoms, _acts_reversed(acts), doc_norm, doc_idx
    )
    reversed_order = restitution_order(source, reversed_positions)
    row["reversed_acts"] = (
        ni.composite_preservation_score(source, reversed_order)
        if reversed_order
        else 0.0
    )
    row["controls"] = controls(state, seed)
    return row


def format_row(row: Dict[str, Any]) -> str:
    """One document's line: ids, kinds and counts — never a corpus passage."""
    if row["measure"] == "none":
        return f"  {row['label']}  no measure — {row.get('reason', 'no atom recorded')}"
    kinds = ", ".join(
        f"{kind} {row['kinds'][kind]}" for kind in KINDS if row["kinds"].get(kind)
    )
    carried = row.get("carried_kinds") or {}
    carried_text = ", ".join(
        f"{kind} {carried[kind]}" for kind in KINDS if carried.get(kind)
    )
    line = (
        f"  {row['label']}  atoms {row['n_atoms']} ({kinds})"
        f" | carried {row['n_carried']} ({carried_text or 'none'})"
        f" | coverage {row['coverage']:.3f} order {row['order_preservation']:.3f}"
        f" score {row['score']:.3f} {row['verdict']}"
        f" | reversed_acts {row['reversed_acts']:.3f}"
    )
    if row.get("unpositioned"):
        line += " | unpositioned " + ", ".join(
            f"{kind} {count}" for kind, count in sorted(row["unpositioned"].items())
        )
    return line


# ---------------------------------------------------------------------------
# The run
# ---------------------------------------------------------------------------


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Free narrative-information replay over recorded panel states."
    )
    parser.add_argument(
        "--states-dir",
        action="append",
        required=True,
        help="a cycle's states directory; repeat for several cycles",
    )
    parser.add_argument(
        "--panel-file",
        default=None,
        help="the panel file the d<N> labels follow (default: the cycle's own record)",
    )
    parser.add_argument("--out", default=None, help="a gitignored JSON path")
    parser.add_argument("--seed", type=int, default=c.DEFAULT_SEED)
    args = parser.parse_args(list(argv) if argv is not None else None)

    directories = [Path(directory) for directory in args.states_dir]
    explicit = Path(args.panel_file) if args.panel_file else None
    blocks: List[Tuple[Path, Optional[Path], List[Dict[str, Any]]]] = []
    loaded = 0
    for directory in directories:
        docs = c.docs_in(directory)
        if not docs:
            continue
        panel, panel_file = c.resolve_panel(directory, explicit)
        labels = c.doc_labels(docs, panel)
        rows: List[Dict[str, Any]] = []
        for doc in docs:
            loaded += 1
            rows.append(
                document_row(c.load_state(directory, doc), labels[doc], args.seed)
            )
        blocks.append((directory, panel_file, rows))

    if not loaded:
        print("no state file loaded — no measure")
        return EXIT_NO_STATES

    header = c.render_provenance(
        Path(__file__),
        list(argv) if argv is not None else sys.argv[1:],
        directories=directories,
        loaded=loaded,
    )
    print(header)

    failed = [
        (directory, row)
        for directory, _panel_file, rows in blocks
        for row in rows
        if row.get("controls") and not row["controls"].get("ok", False)
    ]
    if failed:
        for directory, row in failed:
            print(
                f"  controls failed {directory} {row['label']}:"
                f" {', '.join(row['controls']['failures'])}"
            )
        print("no score printed — the controls come before the numbers")
        return EXIT_CONTROLS

    for directory, panel_file, rows in blocks:
        print(f"dir {c._shown_path(directory)} ({len(rows)} states)")
        print(c.labels_note(panel_file))
        for row in rows:
            print(format_row(row))
    measured = sum(
        1 for _d, _p, rows in blocks for row in rows if row["measure"] == "read"
    )
    empty = loaded - measured
    print(f"summary: documents {loaded} | measured {measured} | no measure {empty}")

    if args.out:
        out_path = Path(args.out)
        c.ensure_gitignored(out_path)
        payload = {
            "provenance": header,
            "directories": [
                {"dir": c._shown_path(directory), "rows": rows}
                for directory, _panel_file, rows in blocks
            ],
        }
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8"
        )
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
