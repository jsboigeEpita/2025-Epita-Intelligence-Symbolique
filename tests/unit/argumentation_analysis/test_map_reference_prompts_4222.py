"""Synthetic, offline witnesses for the measured map reading prompts."""

import json

import pytest

from argumentation_analysis.reporting.restitution.argument_map import (
    InvalidMap,
    _locate,
    produce_map,
    restore_map,
    map_record,
)
from argumentation_analysis.reporting.restitution.map_prompts import (
    DOCUMENT_PROMPT,
    WINDOW_PROMPT,
)


def test_normalized_first_match_and_prefix_fallback():
    doc = "Voici une phrase, avec une ponctuation variée et suffisamment longue. " * 2
    assert _locate(doc, "VOICI UNE PHRASE AVEC UNE PONCTUATION VARIÉE") == 0
    assert (
        _locate(
            doc,
            "Voici une phrase avec une ponctuation variée et suffisamment longue qui diffère ensuite",
        )
        == 0
    )
    assert _locate(doc, "trop court") is None
    assert _locate(doc, "une séquence absolument absente") is None


def test_french_reading_and_normalized_round_trip():
    chunks = [
        f"Mouvement numéro {i} : une phrase de départ distincte et complète. "
        + "texte " * 20
        for i in range(8)
    ]
    document = "".join(chunks)
    rows = [
        {
            "debut": f"MOUVEMENT NUMÉRO {i} une phrase de départ distincte et complète",
            "citation": f"Mouvement numéro {i} une phrase de départ distincte et complète",
            "fait": "Présente une idée.",
            "these": None,
            "raisons": [],
            "role": "recit",
            "sert": None,
            "non_dit": None,
            "repond_a": None,
        }
        for i in range(8)
    ]
    prompts = []

    def reader(prompt):
        prompts.append(prompt)
        return {
            "these_d_ensemble": "Une thèse.",
            "mouvements": rows,
            "ouverture": "Une ouverture.",
            "cloture": "Une clôture.",
        }

    result = produce_map(document, reader)
    assert prompts == [DOCUMENT_PROMPT.format(doc=document)]
    assert (result.opening, result.closing) == ("Une ouverture.", "Une clôture.")
    assert result.movements[0].start_quote == rows[0]["debut"]
    assert len(result.movements) == 8
    record = json.loads(json.dumps(map_record(result, document)))
    assert restore_map(document, record) == result


def test_window_prompt_uses_reference_bounds_and_french_fields():
    chunks = [
        f"Passage numéro {i} présente un argument distinct. " + "mot " * 20
        for i in range(4)
    ]
    document = "".join(chunks)
    prompts = []

    def row(i):
        return {
            "debut": f"Passage numéro {i} présente un argument distinct",
            "citation": f"Passage numéro {i} présente un argument distinct",
            "fait": "Présente.",
            "these": None,
            "raisons": [],
            "role": "recit",
        }

    def reader(prompt):
        prompts.append(prompt)
        if len(prompts) == 1:
            return {"these_d_ensemble": "Thèse.", "mouvements": [row(0)]}
        return {"mouvements": [row(i) for i in range(4)]}

    result = produce_map(document, reader)
    assert len(result.movements) == 4
    assert prompts[1] == WINDOW_PROMPT.format(win=document, these="Thèse.", lo=3, hi=8)


def test_invalid_frozen_report_is_refused_before_reader():
    from scripts.panel.map_replay_4222 import render_spectacular_map_forms

    calls = []
    with pytest.raises(ValueError, match="reference report"):
        render_spectacular_map_forms(
            {"raw_text": "synthetic text"},
            lambda prompt: calls.append(prompt),
            frozen_report="missing markers",
        )
    assert calls == []


def test_reference_reader_retains_missing_locations_and_retries_window():
    from argumentation_analysis.reporting.restitution.reference_reading import (
        read_reference,
    )

    doc = "Un passage avec une ouverture suffisamment longue. " * 3
    calls = []

    def reader(prompt):
        calls.append(prompt)
        if len(calls) == 1:
            return {
                "these_d_ensemble": "Thèse",
                "mouvements": [
                    {
                        "debut": "Un passage avec une ouverture suffisamment longue",
                        "citation": "citation absente mais suffisamment longue",
                        "fait": "Présente.",
                        "raisons": [],
                    },
                    {
                        "debut": "un début introuvable absolument",
                        "citation": "autre citation introuvable",
                        "fait": "Conclut.",
                        "raisons": [],
                    },
                ],
            }
        return {"mouvements": []}

    reading = read_reference(doc, reader)
    assert len(calls) == 3
    assert len(reading["mouvements"]) == 2
    assert reading["mouvements"][0]["start"] == 0
    assert reading["mouvements"][0]["quote_at"] is None
    assert reading["mouvements"][1]["start"] is None
    assert reading["_meta"]["windows_read"] == 0
    assert reading["_meta"]["windows_failed"] == 1


def test_document_character_limit_is_inclusive_and_precedes_reader():
    from argumentation_analysis.reporting.restitution.map_prompts import (
        MAX_DOCUMENT_CHARS,
    )
    from argumentation_analysis.reporting.restitution.reference_reading import (
        read_reference,
    )

    calls = []
    assert MAX_DOCUMENT_CHARS == 250_000

    def reader(prompt):
        calls.append(prompt)
        return {
            "mouvements": [{"debut": "an opening that is absent", "citation": "absent"}]
        }

    for length in (56_000, 180_000):
        read_reference("a" * length, reader)
        assert "a" * length in calls[-1]
    calls.clear()
    read_reference("a" * MAX_DOCUMENT_CHARS, reader)
    assert len(calls) == 1 and "a" * MAX_DOCUMENT_CHARS in calls[0]
    with pytest.raises(ValueError, match="document exceeds"):
        read_reference("a" * (MAX_DOCUMENT_CHARS + 1), reader)
    assert len(calls) == 1
    with pytest.raises(ValueError, match="document exceeds"):
        produce_map("a" * (MAX_DOCUMENT_CHARS + 1), reader)
    assert len(calls) == 1


def test_prompt_limit_is_inclusive_and_applies_to_refinement():
    from argumentation_analysis.reporting.restitution.map_prompts import (
        MAX_PROMPT_CHARS,
    )
    from argumentation_analysis.reporting.restitution.reference_reading import (
        _read,
        read_reference,
    )

    calls = []
    assert MAX_PROMPT_CHARS == 260_000

    def reader(prompt):
        calls.append(prompt)
        return {"mouvements": [{"debut": "absent opening"}]}

    _read(reader, "p" * MAX_PROMPT_CHARS)
    with pytest.raises(ValueError, match="prompt exceeds"):
        _read(reader, "p" * (MAX_PROMPT_CHARS + 1))
    assert len(calls) == 1

    calls.clear()
    document = "Un passage avec une ouverture suffisamment longue. " * 5

    def long_thesis(prompt):
        calls.append(prompt)
        return {
            "these_d_ensemble": "x" * MAX_PROMPT_CHARS,
            "mouvements": [
                {"debut": "Un passage avec une ouverture suffisamment longue"}
            ],
        }

    with pytest.raises(ValueError, match="prompt exceeds"):
        read_reference(document, long_thesis)
    assert len(calls) == 1


def test_absent_normalized_anchor_rejected():
    with pytest.raises(InvalidMap):
        produce_map(
            "document synthétique sans correspondance",
            lambda _: {
                "these_d_ensemble": "Thèse",
                "mouvements": [{"debut": "introuvable ailleurs"}],
            },
        )
