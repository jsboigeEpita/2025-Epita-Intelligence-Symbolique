"""Synthetic engine contract: budget, placement and the optional map reader."""

import asyncio

import pytest

from argumentation_analysis.core.capability_registry import CapabilityRegistry
from argumentation_analysis.core.shared_state import UnifiedAnalysisState
from argumentation_analysis.orchestration.unified_pipeline import run_unified_analysis
from argumentation_analysis.orchestration.workflow_dsl import WorkflowBuilder
from argumentation_analysis.reporting.restitution import (
    pipeline_adapter,
    reference_reading,
)
from argumentation_analysis.reporting.restitution.acts import RestitutionActs
from argumentation_analysis.reporting.restitution.renderer import (
    render_restitution_report,
)

DOCUMENT = "Alpha grows slowly. Beta needs sunlight."


def test_engine_budget_starts_at_act_one_and_ends_at_first_comment_after_act_three():
    acts = RestitutionActs(
        act1_framing="First.\n### Comment avant\nNot the conclusion.",
        act2_narrative="Second.",
        act3_conclusion="Third.\n### Comment décider\nClosing.\n### Comment autre\nMore.",
    )
    plain = render_restitution_report(acts).markdown
    start = plain.index("## Acte I")
    end = plain.index("### Comment décider", plain.index("## Acte III"))
    budgets = []

    def build(budget):
        budgets.append(budget)
        return "## Carte synthétique\n\n"

    mapped = render_restitution_report(acts, map_builder=build).markdown
    assert budgets == [end - start]
    assert mapped == plain[:start] + "## Carte synthétique\n\n" + plain[start:]


def test_engine_without_closing_marker_uses_all_three_acts():
    acts = RestitutionActs(
        act1_framing="First.", act2_narrative="Second.", act3_conclusion="Third."
    )
    budgets = []
    plain = render_restitution_report(acts).markdown
    mapped = render_restitution_report(
        acts, map_builder=lambda budget: budgets.append(budget) or "## Carte\n\n"
    ).markdown
    start = plain.index("## Acte I")
    end = plain.index("\n\n<details", start)
    assert budgets == [len(plain[start:end].rstrip())]
    assert mapped == plain[:start] + "## Carte\n\n" + plain[start:]


def _reading(count=2):
    rows = [
        {
            "debut": sentence,
            "citation": sentence,
            "fait": "Présente une plante.",
            "these": None,
            "raisons": [],
        }
        for sentence in ("Alpha grows slowly.", "Beta needs sunlight.")
    ]
    return {"these_d_ensemble": "Both plants need care.", "mouvements": rows[:count]}


def _run(reader):
    state = UnifiedAnalysisState(DOCUMENT)
    state.act1_framing = "First act."
    state.act2_narrative = "Second act."
    state.act3_conclusion = "Third act."
    workflow = (
        WorkflowBuilder("test")
        .add_phase("missing", capability="not_registered", optional=True)
        .build()
    )
    return asyncio.run(
        run_unified_analysis(
            DOCUMENT,
            registry=CapabilityRegistry(),
            custom_workflow=workflow,
            state=state,
            render_restitution=True,
            context={"argument_map_reader": reader},
        )
    )


def test_engine_places_the_map_before_the_acts():
    calls = []

    def reader(prompt):
        calls.append(prompt)
        return _reading(1 if "<document>" in prompt else 2)

    result = _run(reader)
    assert len(calls) == 2
    report = result["restitution_report"].markdown
    assert "Both plants need care." in report
    assert report.index("## Le document, mouvement par mouvement") < report.index(
        "## Acte I"
    )
    assert "First act." in report and "Second act." in report and "Third act." in report
    assert result["argument_map_status"] == "completed"
    assert result["argument_map_windows_failed"] == 0


def test_failed_window_is_reported_as_degraded():
    calls = []

    def reader(prompt):
        calls.append(prompt)
        return _reading(1) if "<document>" in prompt else {"mouvements": []}

    result = _run(reader)
    assert len(calls) == 3
    assert result["argument_map_status"] == "degraded"
    assert result["argument_map_windows_failed"] == 1
    assert (
        "## Le document, mouvement par mouvement"
        in result["restitution_report"].markdown
    )


@pytest.mark.parametrize("failure", ["reader", "renderer"])
def test_map_failure_keeps_ordinary_report(monkeypatch, failure):
    original = pipeline_adapter.render_spectacular_restitution
    ordinary = []

    def read(*args):
        if failure == "reader":
            raise ValueError("synthetic reading failure")
        return {"mouvements": []}

    def render(*args, **kwargs):
        if kwargs.get("reference_reading") is not None:
            raise ValueError("synthetic map rendering failure")
        rendered = original(*args, **kwargs)
        ordinary.append(rendered.markdown)
        return rendered

    monkeypatch.setattr(reference_reading, "read_reference", read)
    monkeypatch.setattr(pipeline_adapter, "render_spectacular_restitution", render)
    result = _run(lambda _: {})
    assert result["argument_map_status"] == "failed"
    assert len(ordinary) == 1
    assert result["restitution_report"].markdown == ordinary[0]
