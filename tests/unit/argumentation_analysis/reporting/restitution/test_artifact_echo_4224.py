from types import SimpleNamespace

from argumentation_analysis.agents.core.synthesis.deep_synthesis_agent import (
    DeepSynthesisAgent,
)
from argumentation_analysis.reporting.restitution.act3_conclusion_plugin import (
    _belief_revision_finding,
)


def state(**kw):
    return SimpleNamespace(**kw)


def revision(options, cardinality, total, touched):
    return {
        "minimal_retraction": {
            "options": options,
            "cardinality": cardinality,
            "options_total": total,
            "touched_count": touched,
            "base_size": 8,
        }
    }


def test_single_pair_not_a_finding():
    br = revision([["a"], ["¬a"]], 1, 2, 2)
    assert _belief_revision_finding(state(belief_revision_results=[br])) is None
    assert (
        "belief_revision_results.0"
        not in DeepSynthesisAgent.build_artifact_briefing(
            state(belief_revision_results=[br])
        )
    )


def test_many_pairs_not_a_finding():
    br = revision([["a", "b"], ["¬a", "b"], ["a", "¬b"], ["¬a", "¬b"]], 2, 4, 4)
    assert _belief_revision_finding(state(belief_revision_results=[br])) is None


def test_translated_contradictions_absent_neighbours_keep_indices():
    s = state(
        propositional_analysis_results=[{"satisfiable": False}, {"satisfiable": True}],
        fol_analysis_results=[{"consistent": False}, {"consistent": True}],
        modal_analysis_results=[
            # #4301 — a modal base holds a modal operator.
            {
                "valid": False,
                "decided_property": "kb_consistency",
                "formulas": ["<>p"],
            },
            {
                "valid": True,
                "decided_property": "kb_consistency",
                "formulas": ["<>q"],
            },
        ],
    )
    brief = DeepSynthesisAgent.build_artifact_briefing(s)
    for field in (
        "propositional_analysis_results",
        "fol_analysis_results",
        "modal_analysis_results",
    ):
        assert f"[artifact:{field}.0]" not in brief
        assert f"[artifact:{field}.1]" in brief
    assert len(DeepSynthesisAgent._build_formal_findings(s)) == 3


def test_a_rejected_modal_query_is_not_a_contradictory_translation():
    s = state(
        modal_analysis_results=[
            {
                "valid": False,
                "decided_property": "modal_query_acceptance",
                "formulas": ["<>p"],
            },
            {"valid": False, "formulas": ["<>q"]},
        ]
    )
    brief = DeepSynthesisAgent.build_artifact_briefing(s)
    assert "[artifact:modal_analysis_results.0]" in brief
    assert "[artifact:modal_analysis_results.1]" in brief
    results = [f.results[0] for f in DeepSynthesisAgent._build_formal_findings(s)]
    assert results == ["rejected", "invalid"]


def test_capped_product_and_appendix():
    from argumentation_analysis.reporting.restitution.appendix import render_appendix

    br = revision([["a", "b"], ["¬a", "b"]], 2, 4, 4)
    assert _belief_revision_finding(state(belief_revision_results=[br])) is None
    appendix = render_appendix({"belief_revision_results": [br]})
    assert "La ligne « axe revision » recompte les unités signalées" in appendix
    assert "**non mobilisée** — résultat dérivé de la détection" in appendix


def test_empty_product_is_not_citable():
    br = revision([[]], 0, 1, 0)
    assert (
        "belief_revision_results.0"
        not in DeepSynthesisAgent.build_artifact_briefing(
            state(belief_revision_results=[br])
        )
    )


def test_overlapping_options_still_make_a_finding():
    br = revision([["a", "b"], ["a", "c"]], 2, 2, 3)
    assert _belief_revision_finding(state(belief_revision_results=[br])) is not None
