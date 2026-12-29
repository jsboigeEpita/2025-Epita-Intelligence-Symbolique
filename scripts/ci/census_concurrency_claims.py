#!/usr/bin/env python3
"""#4317 — the census of tests that claim a concurrency and prove none.

A test function **claims a concurrency** when its name or its docstring names
one (``concurrent``, ``parallel``, ``simultaneous``, ``together``, ``wave``) in
the sense of parties running at the same time. Such a claim must be backed by
a **witness**: something only a concurrent execution can produce — a count of
parties in flight, a maximum observed in flight, an event or a barrier, a
lock, a budget whose subject *is* the concurrency. Without a witness the test
passes **identically** on a strictly sequential implementation: the name then
promises something the assertion never checks.

**The rule.** A test function enters the population when its name or its
docstring holds a concurrency word AND its own source holds no in-flight
witness. The witness is looked for with a **letter** boundary (``\\b``): a
substring boundary matches ``blocking`` as ``lock`` and hides whole rows.

**The population is not the verdict.** A row can carry a concurrency word in
another sense (``overlap`` of two spans, ``together`` as *in the same report
line*) or be proved by another instrument (a budget whose subject is the
concurrency, a count of builds under two readers). Those rows are declared
below, each with its reason, and the census reports what is left: the rows
that claim a concurrency and prove nothing about it. That list must be empty.

``tests/performance`` is counted apart: a performance suite states its speed
expectation on purpose.

Usage::

    python scripts/ci/census_concurrency_claims.py            # the table
    python scripts/ci/census_concurrency_claims.py --locations # every row
    python scripts/ci/census_concurrency_claims.py --json      # for a guard
"""

from __future__ import annotations

import argparse
import ast
import json
import re
import sys
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

#: The root of the repository — the paths of the table are relative to it.
ROOT = Path(__file__).resolve().parents[2]

#: The root of the test tree the census walks.
TESTS_ROOT = ROOT / "tests"

#: The directory a performance suite lives in — counted apart.
PERFORMANCE_DIR = ROOT / "tests" / "performance"

#: The words that name a concurrency, in the sense of parties running at once.
CONCURRENCY_WORDS = ("concurrent", "parallel", "simultaneous", "together", "wave")

#: The words the census reads before it restricts the sense.
ALL_SENSE_WORDS = CONCURRENCY_WORDS + ("overlap",)

#: The in-flight witnesses, looked for with a letter boundary.
WITNESS = re.compile(
    r"\b(meeting|held|rendezvous|barrier|semaphore|peak|in_flight|inflight"
    r"|active|running|started|pending|max_concurrent|gathered|event|is_set"
    r"|wait_for|call_log|qsize|in_progress|lock|critical_section"
    r"|concurrent_count|max_in_flight)\b",
    re.I,
)

