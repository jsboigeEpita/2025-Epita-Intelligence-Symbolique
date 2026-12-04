"""#3849 — a guard on the mocked ``sys.modules`` window class.

``patch.dict(sys.modules, …)`` restores the entry snapshot on exit, so a
module imported INSIDE the window leaves ``sys.modules`` while the attribute
its import set on the parent package survives: a dangling module (#1870).
``mock.patch`` resolves its target by attribute walk, production resolves
through ``sys.modules`` — the two diverge, and the test that follows runs the
REAL module (#3840).

#3846 repaired one file; #3849 moves the repair to ONE helper
(``tests/support/dangling_modules.py``) and guards the class.

The guard is a census of every ``patch.dict(sys.modules, …)`` call site in the
tracked test tree. A site is excused when it

* is the helper's own window (``tests/support/dangling_modules.py``);
* sits in a file whose fixture calls ``evict_dangling_project_modules()`` —
  that file evicts in its own teardown;
* is a DELIBERATE WITNESS: a window that recreates the dangling state on
  purpose, and cleans it up itself — the witness file's own test asserts the
  cleanup, in the same suite;
* is on ``RAW_WINDOW_ALLOW_LIST``: a window measured to leave nothing
  dangling.

Every other site reddens the census. The allow-list only shrinks: each listed
count is checked against the tree, and ``EXCUSED_CEILING`` — pinned against
the measured baseline — bounds their sum. An entry cannot be added without
raising a constant the guard also pins.

Three more witnesses keep the census honest:

* the raw window leaves the module it carried dangling, and the helper's
  window leaves nothing: the class is real, the repair works;
* the census is not vacuous — it sees the windows of the tree;
* the mutation control: the helper taken off one window of the repaired file,
  the census names that window.

Seat free: no key, no network, no JVM.
"""

from __future__ import annotations

import ast
import sys
from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType
from typing import Any, Iterator
from unittest.mock import patch

from tests.support.dangling_modules import dangling_project_modules
from tests.support.tree_walk import iter_tracked_files

REPO_ROOT = Path(__file__).resolve().parents[3]
HELPER_MODULE = "tests/support/dangling_modules.py"
WINDOW_HELPERS = ("mocked_sys_modules_window", "mocked_sys_modules_patcher")
EVICTION = "evict_dangling_project_modules"

# The helper opens one window per form it offers: the context manager and
# the patcher. The census must see them, and it must see exactly those.
HELPER_OWN_WINDOWS = 2

