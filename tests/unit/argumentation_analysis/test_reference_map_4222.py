"""Synthetic reference renderer witness; no corpus or model access."""

from pathlib import Path

import pytest

from argumentation_analysis.reporting.restitution.map_locations import _locate
from argumentation_analysis.reporting.restitution.pipeline_adapter import (
    render_spectacular_restitution,
)
from argumentation_analysis.reporting.restitution.reference_map import (
    fill,
    fill_with_selection,
    join,
    render_forms,
    report_boundaries,
)


def test_frozen_measured_map_and_two_assembled_forms():
    chunks = [
        f"Mouvement {i} : cette proposition singulière décrit un choix public. "
        + "Une justification locale éclaire la discussion. " * 14
        for i in range(4)
    ]
    doc = "".join(chunks)
    starts = [sum(map(len, chunks[:i])) for i in range(4)]
    rows = [
        {
            "start": starts[i],
            "debut": f"Mouvement {i} : cette proposition singulière décrit un choix public.",
            "citation": f"Mouvement {i} : cette proposition singulière décrit un choix public.",
            "quote_at": starts[i],
            "fait": f"Présente le mouvement {i}.",
            "these": "Une idée.",
            "raisons": ["Une raison."],
            "role": ["these_centrale", "pilier", "recit", "concession"][i],
            "sert": None,
            "non_dit": None,
            "repond_a": None,
        }
        for i in range(4)
    ]
    sp = {
        "mouvements": rows,
        "these_d_ensemble": "Une thèse.",
        "ouverture": "Une ouverture.",
        "cloture": "Une clôture.",
    }
    state = {
        "raw_text": doc,
        "argument_provenance": {
            f"u{i}": {"offset": starts[i], "source_quote": chunks[i][:70]}
            for i in range(4)
        },
        "analysis_coverage": {"fallacy_per_argument": {"unit_ids": ["u0", "u1"]}},
        "identified_fallacies": {
            "a": {
                "target_argument_id": "u0",
                "type": "exemple",
                "family": "famille",
                "confidence": 0.8,
                "justification": "Une justification.",
            },
            "b": {
                "target_argument_id": "u1",
                "type": "autre",
                "family": "famille",
                "confidence": 0.7,
            },
            "c": {
                "problematic_quote": "absent du document inventé et suffisamment long",
                "type": "introuvable",
                "confidence": 0.9,
            },
        },
        "counter_arguments": [
            {
                "target_arg_id": "u2",
                "counter_content": "Une objection.",
                "validation": {"is_valid_attack": True},
                "score": 0.8,
            }
        ],
        "argument_quality_scores": {"u1": {"overall": 0.7}},
        "dung_results": {"verdict": "indéterminé"},
        "coverage_review": {
            "items": [
                {
                    "offset": starts[3],
                    "quote": chunks[3][:50],
                    "class": "formal",
                    "lens": "Dung",
                    "routed": {
                        "status": "answered",
                        "finding": {"message": "Verdict inventé."},
                    },
                }
            ]
        },
    }
    report = (
        "Rapport fictif\n\n### Acte I\n"
        + ("Un acte synthétique. " * 150)
        + "\n### Acte III\n### Comment se faire son avis\nConclusion.\n"
    )
    start = report.index("### Acte I")
    end = report.index("### Comment se faire son avis")
    # Copied verbatim from the inspected reference functions in the offline oracle.
    # The marker preserves the reference's significant trailing space in source control.
    expected_map = (
        Path(__file__)
        .with_name("map_reference_4222_expected.txt")
        .read_bytes()
        .replace(b"<SPACE>\n", b" \n")
    )
    # One block departs from the reference, on purpose (#4284): a finding the
    # code does not place is told — its type and what is known of it — where the
    # reference printed a number and a reason that could be false.
    old_block = (
        "**Constats que le code n'a pas su situer dans le texte.** 1 sophisme. "
        "Leur passage n'a pas été retrouvé mot pour mot : ils ne sont rangés sous "
        "aucun mouvement."
    ).encode()
    new_block = (
        "**Ce que nous relevons sans savoir dire à quel endroit du texte.**\n\n"
        "- Sophisme relevé — introuvable (confiance du détecteur : 0,9 — lecture "
        "ferme) :"
    ).encode()
    import copy

    reading = copy.deepcopy(sp)
    movements, _, _, unplaced = join(state, reading)
    rendered, skeleton, kinds, selected = fill_with_selection(
        reading, movements, unplaced, 100000
    )
    assert (rendered, skeleton, kinds) == fill(reading, movements, unplaced, 100000)
    assert ("fal", 0, 0) in selected
    assert "Une justification." in rendered
    # So does the opening (#4322): it says once, before the first objection,
    # what the lines of the map no longer say one by one.
    old_opening = "puis ce que l'analyse y relève.".encode()
    new_opening = (
        "puis ce que l'analyse y relève. Les objections sont celles de l'analyse, "
        "pas des faits établis ; ce que la suite donne comme su « par ailleurs » ne "
        "vient pas du texte. Aucune source n'a été consultée pour les unes ni pour "
        "l'autre."
    ).encode()
    for old, new in ((old_block, new_block), (old_opening, new_opening)):
        assert expected_map.count(old) == 1
        expected_map = expected_map.replace(old, new)
    forms = render_forms(report, state, sp)
    assert (
        forms["short"].encode("utf-8")
        == report[:start].encode() + expected_map + report[end:].encode()
    )
    assert (
        forms["long"].encode("utf-8")
        == report[:start].encode() + expected_map + report[start:].encode()
    )


