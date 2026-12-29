#!/usr/bin/env python3
"""#4314 — the census of assertions that compare a DURATION to a LIMIT.

A duration compared to a limit is the shape of a speed promise. On a loaded
seat such an assertion says something about the machine, not about the code:
it reddens when the box is busy, and it stays green when the code stopped
doing what it promised. The population is derived here, so that the question
"which of these is a speed promise?" has an answer that can be replayed.

**The rule.** An assertion belongs to the population when it compares a
**duration** to a **limit** with an ordering (``<``, ``<=``, ``>``, ``>=``).
An equality with a duration is a record check, not a limit.

**Two passes, because one rule cannot see everything.**

* **by shape** — the duration is a name whose last identifier carries one
  (``elapsed``, ``wall``, ``duration``, ``*_time``), or a name bound to the
  difference of two clock readings; the limit is a number, or arithmetic over
  numbers and names that is not a duration. A duration whose name says
  nothing is read by shape only when the budget beside it is stated over the
  run's own numbers (``k * sleep * 0.8``): a plain constant beside a plain
  constant is the shape of a whole-suite speed promise, and the data-flow
  pass is the one that reads it. Blind to a duration whose name says nothing
  (``time_2agents``) and to the ``self.assertLess`` forms.
* **by data flow** — inside each test function, the names bound to a clock
  reading, the names bound to a difference of two of them, and every
  assertion that compares one of those, whatever the names are called. Blind
  to a duration the test reads from a result instead of from a clock.

``tests/performance`` is counted apart: a performance suite states its speed
expectation on purpose.

Usage::

    python scripts/ci/census_duration_asserts.py            # the table
    python scripts/ci/census_duration_asserts.py --locations  # every row
    python scripts/ci/census_duration_asserts.py --class-f3   # the class F3 left
"""

from __future__ import annotations

import argparse
import ast
import json
import sys
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple, Union

#: The root of the test tree the census walks.
TESTS_ROOT = Path("tests")

#: The directory a performance suite lives in — counted apart.
PERFORMANCE_DIR = Path("tests/performance")

#: The clock functions whose reading is an instant of the platform clock.
CLOCK_FUNCTIONS = frozenset(
    {
        "monotonic",
        "monotonic_ns",
        "perf_counter",
        "perf_counter_ns",
        "process_time",
        "thread_time",
        "time",
        "now",
        "utcnow",
    }
)

#: The substrings a last identifier carries to be a duration.
DURATION_MARKERS = ("elapsed", "wall", "duration")

#: The suffixes a last identifier carries to be a duration.
DURATION_SUFFIXES = ("_time",)

#: The comparisons that order two values.
ORDERING_OPS = (ast.Lt, ast.LtE, ast.Gt, ast.GtE)

#: The unittest methods that compare two values.
UNITTEST_COMPARISONS = frozenset(
    {
        "assertLess",
        "assertLessEqual",
        "assertGreater",
        "assertGreaterEqual",
    }
)


# ---------------------------------------------------------------------------
# The identifiers an expression carries.
# ---------------------------------------------------------------------------


