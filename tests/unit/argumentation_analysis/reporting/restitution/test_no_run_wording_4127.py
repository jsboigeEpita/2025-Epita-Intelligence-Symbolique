"""#4127 — neither the reader nor an act writer receives the word « run ».

The report printed « ce run » / « du run » and the data blocks handed to the act
writers used the word, so the writers repeated it. The sentences now say « cette
analyse » or « l'analyse ».

Two witnesses: a synthetic state replayed through the three acts and the report,
and a read of the string literals of the modules that write those sentences, for
the branches the synthetic state does not reach. Restoring one sentence reddens
the first when the state reaches it, and the second in any case.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path
from typing import List

import pytest

from argumentation_analysis.core.shared_state import UnifiedAnalysisState
from argumentation_analysis.reporting.restitution.act1_framing_plugin import (
    build_act1_framing,
)
from argumentation_analysis.reporting.restitution.act2_narrative_plugin import (
    build_act2_narrative,
)
from argumentation_analysis.reporting.restitution.act3_conclusion_plugin import (
    build_act3_conclusion,
)
from argumentation_analysis.reporting.restitution.pipeline_adapter import (
    render_spectacular_restitution,
)

_REPO = Path(__file__).resolve().parents[5]
_WORD = re.compile(r"(?<![\w\-./_])runs?(?![\w\-./_(])", re.IGNORECASE)
#: the word as a sentence uses it, in French and in the report's one English form.
_SENTENCE = re.compile(
    r"\b(?:ce|du|le|un|chaque|this|the)\s+run\b(?!['’]s base)", re.IGNORECASE
)

_AAN = _REPO / "argumentation_analysis"
_WRITERS_OF_THE_REPORT = [
    *sorted((_AAN / "reporting" / "restitution").glob("*.py")),
    _AAN / "agents" / "core" / "reading" / "coverage_review.py",
    _AAN / "agents" / "core" / "synthesis" / "deep_synthesis_agent.py",
    _AAN / "orchestration" / "fol_cause.py",
    _AAN / "plugins" / "narrative_synthesis_plugin.py",
    _REPO / "scripts" / "dataset" / "render_campaign_reading_folder.py",
    _REPO / "scripts" / "panel" / "act_replay_fidelity.py",
]

#: what the report does not print: a detector that reads the word, the heading
#: old reports carried, two stored reasons, an English screening caveat and an
#: error message of the folder script.
_NOT_PRINTED = {
    "act_reader_contract_check.py": ("ce run",),
    "reading_record.py": ("Bornes de lecture du run",),
    "conclusion_salience.py": ("salience not derived on this run",),
    "coverage_review.py": ("no dispatcher in this run",),
    "virtuous_identification.py": ("without a pipeline run",),
    "render_campaign_reading_folder.py": ("carry the run's provenance",),
}


def _synthetic_state() -> UnifiedAnalysisState:
    state = UnifiedAnalysisState("Une phrase synthétique. " * 2000)
    for index in range(1, 4):
        state.add_argument(f"Unité synthétique numéro {index}.")
    state.reading_window_status = {
        "fact_extraction": {"status": "selected", "offset": 0, "window": 3000}
    }
    return state


async def _neutral(prompt: str) -> str:
    return "Lecture de remplacement."


async def test_no_act_prompt_and_no_report_line_holds_the_word() -> None:
    state = _synthetic_state()
    prompts: List[str] = []

    async def recording(prompt: str) -> str:
        prompts.append(prompt)
        return await _neutral(prompt)

    for act, build in (
        ("act1_framing", build_act1_framing),
        ("act2_narrative", build_act2_narrative),
        ("act3_conclusion", build_act3_conclusion),
    ):
        result = await build(state, recording)
        setattr(state, act, result.narrative)
    report = render_spectacular_restitution(state, source_id="doc_A").markdown

    assert len(prompts) >= 3, "the three acts must have been asked"
    for name, text in [
        *((f"prompt {i}", p) for i, p in enumerate(prompts)),
        ("report", report),
    ]:
        found = [
            text[max(m.start() - 40, 0) : m.end() + 40] for m in _WORD.finditer(text)
        ]
        assert not found, f"{name}: {found[:3]}"
    # The sentences are still there — the word left, not the claim.
    joined = "\n".join(prompts)
    for passage in (
        "BASE DE L'ANALYSE",
        "[LECTURES DE L'ANALYSE",
        "n'a rien rendu dans cette analyse",
        "indisponible dans cette analyse",
        "pas documentés par cette analyse",
    ):
        assert passage in joined, f"the state no longer reaches {passage!r}"


def _string_literals(path: Path) -> List[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    docstrings = set()
    for node in ast.walk(tree):
        if isinstance(
            node,
            (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef),
        ):
            body = node.body
            if body and isinstance(body[0], ast.Expr):
                docstrings.add(id(body[0].value))
    return [
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and id(node) not in docstrings
    ]


@pytest.mark.parametrize("path", _WRITERS_OF_THE_REPORT, ids=lambda p: p.name)
def test_no_printed_sentence_says_run(path: Path) -> None:
    allowed = _NOT_PRINTED.get(path.name, ())
    offenders = [
        literal[:120]
        for literal in _string_literals(path)
        if _SENTENCE.search(literal) and not any(a in literal for a in allowed)
    ]
    assert not offenders, f"{path.name}: {offenders[:3]}"
