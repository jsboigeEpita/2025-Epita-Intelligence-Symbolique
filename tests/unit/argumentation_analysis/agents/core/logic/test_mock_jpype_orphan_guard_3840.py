"""#3840 — a mocked-jpype import must not leave a module dangling on its package.

The Track A handler tests reload their module under a mocked ``jpype``. When the
reloaded module imports a sibling — ``aspic_handler`` imports ``af_handler`` and
``tweety_initializer`` — that sibling is imported INSIDE the mocked window:
``patch.dict(sys.modules, …)`` restores the entry snapshot on exit, so the
sibling leaves ``sys.modules`` while the attribute the import set on the parent
package survives, dangling on the mock-built module (#1870).

The two consumers of that module then resolve it differently. ``mock.patch``
walks the attributes (``getattr(parent, "af_handler")``) while production
imports through ``sys.modules`` (``from …af_handler import AFHandler``). The
patch lands on the dangling object, production runs the REAL handler, and the
test that follows reads ``call_args is None`` —
``TypeError: 'NoneType' object is not subscriptable``.

Witnesses:

* ``test_the_polluter_and_the_victim_run_green_in_one_process`` runs the pair
  (the ASPIC polluter, then the Dung victim) in ONE pytest process;
* ``test_the_polluters_own_teardown_leaves_no_dangling_module`` checks the
  state the polluter leaves, in-process;
* ``test_the_pair_goes_red_when_the_handler_module_is_left_dangling`` is the
  mutation control: the same pair, with the dangling module recreated just
  before the victim, must FAIL — the pair witness is not vacuous.
"""

import importlib.util
import inspect
import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

REPO_ROOT = Path(__file__).resolve().parents[6]
POLLUTER = (
    "tests/unit/argumentation_analysis/agents/core/logic/"
    "test_track_a_handlers.py::TestASPICHandler"
)
VICTIM = (
    "tests/unit/argumentation_analysis/orchestration/"
    "test_dung_aspic_wiring.py::TestInvokeDungExtensions::"
    "test_extracts_arguments_from_context"
)
LOGIC_PACKAGE = "argumentation_analysis.agents.core.logic"
DANGLING_MODULES = ("af_handler", "tweety_initializer")

# Recreates the state the pre-repair polluter left: a module object bound to
# the parent package while sys.modules no longer holds it.
_ORPHAN_MAKER = """
import sys
from types import ModuleType

LOGIC = "argumentation_analysis.agents.core.logic"
AF = LOGIC + ".af_handler"


def pytest_runtest_setup(item):
    if "test_extracts_arguments_from_context" not in item.nodeid:
        return
    module = ModuleType(AF)
    module.__dict__["AFHandler"] = object
    module.__dict__["SEMANTICS_REASONERS"] = {}
    sys.modules.pop(AF, None)
    setattr(sys.modules[LOGIC], "af_handler", module)
"""


def _run_pair(extra_env=None, plugin=None):
    """Run the polluter and the victim in ONE pytest process."""
    env = dict(os.environ)
    env.pop("PYTEST_ADDOPTS", None)
    env.pop("PYTEST_CURRENT_TEST", None)
    if extra_env:
        env.update(extra_env)
    args = [
        sys.executable,
        "-m",
        "pytest",
        POLLUTER,
        VICTIM,
        "-p",
        "no:cacheprovider",
        "-q",
        "--no-header",
        "-rfE",
    ]
    if plugin:
        args += ["-p", plugin]
    return subprocess.run(
        args,
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=900,
    )


def _load_polluter_module():
    path = (
        REPO_ROOT
        / "tests/unit/argumentation_analysis/agents/core/logic"
        / "test_track_a_handlers.py"
    )
    spec = importlib.util.spec_from_file_location("track_a_polluter_3840", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _fixture_body(fixture_definition):
    """The generator function behind a ``@pytest.fixture`` definition."""
    body = getattr(fixture_definition, "__wrapped__", None)
    assert inspect.isgeneratorfunction(body), (
        "the polluter fixture no longer exposes its body: "
        f"{type(fixture_definition).__name__}"
    )
    return body


def _evict_from_package(child):
    """Take a sibling out of ``sys.modules`` and off its package."""
    sys.modules.pop(f"{LOGIC_PACKAGE}.{child}", None)
    parent = sys.modules.get(LOGIC_PACKAGE)
    if parent is not None and hasattr(parent, child):
        delattr(parent, child)


def test_the_polluter_and_the_victim_run_green_in_one_process():
    """The pair runs green: the polluter leaves nothing the victim trips on."""
    result = _run_pair()
    assert result.returncode == 0, (
        "the ASPIC polluter breaks the Dung victim in one process:\n"
        f"{result.stdout[-4000:]}\n{result.stderr[-2000:]}"
    )


def test_the_polluters_own_teardown_leaves_no_dangling_module():
    """After the polluter, no sibling module dangles on the package."""
    polluter = _load_polluter_module()
    body = _fixture_body(polluter._restore_handler_modules_after_each_test)

    # The dangling attribute only appears when a sibling is imported for the
    # first time inside the mocked window, under a package that was already
    # imported (a package imported inside the window leaves sys.modules with
    # it, taking its attributes along). Force that precondition, and put the
    # session back afterwards.
    importlib.import_module(LOGIC_PACKAGE)
    saved = {
        child: sys.modules.get(f"{LOGIC_PACKAGE}.{child}") for child in DANGLING_MODULES
    }
    try:
        for child in DANGLING_MODULES:
            _evict_from_package(child)

        generator = body()
        next(generator)
        try:
            mock_jpype, _registry = polluter._make_mock_jpype()
            with patch.dict(sys.modules, {"jpype": mock_jpype}):
                from importlib import reload

                import argumentation_analysis.agents.core.logic.aspic_handler as module

                reload(module)
                module.ASPICHandler()
        finally:
            next(generator, None)

        parent = sys.modules[LOGIC_PACKAGE]
        for child in DANGLING_MODULES:
            assert not hasattr(parent, child), (
                f"{child} dangles on the package after the polluter: "
                "mock.patch resolves it by attribute walk while production "
                "resolves it through sys.modules"
            )
    finally:
        for child, module in saved.items():
            if module is not None:
                sys.modules[f"{LOGIC_PACKAGE}.{child}"] = module
                setattr(sys.modules[LOGIC_PACKAGE], child, module)


def test_the_pair_goes_red_when_the_handler_module_is_left_dangling(tmp_path):
    """Mutation control: the pair witness catches the dangling module."""
    plugin = tmp_path / "orphan_maker_3840.py"
    plugin.write_text(_ORPHAN_MAKER, encoding="utf-8")

    result = _run_pair(
        extra_env={"PYTHONPATH": str(tmp_path)},
        plugin="orphan_maker_3840",
    )
    assert result.returncode != 0, (
        "the pair stayed green with the handler module dangling on the "
        f"package: the witness cannot see the defect\n{result.stdout[-4000:]}"
    )
    assert "test_extracts_arguments_from_context" in result.stdout, (
        "the pair failed for another reason than the victim:\n"
        f"{result.stdout[-4000:]}"
    )
