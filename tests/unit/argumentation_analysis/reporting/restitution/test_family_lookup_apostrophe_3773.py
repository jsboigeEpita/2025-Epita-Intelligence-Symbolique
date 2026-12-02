"""Apostrophe variants resolve through the same taxonomy lookup (#3773)."""

import csv

import pytest

from argumentation_analysis.reporting.restitution import act2_narrative_plugin as p


@pytest.mark.parametrize("column", ["nom_vulgarisé", "text_fr"])
def test_csv_keys_are_folded(monkeypatch, column):
    monkeypatch.setattr(p, "_TAXONOMY_NAME_TO_FAMILY", None)
    monkeypatch.setattr(
        csv,
        "DictReader",
        lambda _: iter([{column: "Feindre l’incompétence", "Famille": "Test"}]),
    )
    assert p._load_name_to_family()["feindre l'incompétence"] == "Test"


@pytest.mark.parametrize("label", ["Feindre l’incompétence", "Feindre l'incompétence"])
def test_record_label_is_folded(monkeypatch, label):
    monkeypatch.setattr(
        p, "_TAXONOMY_NAME_TO_FAMILY", {"feindre l'incompétence": "Test"}
    )
    assert p._reconcile_family({"type": label}) == "Test"


def test_recorded_state_groups_variants_in_one_family(monkeypatch):
    monkeypatch.setattr(
        p, "_TAXONOMY_NAME_TO_FAMILY", {"feindre l'incompétence": "Test"}
    )
    state = {
        "raw_text": "Deux arguments dans un débat.",
        "identified_arguments": {"a": "Premier argument.", "b": "Second argument."},
        "identified_fallacies": {
            "f1": {"target_argument_id": "a", "type": "Feindre l’incompétence"},
            "f2": {"target_argument_id": "b", "type": "Feindre l'incompétence"},
        },
        "argument_quality_scores": {},
        "counter_arguments": [],
        "analysis_coverage": {"fallacy_per_argument": {"unit_ids": ["a", "b"]}},
    }
    themes = [m.theme for m in p.build_act2_evidence(state).movements]
    assert themes.count("Test") == 1
    assert "hors taxonomie" not in themes


def test_real_csv_names_answer_the_same_under_both_apostrophes(monkeypatch):
    """Every vendored name carrying U+2019 answers the same under U+0027."""
    monkeypatch.setattr(p, "_TAXONOMY_NAME_TO_FAMILY", None)
    path = p.Path(p.__file__).resolve().parents[2] / "data" / "taxonomy_full.csv"
    with path.open(newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    typographic = [
        row["text_fr"].strip()
        for row in rows
        if "’" in (row.get("text_fr") or "") and row.get("Famille")
    ]
    assert typographic
    differing = [
        name
        for name in typographic
        if p._reconcile_family({"type": name})
        != p._reconcile_family({"type": name.replace("’", "'")})
    ]
    assert not differing, f"{len(differing)} of {len(typographic)} names differ"