#: The rows the population carries that are NOT a claim without a witness:
#: the word means something else, or another instrument proves the claim.
#: Each entry is (path, function, reason). The path is relative to the root.
JUDGED_EXCLUSIONS: Tuple[Tuple[str, str, str], ...] = (
    (
        "tests/integration/argumentation_analysis/agents/core/logic/test_eprover_real.py",
        "test_inconsistent_kb_reports_inconsistent_via_eprover",
        "'together' names the two formulas of the same KB, not parties in flight",
    ),
    (
        "tests/integration/workers/test_worker_ladr_from_structure_2504.py",
        "test_isolation_does_not_degrade_an_unwritable_combined_set",
        "'together' names the input of the survivors — one set, written one survivor at a time",
    ),
    (
        "tests/integration/workers/test_worker_prover9_ladr_2482.py",
        "test_isolation_does_not_degrade_a_refused_combined_set",
        "'together' names the set of formulas, not a simultaneity",
    ),
    (
        "tests/orchestration/hierarchical/test_delegation_decides_firsthand_1471_R648.py",
        "test_delegation_mode_decides_end_to_end_with_real_agents",
        "'parallel' names the Phase 2 of the descent; the test states the descent runs SEQUENTIALLY",
    ),
    (
        "tests/unit/api/test_budget_refund_2820.py",
        "test_concurrent_accepted_requests_are_atomic",
        "the reserve of three is the subject: eight threads, exactly three accepted",
    ),
    (
        "tests/unit/api/test_parametric_api.py",
        "test_all_selectors_propagated",
        "'together' means the selectors reach the same context",
    ),
    (
        "tests/unit/api/test_parametric_api.py",
        "test_endpoint_all_selectors_consumer",
        "'together' means the selectors reach the same context",
    ),
    (
        "tests/unit/argumentation_analysis/agents/core/context/test_borda_condorcet_independent_3530b.py",
        "test_a_points_witness_on_a_cycled_profile_reaches_the_block",
        "'together' names two voters whose points are added",
    ),
    (
        "tests/unit/argumentation_analysis/agents/core/context/test_personas_3377.py",
        "test_a_pair_that_can_move_but_prefers_the_baseline_is_dropped",
        "'together' names two players whose votes are added",
    ),
    (
        "tests/unit/argumentation_analysis/agents/core/reading/test_descent_frame_window_reach_3741.py",
        "test_the_stop_is_whole_not_a_cut_of_the_sentence_that_overflows",
        "'together' means the two nearest sentences fit in one window",
    ),
    (
        "tests/unit/argumentation_analysis/agents/test_plugins_active_in_kernel.py",
        "test_minimum_total_kernel_functions",
        "'together' means the plugins of the same kernel",
    ),
    (
        "tests/unit/argumentation_analysis/orchestration/test_cb1528_intra_invocation_item5.py",
        "test_mutation_without_the_bound_the_turn_is_not_cut",
        "'together' means the two tests read one after the other",
    ),
    (
        "tests/unit/argumentation_analysis/orchestration/test_corpus_kb_build_failure_3548.py",
        "test_simultaneous_readers_build_corpus_only_once",
        "the count of builds is the subject: two readers, one build",
    ),
    (
        "tests/unit/argumentation_analysis/orchestration/test_degraded_ledger_1749.py",
        "test_report_shows_the_three_states_together",
        "'together' means the three lists rendered beside each other",
    ),
    (
        "tests/unit/argumentation_analysis/orchestration/test_orchestration_strategies.py",
        "test_custom_all_parameters",
        "'together' means the parameters of the same call",
    ),
    (
        "tests/unit/argumentation_analysis/orchestration/test_player_play_positive_control_3386.py",
        "test_without_the_condorcet_tier_no_flip",
        "'together' means the casts of the same aggregate",
    ),
    (
        "tests/unit/argumentation_analysis/orchestration/test_spectacular_regression_suite.py",
        "test_l1_parallel_phases",
        "the declared level of the graph is the subject — a static claim",
    ),
    (
        "tests/unit/argumentation_analysis/plugins/test_fallacy_workflow_calibration.py",
        "test_calibrated_text_8_fallacies",
        "'parallel' is part of the method label 'wide_net_parallel'",
    ),
    (
        "tests/unit/argumentation_analysis/reporting/restitution/test_act3_verbatim_beside_restatement_3572.py",
        "test_line_holds_the_restatement_and_the_span_together",
        "'together' means the same report line",
    ),
    (
        "tests/unit/argumentation_analysis/reporting/restitution/test_act3_verbatim_beside_restatement_3572.py",
        "test_line_holds_the_claim_and_the_span_together",
        "'together' means the same report line",
    ),
    (
        "tests/unit/argumentation_analysis/reporting/restitution/test_factual_consistency_check.py",
        "test_fol_incompatible_translation_does_not_support_inconsistance_claim",
        "'hold together' is the consistency of statements, not a simultaneity",
    ),
    (
        "tests/unit/argumentation_analysis/reporting/restitution/test_lens_convergence_3884.py",
        "test_the_cycle_s_families_are_read_together",
        "'together' means the families read one after the other",
    ),
    (
        "tests/unit/argumentation_analysis/reporting/restitution/test_native_dung_decoder_1912.py",
        "test_no_argument_is_simultaneously_accepted_and_rejected",
        "'simultaneously' names the mutual exclusion of two verdicts, not parties in flight",
    ),
    (
        "tests/unit/argumentation_analysis/reporting/restitution/test_whole_scope_superlative_3297.py",
        "test_ranked_id_with_a_ranking_word_is_licensed",
        "'together' means the unit and the word in the same sentence",
    ),
    (
        "tests/unit/argumentation_analysis/services/test_dung_integration.py",
        "test_register_all_phase1_no_conflict",
        "'together' means the components of the same registration",
    ),
    (
        "tests/unit/argumentation_analysis/test_cross_text_parallels_status_2344.py",
        "test_computed_parallels_are_built",
        "'parallels' names textual parallels",
    ),
    (
        "tests/unit/argumentation_analysis/test_deep_synthesis_agent.py",
        "test_s8_cross_text_parallels_empty",
        "'parallels' names textual parallels",
    ),
    (
        "tests/unit/argumentation_analysis/test_parallel_fallacy_workflow_578.py",
        "test_wide_net_parallel_method_name",
        "'parallel' is part of the method label under test",
    ),
    (
        "tests/unit/argumentation_analysis/workflows/test_fact_check_pipeline.py",
        "test_parallel_branches",
        "the declared level of the graph is the subject — a static claim",
    ),
    (
        "tests/unit/docs/test_argumentation_readmes_cover_dirs_2088.py",
        "test_the_waves_script_classifies_as_this_module_does",
        "'waves' is the name of the script under comparison",
    ),
    (
        "tests/unit/docs/test_argumentation_readmes_cover_dirs_2088.py",
        "test_the_comparison_detects_a_drifted_threshold",
        "'waves' is the name of the copied script",
    ),
    (
        "tests/unit/examples/test_spectacular_notebook.py",
        "test_notebook_executes_headless",
        "'parallel runs' are the pytest sessions, not the code under test",
    ),
    (
        "tests/unit/scripts/test_replay_child_stats_3766.py",
        "test_children_running_at_the_same_time_each_keep_their_own_key",
        "the key each child keeps is the subject",
    ),
    (
        "tests/unit/scripts/test_replay_gate_check.py",
        "test_all_counters_violate_together",
        "the three counters are read in one check; nothing runs at the same time",
    ),
)


