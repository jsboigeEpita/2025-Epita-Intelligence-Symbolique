"""Synthetic reference renderer witness; no corpus or model access."""

import hashlib
import json
from pathlib import Path

from argumentation_analysis.reporting.restitution.argument_map import (
    ArgumentMap,
    Movement,
    map_record,
)
from argumentation_analysis.reporting.restitution.pipeline_adapter import (
    render_frozen_reference_forms,
    render_serialized_map_forms,
)
from argumentation_analysis.reporting.restitution.reference_map import render_forms


def test_frozen_measured_map_and_two_assembled_forms(monkeypatch):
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
        + "\n### Comment se faire son avis\nConclusion.\n"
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
    old_reason = "Leur passage n'a pas été retrouvé mot pour mot".encode()
    new_reason = "Leur attribution à un mouvement n'a pas pu être établie".encode()
    assert expected_map.count(old_reason) == 1
    corrected_map = expected_map.replace(old_reason, new_reason)
    forms = render_forms(report, state, sp)
    for name, suffix in (("short", report[end:]), ("long", report[start:])):
        rendered = forms[name].encode("utf-8")
        original = report[:start].encode() + expected_map + suffix.encode()
        assert rendered != original  # Preserve the reference, report the divergence.
        assert rendered == report[:start].encode() + corrected_map + suffix.encode()
    argument_map = ArgumentMap(
        thesis=sp["these_d_ensemble"],
        opening=sp["ouverture"],
        closing=sp["cloture"],
        document_length=len(doc),
        movements=tuple(
            Movement(
                start=starts[i],
                end=starts[i + 1] if i < 3 else len(doc),
                quote=row["citation"],
                action=row["fait"],
                claim=row["these"],
                reasons=tuple(row["raisons"]),
                role=row["role"],
                start_quote=row["debut"],
            )
            for i, row in enumerate(rows)
        ),
    )
    from types import SimpleNamespace
    from argumentation_analysis.reporting.restitution import pipeline_adapter as adapter

    monkeypatch.setattr(
        adapter,
        "render_spectacular_restitution",
        lambda snapshot, source_id=None: SimpleNamespace(markdown=report),
    )
    provenance = {
        "state_sha256": adapter._state_digest(state),
        "report_sha256": hashlib.sha256(report.encode("utf-8")).hexdigest(),
        "source_id": None,
    }
    state["argument_map_4203"] = dict(map_record(argument_map, doc), **provenance)
    restored_forms = render_frozen_reference_forms(json.dumps(state), report)
    assert restored_forms == forms
    state["argument_map_4203"] = {
        **provenance,
        "document_sha256": hashlib.sha256(doc.encode("utf-8")).hexdigest(),
        "reading": sp,
        "reading_sha256": hashlib.sha256(
            json.dumps(
                sp, ensure_ascii=False, sort_keys=True, separators=(",", ":")
            ).encode("utf-8")
        ).hexdigest(),
    }
    serialized = json.dumps(state)
    assert render_frozen_reference_forms(serialized, report) == forms
    reports = render_serialized_map_forms(serialized, frozen_report=report)
    assert {name: result.markdown for name, result in reports.items()} == forms


def test_reference_edge_cases_are_observable():
    from argumentation_analysis.reporting.restitution.argument_map import _locate
    from argumentation_analysis.reporting.restitution.reference_map import join, fill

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
    assert lost["fallacy"] == 1
    assert len(unplaced["fallacy"]) == 1
    assert movements[0]["fallacies"] == []
    assert movements[0]["units"] == []
    assert movements[0]["quality"] == []
    assert lost["quality"] == 1
    text, _, _ = fill(reading, movements, unplaced, 10000)
    assert quote not in text


