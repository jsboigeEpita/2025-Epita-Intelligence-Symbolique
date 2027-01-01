"""#3544 — « N arguments rest on this passage » counts a sentence once.

Extraction records one sentence of a document as two units (a quoting one and
a splitter chunk that contains it); the lens then told the reader that two
arguments rested on the passage.

Invented text only: opaque ids and neutral French sentences.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any, Dict, List

from argumentation_analysis.agents.core.logic.bipolar_insight import (
    detect_multi_dependent_supports,
)
from argumentation_analysis.reporting.restitution import lens_convergence as lc
from argumentation_analysis.reporting.restitution.act3_conclusion_plugin import (
    build_act3_evidence,
)
from scripts.panel import credit_items

PASSAGE = "Le rapport d'inspection date d'un an et ne releve aucun defaut."
CLAIM = "Le pont n'a donc pas besoin de travaux cette annee."
OTHER_A = "Le budget de reparation peut financer la bibliotheque."
OTHER_B = "Les reserves de la commune sont saines."
DOC = " ".join(("Le conseil examine le budget du pont.", PASSAGE, CLAIM)) + "\n\n"
DOC += " ".join((OTHER_A, OTHER_B))

# unit id -> (recorded text, recorded quote or None)
UNITS = {
    "arg_1": (PASSAGE, PASSAGE),
    "arg_2": ("Le pont peut attendre.", CLAIM),
    # A splitter chunk: no quote, its text is the document's own, and it
    # contains the sentence arg_2 quotes.
    "arg_3": (f"{CLAIM}\n\n{OTHER_A}", None),
    "arg_4": (OTHER_B, OTHER_B),
    "arg_5": ("Une autre lecture du rapport.", PASSAGE),
    "arg_6": ("Rien ne presse pour ce pont selon le texte.", None),
    "arg_7": ("La commune peut depenser ailleurs sans risque.", None),
}


def _state(supported: List[str]) -> SimpleNamespace:
    """``arg_1`` recorded as supporting each of ``supported``."""
    labels = {unit: text for unit, (text, _) in UNITS.items()}
    provenance: Dict[str, Dict[str, Any]] = {
        unit: {"source_quote": quote} for unit, (_, quote) in UNITS.items() if quote
    }
    return SimpleNamespace(
        raw_text=DOC,
        identified_arguments=dict(labels),
        argument_provenance=provenance,
        argument_quality_scores={},
        counter_arguments=[],
        dung_frameworks=None,
        deanonymized=True,
        workflow_results=None,
        identified_fallacies={},
        identified_fallacies_families=None,
        strategic_read={"players": []},
        bipolar_results=[
            {
                "id": "b1",
                "arguments": list(labels),
                "supports": [["arg_1", target] for target in supported],
                "support_cycles": [],
                "argument_labels": labels,
            }
        ],
    )


def _statement(state: SimpleNamespace) -> str:
    """The statement and reader sentence of the act's bipolar finding."""
    findings = [
        finding
        for finding in build_act3_evidence(state).structured_findings
        if finding.capability == "bipolar_argumentation"
    ]
    assert len(findings) == 1
    return f"{findings[0].statement}\n{findings[0].reader_statement}"


def _signals(state: SimpleNamespace) -> List[str]:
    found = lc._bipolar_signals(state, set(UNITS))
    return [signal.detail for signal in found.get("arg_1", [])]


def test_one_sentence_recorded_twice_is_not_two_arguments() -> None:
    """The witness: two units, one sentence — no « several rest on it » in the
    act, the lens signals or the panel's credit item."""
    state = _state(["arg_2", "arg_3"])

    assert "s'appuient" not in _statement(state)
    assert _signals(state) == []
    assert credit_items._bipolar(vars(state)) == credit_items.CONSISTENT_ONLY


def test_the_printed_number_counts_the_sentence_once() -> None:
    state = _state(["arg_2", "arg_3", "arg_4"])
    statement = _statement(state)

    assert "au moins un argument parmi" in statement
    assert "au moins un autre argument sur le passage qui dit" in statement
    assert "2 arguments" not in statement
    assert _signals(state) == ["un passage sur lequel le texte s'appuie"]
    assert credit_items._bipolar(vars(state)) == credit_items.DISCRIMINATES


def test_a_unit_quoting_the_passage_itself_is_not_resting_on_it() -> None:
    state = _state(["arg_4", "arg_5"])

    assert "s'appuient" not in _statement(state)
    assert _signals(state) == []


def test_units_with_no_recorded_words_are_still_counted() -> None:
    """Two paraphrases take no words from the document: nothing shows that one
    repeats the other, so both count."""
    state = _state(["arg_6", "arg_7"])

    assert "arg_6" not in lc.unit_passages(state)
    assert "au moins un argument parmi" in _statement(state)
    assert (
        len(
            detect_multi_dependent_supports(
                state.bipolar_results[0]["supports"], lc.unit_passages(state)
            )[0]["dependents"]
        )
        == 2
    )


class TestDetector:
    SUPPORTS = [["a", "short"], ["a", "other"], ["a", "chunk"]]
    PASSAGES = {
        "a": "le rapport ne releve aucun defaut cette annee",
        "short": "le pont peut donc attendre un an",
        "other": "la bibliotheque sera financee par le budget",
        "chunk": (
            "le pont peut donc attendre un an et "
            "la bibliotheque sera financee par le budget"
        ),
    }

    def test_a_chunk_holding_two_counted_sentences_adds_none(self) -> None:
        assert detect_multi_dependent_supports(self.SUPPORTS, self.PASSAGES) == [
            {"node": "a", "dependents": ["other", "short"]}
        ]

    def test_without_passages_every_unit_counts(self) -> None:
        assert detect_multi_dependent_supports(self.SUPPORTS) == [
            {"node": "a", "dependents": ["chunk", "other", "short"]}
        ]

    def test_a_dependent_that_quotes_the_node_and_goes_on_is_kept(self) -> None:
        passages = {
            "a": "le rapport ne releve aucun defaut",
            "b": "le rapport ne releve aucun defaut donc le pont attend",
            "c": "la commune a des reserves saines cette annee",
        }

        assert detect_multi_dependent_supports([["a", "b"], ["a", "c"]], passages) == [
            {"node": "a", "dependents": ["b", "c"]}
        ]

    def test_a_few_shared_words_do_not_make_one_sentence(self) -> None:
        passages = {
            "b": "le pont attend",
            "c": "le pont attend une inspection complete",
        }

        assert detect_multi_dependent_supports([["a", "b"], ["a", "c"]], passages) == [
            {"node": "a", "dependents": ["b", "c"]}
        ]
