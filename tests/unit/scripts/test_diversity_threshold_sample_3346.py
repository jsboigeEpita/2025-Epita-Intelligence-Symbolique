# -*- coding: utf-8 -*-
"""#3346 — a distinct-count threshold over random draws needs a sound sample.

The Cluedo suite draws a secret solution with unseeded ``random.choice`` over
27 equally likely outcomes and asserts that at least three of the draws are
distinct. Over five draws that assertion fails by chance: measured on 02/01
(2027) on this seat, **5 failures in 5000 draws (0.10 %)**, and it reddened
the gate of an unrelated pull request (run 53225360439) — the failure had
nothing to do with the code under test.

The repair (#3346, pull request #3352) is a sample of 50: the threshold is
**not** lowered, no seed is fixed, nothing is rerun or xfailed — over 50
draws P(at most 2 distinct of 27) is 351 · (2/27)⁵⁰ ≈ 10⁻³¹, so the
assertion stops being luck and starts measuring diversity.

The repair of 02/11 reached one copy of that suite only. The copy the gate
runs — ``tests/integration/workers/worker_cluedo_extended_workflow.py``, run
in a subprocess by ``tests/integration/triage/test_cluedo_extended_workflow.py``
— kept the five draws and kept reddening the gate. The guard below is what
makes that loss impossible to repeat silently: **no test may assert a
distinct-count threshold over draws whose sample is too small for the
threshold to hold.**

The rule is one number, 50, the bound #3346 established for a 27-outcome
space. The census of the whole test tree (02/01) finds exactly four
assertions of this shape, all of them the Cluedo diversity one: a threshold
of 3 over draws. A threshold of 1 is trivially safe and is not judged.

The population is the TRACKED files (#2821): a file not yet committed is
absent from the index, so the guard stays green on a seat and reddens on CI,
where the file exists.
"""

import ast
from pathlib import Path
from typing import Dict, List, NamedTuple, Optional

from tests.support.tree_walk import iter_tracked_files

REPO = Path(__file__).resolve().parents[3]

#: The sample #3346 established. Over 50 draws of 27 equally likely
#: outcomes, P(at most 2 distinct) ≈ 351 · (2/27)⁵⁰ ≈ 10⁻³¹.
MIN_SAMPLE = 50


class Threshold(NamedTuple):
    """One ``assert <distinct count> >= k`` over a drawn list."""

    path: str
    line: int
    name: str
    threshold: int
    source: str
    sample: Optional[int]


def _draw_bounds(function: ast.AST) -> Dict[str, int]:
    """The list name -> the bound of the loop that fills it."""
    bounds: Dict[str, int] = {}
    for node in ast.walk(function):
        if not isinstance(node, ast.For):
            continue
        if not (
            isinstance(node.iter, ast.Call)
            and isinstance(node.iter.func, ast.Name)
            and node.iter.func.id == "range"
            and len(node.iter.args) == 1
            and isinstance(node.iter.args[0], ast.Constant)
            and isinstance(node.iter.args[0].value, int)
        ):
            continue
        for statement in ast.walk(node):
            if (
                isinstance(statement, ast.Call)
                and isinstance(statement.func, ast.Attribute)
                and statement.func.attr == "append"
                and isinstance(statement.func.value, ast.Name)
            ):
                bounds[statement.func.value.id] = node.iter.args[0].value
    return bounds


def _distinct_counts(function: ast.AST) -> Dict[str, str]:
    """The counted name -> the list whose distinct values it counts."""
    mapping: Dict[str, str] = {}
    for node in ast.walk(function):
        if not isinstance(node, ast.Assign) or not isinstance(node.value, ast.Call):
            continue
        call = node.value
        if not (isinstance(call.func, ast.Name) and call.func.id == "len"):
            continue
        if len(call.args) != 1 or not isinstance(call.args[0], ast.Call):
            continue
        inner = call.args[0]
        if not (isinstance(inner.func, ast.Name) and inner.func.id == "set"):
            continue
        if len(inner.args) != 1 or not isinstance(inner.args[0], ast.GeneratorExp):
            continue
        generators = inner.args[0].generators
        if not generators or not isinstance(generators[0].iter, ast.Name):
            continue
        for target in node.targets:
            if isinstance(target, ast.Name):
                mapping[target.id] = generators[0].iter.id
    return mapping


def _thresholds_in(path: Path, relative: str) -> List[Threshold]:
    found: List[Threshold] = []
    try:
        tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
    except (SyntaxError, ValueError):
        return found
    for function in ast.walk(tree):
        if not isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        bounds = _draw_bounds(function)
        counts = _distinct_counts(function)
        if not counts:
            continue
        for node in ast.walk(function):
            if not isinstance(node, ast.Assert) or not isinstance(
                node.test, ast.Compare
            ):
                continue
            compare = node.test
            if len(compare.ops) != 1 or not isinstance(compare.ops[0], ast.GtE):
                continue
            if not isinstance(compare.left, ast.Name):
                continue
            limit = compare.comparators[0]
            if not (isinstance(limit, ast.Constant) and isinstance(limit.value, int)):
                continue
            source = counts.get(compare.left.id)
            if source is None:
                continue
            found.append(
                Threshold(
                    path=relative,
                    line=node.lineno,
                    name=compare.left.id,
                    threshold=limit.value,
                    source=source,
                    sample=bounds.get(source),
                )
            )
    return found


def _all_thresholds() -> List[Threshold]:
    found: List[Threshold] = []
    for path in iter_tracked_files(REPO):
        relative = path.relative_to(REPO).as_posix()
        if not relative.startswith("tests/") or not relative.endswith(".py"):
            continue
        if not path.is_file():
            continue
        found.extend(_thresholds_in(path, relative))
    return found


def test_every_distinct_threshold_over_draws_has_a_sound_sample():
    """A threshold above 1 over random draws needs a sample of at least 50."""
    unsound = [
        threshold
        for threshold in _all_thresholds()
        if threshold.threshold > 1
        and (threshold.sample is None or threshold.sample < MIN_SAMPLE)
    ]
    assert not unsound, (
        "a distinct-count threshold over random draws is not safe with this "
        f"sample (minimum {MIN_SAMPLE}, #3346): "
        + "; ".join(
            f"{item.path}:{item.line} — {item.name} >= {item.threshold} over "
            f"{item.sample} draw(s)"
            for item in unsound
        )
    )


def test_the_cluedo_diversity_sample_is_the_repaired_one():
    """The suite the gate runs draws 50 solutions, not 5.

    The repair of 02/11 (#3346, pull request #3352) reached one copy of the
    Cluedo suite only; the copy the gate runs in a subprocess kept the five
    draws and kept reddening the gate. This test names that copy.
    """
    relative = "tests/integration/workers/worker_cluedo_extended_workflow.py"
    thresholds = [
        threshold
        for threshold in _all_thresholds()
        if threshold.path == relative and threshold.threshold > 1
    ]
    assert thresholds, f"the diversity assertion is no longer found in {relative}"
    for threshold in thresholds:
        assert threshold.sample == MIN_SAMPLE, (
            f"{relative}:{threshold.line} — {threshold.name} >= "
            f"{threshold.threshold} is drawn over {threshold.sample} "
            f"solution(s); #3346 draws {MIN_SAMPLE}"
        )
