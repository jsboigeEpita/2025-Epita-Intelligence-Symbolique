# -*- coding: utf-8 -*-
"""#4472 — the Cluedo comparison suite lives in one file, the one the gate names.

The suite existed in two copies: the file the gate names, and a worker copy
that a launcher ran in a child process. Nine of their thirteen common tests
differed, so a repair reached only the copy it was written in — #3346 was
repaired twice (#3352, then #4470) for that reason.

Three witnesses, read on the tree and on the workflow files:

1. **One copy.** Among the tracked Python files under ``tests/``, exactly
   one class holds the two tests that sign the suite — read by the tests,
   never by a file list a third copy could slip past.
2. **Nothing lost.** That file holds the fourteen tests of the two former
   copies: the thirteen they had in common and the one the worker copy alone
   held. A test added to the suite updates the table here.
3. **The gate's line.** The pytest line of ``ci.yml`` names the file and the
   two directories around it, and each of these directories still holds a
   test file: a directory argument that a removal empties makes pytest stop
   on a path it cannot find.

Born red on ``ffcc87bbc``, where the worker copy is a second definition.

Privacy: no document and no source name here. Deterministic: no JVM, no LLM,
no network.
"""

import ast
from pathlib import Path

import pytest

from tests.support.tree_walk import iter_tracked_files

_ROOT = Path(__file__).resolve().parents[2]
_TESTS = _ROOT / "tests"
_WORKFLOWS = _ROOT / ".github" / "workflows"

#: The file the gate names.
SUITE = "tests/integration/test_cluedo_extended_workflow_recovered1.py"

#: Two tests that sign the suite: a class holding both is the suite.
_SIGNATURE = frozenset(
    {"test_workflow_setup_comparison", "test_scalability_comparison"}
)

#: The fourteen tests, by class.
_TESTS_OF_SUITE = {
    "TestNewOrchestrator": {"test_orchestrator_runs_successfully"},
    "TestWorkflowComparison": {
        "test_workflow_setup_comparison",
        "test_agent_capabilities_comparison",
        "test_conversation_length_comparison",
        "test_information_richness_comparison",
        "test_resolution_efficiency_simulation",
        "test_scalability_comparison",
        "test_strategy_adaptation_comparison",
    },
    "TestPerformanceComparison": {
        "test_memory_usage_comparison",
        "test_query_performance_comparison",
        "test_solution_quality_comparison",
    },
    "TestUserExperienceComparison": {
        "test_output_richness_comparison",
        "test_debugging_capability_comparison",
        "test_educational_value_comparison",
    },
}

#: The two directories the gate's line names around the suite. The suite
#: lived in one of them; they were not removed from the line.
_DIRECTORIES = ("tests/integration/workers/", "tests/integration/triage/")


def _test_classes(path):
    """class name -> the set of its tests, in one file (empty if it does not read)."""
    try:
        tree = ast.parse(path.read_bytes().decode("utf-8"), filename=str(path))
    except (OSError, SyntaxError, UnicodeDecodeError):
        return {}
    found = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef):
            found[node.name] = {
                item.name
                for item in node.body
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef))
                and item.name.startswith("test_")
            }
    return found


def _pytest_lines(workflow):
    """The pytest commands of a workflow file, as they are written."""
    lines = []
    try:
        text = workflow.read_text(encoding="utf-8")
    except OSError:
        return lines
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("conda run") and " pytest " in stripped:
            lines.append(stripped)
    return lines


def _suite_lines():
    """(workflow name, command) for every pytest command that names the suite."""
    for workflow in sorted(_WORKFLOWS.glob("*.yml")):
        for command in _pytest_lines(workflow):
            if SUITE in command:
                yield workflow.name, command


class TestOneCopy:
    def test_the_suite_is_defined_once(self):
        holders = []
        for path in iter_tracked_files(_TESTS):
            relative = path.relative_to(_ROOT).as_posix()
            for name, tests in _test_classes(path).items():
                if _SIGNATURE <= tests:
                    holders.append((relative, name))

        # The two former copies, read on the tree before this guard: the file
        # the gate names and `tests/integration/workers/`.
        assert holders == [(SUITE, "TestWorkflowComparison")]

    def test_the_two_former_paths_are_gone(self):
        for former in (
            "tests/integration/workers/worker_cluedo_extended_workflow.py",
            "tests/integration/triage/test_cluedo_extended_workflow.py",
        ):
            assert former not in [
                p.relative_to(_ROOT).as_posix() for p in iter_tracked_files(_TESTS)
            ]


class TestNothingLost:
    def test_the_four_classes_are_there(self):
        assert set(_test_classes(_ROOT / SUITE)) == set(_TESTS_OF_SUITE)

    @pytest.mark.parametrize("klass, tests", sorted(_TESTS_OF_SUITE.items()))
    def test_every_test_of_the_two_copies_is_in_the_file(self, klass, tests):
        assert _test_classes(_ROOT / SUITE)[klass] == tests


class TestTheGatesLine:
    def test_the_gate_names_the_file_and_its_two_directories(self):
        commands = [command for name, command in _suite_lines() if name == "ci.yml"]

        assert len(commands) == 1
        for directory in _DIRECTORIES:
            assert directory in commands[0], directory

    @pytest.mark.parametrize("name, command", sorted(_suite_lines()))
    def test_a_directory_the_line_names_holds_a_test_file(self, name, command):
        for directory in _DIRECTORIES:
            if directory not in command:
                continue
            held = [
                path
                for path in iter_tracked_files(_ROOT / directory.rstrip("/"))
                if path.name.startswith("test_")
            ]
            assert held, f"{name} names {directory}, which holds no test file"
