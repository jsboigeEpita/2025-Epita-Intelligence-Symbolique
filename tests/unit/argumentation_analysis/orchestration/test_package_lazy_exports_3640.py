"""#3640 — the orchestration package re-exports lazily, so a light submodule
does not drag the key-loading runtime into the process.

The reach census (``scripts/audit/reach_census.py``) imports one name from
the reporting layer, which imports ``argumentation_analysis.orchestration``
— so the package body used to run on the census's import path. That body
imported ``cluedo_extended_orchestrator`` eagerly, and through it
``core.environment``, whose import-time ``.env`` auto-load (#2130) prints a
warning on stdout when the checkout holds no ``.env``. The CI shape is
exactly that shape: an offline, key-free auditor was printing an
environment warning it had no business triggering.

The repair is a lazy re-export (PEP 562): the four names the package
publishes are resolved on first access, so the package body stays light.
The witnesses here lock that property, and they lock it on its *cause* —
which module the process ends up holding — rather than on a symptom that
only shows up in one seat.

Two seats, two claims:

- **Seat-independent (always asserted).** The census's import chain loads
  neither ``argumentation_analysis.core.environment`` (the key loader) nor
  ``argumentation_analysis.orchestration.cluedo_extended_orchestrator`` (the
  runtime the eager body used to pull). That holds whatever the checkout
  holds.
- **CI-shaped (asserted only where the checkout has no ``.env``).** The
  census prints no ``[auto_env]`` warning. Where a ``.env`` exists, the
  loader would have printed nothing anyway, so the symptom carries no
  information there — the cause above still does.

The witnesses run in children: a parent process cannot witness an import's
own cost, and the parent's own imports would hide it. Each child reports
names, counts and booleans only — never an environment value — and its
stderr is kept out of every failure message (the environment manager's
startup lines name two keys' fingerprints).

A control proves the instrument can see the warning at all: the child that
imports the key loader *on purpose* must print it. Without that, "no
warning" would be the silence of an instrument that never looked.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Optional

import pytest

REPO_ROOT = Path(__file__).resolve().parents[4]

_HEAVY = ("torch", "openai", "semantic_kernel", "jpype", "numpy")

# Names only — no value is read, kept or printed. Removed from the child's
# environment so that a `.env` auto-load shows up as an addition.
_CREDENTIAL_SHAPED = re.compile(r"KEY|TOKEN|SECRET|PASS", re.IGNORECASE)

# The census's own import chain: one name from the reporting layer, which
# imports the orchestration package.
_CENSUS_STATEMENT = "import scripts.audit.reach_census"

_REPORT_PREFIX = "__REPORT__"


def _run_child(statement_lines: str, *argv: str) -> Optional[dict]:
    """Run ``statement_lines`` in a fresh interpreter and read its report.

    The report is a JSON object printed on the child's stdout, after every
    other line. Whether the child's stdout carries the #2130 ``[auto_env]``
    warning is decided here, from the lines the report does not own — the
    child cannot see its own stdout.
    """
    child_env = {
        name: value
        for name, value in os.environ.items()
        if not _CREDENTIAL_SHAPED.search(name)
    }
    report_block = (
        "print(%r + json.dumps({"
        "    'env_added_names': sorted(set(os.environ) - before),"
        "    'modules_delta': len(sys.modules) - before_modules,"
        "    'heavy': [name for name in heavy if name in sys.modules],"
        "    'key_loader_loaded': ("
        "        'argumentation_analysis.core.environment' in sys.modules),"
        "    'cluedo_loaded': ("
        "        'argumentation_analysis.orchestration."
        "cluedo_extended_orchestrator' in sys.modules),"
        "    'conversation_loaded': ("
        "        'argumentation_analysis.orchestration."
        "conversation_orchestrator' in sys.modules),"
        "    'package_loaded': ("
        "        'argumentation_analysis.orchestration' in sys.modules),"
        "    'result': result,"
        "}))"
    ) % (_REPORT_PREFIX,)
    code = "\n".join(
        [
            "import json, os, sys",
            "before = set(os.environ)",
            "before_modules = len(sys.modules)",
            "heavy = %r" % (_HEAVY,),
            "result = None",
            statement_lines,
            report_block,
        ]
    )
    completed = subprocess.run(
        [sys.executable, "-c", code, *argv],
        cwd=REPO_ROOT,
        env=child_env,
        capture_output=True,
        text=True,
        timeout=300,
    )
    assert completed.returncode == 0, (
        f"the child failed with rc={completed.returncode}; its stderr is not "
        "reported here on purpose (it can carry key fingerprints) — rerun the "
        "statement by hand if it matters"
    )
    report_line = None
    other_lines = []
    for line in completed.stdout.splitlines():
        if line.startswith(_REPORT_PREFIX):
            report_line = line[len(_REPORT_PREFIX) :]
        else:
            other_lines.append(line)
    assert report_line, "the child printed no report"
    facts = json.loads(report_line)
    facts["warned"] = any("[auto_env]" in line for line in other_lines)
    facts["stdout_lines"] = other_lines
    return facts


def test_the_census_chain_loads_neither_the_key_loader_nor_the_runtime() -> None:
    """The cause, seat-independent: the census's import path stays light.

    The chain does import the orchestration *package* — the reporting layer
    asks it for a constant. What it must not do is run the package's eager
    body, which is what used to drag the key loader in.
    """
    facts = _run_child(_CENSUS_STATEMENT)

    assert facts["package_loaded"] is True, (
        "the census's chain no longer touches the orchestration package at "
        "all: this witness would then measure nothing about the repair"
    )
    assert facts["cluedo_loaded"] is False, (
        "the census's import chain loaded cluedo_extended_orchestrator: the "
        "package body is eager again"
    )
    assert facts["key_loader_loaded"] is False, (
        "the census's import chain loaded core.environment: the key loader "
        "is back on the import path"
    )


def test_the_census_prints_no_environment_warning() -> None:
    """The symptom, in the CI shape: no ``.env`` in the checkout.

    Where the checkout holds a ``.env``, the loader would have printed
    nothing anyway — the symptom carries no information there, and the
    cause is asserted by the witness above.
    """
    facts = _run_child(_CENSUS_STATEMENT)

    if (REPO_ROOT / ".env").is_file():
        pytest.skip(
            "the checkout holds a .env: the loader would print nothing there, "
            "so the symptom carries no information on this seat (the cause is "
            "asserted by the witness above)"
        )
    assert not facts[
        "warned"
    ], "the census's import chain printed the #2130 environment warning"


def test_the_control_child_sees_the_warning_it_looks_for() -> None:
    """The instrument can render non-zero: a child that loads the key loader
    on purpose must print the warning, in the CI shape."""
    if (REPO_ROOT / ".env").is_file():
        pytest.skip(
            "the checkout holds a .env: the warning is silent there, so the "
            "control would measure nothing on this seat"
        )

    facts = _run_child("import argumentation_analysis.core.environment")

    assert facts["key_loader_loaded"] is True
    assert facts["warned"], (
        "the control child loaded the key loader but printed no warning: the "
        "instrument that watches for it would see nothing ever"
    )


def test_the_campaign_runner_no_longer_pulls_the_key_loader() -> None:
    """The runner is light too — the fact that moved #3700's control.

    ``scripts.dataset.run_corpus_batch`` used to be the runtime-bearing
    import; the lazy package body (measured 03/12: 746 modules, no heavy
    module, no key loader) means it no longer is. The #3700 file's control
    points at the runtime itself for that reason.
    """
    facts = _run_child("import scripts.dataset.run_corpus_batch")

    assert (
        facts["key_loader_loaded"] is False
    ), "the campaign runner pulled the key loader back in"
    assert (
        facts["heavy"] == []
    ), f"the campaign runner loaded runtime modules: {facts['heavy']}"


def test_the_four_lazy_exports_resolve_to_their_own_objects() -> None:
    """A lazy re-export is the submodule's object, not a copy of it."""
    facts = _run_child(
        "import argumentation_analysis.orchestration as package\n"
        "from argumentation_analysis.orchestration import strategies\n"
        "from argumentation_analysis.orchestration import conversation_orchestrator\n"
        "from argumentation_analysis.orchestration import cluedo_extended_orchestrator\n"
        "result = {\n"
        "    'CluedoExtendedOrchestrator': (\n"
        "        package.CluedoExtendedOrchestrator\n"
        "        is cluedo_extended_orchestrator.CluedoExtendedOrchestrator),\n"
        "    'ConversationOrchestrator': (\n"
        "        package.ConversationOrchestrator\n"
        "        is conversation_orchestrator.ConversationOrchestrator),\n"
        "    'CyclicSelectionStrategy': (\n"
        "        package.CyclicSelectionStrategy\n"
        "        is strategies.CyclicSelectionStrategy),\n"
        "    'OracleTerminationStrategy': (\n"
        "        package.OracleTerminationStrategy\n"
        "        is strategies.OracleTerminationStrategy),\n"
        "}"
    )

    for name, same in facts["result"].items():
        assert same is True, f"the lazy export {name} is not the submodule's own object"


