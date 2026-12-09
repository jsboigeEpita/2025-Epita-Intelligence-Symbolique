"""#3890 — the ported narrative-information measure keeps CoursIA's numbers.

The measure is the compatible surface between the two projects: the same
definition and the same names as CoursIA's ``scripts/argumentation/
narrative_information.py``. The values asserted here are the ones CoursIA's
own test file asserts (reverse of four shared atoms, the palindrome, the
half-shared coverage, the empty cases, the verdict thresholds, the order of a
single shared atom): a port that drifts from one of them breaks the property
the two projects need.

Hermetic: strings of one letter, no corpus, no seat, no key.
"""

from __future__ import annotations

import math
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[4]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.panel import narrative_information as ni  # noqa: E402

# --- coverage ----------------------------------------------------------------


def test_coverage_of_a_half_shared_source():
    assert ni.coverage_score(["a", "b", "g", "d"], ["a", "g", "extra"]) == 0.5


def test_an_empty_source_covers_everything():
    # CoursIA's rule, kept as it is: nothing to carry, nothing lost.
    assert ni.coverage_score([], ["a"]) == 1.0


def test_an_empty_restitution_covers_nothing():
    assert ni.coverage_score(["a", "b"], []) == 0.0


def test_coverage_counts_distinct_atoms():
    assert ni.coverage_score(["a", "a", "b"], ["a"]) == 0.5


# --- order -------------------------------------------------------------------


def test_dedup_keeps_the_first_appearance():
    assert ni._dedup_preserve_order(["b", "a", "b", "c", "a"]) == ["b", "a", "c"]


def test_reversed_atoms_lose_the_order():
    source = ["a", "b", "c", "d"]
    assert ni.kendall_tau_on_shared(source, list(reversed(source))) == 0.0
    assert ni.composite_preservation_score(source, list(reversed(source))) == 0.0


def test_palindrome_keeps_a_third_of_the_order():
    assert ni.kendall_tau_on_shared(["a", "b", "c"], ["c", "b", "a"]) == pytest.approx(
        1.0 / 3.0
    )
    assert ni.composite_preservation_score(["a", "b", "c"], ["c", "b", "a"]) == (
        pytest.approx(0.5)
    )


def test_one_shared_atom_keeps_the_order():
    assert ni.kendall_tau_on_shared(["a"], ["a", "z"]) == 1.0
    assert ni.kendall_tau_on_shared(["a"], ["b"]) == 1.0


def test_identity_is_full_preservation():
    report = ni.measure_preservation("d0", ["a", "b", "c"], ["a", "b", "c"])
    assert report.coverage == 1.0
    assert report.order_preservation == 1.0
    assert report.order_score == 1.0
    assert report.verdict == "PRESERVES >80%"


def test_nothing_carried_scores_zero():
    report = ni.measure_preservation("d0", ["a", "b", "c"], [])
    assert report.coverage == 0.0
    assert report.order_score == 0.0
    assert report.verdict == "LOSSY <50%"


def test_both_empty_is_identity():
    assert ni.composite_preservation_score([], []) == 1.0
    assert ni.normalised_order_score([], []) == 1.0


# --- verdict -----------------------------------------------------------------


def test_verdict_thresholds_are_strict_at_the_top():
    assert ni.verdict_from_score(0.80) == "PRESERVES 50-80%"
    assert ni.verdict_from_score(0.81) == "PRESERVES >80%"
    assert ni.verdict_from_score(0.50) == "PRESERVES 50-80%"
    assert ni.verdict_from_score(0.49) == "LOSSY <50%"


# --- report ------------------------------------------------------------------


def test_infonce_lower_bound_is_log_minus_one():
    assert ni.infonce_lower_bound(0) == 0.0
    assert ni.infonce_lower_bound(1) == pytest.approx(-1.0)
    assert ni.infonce_lower_bound(math.e**3) == pytest.approx(2.0)


def test_report_counts_and_rounds():
    report = ni.measure_preservation("d0", ["a", "b", "c", "d"], ["a", "c"])
    assert report.n_source == 4
    assert report.n_restitution == 2
    assert report.coverage == 0.5
    as_dict = report.as_dict()
    assert as_dict["corpus"] == "d0"
    assert as_dict["n_source"] == 4
    assert set(as_dict) == {
        "corpus",
        "n_source",
        "n_restitution",
        "coverage",
        "order_preservation",
        "order_score",
        "infonce_lower_bound",
        "verdict",
    }
    assert all(
        isinstance(as_dict[key], float)
        for key in ("coverage", "order_preservation", "order_score")
    )
    assert as_dict["coverage"] == round(report.coverage, 4)