# The windows that stay raw, per file, with the measurement that excuses them.
# Measured 2026-12-04 with the #3849 probe (a ``mock.patch.dict`` wrapper
# recording, per window, the project modules imported inside it and those left
# dangling once it closed, one pytest PROCESS PER FILE so that one file's
# leftovers cannot hide another file's imports): every window listed here
# imports NO project module inside it, so it cannot leave one dangling — it
# mocks the import the code is about to attempt, and the code fails there.
#
# The keys are the scopes that hold the windows; the values are the windows of
# that scope, in the order they appear. The index is part of the key: a window
# added to a listed scope takes an index the list does not name, and the
# census reddens.
RAW_WINDOW_ALLOW_LIST: dict[str, dict[str, int]] = {
    "tests/unit/api/test_shield_endpoints.py": {
        "TestAIShieldInvoke.test_invoke_handles_import_error": 1,
    },
    "tests/unit/argumentation_analysis/adapters/test_dung_student_provider.py": {
        "TestDungStudentProvider.test_unavailable_when_import_fails": 1,
    },
    "tests/unit/argumentation_analysis/adapters/test_french_fallacy_adapter.py": {
        "TestSymbolicDetector.test_is_available_without_spacy": 1,
    },
    "tests/unit/argumentation_analysis/agents/core/quality/test_quality_evaluator.py": {
        "TestDllFailureFailLoud.test_dll_failure_raises_runtime_error": 1,
    },
    "tests/unit/argumentation_analysis/core/test_bootstrap.py": {
        "TestLoadTweetyClasses.test_handles_import_error": 1,
        "TestLoadTweetyClasses.test_loads_aspic_parser_when_jvm_available": 1,
        "TestPreInitSafetyChecks.test_fails_when_jpype_not_available": 1,
        "TestPreInitSafetyChecks.test_skips_memory_check_when_psutil_unavailable": 1,
    },
    "tests/unit/argumentation_analysis/core/test_environment.py": {
        "TestEnsureEnv.test_load_dotenv_handles_import_error": 1,
    },
    "tests/unit/argumentation_analysis/evaluation/test_benchmark_conversational.py": {
        "TestListAvailableWorkflows.test_fallback_includes_conversational": 1,
    },
    "tests/unit/argumentation_analysis/evaluation/test_benchmark_runner_advanced.py": {
        "TestRunCell.test_run_cell_setup_error_restores_the_environment": 1,
    },
    "tests/unit/argumentation_analysis/orchestration/test_conversational_orchestrator.py": {
        "TestEdgeCases.test_run_phase_with_empty_agents_list": 1,
        "TestRunPhase.test_phase_captures_agent_content": 1,
        "TestRunPhase.test_phase_handles_agent_error_gracefully": 1,
        "TestRunPhase.test_phase_respects_max_turns": 1,
        "TestRunPhase.test_round_robin_fallback": 1,
    },
    "tests/unit/argumentation_analysis/orchestration/test_dung_aspic_wiring.py": {
        "TestDungInvokeFallbackSentinel.test_returns_degraded_when_afhandler_unavailable": 1,
    },
    "tests/unit/argumentation_analysis/orchestration/test_external_solvers.py": {
        "TestParseFailureIsNotAVerdict._fol_with_handler_reply": 1,
        "TestParseFailureIsNotAVerdict.test_modal_parse_failure_is_undecided.run": 1,
        "TestParseFailureIsNotAVerdict.test_prover9_reports_what_the_binary_actually_said.run": 1,
    },
    "tests/unit/argumentation_analysis/orchestration/test_nl_to_logic_wiring.py": {
        "TestFOLReasoningNLWiring.test_fol_ignores_propositional_translations": 1,
        "TestFOLReasoningNLWiring.test_fol_nl_translator_import_failure": 1,
        "TestFOLReasoningNLWiring.test_fol_unavailable_when_no_translation": 1,
        "TestPropositionalLogicNLWiring.test_pl_nl_translator_import_failure": 1,
    },
    "tests/unit/argumentation_analysis/orchestration/test_parent_harness_578.py": {
        "TestInvokeHierarchicalFallacyPerArgument.test_dedup_same_taxonomy_different_args": 1,
        "TestInvokeHierarchicalFallacyPerArgument.test_parallel_execution_with_mocked_plugin": 1,
        "TestInvokeHierarchicalFallacyPerArgument.test_timeout_falls_back_to_oneshot": 1,
        "TestInvokeHierarchicalFallacyPerArgument.test_timeout_per_argument_doesnt_block": 1,
    },
    "tests/unit/argumentation_analysis/orchestration/test_service_manager.py": {
        "TestRunSpecializedAnalysis.test_fact_checking_interface": 1,
    },
    "tests/unit/argumentation_analysis/orchestration/test_track_b_fol_fail_loud_1278.py": {
        "TestFolUnavailableNoTranslation.test_no_formulas_marks_unavailable": 1,
    },
    "tests/unit/argumentation_analysis/orchestration/test_unified_pipeline.py": {
        "TestInvokeCallables.test_invoke_dung_extensions_no_arguments": 1,
    },
    "tests/unit/argumentation_analysis/services/test_mcp_server.py": {
        "_make_mcp_service": 1,
    },
    "tests/unit/argumentation_analysis/test_camembert_integration.py": {
        "TestCamemBERTFallacyDetector.test_not_available_without_transformers": 1,
    },
    "tests/unit/argumentation_analysis/test_deep_synthesis_wiring.py": {
        "TestCLIRunner.test_cli_run_on_text_fails_loud_on_empty_state": 1,
    },
    "tests/unit/argumentation_analysis/test_ra8_anti_theater.py": {
        "TestADFFailLoud.test_raises_runtime_error": 1,
        "TestCLFailLoud.test_raises_runtime_error": 1,
        "TestDLFailLoud.test_raises_runtime_error": 1,
        "TestDeLPFailLoud.test_raises_runtime_error": 1,
        "TestDialogueFailLoud.test_raises_runtime_error": 1,
        "TestEAFFailLoud.test_raises_runtime_error": 1,
        "TestProbabilisticFailLoud.test_raises_runtime_error": 1,
        "TestRankingFailLoud.test_raises_runtime_error": 1,
        "TestSocialFailLoud.test_raises_runtime_error": 1,
    },
    "tests/unit/argumentation_analysis/utils/test_system_utils.py": {
        "TestIsRunningInNotebook.test_detects_notebook_when_ipykernel_loaded": 1,
    },
    "tests/unit/utils/test_analysis_fallback_named_2344.py": {
        "_no_module": 1,
    },
}

