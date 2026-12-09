"""The narrative-information measure, ported from CoursIA — same definition, same names.

#3890. CoursIA's ``scripts/argumentation/narrative_information.py`` (commit
``2e89158cda5``, 2026-10-07; CoursIA #19603 / #19606) adapts Ashley et al.,
*On Narrative Information and the Distillation of Stories*
(arXiv:2211.12423). Given the atoms of a trace (the producer) and of a
restitution (the consumer), it reads:

- :func:`coverage_score` — the share of the source's atoms the restitution
  carries;
- :func:`kendall_tau_on_shared` — the order the shared atoms keep;
- :func:`composite_preservation_score` — the harmonic mean of the two, and
  :func:`verdict_from_score` the band it falls in.

**The order term is CoursIA's, kept as it is.** It is called a Kendall tau
there, but it is ``1 - levenshtein(sub_src, sub_rest) / max(len)`` over the
deduplicated first-appearance subsequences of the **shared** atoms — a rank
distance, not Kendall's pair count. The two projects must stay comparable, so
this port keeps the formula, the names and the thresholds; a true Kendall tau
here would read another number under the same name.

**The extractors are not ported.** CoursIA's atoms are the trace's axes and
probatory roles, found by a regex over a text; this project's atoms are the
recorded state's findings, and :mod:`scripts.panel.narrative_information_replay`
builds them from the record (the units, the defeated arguments, the
articulation points, the first reading's moves). This module is the surface the
two projects share: the measure.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Dict, List, Sequence

#: Above this composite score the restitution keeps order AND substance.
PRESERVES_HIGH = 0.80
#: Between this and ``PRESERVES_HIGH``: the substance survives, the order breaks.
PRESERVES_MID = 0.50


def levenshtein(a: Sequence[str], b: Sequence[str]) -> int:
    """The edit distance between two atom sequences (insert, delete, replace)."""
    if not a:
        return len(b)
    if not b:
        return len(a)
    n, m = len(a), len(b)
    prev: List[int] = list(range(m + 1))
    curr: List[int] = [0] * (m + 1)
    for i in range(1, n + 1):
        curr[0] = i
        for j in range(1, m + 1):
            cost = 0 if a[i - 1] == b[j - 1] else 1
            curr[j] = min(curr[j - 1] + 1, prev[j] + 1, prev[j - 1] + cost)
        prev, curr = curr, prev
    return prev[m]


def normalised_order_score(source: Sequence[str], restitution: Sequence[str]) -> float:
    """``1 - levenshtein / max(len)``: 1.0 identical, 0.0 nothing in common.

    CoursIA's rule for two empty sequences is 1.0 (nothing to break), and 0.0
    when only one is empty.
    """
    if not source and not restitution:
        return 1.0
    if not source or not restitution:
        return 0.0
    return 1.0 - levenshtein(source, restitution) / max(len(source), len(restitution))


def coverage_score(source: Sequence[str], restitution: Sequence[str]) -> float:
    """The share of the source's distinct atoms the restitution carries.

    An empty source covers everything (CoursIA's rule): there was nothing to
    carry. Callers that would read that 1.0 as « full preservation » must
    refuse to measure a source of zero atoms instead.
    """
    if not source:
        return 1.0
    return len(set(source) & set(restitution)) / len(set(source))


def _dedup_preserve_order(seq: Sequence[str]) -> List[str]:
    """The sequence's atoms, each kept at its first appearance."""
    seen = set()
    out: List[str] = []
    for atom in seq:
        if atom not in seen:
            seen.add(atom)
            out.append(atom)
    return out


def kendall_tau_on_shared(source: Sequence[str], restitution: Sequence[str]) -> float:
    """The order the shared atoms keep, by CoursIA's normalised distance.

    With one shared atom or none there is no pair to disorder: 1.0.
    """
    shared = set(source) & set(restitution)
    if len(shared) <= 1:
        return 1.0
    sub_src = _dedup_preserve_order([atom for atom in source if atom in shared])
    sub_rest = _dedup_preserve_order([atom for atom in restitution if atom in shared])
    return normalised_order_score(sub_src, sub_rest)


def composite_preservation_score(
    source: Sequence[str], restitution: Sequence[str]
) -> float:
    """The harmonic mean of coverage and order; 0.0 if either is 0.0."""
    if not source and not restitution:
        return 1.0
    coverage = coverage_score(source, restitution)
    tau = kendall_tau_on_shared(source, restitution)
    if coverage == 0.0 or tau == 0.0:
        return 0.0
    return 2.0 * coverage * tau / (coverage + tau)


def infonce_lower_bound(num_atoms: float) -> float:
    """CoursIA's ``log(n) - 1`` binding: 0 for fewer than one atom."""
    if num_atoms < 1:
        return 0.0
    return math.log(num_atoms) - 1.0


def verdict_from_score(score: float) -> str:
    """The band a composite score falls in, by CoursIA's thresholds."""
    if score > PRESERVES_HIGH:
        return "PRESERVES >80%"
    if score >= PRESERVES_MID:
        return "PRESERVES 50-80%"
    return "LOSSY <50%"


@dataclass
class PreservationReport:
    """One document's preservation reading, in CoursIA's field names."""

    corpus: str
    n_source: int
    n_restitution: int
    coverage: float
    order_preservation: float
    order_score: float
    infonce_lower_bound: float
    verdict: str

    def as_dict(self) -> Dict[str, object]:
        return {
            "corpus": self.corpus,
            "n_source": self.n_source,
            "n_restitution": self.n_restitution,
            "coverage": round(self.coverage, 4),
            "order_preservation": round(self.order_preservation, 4),
            "order_score": round(self.order_score, 4),
            "infonce_lower_bound": round(self.infonce_lower_bound, 4),
            "verdict": self.verdict,
        }


def measure_preservation(
    corpus: str, source: Sequence[str], restitution: Sequence[str]
) -> PreservationReport:
    """The full reading of one restitution against one source's atoms."""
    coverage = coverage_score(source, restitution)
    tau = kendall_tau_on_shared(source, restitution)
    score = composite_preservation_score(source, restitution)
    n = max(len(source), len(restitution))
    return PreservationReport(
        corpus=corpus,
        n_source=len(source),
        n_restitution=len(restitution),
        coverage=coverage,
        order_preservation=tau,
        order_score=score,
        infonce_lower_bound=infonce_lower_bound(float(n)),
        verdict=verdict_from_score(score),
    )
