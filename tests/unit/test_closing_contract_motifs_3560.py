"""Synthetic controls for recorded contract motifs, without corpus data."""

import pytest

from scripts.panel.closing_contract_motifs_3560 import count_motifs


def state(act2="", act3=""):
    return {
        "restitution_acts_degraded": {
            "act2_narrative": {"act2_render_contract": act2},
            "act3_conclusion": {"act3_render_contract": act3},
        }
    }


def test_aggregates_partition_and_preserves_absence_as_distinct():
    motif = (
        "4 constats de couverture remis au rédacteur : 2 sur unités examinées, "
        "1 sur unités non examinées, 1 sans unité portée par un mouvement examiné, "
        "mesure non éprouvée sur ce canal — aucun compte énoncé ; "
        "total du rédacteur : 3 pour 4 constats de couverture remis"
    )
    result = count_motifs([state(motif, "Acte III : motif"), state()])
    assert result == {
        "states": 2,
        "act2_motifs": 1,
        "act3_motifs": 1,
        "coverage_unmeasured_motifs": 1,
        "coverage_on_examined_units": 2,
        "coverage_on_unexamined_units": 1,
        "coverage_without_unit_anchor": 1,
        "act2_writer_total_disagreement_motifs": 1,
    }


def test_optional_anchor_bucket():
    result = count_motifs(
        [
            state(
                "2 sur unités examinées, 3 sur unités non examinées, mesure non éprouvée sur ce canal"
            )
        ]
    )
    assert result["coverage_without_unit_anchor"] == 0
    assert result["coverage_on_unexamined_units"] == 3


def test_rejects_empty_population_and_unknown_motif_format():
    with pytest.raises(ValueError):
        count_motifs([])
    with pytest.raises(ValueError):
        count_motifs([state("mesure non éprouvée sur ce canal")])


def test_rejects_invalid_motif_and_maps():
    with pytest.raises(ValueError):
        count_motifs([state(42)])
    with pytest.raises(ValueError):
        count_motifs([{"restitution_acts_degraded": ["bad"]}])