def test_quality_only_is_a_finding_and_full_quote_is_kept():
    from argumentation_analysis.reporting.restitution.reference_map import join, fill

    doc = "Une citation intégrale avec une ponctuation vérifiable et une fin."
    reading = {
        "mouvements": [
            {"start": 0, "debut": doc, "citation": doc, "quote_at": 0, "role": "pilier"}
        ]
    }
    state = {
        "raw_text": doc,
        "argument_provenance": {"a": {"offset": 0, "source_quote": doc}},
        "argument_quality_scores": {"a": {"overall": 0.7}},
    }
    movements, lost, _, unplaced = join(state, reading)
    assert lost["quality"] == 0
    text, _, _ = fill(reading, movements, unplaced, 10000)
    assert doc in text
    assert "aucun constat" not in text
    assert "rien relevé" not in text
    assert "Note de qualité" in text


def test_provenance_refuses_foreign_report_and_mutated_snapshot(monkeypatch):
    from types import SimpleNamespace
    import pytest
    from argumentation_analysis.reporting.restitution import pipeline_adapter as adapter

    def render(snapshot, source_id=None):
        return SimpleNamespace(
            markdown=(
                f"### Acte I\n{snapshot['raw_text']}\n"
                "### Comment se faire son avis\nConclusion."
            )
        )

    monkeypatch.setattr(adapter, "render_spectacular_restitution", render)
    state = {"raw_text": "premier document synthétique"}
    other = {"raw_text": "autre document synthétique"}
    calls = []

    def reader(prompt):
        calls.append(prompt)
        return {"mouvements": [{"debut": "aucune ouverture localisable"}]}

    with pytest.raises(ValueError, match="does not match the state render"):
        adapter.build_serialized_map_state(
            state, reader, frozen_report=render(other).markdown
        )
    assert calls == []
    report = render(state).markdown
    serialized = adapter.build_serialized_map_state(state, reader, frozen_report=report)
    assert calls
    altered = json.loads(serialized)
    altered["raw_text"] = other["raw_text"]
    with pytest.raises(ValueError, match="state digest"):
        adapter.render_frozen_reference_forms(json.dumps(altered), report)
    altered["argument_map_4203"]["state_sha256"] = adapter._state_digest(other)
    with pytest.raises(ValueError, match="state render"):
        adapter.render_frozen_reference_forms(json.dumps(altered), report)
    with pytest.raises(ValueError, match="report.*digest"):
        adapter.render_frozen_reference_forms(serialized, render(other).markdown)


def test_report_boundaries_require_headings_and_order():
    import pytest
    from argumentation_analysis.reporting.restitution.reference_map import (
        report_boundaries,
    )

    for heading in ("## Acte I — Mise en situation", "### Acte I"):
        report = f"Préface\n{heading}\nActe.\n### Comment se faire son avis\nFin."
        start, end = report_boundaries(report)
        assert report[start:].startswith(heading)
        assert report[end:].startswith("### Comment se faire son avis")
    for report in (
        "## Acte III\n### Comment se faire son avis\n",
        "Texte ## Acte I\n### Comment se faire son avis\n",
        "### Comment se faire son avis\n## Acte I\n",
        "## Acte I\nPas de conclusion structurée.\n",
    ):
        with pytest.raises(ValueError, match="ordered"):
            report_boundaries(report)


def test_actual_renderer_without_conclusion_marker_is_refused():
    import pytest
    from argumentation_analysis.reporting.restitution import pipeline_adapter as adapter

    state = {"raw_text": "Un texte synthétique distinct."}
    actual = adapter.render_spectacular_restitution(state).markdown
    assert "### Acte I" not in actual
    calls = []
    with pytest.raises(ValueError, match="reference report"):
        adapter.build_serialized_map_state(
            state, lambda prompt: calls.append(prompt), frozen_report=actual
        )
    foreign = "### Acte I\nAutre texte.\n### Comment se faire son avis\nFin."
    with pytest.raises(ValueError, match="state render"):
        adapter.build_serialized_map_state(
            state, lambda prompt: calls.append(prompt), frozen_report=foreign
        )
    assert calls == []
