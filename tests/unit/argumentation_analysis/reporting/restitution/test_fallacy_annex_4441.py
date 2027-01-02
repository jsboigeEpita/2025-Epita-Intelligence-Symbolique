"""Synthetic witnesses for the fallacy inventory."""

from argumentation_analysis.reporting.restitution.fallacy_annex import (
    render_fallacy_annex,
)


def test_each_record_is_listed_and_only_selected_reason_points_to_map():
    passage = "Une proposition inventée pour cette démonstration."
    first = {
        "type": "Faux choix",
        "justification": "La proposition omet une alternative.",
        "problematic_quote": passage,
        "confidence": 0.8,
    }
    second = dict(first)
    unplaced = {
        "type": "Généralisation",
        "justification": "Un cas ne prouve pas une règle générale.",
        "problematic_quote": "Une phrase absente du document.",
        "move_author": "audience",
    }
    state = {
        "raw_text": passage,
        "identified_fallacies": {"a": first, "b": second, "c": unplaced},
    }
    movements = [{"fallacies": [dict(first, id="a"), dict(second, id="b")]}]
    result = render_fallacy_annex(
        state, movements, {"fallacy": [unplaced]}, {("fal", 0, 0)}
    )
    assert result.count("**Faux choix**") == 2
    assert result.count("raison présentée dans la carte") == 1
    assert result.count("La proposition omet une alternative.") == 1
    assert result.count(passage) == 1
    assert "Un cas ne prouve pas une règle générale." in result
    assert "procédé du public" in result
    assert "Une phrase absente du document." not in result
    assert "Emplacement non établi" in result


def test_judge_and_report_include_the_inventory_without_a_map():
    from argumentation_analysis.reporting.restitution.pipeline_adapter import (
        render_spectacular_restitution,
    )
    from scripts.dataset.judge_panel import pipeline_text_from_state

    passage = "Un passage inventé soutient cette affirmation."
    state = {
        "raw_text": passage,
        "act1_framing": "Cadrage.",
        "act2_narrative": "Analyse.",
        "act3_conclusion": "Conclusion.",
        "identified_fallacies": {
            "f1": {
                "type": "Faux choix",
                "problematic_quote": passage,
                "justification": "Une autre possibilité existe.",
            }
        },
    }
    judged = pipeline_text_from_state(state, {"outcome": {}})
    report = render_spectacular_restitution(state).markdown
    for text in (judged, report):
        assert "<summary>Sophismes relevés, passage par passage</summary>" in text
        assert "Une autre possibilité existe." in text
        assert passage in text
