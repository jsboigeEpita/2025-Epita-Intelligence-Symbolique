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
fallacies' record order (the order the walk identified them in, never the
spelling of their ids) — then the document offset, then the id. One passage can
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

**The same reversal on the recorded restitution is a reading, never a
control.** The positive control reverses a list the instrument writes itself,
so it holds or fails on the measure, whatever the record. Applied to the
recorded acts, the same gesture reads the record: the acts swapped (act1 ↔
act3, each act kept) print as ``reversed_acts``, the carried list reversed
atom by atom as ``list_rev``. Neither is asserted. A record whose order term
sits at the measure's floor has nothing left to lose — there the reversed
reading ties or rises — so the summary counts how many documents read higher,
lower or tied. On the twenty recorded panel states (c23b and c25) the acts
swap rose on 8 documents, fell on 3 and tied on 9; the carried list reversed
read higher on 3 of the 18 that carry two atoms or more, lower on 9 and tied
on 6.

Two more readings stand beside each score, because the order term depends on
which list is called the source and the coverage on what counts as carried.
``doc_order`` prints the order term again, with the source list following the
document (the findings by the offset of their passage) instead of the trace's
support order. ``carriers`` counts how many carried atoms a « quote » anchors
where the acts first carry them, and how many a six-word run does.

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
import statistics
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
#: What anchors a carried atom: a « quote » naming its span, or a run only.
CARRIER_QUOTE = "quote"
CARRIER_RUN = "run"
#: Two scores closer than this are one reading, not a rise or a fall.
EPS = 1e-12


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


def atoms_of(
    state: Dict[str, Any],
) -> Tuple[List[Atom], Dict[str, int], Dict[str, int]]:
    """The recorded findings as atoms, plus the two denominators a reader needs.

    ``unpositioned`` counts, by kind, the findings the instrument could not
    place in the document (no evidence quoted, or a quote that does not occur
    there) — they are counted, never scored. ``no_target`` counts the fallacy
    records that name no examined unit, so a defeat total can be read against
    the record's own total rather than against nothing.
    """
    raw = state.get("raw_text") or ""
    if not isinstance(raw, str):
        raw = ""
    norm, idx = c.normalized(raw)
    evidence = _unit_evidence(state, raw)
    ranks = _trace_ranks(state)
    units = state.get("identified_arguments") or {}
    atoms: List[Atom] = []
    unpositioned: Counter[str] = Counter()
    no_target: Counter[str] = Counter()
    seen: Set[str] = set()

    def add(atom: Atom) -> None:
        if atom.atom_id not in seen:
            seen.add(atom.atom_id)
            atoms.append(atom)

    moves = (state.get("defining_moves") or {}).get("moves") or []
    from argumentation_analysis.agents.core.reading import is_editorial_move

    for position, move in enumerate(moves):
        if not isinstance(move, dict):
            continue
        # #4037 — a move the first reading filed ``editorial`` (its quote lies
        # inside a bracketed note of the document) is never the thesis, the
        # mechanism nor a pillar: it is context about the document and forms
        # no atom here.
        if is_editorial_move(move):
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
            unpositioned[move_kind] += 1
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
    # The record's own order — the order the walk identified them in. Sorting
    # the keys would order the defeats by the spelling of their ids, and the
    # lexicographic order of ``fallacy_10`` and ``fallacy_2`` is neither the
    # walk's nor the document's.
    for position, (fallacy_id, fallacy) in enumerate(fallacies.items()):
        if not isinstance(fallacy, dict):
            continue
        target = fallacy.get("target_argument_id")
        if not isinstance(target, str) or target not in units:
            no_target[DEFEAT] += 1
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

    return atoms, dict(unpositioned), dict(no_target)


def _support_key(atom: Atom) -> Tuple[int, int, int, int, str]:
    return (
        atom.tier,
        SUB[atom.kind],
        atom.order,
        atom.span[0] if atom.span else 0,
        atom.atom_id,
    )


def _document_key(atom: Atom) -> Tuple[int, int, str]:
    return (
        atom.span[0] if atom.span else 0,
        atom.span[1] if atom.span else 0,
        atom.atom_id,
    )


def support_order(atoms: Sequence[Atom]) -> List[str]:
    """The findings in the trace's support order (the source list)."""
    return [atom.atom_id for atom in sorted(atoms, key=_support_key)]


def document_order(atoms: Sequence[Atom]) -> List[str]:
    """The same findings in the document's own order — the other source list."""
    return [atom.atom_id for atom in sorted(atoms, key=_document_key)]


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


