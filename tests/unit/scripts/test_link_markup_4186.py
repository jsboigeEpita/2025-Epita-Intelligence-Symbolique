"""Synthetic guards: link markup never reaches the analysed text (#4186)."""

import pytest

from scripts.dataset import run_zeroshot_arm
from scripts.dataset.judge_panel import document_texts_from_definitions
from scripts.dataset.run_corpus_batch import expand_corpus

_URL = "https://example.invalid/transcript-editor/shared/abc\\_def?ts=2.25"
_STAMP = f"(\\[00:02\\]({_URL}))"


def _definitions(text):
    return [{"source_name": "synthetic", "extracts": [{"extract_text": text}]}]


def _analysed(monkeypatch, text):
    monkeypatch.setenv("OPAQUE_ID_SALT", "synthetic-4186")
    docs, _, _ = expand_corpus(_definitions(text))
    return docs[0]


@pytest.mark.parametrize(
    "source, analysed",
    [
        (
            f"Le débat ouvre. {_STAMP} Nous commençons.",
            "Le débat ouvre. Nous commençons.",
        ),
        (f"{_STAMP} Bonjour à toutes et à tous.", "Bonjour à toutes et à tous."),
        (f"Première phrase.\n{_STAMP} Deuxième.", "Première phrase.\nDeuxième."),
        (f"Sans espace après.{_STAMP}\nSuite.", "Sans espace après.\nSuite."),
        (f"Fin. [1:02:03]({_URL}) Merci.", "Fin. Merci."),
        (
            "Lire [le rapport](https://example.invalid/r_(2001)) avant le vote.",
            "Lire le rapport avant le vote.",
        ),
    ],
)
def test_link_markup_leaves_the_analysed_text(monkeypatch, source, analysed):
    doc = _analysed(monkeypatch, source)
    assert doc["full_text"] == analysed
    assert doc["link_markup_stripped"] == len(source) - len(analysed)


def test_every_reader_of_the_corpus_gets_the_same_text(monkeypatch):
    doc = _analysed(monkeypatch, f"Avant. {_STAMP} Après.")
    definitions = _definitions(f"Avant. {_STAMP} Après.")
    judged = document_texts_from_definitions(definitions, [doc["opaque_id"]])
    assert judged[doc["opaque_id"]] == "Avant. Après."
    assert run_zeroshot_arm.expand_corpus(definitions)[0][0]["full_text"] == (
        "Avant. Après."
    )


@pytest.mark.parametrize(
    "source",
    [
        "Texte ordinaire,  avec deux espaces (00:02) et une [note].\r\n",
        "Une adresse nue https://example.invalid/r reste, comme [00:02] seul.",
        "Un appel f[i](x) et une ![image](https://example.invalid/i.png).",
    ],
)
def test_a_text_without_a_link_is_unchanged(monkeypatch, source):
    doc = _analysed(monkeypatch, source)
    assert doc["full_text"] == source
    assert doc["link_markup_stripped"] == 0