# The windows that recreate the dangling state on purpose. Each one is a
# window of a file whose OWN test asserts that nothing dangles once it is
# done — the assertion runs in the same suite as this guard.
DELIBERATE_WITNESSES: dict[str, dict[str, int]] = {
    "tests/unit/argumentation_analysis/agents/core/logic/"
    "test_mock_jpype_orphan_guard_3840.py": {
        "test_the_polluters_own_teardown_leaves_no_dangling_module": 1,
    },
}

# The baseline the lists were measured at. It may only go DOWN: the ceiling
# is pinned against this value, so raising it reddens the guard.
#
# Measured 2026-12-04: 45 windows of the allow-list (each measured to import
# no project module inside it) + 1 deliberate witness = 46 excused windows.
EXCUSED_CEILING = 46
MEASURED_BASELINE = 46


@dataclass(frozen=True)
class Site:
    """A window in a file, named by the scope that holds it."""

    scope: str
    line: int
    index: int

    @property
    def key(self) -> str:
        """The scope and the ordinal of the window inside that scope."""
        return f"{self.scope}#{self.index}"

    def __str__(self) -> str:
        return f"{self.scope}#{self.index} (line {self.line})"


@dataclass
class FileCensus:
    """What one test file does with the mocked ``sys.modules`` windows."""

    path: str
    raw_windows: list[Site] = field(default_factory=list)
    helper_windows: list[Site] = field(default_factory=list)
    evicts_in_fixture: bool = False


def _is_sys_modules(node: ast.AST) -> bool:
    """``sys.modules``, the attribute or the string target patch.dict accepts."""
    if isinstance(node, ast.Attribute):
        return (
            node.attr == "modules"
            and isinstance(node.value, ast.Name)
            and node.value.id == "sys"
        )
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value == "sys.modules"
    return False


def _is_patch_dict(call: ast.Call) -> bool:
    """A ``patch.dict(…)`` call — ``patch`` or ``mock.patch``."""
    func = call.func
    if not isinstance(func, ast.Attribute) or func.attr != "dict":
        return False
    owner = func.value
    if isinstance(owner, ast.Name):
        return owner.id == "patch"
    if isinstance(owner, ast.Attribute):
        return owner.attr == "patch"
    return False


def _is_named_call(call: ast.Call, name: str) -> bool:
    func = call.func
    if isinstance(func, ast.Name):
        return func.id == name
    if isinstance(func, ast.Attribute):
        return func.attr == name
    return False