def _anchors(
    atom: Atom,
    per_act: Sequence[Tuple[str, List[int], Set[str], List[Tuple[int, c.Span]]]],
) -> List[Tuple[int, int, int]]:
    """Every place the acts carry ``atom``: ``(act index, offset, carrier)``.

    ``carrier`` is 0 when a « quote » names the atom's span there, 1 when only
    a six-word run of its evidence does — the smallest tuple wins, so a quote
    and a run at the same offset read as a quote.
    """
    runs = c.word_runs(atom.evidence, RUN_WORDS) if atom.evidence else set()
    out: List[Tuple[int, int, int]] = []
    for act_index, (norm, idx, act_runs, quotes) in enumerate(per_act):
        if atom.span is not None:
            for start, span in quotes:
                if c.overlaps(span, atom.span):
                    out.append((act_index, start, 0))
        for run in runs & act_runs:
            place = norm.find(run)
            if place >= 0:
                out.append((act_index, idx[place], 1))
    return out


def carried_anchors(
    atoms: Sequence[Atom],
    acts: Mapping[str, str],
    doc_norm: str,
    doc_idx: Sequence[int],
) -> Tuple[Dict[str, Tuple[int, int]], Dict[str, str]]:
    """Each carried atom's first anchor, and what anchors it (quote or run)."""
    per_act = _act_indexes(acts, doc_norm, doc_idx)
    positions: Dict[str, Tuple[int, int]] = {}
    carriers: Dict[str, str] = {}
    for atom in atoms:
        anchors = _anchors(atom, per_act)
        if not anchors:
            continue
        act_index, position, carrier = min(anchors)
        positions[atom.atom_id] = (act_index, position)
        carriers[atom.atom_id] = CARRIER_RUN if carrier else CARRIER_QUOTE
    return positions, carriers


