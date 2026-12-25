"""#4107 — a unit its walk settled stays settled.

The per-argument walk opens one branch per candidate node, and each branch
ends with a verdict. When every one of them had answered « no fallacy », the
plugin still called the one-shot prompt, which orders the reply to name the
most relevant fallacy of the taxonomy. On nine documents of one cycle that
call filed 45 findings: 21 false and 14 right, read by hand. The walk's own
findings, read the same way: 4 false and 25 right of 34.

The same call was also the one route handed the bare text: neither the
document's frame, nor its statements, nor the stated author, nor the « no
proposition » answer, which the two other routes pass.

Privacy: invented filler, no corpus text. Deterministic: no JVM, no LLM, no
network.
"""

import ast
import inspect
import json
from unittest.mock import MagicMock, create_autospec

import pytest
from semantic_kernel import Kernel
from semantic_kernel.contents import AuthorRole

import argumentation_analysis.plugins.fallacy_workflow_plugin as plugin_module
from argumentation_analysis.orchestration.invoke_callables import _unanswered
from argumentation_analysis.orchestration.walk_outcomes import (
    PASS_PER_ARGUMENT,
    WalkRecord,
)

UNIT = "Le dépôt restera ouvert pendant les travaux"
FRAME = {
    "before": "Le directeur répond à une question du conseil.",
    "after": "Il donne ensuite les horaires.",
}
STATEMENTS = ["Le calendrier peut encore changer."]

#: The ends of a branch that settle nothing: the question was put and got no
#: readable answer, or was not put at all.
UNSETTLED = (
    "incomplete",
    "budget",
    "timeout",
    "error",
    "missing_node",
    "no_function_call",
    "no_verdict",
    "no_target",
    "superseded",
)
#: ``confirmed`` files a finding, so it never reaches the fallback.
CLEARING = (
    "concluded_no_fallacy",
    "legitimate_in_register",
    "refuted_by_document",
    "refused",
)


def _taxonomy():
    rows = [
        ("1", "1", "4", "Erreur de raisonnement"),
        ("2", "1.1", "41", "Association"),
        ("2", "1.2", "42", "Faux dilemme"),
    ]
    return [
        {
            "PK": pk,
            "path": path,
            "depth": depth,
            "text_fr": name,
            "text_en": name,
            "desc_fr": name,
            "desc_en": name,
            "Famille": "test",
            "Sous-Famille": name,
            "nom_vulgarisé": name,
            "example_fr": "",
            "example_en": "",
        }
        for depth, path, pk, name in rows
    ]


class _OneShotTransport:
    """Answers the one-shot call as measured: it names something."""

    def __init__(self):
        self.prompts = []

    async def get_chat_message_content(
        self, chat_history=None, settings=None, kernel=None, **kw
    ):
        self.prompts.append(
            "\n".join(
                str(m.content)
                for m in chat_history.messages
                if m.role == AuthorRole.USER
            )
        )
        return json.dumps(
            {
                "fallacy_name": "Faux dilemme",
                "taxonomy_pk": "42",
                "explanation": "faute de meilleure correspondance",
                "confidence": 0.1,
            }
        )


def _plugin(*branch_ends):
    """The real plugin; only the wide net and the branches are scripted."""
    transport = _OneShotTransport()
    plugin = plugin_module.FallacyWorkflowPlugin(
        master_kernel=create_autospec(Kernel, instance=True),
        llm_service=transport,
        taxonomy_data=_taxonomy(),
    )
    plugin._create_one_shot_kernel = lambda: (MagicMock(), MagicMock())
    plugin._create_slave_kernel = lambda: (MagicMock(), MagicMock())
    ends = list(branch_ends)

    async def _candidates(text):
        return ["41", "42"][: len(ends)] or ["41"]

    async def _branch(text, pk, *args, outcomes=None, **kwargs):
        action = ends[["41", "42"].index(pk)]
        outcomes.append({"start_pk": pk, "action": action, "reason": "motif"})
        return None

    plugin._wide_net_candidates = _candidates
    plugin._explore_single_branch = _branch
    return plugin, transport