def _subscript_key(node: ast.AST) -> Optional[str]:
    """The key a subscript reads — the innermost one, for a chain."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.Subscript):
        return _subscript_key(node.slice)
    return None


def _last_identifier(node: ast.AST) -> Optional[str]:
    """The last identifier of an expression: its name, attribute or key."""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    if isinstance(node, ast.Subscript):
        return _subscript_key(node)
    if isinstance(node, ast.Call):
        return _last_identifier(node.func)
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return None


def _is_name_like(node: ast.AST) -> bool:
    """A name, an attribute or a keyed read — something that NAMES a value."""
    return isinstance(node, (ast.Name, ast.Attribute, ast.Subscript))


def _carries_duration(node: ast.AST) -> bool:
    """The expression names a duration: its last identifier carries one.

    Only a name, an attribute or a keyed read names a value. A call does
    not: ``phase._get_duration()`` is a duration the reader has to compute,
    and an assertion that compares it proves nothing about a speed.
    """
    if not _is_name_like(node):
        return False
    token = _last_identifier(node)
    if token is None:
        return False
    lowered = token.lower()
    if any(marker in lowered for marker in DURATION_MARKERS):
        return True
    return lowered.endswith(DURATION_SUFFIXES)


def _is_number_like(node: ast.AST) -> bool:
    """A number, or arithmetic over numbers and names."""
    if isinstance(node, ast.Constant):
        return isinstance(node.value, (int, float)) and not isinstance(node.value, bool)
    if isinstance(node, ast.Name):
        return True
    if isinstance(node, ast.UnaryOp):
        return _is_number_like(node.operand)
    if isinstance(node, ast.BinOp):
        return _is_number_like(node.left) and _is_number_like(node.right)
    return False


def _is_limit(node: ast.AST) -> bool:
    """The limit side: number-like arithmetic that is not itself a duration."""
    return _is_number_like(node) and not _carries_duration(node)


def _mentions_name(node: ast.AST) -> bool:
    """The expression reads a name of the run — not a constant of its own."""
    return any(isinstance(child, ast.Name) for child in ast.walk(node))


# ---------------------------------------------------------------------------
# The clock arithmetic.
# ---------------------------------------------------------------------------


def _is_clock_call(node: ast.AST) -> bool:
    """A reading of the platform clock (``time.monotonic()``, ``now()``)."""
    if not isinstance(node, ast.Call):
        return False
    name = _last_identifier(node.func)
    return name is not None and name in CLOCK_FUNCTIONS


def _is_clock_side(node: ast.AST, clocks: Set[str]) -> bool:
    """One side of a difference: a clock reading, or a name bound to one."""
    if isinstance(node, ast.Name):
        return node.id in clocks
    return _is_clock_call(node)


def _is_difference_of_clocks(node: ast.AST, clocks: Set[str]) -> bool:
    """The expression is a difference of two clock readings."""
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Sub):
        return _is_clock_side(node.left, clocks) and _is_clock_side(node.right, clocks)
    if isinstance(node, ast.Call):
        func = node.func
        if isinstance(func, ast.Attribute) and func.attr in {
            "total_seconds",
            "total_milliseconds",
        }:
            return _is_difference_of_clocks(func.value, clocks)
    return False


# ---------------------------------------------------------------------------
# The bindings of a function.
# ---------------------------------------------------------------------------


def _assignments(fn: ast.AST) -> List[Tuple[str, ast.AST]]:
    """The names bound in a function, in the order they are written."""
    found: List[Tuple[ast.stmt, str, ast.expr]] = []
    for node in ast.walk(fn):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    found.append((node, target.id, node.value))
        elif isinstance(node, ast.AnnAssign):
            if isinstance(node.target, ast.Name) and node.value is not None:
                found.append((node, node.target.id, node.value))
    found.sort(key=lambda item: (item[0].lineno, item[0].col_offset))
    return [(name, value) for _node, name, value in found]


def _bindings(fn: ast.AST) -> Tuple[Set[str], Set[str], Set[str]]:
    """The clock names, the duration names, and the shape-duration names.

    * a **clock name** is bound to a reading of the platform clock;
    * a **duration name** is bound to the difference of two clock readings —
      the name says nothing, the binding says it all;
    * a **shape duration name** is bound to the difference of a clock reading
      and a name that says nothing — the difference is visible in the source
      alone, without following what the names were bound to.
    """
    clocks: Set[str] = set()
    durations: Set[str] = set()
    shapes: Set[str] = set()
    for name, value in _assignments(fn):
        if _is_clock_call(value):
            clocks.add(name)
            continue
        if _is_difference_of_clocks(value, clocks):
            durations.add(name)
            if isinstance(value, ast.BinOp) and isinstance(value.op, ast.Sub):
                right = value.right
                if isinstance(right, ast.Name) and not _carries_duration(right):
                    shapes.add(name)
            continue
        if isinstance(value, ast.Call):
            func = value.func
            if isinstance(func, ast.Attribute) and func.attr in {
                "total_seconds",
                "total_milliseconds",
            }:
                receiver = func.value
                if (
                    isinstance(receiver, ast.BinOp)
                    and isinstance(receiver.op, ast.Sub)
                    and isinstance(receiver.right, ast.Name)
                    and not _carries_duration(receiver.right)
                ):
                    shapes.add(name)
    return clocks, durations, shapes


# ---------------------------------------------------------------------------
# The two passes.
# ---------------------------------------------------------------------------


def _compared_sides(test: ast.AST) -> Optional[Tuple[ast.AST, ast.AST]]:
    """The two sides of a comparison, and whether it orders them."""
    if isinstance(test, ast.Compare):
        if len(test.ops) != 1 or len(test.comparators) != 1:
            return None
        if not isinstance(test.ops[0], ORDERING_OPS):
            return None
        return test.left, test.comparators[0]
    if isinstance(test, ast.Call):
        name = _last_identifier(test.func)
        if name in UNITTEST_COMPARISONS and len(test.args) == 2:
            return test.args[0], test.args[1]
    return None


def _duration_side(node: ast.AST, shapes: Set[str]) -> Optional[str]:
    """How the compared value is a duration, by shape.

    ``"name"`` when the name itself carries a duration; ``"binding"`` when
    the source alone shows it bound to the difference of a clock reading and
    a name that says nothing; ``None`` when it says nothing.
    """
    if _carries_duration(node):
        return "name"
    if isinstance(node, ast.Name) and node.id in shapes:
        return "binding"
    return None


def _shape_rows(fn: ast.AST) -> List[ast.Assert]:
    """The assertions of a function whose compared value names a duration."""
    _clocks, _durations, shapes = _bindings(fn)
    rows: List[ast.Assert] = []
    for node in ast.walk(fn):
        if not isinstance(node, ast.Assert):
            continue
        sides = _compared_sides(node.test)
        if sides is None:
            continue
        left, right = sides
        for duration, limit in ((left, right), (right, left)):
            how = _duration_side(duration, shapes)
            if how is None or not _is_limit(limit):
                continue
            # A duration whose NAME says nothing is only a duration by shape
            # when the budget beside it is stated over the run's own numbers
            # (``k * sleep * 0.8``). A plain constant beside a plain constant
            # is the shape of a whole-suite speed promise, and the data-flow
            # pass is the one that reads it.
            if how == "binding" and not _mentions_name(limit):
                continue
            rows.append(node)
            break
    return rows


def _dataflow_rows(fn: ast.AST) -> List[Union[ast.Assert, ast.Call]]:
    """The assertions of a function that compare a duration bound in it."""
    _clocks, durations, _shapes = _bindings(fn)
    rows: List[Union[ast.Assert, ast.Call]] = []
    for node in ast.walk(fn):
        sides: Optional[Tuple[ast.AST, ast.AST]] = None
        if isinstance(node, ast.Assert):
            sides = _compared_sides(node.test)
        elif isinstance(node, ast.Call):
            name = _last_identifier(node.func)
            if name in UNITTEST_COMPARISONS and len(node.args) == 2:
                sides = (node.args[0], node.args[1])
        if sides is None:
            continue
        left, right = sides
        if not (_uses_derived(left, durations) or _uses_derived(right, durations)):
            continue
        if isinstance(node, (ast.Assert, ast.Call)):
            rows.append(node)
    return rows


def _uses_derived(node: ast.AST, derived: Set[str]) -> bool:
    """The expression reads a name bound to a difference of two clocks."""
    for child in ast.walk(node):
        if isinstance(child, ast.Name) and child.id in derived:
            return True
    return False


# ---------------------------------------------------------------------------
# The walk.
# ---------------------------------------------------------------------------


class Row:
    """One located assertion of the population."""

    def __init__(self, path: str, line: int, op: str, source: str) -> None:
        self.path = path
        self.line = line
        self.op = op
        self.source = source

    def key(self) -> Tuple[str, int]:
        return (self.path, self.line)

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, Row):
            return NotImplemented
        return self.key() == other.key()

    def __hash__(self) -> int:
        return hash(self.key())

    def as_dict(self) -> Dict[str, object]:
        return {
            "file": self.path,
            "line": self.line,
            "op": self.op,
            "source": self.source,
        }


def _op_name(node: ast.AST) -> str:
    if isinstance(node, ast.Compare):
        return type(node.ops[0]).__name__
    if isinstance(node, ast.Call):
        name = _last_identifier(node.func)
        return name or "Call"
    return "Compare"


def _source_of(lines: Sequence[str], node: Union[ast.Assert, ast.Call]) -> str:
    start = max(node.lineno - 1, 0)
    end = min(node.end_lineno or node.lineno, len(lines))
    return " ".join(line.strip() for line in lines[start:end])[:160]


def _walk_file(path: Path, root: Path) -> Tuple[Set[Row], Set[Row]]:
    """The shape rows and the data-flow rows of one file."""
    text = path.read_text(encoding="utf-8")
    lines = text.splitlines()
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return set(), set()
    rel = path.relative_to(root).as_posix()
    shape: Set[Row] = set()
    dataflow: Set[Row] = set()

    def locate(node: Union[ast.Assert, ast.Call], test: ast.AST) -> Row:
        return Row(rel, node.lineno, _op_name(test), _source_of(lines, node))

    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for assertion in _shape_rows(node):
                shape.add(locate(assertion, assertion.test))
            for comparison_row in _dataflow_rows(node):
                comparison = (
                    comparison_row.test
                    if isinstance(comparison_row, ast.Assert)
                    else comparison_row
                )
                dataflow.add(locate(comparison_row, comparison))
        elif isinstance(node, ast.Assert):
            # An assertion outside any function: only the name can say so.
            sides = _compared_sides(node.test)
            if sides is None:
                continue
            left, right = sides
            if (_carries_duration(left) and _is_limit(right)) or (
                _carries_duration(right) and _is_limit(left)
            ):
                shape.add(locate(node, node.test))
    return shape, dataflow


def census(root: Path) -> Dict[str, Set[Row]]:
    """The population, by pass, over the whole test tree."""
    shape_all: Set[Row] = set()
    flow_all: Set[Row] = set()
    for path in sorted((root / TESTS_ROOT).rglob("*.py")):
        if "__pycache__" in path.parts:
            continue
        if any(part.startswith("_") for part in path.parts):
            # pytest's ``norecursedirs`` skips the underscore directories
            # (``tests/_archived``): a file the gate never collects is not
            # part of the population the gate sees.
            continue
        shape, flow = _walk_file(path, root)
        shape_all |= shape
        flow_all |= flow
    return {
        "shape": shape_all,
        "dataflow": flow_all,
        "both": {r for r in shape_all if r in flow_all},
        "union": shape_all | flow_all,
    }


def _outside_performance(row: Row) -> bool:
    return not row.path.startswith(PERFORMANCE_DIR.as_posix() + "/")


#: The ordering each comparison form states — a ceiling or a floor.
CEILING_OPS = frozenset({"Lt", "LtE", "assertLess", "assertLessEqual"})
FLOOR_OPS = frozenset({"Gt", "GtE", "assertGreater", "assertGreaterEqual"})


#: The class F3 — the floors that a fast machine can undercut.
#:
#: A floor on a duration the **platform clock** produces is a promise about
#: the machine, not about the code: the clock's resolution is coarse, so a
#: sub-millisecond operation reads ``0.0``, and the floor fails while the
#: code keeps what it promised.  It is the mirror of a ceiling, which fails
#: on a slow seat.
#:
#: #4316 names twelve such rows and repairs them one by one, each with the
#: instrument that replaces the clock (a scripted clock, or a counter that
#: states the path instead of the duration).  The class is **declared** here,
#: file by file and source by source, so that "the class is empty" is a
#: measurement and not a claim: a row of the class is *still counted* while
#: the population holds it, and *repaired* when the population does not.
#:
#: Nine of the twelve read a duration the platform clock produces; three read
#: a value the test supplies itself (a mock's constant, a synthetic average,
#: a mock total) — for those the floor says nothing about the code either,
#: and the repair states the value exactly.
F3_ROWS: Tuple[Tuple[str, str], ...] = (
    (
        "tests/integration/test_orchestration_finale_integration.py",
        "assert session_result.total_duration > 0.0",
    ),
    (
        "tests/test_integration_success_validation.py",
        "assert response.processing_time > 0.0",
    ),
    (
        "tests/unit/argumentation_analysis/evaluation/test_benchmark_runner_advanced.py",
        "assert result.duration_seconds >= 0.025",
    ),
    (
        "tests/unit/argumentation_analysis/evaluation/test_synergy_analyzer_advanced.py",
        "assert light_metric.avg_duration > 0",
    ),
    (
        "tests/unit/argumentation_analysis/orchestration/test_conversation_orchestrator.py",
        "assert orch.state.processing_time > 0",
    ),
    (
        "tests/unit/argumentation_analysis/orchestration/test_conversational_orchestrator.py",
        'assert results["duration_seconds"] > 0',
    ),
    (
        "tests/unit/argumentation_analysis/reporting/test_real_time_trace_analyzer.py",
        "assert duration > 0",
    ),
    (
        "tests/unit/argumentation_analysis/test_plugin_framework.py",
        "assert result.average_duration_ms > 0",
    ),
    (
        "tests/unit/argumentation_analysis/test_plugin_framework.py",
        "assert result.min_duration_ms > 0",
    ),
    (
        "tests/unit/authentication/test_mock_elimination_advanced.py",
        "assert auth_duration > 0.05  # Authentique plus lent mais acceptable",
    ),
    (
        "tests/unit/scripts/test_run_live_reverify.py",
        'assert agg["total_duration_s"] > 0',
    ),
    (
        "tests/unit/utils/test_unified_pipeline.py",
        "assert result.execution_time > 0",
    ),
)


def class_f3(rows: Iterable[Row]) -> List[Tuple[str, str]]:
    """The rows of the class F3 that the population still counts."""
    counted = {(row.path, row.source) for row in rows}
    return [(path, source) for path, source in F3_ROWS if (path, source) in counted]


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--root",
        default=".",
        help="the checkout root (the test tree is walked from here)",
    )
    parser.add_argument(
        "--locations",
        action="store_true",
        help="print every located row, not only the table",
    )
    parser.add_argument("--json", action="store_true", help="print the table as JSON")
    parser.add_argument(
        "--class-f3",
        action="store_true",
        help="print the rows of the class F3 that the population still counts",
    )
    args = parser.parse_args(argv)

    root = Path(args.root).resolve()
    found = census(root)
    shape = found["shape"]
    flow = found["dataflow"]
    both = found["both"]
    union = found["union"]

    def outside(rows: Iterable[Row]) -> List[Row]:
        return [r for r in rows if _outside_performance(r)]

    def ceilings(rows: Iterable[Row]) -> List[Row]:
        return [r for r in rows if r.op in CEILING_OPS]

    def floors(rows: Iterable[Row]) -> List[Row]:
        return [r for r in rows if r.op in FLOOR_OPS]

    union_out = outside(union)
    table = {
        "by shape": {
            "whole tree": len(shape),
            "outside tests/performance": len(outside(shape)),
        },
        "by data flow": {
            "whole tree": len(flow),
            "outside tests/performance": len(outside(flow)),
        },
        "by both passes": {
            "whole tree": len(both),
            "outside tests/performance": len(outside(both)),
        },
        "union": {
            "whole tree": len(union),
            "outside tests/performance": len(union_out),
        },
    }
    f3_remaining = class_f3(union_out)
    summary: Dict[str, Any] = {
        "ceilings": len(ceilings(union_out)),
        "floors": len(floors(union_out)),
        "class F3": {
            "declared": len(F3_ROWS),
            "still counted": len(f3_remaining),
        },
    }

    if args.locations:
        for row in sorted(union, key=lambda r: (r.path, r.line)):
            print(f"{row.path}:{row.line}: {row.source}")
        return 0

    if args.class_f3:
        for path, source in f3_remaining:
            print(f"{path}: {source}")
        return 0

    if args.json:
        print(
            json.dumps({"table": table, "outside tests/performance": summary}, indent=2)
        )
        return 0

    print("#4314 — the population of duration-vs-limit assertions")
    print()
    print(f"{'pass':<20} {'whole tree':>12} {'outside tests/performance':>28}")
    for name, counts in table.items():
        print(
            f"{name:<20} {counts['whole tree']:>12} "
            f"{counts['outside tests/performance']:>28}"
        )
    print()
    print(
        f"outside tests/performance: {summary['ceilings']} ceilings, "
        f"{summary['floors']} floors"
    )
    print(
        f"class F3 (the floors #4316 named): {summary['class F3']['declared']} "
        f"declared, {summary['class F3']['still counted']} still counted"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