def carried_positions(
    atoms: Sequence[Atom],
    acts: Mapping[str, str],
    doc_norm: str,
    doc_idx: Sequence[int],
) -> Dict[str, Tuple[int, int]]:
    """``atom id -> (act index, character offset in that act)`` of its first anchor."""
    return carried_anchors(atoms, acts, doc_norm, doc_idx)[0]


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
    atoms, _unpositioned, _no_target = atoms_of(state)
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
    atoms, unpositioned, no_target = atoms_of(state)
    source = support_order(atoms)
    row: Dict[str, Any] = {
        "label": label,
        "measure": "read" if source else "none",
        "n_atoms": len(atoms),
        "kinds": dict(Counter(atom.kind for atom in atoms)),
        "unpositioned": unpositioned,
        "no_target": no_target,
    }
    if not source:
        row.update(n_source=0, n_restitution=0, n_carried=0, reason="no atom recorded")
        return row

    acts = act_texts(state)
    doc_norm, doc_idx = document_stream(state)
    positions, carriers = carried_anchors(atoms, acts, doc_norm, doc_idx)
    restitution = restitution_order(source, positions)
    report = ni.measure_preservation(label, source, restitution)
    carried = Counter(atom.kind for atom in atoms if atom.atom_id in positions)
    by_document = document_order(atoms)
    row.update(
        n_source=report.n_source,
        n_restitution=report.n_restitution,
        n_carried=len(restitution),
        carried_kinds=dict(carried),
        carriers=dict(Counter(carriers.values())),
        coverage=report.coverage,
        order_preservation=report.order_preservation,
        score=report.order_score,
        infonce_lower_bound=report.infonce_lower_bound,
        verdict=report.verdict,
        document_order=ni.kendall_tau_on_shared(
            by_document, restitution_order(by_document, positions)
        ),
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
    # The same reversal applied to the recorded restitution, atom by atom: a
    # reading of the record, never a control (see the module docstring).
    row["reversed_restitution"] = (
        ni.composite_preservation_score(source, list(reversed(restitution)))
        if len(restitution) >= 2
        else None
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
    carriers = row.get("carriers") or {}
    carriers_text = ", ".join(
        f"{name} {carriers[name]}"
        for name in (CARRIER_QUOTE, CARRIER_RUN)
        if carriers.get(name)
    )
    list_rev = row.get("reversed_restitution")
    line = (
        f"  {row['label']}  atoms {row['n_atoms']} ({kinds})"
        f" | carried {row['n_carried']} ({carried_text or 'none'})"
        f" | carriers {carriers_text or 'none'}"
        f" | coverage {row['coverage']:.3f} order {row['order_preservation']:.3f}"
        f" score {row['score']:.3f} {row['verdict']}"
        f" | doc_order {row['document_order']:.3f}"
        f" | reversed_acts {row['reversed_acts']:.3f}"
        f" | list_rev {'-' if list_rev is None else format(list_rev, '.3f')}"
    )
    if row.get("unpositioned"):
        line += " | unpositioned " + ", ".join(
            f"{kind} {count}" for kind, count in sorted(row["unpositioned"].items())
        )
    if row.get("no_target"):
        line += " | names no examined unit " + ", ".join(
            f"{kind} {count}" for kind, count in sorted(row["no_target"].items())
        )
    return line


# ---------------------------------------------------------------------------
# What a set of documents reads together
# ---------------------------------------------------------------------------


def _median(values: Sequence[float]) -> Optional[float]:
    return statistics.median(values) if values else None


def _tally(rows: Sequence[Dict[str, Any]], field: str) -> Dict[str, int]:
    """How many documents a second reading reads higher, lower or tied."""
    out = {"higher": 0, "lower": 0, "tied": 0}
    for row in rows:
        other = row.get(field)
        if other is None:
            continue
        if other > row["score"] + EPS:
            out["higher"] += 1
        elif other < row["score"] - EPS:
            out["lower"] += 1
        else:
            out["tied"] += 1
    return out


def summary_of(rows: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    """A block's medians and reversal tallies — the readings' shape.

    The two order medians are taken over the documents carrying two or more
    atoms: below that the measure's order term has no pair to disorder and
    reads 1.0 by its own rule, which is a convention, not an order.
    """
    read = [row for row in rows if row["measure"] == "read"]
    ordered = [row for row in read if row["n_carried"] >= 2]
    carriers: Counter[str] = Counter()
    kinds: Counter[str] = Counter()
    for row in read:
        carriers.update(row.get("carriers") or {})
        kinds.update(row.get("kinds") or {})
    return {
        "documents": len(rows),
        "measured": len(read),
        "no_measure": len(rows) - len(read),
        "atoms": sum(kinds.values()),
        "kinds": dict(kinds),
        "coverage_median": _median([row["coverage"] for row in read]),
        "order_median": _median([row["order_preservation"] for row in ordered]),
        "document_order_median": _median([row["document_order"] for row in ordered]),
        "ordered_documents": len(ordered),
        "acts_reversed": _tally(read, "reversed_acts"),
        "list_reversed": _tally(ordered, "reversed_restitution"),
        "carriers": dict(carriers),
    }


def format_summary(block: Mapping[str, Any], label: str = "summary") -> str:
    """One line: the block's medians and tallies — counts and numbers only."""

    def fmt(value: Optional[float]) -> str:
        return "-" if value is None else f"{value:.3f}"

    acts = block["acts_reversed"]
    listed = block["list_reversed"]
    carriers = block.get("carriers") or {}
    carriers_text = ", ".join(
        f"{name} {carriers[name]}"
        for name in (CARRIER_QUOTE, CARRIER_RUN)
        if carriers.get(name)
    )
    kinds = block.get("kinds") or {}
    kinds_text = ", ".join(f"{kind} {kinds[kind]}" for kind in KINDS if kinds.get(kind))
    return (
        f"  {label}: documents {block['documents']} | measured {block['measured']}"
        f" | no measure {block['no_measure']}"
        f" | atoms {block['atoms']} ({kinds_text or 'none'})"
        f" | coverage median {fmt(block['coverage_median'])}"
        f" | order median {fmt(block['order_median'])}"
        f" (document order {fmt(block['document_order_median'])},"
        f" {block['ordered_documents']} documents with 2+ carried atoms)"
        f" | carriers {carriers_text or 'none'}"
        f" | acts reversed: higher {acts['higher']} lower {acts['lower']}"
        f" tied {acts['tied']}"
        f" | list reversed: higher {listed['higher']} lower {listed['lower']}"
        f" tied {listed['tied']}"
    )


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
        print(format_summary(summary_of(rows), label="cycle"))
    overall = [row for _directory, _panel_file, rows in blocks for row in rows]
    print(format_summary(summary_of(overall)))

    if args.out:
        out_path = Path(args.out)
        c.ensure_gitignored(out_path)
        payload = {
            "provenance": header,
            "directories": [
                {
                    "dir": c._shown_path(directory),
                    "summary": summary_of(rows),
                    "rows": rows,
                }
                for directory, _panel_file, rows in blocks
            ],
            "summary": summary_of(overall),
        }
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8"
        )
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
