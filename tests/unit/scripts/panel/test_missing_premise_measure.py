"""Local doubles for the #3545 measurement adapter."""

import json
from pathlib import Path
import sys
from types import SimpleNamespace

import pytest

from scripts.panel.missing_premise_measure import (
    Document,
    ModelAdapter,
    ROOT,
    measure,
    nothing_measured,
    quiet,
    safe_output_dir,
)
from scripts.panel.missing_premise_checks import Proposal
from scripts.panel.missing_premise_experiment import GeneratedProposal


@pytest.mark.asyncio
async def test_joint_proposal_and_whole_document_questions():
    seen = []
    answers = [
        {
            "premises": [{"formula": "Flies(dana)", "quote": "flies"}],
            "conclusion": {"formula": "Passed(dana)", "quote": "passed"},
            "rule": {
                "formula": "forall X: (Flies(X) => Passed(X))",
                "sentence": "règle",
            },
        },
        {"stated": False},
    ]

    async def create(**kwargs):
        seen.append(kwargs)
        content = json.dumps(answers.pop(0))
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=content))]
        )

    client = SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=create))
    )
    adapter = ModelAdapter(client, "test-model")
    item = await adapter.generate("flies and passed")
    assert item is not None
    assert item.premise_quotes == ("flies",)
    assert item.formulas.conclusion == "Passed(dana)"
    assert (
        await adapter.document_check("the entire document", item.rule_sentence) is False
    )
    assert len(seen) == 2
    assert "forall X:" in seen[0]["messages"][0]["content"]
    assert "the entire document" in seen[1]["messages"][1]["content"]


@pytest.mark.asyncio
async def test_a_proposal_wrapped_under_its_key_is_read():
    # The prompt names the key ``proposal`` for the empty answer, so a model
    # may answer with the object under that key.
    wrapped = {
        "proposal": {
            "premises": [{"formula": "Flies(dana)", "quote": "flies"}],
            "conclusion": {"formula": "Passed(dana)", "quote": "passed"},
            "rule": {
                "formula": "forall X: (Flies(X) => Passed(X))",
                "sentence": "règle",
            },
        }
    }

    async def create(**kwargs):
        return SimpleNamespace(
            choices=[
                SimpleNamespace(message=SimpleNamespace(content=json.dumps(wrapped)))
            ]
        )

    client = SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=create))
    )
    item = await ModelAdapter(client, "test-model").generate("flies and passed")
    assert item is not None
    assert item.formulas.conclusion == "Passed(dana)"
    assert item.premise_quotes == ("flies",)


@pytest.mark.asyncio
async def test_measure_reports_counts_and_retains_private_finding():
    class Adapter:
        served = {"served-name"}

        async def generate(self, unit):
            return GeneratedProposal(
                Proposal(("P(a)",), "P(b)", "P(c)"), (unit,), unit, "rule"
            )

        async def document_check(self, document, rule):
            return False

    class Solver:
        def __init__(self):
            self.index = 0

        def prepare(self, proposal):
            pass

        def has_conclusion_predicate(self, proposal):
            return True

        def entails(self, axioms, query):
            self.index += 1
            return self.index == 2

        def consistent(self, axioms):
            return True

    summary, findings = await measure(
        [Document("whole passage", ("passage",))], Adapter(), Solver
    )
    assert summary["documents"] == summary["units"] == summary["proposals"] == 1
    assert summary["kept"] == summary["documents_with_kept"] == 1
    assert summary["reasons"]["premises_entail"] == 0
    assert findings[0]["passage"] == "passage"
    assert "passage" not in json.dumps(summary)


def test_quiet_sink_takes_the_reconfigure_call_of_setup_logging(capsys):
    """The first paid run died here: ``io.StringIO`` has no ``reconfigure``."""
    with quiet():
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
        assert sys.stdout.encoding == "utf-8"
        print("library output")
    assert capsys.readouterr().out == ""


@pytest.mark.asyncio
async def test_failed_calls_are_not_a_measure():
    class Adapter:
        served: set[str] = set()

        async def generate(self, unit):
            raise PermissionError("secret")

        async def document_check(self, document, rule):
            raise AssertionError("must not run")

    summary, _ = await measure(
        [Document("whole passage", ("passage",))], Adapter(), None
    )
    assert summary["error_types"] == {"PermissionError": 1}
    assert "secret" not in json.dumps(summary)
    assert nothing_measured(summary)
    summary["reasons"]["generator_error"] = 0
    assert not nothing_measured(summary)


def test_output_must_be_inside_ignored_results():
    base = ROOT / "argumentation_analysis/evaluation/results"
    assert safe_output_dir(base / "private-run") == (base / "private-run").resolve()
    with pytest.raises(ValueError):
        safe_output_dir(Path(ROOT / "not-ignored"))
    with pytest.raises(ValueError):
        safe_output_dir(base)
