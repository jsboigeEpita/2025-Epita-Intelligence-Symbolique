"""Synthetic reference renderer witness; no corpus or model access."""

from pathlib import Path

import pytest

from argumentation_analysis.reporting.restitution.map_locations import _locate
from argumentation_analysis.reporting.restitution.pipeline_adapter import (
    render_spectacular_restitution,
)
from argumentation_analysis.reporting.restitution.reference_map import (
    fill,
    group_entry,
    join,
    render_forms,
    render_map,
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
    # One sentence departs from the reference, on purpose: a finding the code
    # does not place may have been found word for word (before the first
    # movement), so the reason it gives is the attribution, not the passage.
    old_reason = "Leur passage n'a pas été retrouvé mot pour mot".encode()
    new_reason = "Leur attribution à un mouvement n'a pas pu être établie".encode()
    assert expected_map.count(old_reason) == 1
    expected_map = expected_map.replace(old_reason, new_reason)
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


def test_a_quality_note_is_a_finding_and_a_full_quotation_is_printed():
    document = "Une citation entière, avec sa ponctuation, et une fin vérifiable."
    reading = {
        "mouvements": [
            {
                "start": 0,
                "debut": document,
                "citation": document,
                "quote_at": 0,
                "role": "pilier",
            }
        ]
    }
    state = {
        "raw_text": document,
        "argument_provenance": {"a": {"offset": 0, "source_quote": document}},
        "argument_quality_scores": {"a": {"overall": 0.7}},
    }
    movements, lost, _, unplaced = join(state, reading)
    assert movements[0]["quality"] == [("a", 0.7)]
    assert lost["quality"] == 0
    text, _, _ = fill(reading, movements, unplaced, 10000)
    assert document in text
    assert "Note de qualité" in text
    assert "aucun constat" not in text
    assert "rien relevé" not in text


def _one_movement(document):
    return {
        "mouvements": [
            {
                "start": 0,
                "debut": document,
                "role": "pilier",
                "these": "Une idée à faire admettre.",
            }
        ]
    }


def test_a_quality_note_takes_no_room_from_what_a_movement_says():
    """Under a tight budget, a movement with an objection and a quality note
    prints what it printed without the note."""
    document = "Une phrase qui porte un mouvement, puis une autre qui la suit."
    state = {
        "raw_text": document,
        "argument_provenance": {"a": {"offset": 0, "source_quote": document}},
        "counter_arguments": [
            {
                "target_arg_id": "a",
                "counter_content": "Une objection.",
                "validation": {"is_valid_attack": True},
                "score": 0.8,
            }
        ],
    }
    reading = _one_movement(document)
    movements, _, _, unplaced = join(state, reading)
    without, _, _ = fill(reading, movements, unplaced, 10000)
    assert "Ce qu'il veut faire admettre : Une idée à faire admettre." in without
    state["argument_quality_scores"] = {"a": {"overall": 0.7}}
    reading = _one_movement(document)
    movements, _, _, unplaced = join(state, reading)
    assert movements[0]["quality"] and movements[0]["counters"]
    text, _, _ = fill(reading, movements, unplaced, len(without))
    assert "évaluation de qualité" not in text
    assert text == without


def test_a_quality_note_alone_is_still_counted():
    movement = {
        "role": "recit",
        "debut": "Un récit.",
        "units": ["a"],
        "examined": 1,
        "fallacies": [],
        "counters": [],
        "review": [],
        "quality": [("a", 0.7)],
    }
    other = {**movement, "quality": [], "counters": [{"validation": {}}]}
    alone = group_entry([movement, {**movement, "quality": []}], 0, 1)
    beside = group_entry([movement, other], 0, 1)
    assert "1 évaluation de qualité" in alone[2]
    assert "évaluation de qualité" not in beside[2]
    printed = render_map({}, [movement], set(), {"fallacy": [], "counter": []})
    assert "1 évaluation de qualité" in printed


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
