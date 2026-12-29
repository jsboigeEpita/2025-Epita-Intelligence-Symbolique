"""#4304 — the evidential name stops being offered, with the reason in the code.

Tweety 1.31 exposes the enum member ``Support.Type.EVIDENTIAL`` but the
library holds no evidential class at all, and the associated theory of that
type carries neither the support relations nor the direct attacks. Nothing in
production asks for the name: every default is ``necessity`` and no caller
sets it.

Pinned here, without the JVM:

1. the name is refused by name, and the refusal carries the measurement;
2. the one offered type is ``necessity``, in the handler and in the plugin;
3. the name is offered nowhere in the production package: no string constant
   holds it, except the comparison that refuses it, and the plugin -- the
   surface whose parameter description an LLM reads to choose the value --
   does not mention it at all.

The real-JVM witness (the associated theory that carries nothing) is in
``test_bipolar_evidential_witness_4304.py``.
"""

from __future__ import annotations

import ast
import inspect
import re
from pathlib import Path

import pytest

import argumentation_analysis
from argumentation_analysis.agents.core.logic.bipolar_handler import BipolarHandler

#: The withdrawn name — kept in this test only, as the object of the refusal.
WITHDRAWN = "evidential"

#: The stable root of the declared recursive walk: the production package.
PACKAGE = Path(argumentation_analysis.__file__).resolve().parent

#: The surface an LLM reads to choose the parameter value.
PLUGIN = PACKAGE / "plugins" / "tweety_logic_plugin.py"


def _refused_constants(tree: ast.AST) -> set[int]:
    """The ids of the constants that are operands of a comparison."""
    allowed: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Compare):
            for operand in [node.left, *node.comparators]:
                if isinstance(operand, ast.Constant):
                    allowed.add(id(operand))
    return allowed


def test_the_withdrawn_name_is_refused_by_name() -> None:
    # No JVM: the refusal is decided before any class is resolved, so the
    # handler is built without running its constructor.
    handler = BipolarHandler.__new__(BipolarHandler)
    with pytest.raises(NotImplementedError) as excinfo:
        handler.analyze_bipolar_framework(
            ["a", "b", "c"], [["a", "b"]], [["c", "b"]], framework_type=WITHDRAWN
        )
    message = str(excinfo.value)
    assert "evidential support" in message
    # The measurement rides with the refusal: what the library holds, and what
    # the reduction would have read.
    assert "no evidential class" in message
    assert "no attack" in message
    assert "no support" in message


def test_the_only_offered_type_names_the_support_the_backend_reads() -> None:
    signature = inspect.signature(BipolarHandler.analyze_bipolar_framework)
    assert signature.parameters["framework_type"].default == "necessity"


def test_the_withdrawn_name_is_offered_nowhere_in_production() -> None:
    """One guard for the whole production package.

    A string constant equal to the withdrawn name is an offer: a default, an
    entry of a vocabulary, a value a caller can choose. The one exception is
    the comparison that refuses it — the refusal is not an offer. Prose that
    explains the withdrawal is longer than the name and does not match. The
    files are read first and parsed only when they hold the name as text, so
    the walk stays cheap.
    """
    offenders: list[str] = []
    walked = 0
    for path in sorted(PACKAGE.rglob("*.py")):
        walked += 1
        text = path.read_text(encoding="utf-8-sig", errors="replace")
        if WITHDRAWN not in text:
            continue
        tree = ast.parse(text, filename=str(path))
        refused = _refused_constants(tree)
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and node.value == WITHDRAWN:
                if id(node) in refused:
                    continue
                relative = path.relative_to(PACKAGE).as_posix()
                offenders.append(f"{relative}:{node.lineno}")
    # The walk really ran: an empty package would pass for the wrong reason.
    assert walked > 100, f"the production package holds {walked} modules"
    assert offenders == [], (
        "the withdrawn support type is offered again, as a value: "
        + "; ".join(offenders)
        + " — it answers under a name it does not implement (#4304)"
    )


def test_the_plugin_does_not_offer_the_name_to_a_caller() -> None:
    """The description an LLM reads must not name the type.

    The plugin is the surface that offers: its parameter description is what a
    model reads when it fills the argument. The name does not appear in it,
    nor anywhere else in the module.
    """
    text = PLUGIN.read_text(encoding="utf-8-sig")
    hits = [
        number
        for number, line in enumerate(text.splitlines(), start=1)
        if re.search(re.escape(WITHDRAWN), line, re.IGNORECASE)
    ]
    assert hits == [], (
        f"the plugin still names the withdrawn type on lines {hits} — the "
        "description is read by the model that fills the argument (#4304)"
    )


def test_a_state_recorded_under_the_withdrawn_name_still_reads() -> None:
    """The withdrawal is an offer that stops, not a relabelling of history.

    Entries recorded before it keep their name: the writer passes the type
    through, and no reader of the state keys on it.
    """
    from argumentation_analysis.core.shared_state import UnifiedAnalysisState

    state = UnifiedAnalysisState("Text")
    state.add_bipolar_result(
        framework_type=WITHDRAWN,
        arguments=["arg_1", "arg_2"],
        supports=[["arg_1", "arg_2"]],
    )
    entry = state.bipolar_results[-1]
    assert entry["framework_type"] == WITHDRAWN