def test_reference_edge_cases_are_observable():
    """A quotation right on its first letters only, a finding before the map."""
    prefix = "Une citation qui commence par une longue formule vérifiable "
    document = prefix + "avec une véritable fin. " + "Un second passage. " * 20
    quote = prefix + "avec une fin inventée."
    location = _locate(document, quote)
    assert location == 0
    assert quote not in document
    reading = {
        "mouvements": [
            {
                "start": 90,
                "debut": "second passage",
                "citation": quote,
                "quote_at": location,
                "role": "pilier",
            }
        ]
    }
    state = {
        "raw_text": document,
        "argument_provenance": {"early": {"offset": 0, "source_quote": "premier"}},
        "argument_quality_scores": {"early": {"overall": 0.7}},
        "identified_fallacies": {"f": {"target_argument_id": "early"}},
    }
    movements, lost, _, unplaced = join(state, reading)
    # The recorded position came from the first letters; it is checked again.
    assert movements[0]["quote_at"] is None
    # What precedes the first movement is placed under none.
    assert lost["fallacy"] == 1
    assert lost["quality"] == 1
    assert len(unplaced["fallacy"]) == 1
    assert movements[0]["units"] == []
    assert movements[0]["fallacies"] == []
    assert movements[0]["quality"] == []
    text, _, _ = fill(reading, movements, unplaced, 10000)
    assert quote not in text


def test_report_boundaries_require_headings_and_order():
    for heading in ("## Acte I — Mise en situation", "### Acte I"):
        report = (
            f"Préface\n{heading}\n### Comment avant\nActe.\n"
            "### Acte III\n### Comment décider\nFin.\n### Comment autre\n"
        )
        start, end = report_boundaries(report)
        assert report[start:].startswith(heading)
        assert report[end:].startswith("### Comment décider")
    for report in (
        "## Acte III\n### Comment se faire son avis\n",
        "Texte ## Acte I\n### Comment se faire son avis\n",
        "### Comment se faire son avis\n## Acte I\n",
        "## Acte I\nPas de conclusion structurée.\n",
    ):
        with pytest.raises(ValueError, match="ordered"):
            report_boundaries(report)


def test_actual_renderer_without_conclusion_marker_is_refused():
    state = {"raw_text": "Un texte synthétique distinct."}
    actual = render_spectacular_restitution(state).markdown
    assert "### Acte I" not in actual
    with pytest.raises(ValueError, match="reference report"):
        report_boundaries(actual)
