"""#4303 — a revision method answers under the name of the operator that runs.

The distance-based revision is withdrawn. Tweety 1.31 ships the metric
(``org.tweetyproject.logics.pl.analysis.DalalDistance``) but no revision
operator that uses it, and the withdrawn name used to answer here while the
Levi pattern ran: a state carried that name for a contraction, and the
briefing told it to the reader.

Pinned here, without the JVM:

1. the name is refused by name, and the refusal carries the reason;
2. the one offered method is ``levi``, in the handler and in the plugin;
3. no module of the production package holds the withdrawn name as a value
   any more — the guard against its return as a default or an entry of a
   vocabulary.

The real-JVM witness (the distance conditions the running operator fails) is
in ``test_belief_revision_distance_witness_4303.py``.
"""

from __future__ import annotations

import ast
import inspect
import json
from pathlib import Path

import pytest

import argumentation_analysis
from argumentation_analysis.agents.core.logic.belief_revision_handler import (
    BeliefRevisionHandler,
)
from argumentation_analysis.plugins.belief_revision_plugin import (
    BeliefRevisionPlugin,
)

#: The withdrawn name — kept in this test only, as the object of the refusal.
WITHDRAWN = "dalal"

#: The stable root of the declared recursive walk: the production package.
PACKAGE = Path(argumentation_analysis.__file__).resolve().parent


def test_the_withdrawn_name_is_refused_by_name() -> None:
    # No JVM: the refusal is decided before any class is resolved, so the
    # handler is built without running its constructor.
    handler = BeliefRevisionHandler.__new__(BeliefRevisionHandler)
    with pytest.raises(ValueError) as excinfo:
        handler.revise(["a", "b"], "!a || !b", method=WITHDRAWN)
    message = str(excinfo.value)
    assert WITHDRAWN in message
    assert "levi" in message
    # The reason rides with the refusal: what is missing, and what ran.
    assert "distance-based revision" in message
    assert "Levi" in message


def test_an_unknown_name_is_refused_the_same_way() -> None:
    handler = BeliefRevisionHandler.__new__(BeliefRevisionHandler)
    with pytest.raises(ValueError, match="is not offered"):
        handler.revise(["a"], "b", method="something_else")


def test_the_only_offered_method_names_the_operator_that_runs() -> None:
    assert BeliefRevisionHandler.REVISION_METHODS == {"levi"}
    # The default of ``revise`` is that name, not the withdrawn one.
    signature = inspect.signature(BeliefRevisionHandler.revise)
    assert signature.parameters["method"].default == "levi"


def test_the_plugin_lists_the_offered_method_only() -> None:
    assert json.loads(BeliefRevisionPlugin().list_revision_methods()) == ["levi"]


def test_the_withdrawn_name_is_offered_nowhere_in_production() -> None:
    """One guard for the whole production package.

    A string constant equal to the withdrawn name is an offer: a default, an
    entry of a vocabulary, a value a caller can choose. Prose that explains
    the withdrawal (a docstring, a comment) is longer than the name and does
    not match. The files are read first and parsed only when they hold the
    name as text, so the walk stays cheap.
    """
    offenders: list[str] = []
    walked = 0
    for path in sorted(PACKAGE.rglob("*.py")):
        walked += 1
        text = path.read_text(encoding="utf-8-sig", errors="replace")
        if WITHDRAWN not in text:
            continue
        tree = ast.parse(text, filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and node.value == WITHDRAWN:
                relative = path.relative_to(PACKAGE).as_posix()
                offenders.append(f"{relative}:{node.lineno}")
    # The walk really ran: an empty package would pass for the wrong reason.
    assert walked > 100, f"the production package holds {walked} modules"
    assert offenders == [], (
        "the withdrawn revision name is offered again, as a value: "
        + "; ".join(offenders)
        + " — it answers under a name it does not implement (#4303)"
    )


def test_a_state_recorded_under_the_withdrawn_name_still_reads() -> None:
    """The withdrawal is an offer that stops, not a relabelling of history.

    Entries recorded before it keep their name: the writer passes the method
    through, and no reader of the state keys on it.
    """
    from argumentation_analysis.core.shared_state import UnifiedAnalysisState

    state = UnifiedAnalysisState("Text")
    state.add_belief_revision_result(
        method=WITHDRAWN,
        original=["arg_1", "arg_2"],
        revised=["arg_1"],
    )
    entry = state.belief_revision_results[-1]
    assert entry["method"] == WITHDRAWN
    assert sorted(set(entry["original"]) - set(entry["revised"])) == ["arg_2"]