def test_resolving_a_lazy_export_loads_its_submodule() -> None:
    """Laziness is real: the submodule arrives when the name is resolved."""
    facts = _run_child(
        "import argumentation_analysis.orchestration as package\n"
        "seen_before = (\n"
        "    'argumentation_analysis.orchestration.conversation_orchestrator'\n"
        "    in sys.modules\n"
        ")\n"
        "package.ConversationOrchestrator\n"
        "result = (\n"
        "    seen_before,\n"
        "    'argumentation_analysis.orchestration.conversation_orchestrator'\n"
        "    in sys.modules,\n"
        ")"
    )

    before, after = facts["result"]
    assert before is False, (
        "importing the package loaded the conversation orchestrator: the "
        "re-export is eager again"
    )
    assert after is True, (
        "resolving the lazy export did not load its submodule: the name "
        "would have to come from somewhere else"
    )


def test_a_name_the_package_does_not_export_raises() -> None:
    """The lazy body is not a blanket namespace: an unknown name still fails."""
    facts = _run_child(
        "import argumentation_analysis.orchestration as package\n"
        "try:\n"
        "    package.NotAnExportedName\n"
        "    result = 'no error'\n"
        "except AttributeError as exc:\n"
        "    result = str(exc)"
    )

    assert (
        facts["result"] != "no error"
    ), "an unknown name resolved instead of raising AttributeError"
    assert "NotAnExportedName" in facts["result"], facts["result"]