async def _read_unit(plugin, **changes):
    arguments = {
        "argument_text": UNIT,
        "document_statements": STATEMENTS,
        "document_frame": FRAME,
        "allow_no_proposition": True,
        **changes,
    }
    return json.loads(await plugin.run_guided_analysis(**arguments))


@pytest.mark.parametrize("action", CLEARING)
async def test_a_unit_whose_branches_all_answered_no_gets_no_last_call(action):
    plugin, transport = _plugin(action, "concluded_no_fallacy")
    answer = await _read_unit(plugin)
    assert transport.prompts == []
    assert answer["fallacies"] == []


async def test_the_cleared_unit_carries_its_verdicts_to_the_record():
    """The pass must read « examined, clean », and how every branch ended."""
    plugin, _ = _plugin("concluded_no_fallacy", "legitimate_in_register")
    answer = await _read_unit(plugin)
    assert _unanswered(answer) is None
    assert answer["exploration_method"] == "wide_net_parallel"
    assert answer["branches_explored"] == 2
    assert "descent_calls_made" in answer
    record = WalkRecord()
    record.fold("arg_1", PASS_PER_ARGUMENT, answer)
    assert record.counts() == {
        "arg_1": {
            PASS_PER_ARGUMENT: {
                "concluded_no_fallacy": 1,
                "legitimate_in_register": 1,
            }
        }
    }


@pytest.mark.parametrize("action", UNSETTLED)
async def test_one_unsettled_branch_keeps_the_last_call(action):
    """A branch that got no answer leaves the question open: the fallback is
    what recovers it, as before."""
    plugin, transport = _plugin("concluded_no_fallacy", action)
    answer = await _read_unit(plugin)
    assert len(transport.prompts) == 1
    assert [f["fallacy_type"] for f in answer["fallacies"]] == ["Faux dilemme"]


async def test_the_last_call_reads_what_the_branches_read():
    """Same unit, same contract: the prompt of this route is the prompt of the
    direct one-shot, frame, statements, author and « no proposition » included."""
    plugin, transport = _plugin("timeout")
    await _read_unit(plugin, stated_author="reported")
    direct, direct_transport = _plugin()
    await _read_unit(direct, stated_author="reported", use_one_shot=True)
    assert transport.prompts == direct_transport.prompts
    (prompt,) = transport.prompts
    assert FRAME["before"] in prompt
    assert STATEMENTS[0] in prompt
    assert plugin_module.PROPOSITION_ABSTENTION_PROMPT in prompt


async def test_the_document_pass_keeps_its_last_call_and_its_prompt():
    """Not measured, so not changed: a wide net of a few candidates does not
    settle a whole document."""
    plugin, transport = _plugin("concluded_no_fallacy", "concluded_no_fallacy")
    answer = json.loads(await plugin.run_guided_analysis(argument_text=UNIT))
    assert len(answer["fallacies"]) == 1
    direct, direct_transport = _plugin()
    await direct.run_guided_analysis(argument_text=UNIT, use_one_shot=True)
    assert transport.prompts == direct_transport.prompts
    assert "proposition_test" not in transport.prompts[0]


def test_a_walk_without_a_branch_settled_nothing():
    assert plugin_module.every_branch_gave_a_verdict([]) is False


def test_every_end_the_descent_can_write_is_classed_here():
    """A new way for a branch to end must be put on one side by a person."""
    tree = ast.parse(inspect.getsource(plugin_module.FallacyWorkflowPlugin).lstrip())
    written = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant):
            for target in node.targets:
                if (
                    isinstance(target, ast.Subscript)
                    and isinstance(target.value, ast.Name)
                    and target.value.id == "outcome"
                    and isinstance(target.slice, ast.Constant)
                    and target.slice.value == "action"
                ):
                    written.add(node.value.value)
    assert "concluded_no_fallacy" in written and "timeout" in written
    assert plugin_module.WALK_VERDICT_ACTIONS == {*CLEARING, "confirmed"}
    assert written | {"incomplete"} == plugin_module.WALK_VERDICT_ACTIONS | set(
        UNSETTLED
    )