#: The answer of the census, kept: the walk of the tree is the expensive
#: part, and the answer depends on nothing but the tree.
_COLLECTED: Dict[Tuple[str, bool], Dict[str, List["Row"]]] = {}


class Row:
    """One test function of the population."""

    def __init__(self, path: str, name: str, lineno: int, docstring: str) -> None:
        self.path = path
        self.name = name
        self.lineno = lineno
        self.docstring = docstring

    @property
    def key(self) -> Tuple[str, str]:
        return (self.path, self.name)

    def __repr__(self) -> str:  # pragma: no cover — a debugging aid
        return f"<Row {self.path}:{self.lineno} {self.name}>"


def _source_lines(path: Path) -> List[str]:
    return path.read_text(encoding="utf-8", errors="replace").splitlines()


def _relative(path: Path) -> str:
    """The path of a file, relative to the repository root."""
    try:
        return str(path.resolve().relative_to(ROOT)).replace("\\", "/")
    except ValueError:
        return str(path).replace("\\", "/")


def _docstring_of(node: ast.AST) -> str:
    """The docstring of a node, or an empty string when it has none."""
    if not isinstance(
        node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)
    ):
        return ""
    return ast.get_docstring(node) or ""


def _holds_word(text: str, words: Sequence[str]) -> bool:
    """True when the text holds one of the words.

    The claim is read on a **substring**, not on a letter boundary: a test
    named ``test_a_batch_family_submits_its_passes_together`` claims a
    concurrency, and ``_`` is a word character — a ``\\b`` boundary would
    miss the word in every snake_case name, and the docstrings of this tree
    are half in French (``opérations concurrentes``). The *witness* is the
    side that needs the boundary: ``blocking`` must not pass for ``lock``.
    """
    lowered = text.lower()
    return any(word in lowered for word in words)


def _has_witness(source: str) -> bool:
    return WITNESS.search(source) is not None


