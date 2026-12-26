"""Printed passage counts use invented text; graph state is never mutated."""

from copy import deepcopy
from types import SimpleNamespace

from argumentation_analysis.core.passage_groups import passage_groups
from argumentation_analysis.reporting.restitution.act2_narrative_plugin import (
    build_act2_evidence,
    build_act2_prompt,
)
from argumentation_analysis.reporting.restitution.appendix import _provenance_counts
from argumentation_analysis.reporting.restitution.dung_reader import reader_consequence
from argumentation_analysis.reporting.restitution.virtuous_identification import (
    detect_virtuous_mode,
)
from argumentation_analysis.reporting.restitution.state_adapter import (
    state_to_appendix_mapping,
)
from argumentation_analysis.reporting.restitution.act3_conclusion_plugin import (
    _collect_quality_strengths,
)

QUOTE = "Le conseil ouvre une nouvelle bibliotheque municipale."
CHUNK = QUOTE + " Les travaux commencent bientot."
OTHER = "Les habitants disposent aussi de jardins partages."


def state():
    return SimpleNamespace(
        raw_text=CHUNK + " " + OTHER,
        identified_arguments={"a": QUOTE, "b": CHUNK, "c": OTHER},
        argument_provenance={"a": {"source_quote": QUOTE}},
        analysis_coverage={"fallacy_per_argument": {"unit_ids": ["a"]}},
        identified_fallacies={},
        argument_quality_scores={},
        counter_arguments=[],
    )


def test_groups_preserve_units_without_recorded_passage():
    groups = passage_groups(["a", "b", "c", "d"], {"a": QUOTE, "b": CHUNK})
    assert sorted(map(len, groups)) == [1, 1, 2]
    assert (
        len(
            passage_groups(
                ["x", "y"], {"x": "un deux trois quatre", "y": "un deux trois quatre"}
            )
        )
        == 2
    )


def test_coverage_counts_both_sides_and_keeps_state():
    s = state()
    before = deepcopy(vars(s))
    evidence = build_act2_evidence(s)
    assert evidence.args_total == 2
    assert evidence.fallacy_sample_size == 1
    assert "1 passage examiné sur 2 passages extraits" in build_act2_prompt(evidence)
    assert vars(s) == before


def test_appendix_counts_passages_not_rows():
    assert _provenance_counts(vars(state()))["arguments_extraits"] == 2
    adapted = state_to_appendix_mapping(state())
    assert "raw_text" not in adapted and "argument_provenance" not in adapted
    assert _provenance_counts(adapted)["arguments_extraits"] == 2


def test_quality_strength_counts_evaluated_and_top_passages():
    groups = [["a", "b"], ["c"]]
    quality = {
        "a": {"scores": {"clarte": 1.0}},
        "b": {"scores": {"clarte": 1.0}},
        "c": {"scores": {"clarte": 0.5}},
    }
    strength = _collect_quality_strengths(quality, 2, groups)[0]
    assert (strength.args_at_top, strength.args_evaluated, strength.units_total) == (
        1,
        2,
        2,
    )


def test_virtuous_mode_remains_row_based_when_a_passage_was_examined():
    s = state()
    s.identified_arguments = {"a": QUOTE, "b": CHUNK}
    s.argument_quality_scores = {"a": {"scores": {"clarte": 1.0}}}
    assessment = detect_virtuous_mode(s)
    assert not assessment.is_virtuous
    assert "1 passage examiné sur 1" in assessment.reasoning
    assert "lignes enregistrées" in assessment.reasoning


def test_dung_keeps_main_wording_and_graph_counts():
    sentence = reader_consequence(3, 1, 1, "grounded")
    assert "3 arguments" in sentence
    assert "1 des 3 arguments extraits" in sentence
