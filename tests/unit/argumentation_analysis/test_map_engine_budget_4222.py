"""Synthetic engine contract: budget and placement without a frozen report."""

from argumentation_analysis.reporting.restitution.acts import RestitutionActs
from argumentation_analysis.reporting.restitution.renderer import (
    render_restitution_report,
)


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