def _is_fixture(node: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    for decorator in node.decorator_list:
        target = decorator.func if isinstance(decorator, ast.Call) else decorator
        if isinstance(target, ast.Name) and target.id == "fixture":
            return True
        if isinstance(target, ast.Attribute) and target.attr == "fixture":
            return True
    return False


class _Census(ast.NodeVisitor):
    """Collects the windows of one file."""

    def __init__(self) -> None:
        self.raw: list[Site] = []
        self.helper: list[Site] = []
        self.evicts_in_fixture = False
        self._scope: list[str] = []
        self._fixture_depth = 0
        self._counters: dict[str, int] = {}

    def _visit_function(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        self._scope.append(node.name)
        is_fixture = _is_fixture(node)
        if is_fixture:
            self._fixture_depth += 1
        self.generic_visit(node)
        if is_fixture:
            self._fixture_depth -= 1
        self._scope.pop()

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._visit_function(node)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self._visit_function(node)

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        self._scope.append(node.name)
        self.generic_visit(node)
        self._scope.pop()

    def visit_Call(self, node: ast.Call) -> None:
        scope = ".".join(self._scope) or "<module>"
        if _is_patch_dict(node) and node.args and _is_sys_modules(node.args[0]):
            index = self._counters.get(scope, 0)
            self._counters[scope] = index + 1
            self.raw.append(Site(scope, node.lineno, index))
        if any(_is_named_call(node, name) for name in WINDOW_HELPERS):
            index = self._counters.get(f"helper:{scope}", 0)
            self._counters[f"helper:{scope}"] = index + 1
            self.helper.append(Site(scope, node.lineno, index))
        if _is_named_call(node, EVICTION) and self._fixture_depth:
            self.evicts_in_fixture = True
        self.generic_visit(node)


def census_source(source: str) -> tuple[list[Site], list[Site], bool]:
    """The raw windows, the helper windows and the fixture eviction of a source."""
    census = _Census()
    census.visit(ast.parse(source))
    return census.raw, census.helper, census.evicts_in_fixture


def census_tree() -> dict[str, FileCensus]:
    """The census of every tracked test file that opens a window."""
    censuses: dict[str, FileCensus] = {}
    for path in iter_tracked_files(REPO_ROOT / "tests", "*.py"):
        try:
            # utf-8-sig: a tracked test file may carry a BOM, and ast.parse
            # refuses it. The census reads what the file holds, BOM included.
            source = path.read_text(encoding="utf-8-sig")
        except (OSError, UnicodeDecodeError):  # pragma: no cover - unreadable file
            continue
        if "modules" not in source:
            continue
        try:
            raw, helper, evicts = census_source(source)
        except SyntaxError:  # pragma: no cover - a file python itself refuses
            continue
        if not raw and not helper:
            continue
        relative = path.relative_to(REPO_ROOT).as_posix()
        censuses[relative] = FileCensus(relative, raw, helper, evicts)
    return censuses


def _excused_scopes(
    path: str,
    allow_list: dict[str, dict[str, int]],
    witnesses: dict[str, dict[str, int]],
) -> set[str]:
    """The scopes a file's windows may sit in without being an offender."""
    excused: set[str] = set()
    for table in (allow_list, witnesses):
        for scope, count in table.get(path, {}).items():
            excused.update(f"{scope}#{index}" for index in range(count))
    return excused


def offending_windows(
    censuses: dict[str, FileCensus],
    allow_list: dict[str, dict[str, int]] = RAW_WINDOW_ALLOW_LIST,
    witnesses: dict[str, dict[str, int]] = DELIBERATE_WITNESSES,
) -> dict[str, list[Site]]:
    """The raw windows that no rule excuses."""
    offenders: dict[str, list[Site]] = {}
    for path, census in censuses.items():
        if path == HELPER_MODULE:
            continue  # the helper's own window
        if census.evicts_in_fixture:
            continue  # the file's own teardown evicts
        excused = _excused_scopes(path, allow_list, witnesses)
        unexpected = [site for site in census.raw_windows if site.key not in excused]
        if unexpected:
            offenders[path] = unexpected
    return offenders


def _probe_module(name: str) -> ModuleType:
    """A module object standing for one imported inside a window."""
    return ModuleType(name)


def _dangling_after_raw_window(parent: Any, attribute: str, name: str) -> bool:
    """Whether a raw window leaves ``parent.attribute`` dangling.

    The window registers the module the way an import does — in
    ``sys.modules`` and on its parent package — and the window is closed the
    way the code under test closes it: the entry snapshot is restored, which
    is what ``patch.dict`` does on exit. The snapshot is taken and restored
    here rather than through ``patch.dict`` so that this guard holds no
    window of its own for the census to have to excuse.
    """
    snapshot = dict(sys.modules)
    try:
        sys.modules[name] = _probe_module(name)
        setattr(parent, attribute, sys.modules[name])
    finally:
        sys.modules.clear()
        sys.modules.update(snapshot)
    return getattr(parent, attribute, None) is not None


def test_the_census_sees_the_windows_it_guards() -> None:
    """The census is not vacuous: it sees the windows of the tree."""
    censuses = census_tree()
    helper = censuses.get(HELPER_MODULE)
    assert helper is not None, (
        f"{HELPER_MODULE} is not in the census: the guard does not see the "
        "helper's own window"
    )
    assert len(helper.raw_windows) == HELPER_OWN_WINDOWS, (
        "the helper opens exactly two windows of its own — the context form "
        "and the patcher form: "
        f"{[str(site) for site in helper.raw_windows]}"
    )
    files_with_windows = {
        path for path, census in censuses.items() if census.raw_windows
    }
    assert len(files_with_windows) >= 8, (
        "the census found fewer windows files than the class has: "
        f"{sorted(files_with_windows)}"
    )


def test_every_mocked_sys_modules_window_goes_through_the_helper_or_is_listed() -> None:
    """No raw window is left to the class: the helper or the list covers them."""
    offenders = offending_windows(census_tree())
    assert not offenders, (
        "these mocked sys.modules windows do not go through the shared helper:\n"
        + "\n".join(
            f"  {path}: " + ", ".join(str(site) for site in sites)
            for path, sites in offenders.items()
        )
    )


def test_the_lists_match_the_tree_and_only_shrink() -> None:
    """The lists describe the tree they were measured on, and no more."""
    censuses = census_tree()
    for table in (RAW_WINDOW_ALLOW_LIST, DELIBERATE_WITNESSES):
        for path, scopes in table.items():
            census = censuses.get(path)
            assert census is not None, (
                f"{path} is on a list but the census does not see it: the "
                "entry is dead"
            )
            present = {site.key for site in census.raw_windows}
            for scope, count in scopes.items():
                for index in range(count):
                    key = f"{scope}#{index}"
                    assert key in present, (
                        f"{path}: the listed window {key} is not in the tree "
                        "any more: the list was not re-measured"
                    )
    total = sum(
        count
        for table in (RAW_WINDOW_ALLOW_LIST, DELIBERATE_WITNESSES)
        for scopes in table.values()
        for count in scopes.values()
    )
    assert total <= EXCUSED_CEILING, (
        f"the lists hold {total} windows, the ceiling is {EXCUSED_CEILING}: "
        "they may only shrink"
    )
    assert EXCUSED_CEILING == MEASURED_BASELINE, (
        "the ceiling was raised: it is pinned to the measured baseline so that "
        "an added entry cannot pass"
    )


def test_a_raw_window_leaves_its_module_dangling_and_the_helper_leaves_nothing() -> (
    None
):
    """The class is real, and the helper's window closes it.

    The window registers a module the way an import does — in
    ``sys.modules`` and on its parent package. ``patch.dict`` restores the
    snapshot it took at entry, so the module leaves ``sys.modules`` while the
    attribute survives: the dangling state #3840 measured. The helper's
    window evicts it.
    """
    from tests.support.dangling_modules import (
        mocked_sys_modules_patcher,
        mocked_sys_modules_window,
    )

    import importlib

    parent_name = "argumentation_analysis"
    attribute = "_probe_3849"
    name = f"{parent_name}.{attribute}"

    parent = importlib.import_module(parent_name)
    saved_attribute = getattr(parent, attribute, None)
    saved_module = sys.modules.get(name)
    try:
        assert _dangling_after_raw_window(parent, attribute, name), (
            "the raw window left nothing dangling: the class this guard "
            "watches is not the class the code has"
        )
        assert name not in sys.modules, (
            "the raw window kept the module in sys.modules: the snapshot was "
            "not restored, so the witness measures another mechanism"
        )
        assert f"{parent_name}.{attribute}" in dangling_project_modules(), (
            "the dangling module is not seen by the detector: the detector "
            "and the defect measure different things"
        )
        with mocked_sys_modules_window({name: None}):
            sys.modules[name] = _probe_module(name)
            setattr(parent, attribute, sys.modules[name])
        assert (
            getattr(parent, attribute, None) is None
        ), "the helper's window left the module dangling on its package"
        assert (
            name not in sys.modules
        ), "the helper's window kept the module in sys.modules"
        assert (
            f"{parent_name}.{attribute}" not in dangling_project_modules()
        ), "the helper's window left the module dangling for the detector"

        # The patcher form carries the same sweep on its stop().
        patcher = mocked_sys_modules_patcher({name: None})
        patcher.start()
        sys.modules[name] = _probe_module(name)
        setattr(parent, attribute, sys.modules[name])
        patcher.stop()
        assert (
            getattr(parent, attribute, None) is None
        ), "the patcher's stop left the module dangling on its package"
        assert (
            f"{parent_name}.{attribute}" not in dangling_project_modules()
        ), "the patcher's stop left the module dangling for the detector"
    finally:
        if saved_module is not None:
            sys.modules[name] = saved_module
        if saved_attribute is not None:
            setattr(parent, attribute, saved_attribute)
        elif hasattr(parent, attribute):
            delattr(parent, attribute)
        sys.modules.pop(name, None)


def test_the_census_names_the_window_the_helper_was_taken_off() -> None:
    """Mutation control: the helper taken off one window, the census names it.

    The repaired file is read, the helper is taken off ONE of its windows
    (the same call rewritten as the raw ``patch.dict(sys.modules, …)`` the
    repair replaced), and the census must report that window as uncovered.
    """
    repaired = REPO_ROOT / "tests/unit/argumentation_analysis/test_ra8_anti_theater.py"
    source = repaired.read_text(encoding="utf-8-sig")
    assert WINDOW_HELPERS[0] in source, (
        "the repaired file no longer opens a helper window: the mutation "
        "control has nothing to remove"
    )
    first = source.index(f"{WINDOW_HELPERS[0]}(")
    mutated = (
        source[:first]
        + "patch.dict(sys.modules, "
        + source[first + len(WINDOW_HELPERS[0]) + 1 :]
    )

    raw, helper, _ = census_source(mutated)
    assert (
        len(helper) == len(census_source(source)[1]) - 1
    ), "the mutation did not take the helper off exactly one window"
    offenders = offending_windows(
        {
            "tests/unit/argumentation_analysis/test_ra8_anti_theater.py": FileCensus(
                "tests/unit/argumentation_analysis/test_ra8_anti_theater.py",
                raw,
                helper,
            )
        }
    )
    assert offenders, (
        "the census did not name the window the helper was taken off: the "
        "guard cannot see the mutation"
    )