def iter_test_functions(
    tests_root: Path = TESTS_ROOT,
    include_performance: bool = False,
) -> List[Tuple[Path, ast.FunctionDef | ast.AsyncFunctionDef, List[str]]]:
    """Every test function of the tree, with the file and its lines.

    ``tests/performance`` is skipped: a performance suite states its speed
    expectation on purpose, and it is counted apart by the caller.
    """
    found: List[Tuple[Path, ast.FunctionDef | ast.AsyncFunctionDef, List[str]]] = []
    for path in sorted(tests_root.rglob("*.py")):
        if any(part.startswith("_") for part in path.parts):
            continue
        if path.name == "conftest.py":
            continue
        if not include_performance and PERFORMANCE_DIR in path.parents:
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
            tree = ast.parse(text)
        except SyntaxError:  # pragma: no cover — a broken file is not a claim
            continue
        lines = text.splitlines()
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                if node.name.startswith("test"):
                    found.append((path, node, lines))
    return found


def collect(
    tests_root: Path = TESTS_ROOT,
    include_performance: bool = False,
) -> Dict[str, List[Row]]:
    """The rows of the tree, split by what the census says of them.

    The walk of the tree is the expensive part, and the answer depends on
    nothing but the tree: the result is kept, so a second reader of the
    census pays nothing.
    """
    key = (str(tests_root), include_performance)
    if key in _COLLECTED:
        return _COLLECTED[key]
    candidates: List[Row] = []
    proved: List[Row] = []
    for path, node, lines in iter_test_functions(tests_root, include_performance):
        source = "\n".join(lines[node.lineno - 1 : node.end_lineno or node.lineno])
        row = Row(
            path=_relative(path),
            name=node.name,
            lineno=node.lineno,
            docstring=_docstring_of(node),
        )
        if not _holds_word(row.name + " " + row.docstring, ALL_SENSE_WORDS):
            continue
        if not _holds_word(row.name + " " + row.docstring, CONCURRENCY_WORDS):
            continue
        if _has_witness(source):
            proved.append(row)
        else:
            candidates.append(row)
    excluded = {key for key, _reason in _exclusion_keys()}
    unproven = [row for row in candidates if row.key not in excluded]
    judged = [row for row in candidates if row.key in excluded]
    collected = {
        "proved": proved,
        "judged": judged,
        "unproven": unproven,
    }
    _COLLECTED[key] = collected
    return collected


def _exclusion_keys() -> List[Tuple[Tuple[str, str], str]]:
    return [((path, name), reason) for path, name, reason in JUDGED_EXCLUSIONS]


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--locations", action="store_true", help="print every row of the table"
    )
    parser.add_argument("--json", action="store_true", help="print the table as JSON")
    args = parser.parse_args(argv)

    rows = collect()
    performance = Path(PERFORMANCE_DIR)
    if performance.is_dir():
        rows["performance"] = list(
            collect(performance, include_performance=True)["unproven"]
        )

    summary = {
        "proved_by_a_witness": len(rows["proved"]),
        "judged_and_excluded": len(rows["judged"]),
        "unproven": len(rows["unproven"]),
        "performance_counted_apart": len(rows.get("performance", [])),
    }

    if args.json:
        print(
            json.dumps(
                {
                    "summary": summary,
                    "unproven": [
                        {"path": row.path, "line": row.lineno, "function": row.name}
                        for row in rows["unproven"]
                    ],
                },
                indent=2,
                ensure_ascii=False,
            )
        )
        return 0 if not rows["unproven"] else 1

    print("#4317 — the census of concurrency claims without a witness")
    print()
    print(f"proved by a witness : {summary['proved_by_a_witness']}")
    print(f"judged and excluded : {summary['judged_and_excluded']}")
    print(f"claiming, unproven   : {summary['unproven']}")
    print(f"performance (apart)  : {summary['performance_counted_apart']}")
    print()
    if args.locations:
        for row in rows["unproven"]:
            print(f"{row.path}:{row.lineno}  {row.name}")
            if row.docstring:
                print(f"    {row.docstring.strip().splitlines()[0]}")
    else:
        print("the rows that claim a concurrency and prove nothing:")
        if not rows["unproven"]:
            print("    (none)")
        for row in rows["unproven"]:
            print(f"    {row.path}:{row.lineno}  {row.name}")
    return 0 if not rows["unproven"] else 1


if __name__ == "__main__":
    sys.exit(main())
