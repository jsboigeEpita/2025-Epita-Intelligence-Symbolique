"""#4423 — the « Spectacular » tab shows what the things say, never the
writers' marks.

The visit of the panel read the page and found the run's own words on it:
the writers' notations (``[quote: "…"]``, ``[quality=…]``, ``[taxonomy:…]``,
``[trace:…]``), the descent's trace (``| Reasoning path: …``), the opening
of a reading (``our reading of it [type]:``) and the labels the debate's
own prompt gave its units (``A1``, ``F1``, ``CA1``). Measured on the panel's
ten recorded states: 133 ``[quote:``, 80 ``[quality``, 91 ``Reasoning
path`` and 42 ``our reading of it`` reached the page, and 59 labels of the
debate were read as if they were the names of things.

The rule is the reader's, so it is applied where the answer leaves: one
seam, every text (#4350).

What is asserted here is what the page receives:

- none of the writers' marks travels — the trip-wire reads the WHOLE
  answer;
- a counter-argument's « Argument » is the statement alone, never the
  producer's cut echo;
- the debate's labels are shown by the units' words.

The state is built by the engine's own writers, on a synthetic document
that names nobody. No network, no paid call, no JVM.
"""

import json
from types import SimpleNamespace
from typing import Any, Dict, List

import pytest

from api.spectacular_service import spectacular_sections
from argumentation_analysis.reporting.restitution.cited_units import CUT_MARKER
from argumentation_analysis.core.shared_state import UnifiedAnalysisState
from argumentation_analysis.orchestration import state_writers

#: A synthetic document: a village and its reservoir. It names nobody.
DOCUMENT = (
    "Le conseil affirme que le nouveau réservoir suffira pendant dix ans. "
    "Les riverains répondent que l'étude ne compte pas les étés secs."
)

ARG_RESERVOIR = "Le nouveau réservoir suffira pendant dix ans."
QUOTE_RESERVOIR = "le nouveau réservoir suffira pendant dix ans"
ARG_ETUDE = "L'étude ne compte pas les étés secs."

#: What the quality phase stamps in front of the text it scored: the
#: label of the score, then the text.
QUALITY_LABEL = "[quality=62% des dimensions applicables]"

#: What the descent writes when it confirms a branch: the reason, then the
#: trace of the descent.
REASONING_PATH = " | Reasoning path: racine; autorite; citation"

#: The reading's opening: the analyst's own reading of the passage, with
#: the type it gives it.
READING_OPENING = "our reading of it [ad hominem]: "

#: The producer's echo of the argument it answers — long enough to be cut
#: by the writer, which stops at 200 characters.
LONG_ECHO = (
    "Le conseil affirme que le nouveau réservoir suffira pendant dix ans, "
    "ce qui suppose que la pluviométrie reste constante, ce qu'aucune étude "
    "publiée n'établit, et que les travaux prévus ont été financés, "
    "ce que le budget de la commune ne permet pas de vérifier aujourd'hui."
)

#: The labels the debate's prompt gave its units.
POINT = (
    "A1 asserts the reservoir will suffice; F1 answers it with the "
    "taxonomy and CA1 counters it."
)
REBUTTAL = "CA1 is the strongest of the three answers to A1."

#: The marks that must not travel.
MARKS = (
    "[quote:",
    "[quality",
    "[taxonomy:",
    "[trace:",
    "Reasoning path",
    "our reading of it",
)

#: The labels of the debate's prompt that must not travel either.
LABELS = ("A1", "F1", "CA1")


def _sections(state: Any) -> List[Dict[str, Any]]:
    return [section.model_dump() for section in spectacular_sections(state, [])]


def _answer(state: Any) -> str:
    """The whole answer, as the page receives it."""
    return json.dumps(_sections(state), ensure_ascii=False, default=str)


def _items(state: Any, key: str, field: str) -> List[Dict[str, Any]]:
    section = next(s for s in _sections(state) if s["key"] == key)
    found = next(f for f in section["fields"] if f["key"] == field)
    values = found["value"]
    assert isinstance(values, list)
    return values


@pytest.fixture
def run() -> SimpleNamespace:
    """A state whose writers leave their marks, as they do on a real run."""
    state = UnifiedAnalysisState(DOCUMENT)

    state_writers._write_fact_extraction_to_state(
        {
            "claims": [],
            "arguments": [
                {"text": ARG_RESERVOIR, "source_quote": QUOTE_RESERVOIR},
                {"text": ARG_ETUDE},
            ],
        },
        state,
        {},
    )
    reservoir, etude = list(state.identified_arguments)

    state_writers._write_hierarchical_fallacy_to_state(
        {
            "fallacies": [
                {
                    "type": "Argument d’autorité personnelle",
                    "family": "Insuffisance",
                    "explanation": (
                        "La promesse s'appuie sur le rang du locuteur." + REASONING_PATH
                    ),
                    "taxonomy_pk": "1.2.3",
                    "navigation_trace": ["racine", "autorite", "citation"],
                    "confidence": 0.6,
                    # The passage, as the document carries it.
                    "problematic_quote": QUOTE_RESERVOIR,
                    "target_argument_id": reservoir,
                }
            ]
        },
        state,
        {},
    )

    state_writers._write_counter_argument_to_state(
        {
            "llm_counter_arguments": [
                {
                    "counter_argument": "L'été dernier, le réservoir a manqué d'eau.",
                    "target_unit_id": etude,
                    # What the quality phase and the reading handed over.
                    "target_text": QUALITY_LABEL + ARG_ETUDE + READING_OPENING,
                    "strategy_used": "evidence-based rebuttal",
                    "evaluation": {"overall_score": 0.445},
                    "attacked_component": "inference",
                }
            ]
        },
        state,
        {},
    )

    # What the debate phase hands over: the units it selected, in order.
    state.record_analysis_coverage(
        "debate",
        2,
        2,
        2,
        2,
        unit_ids=[reservoir, etude],
    )

    state_writers._write_debate_to_state(
        {
            "llm_debate_assessment": {
                "key_exchanges": [
                    {"agent_a_point": POINT, "agent_b_rebuttal": REBUTTAL}
                ]
            },
            "winner": "Agent B",
        },
        state,
        {"input_data": DOCUMENT},
    )

    return SimpleNamespace(state=state, reservoir=reservoir, etude=etude)


class TestTheMarksDoNotTravel:
    """The trip-wire reads the WHOLE answer."""

    def test_no_writer_mark_reaches_the_page(self, run: SimpleNamespace) -> None:
        answer = _answer(run.state)
        for mark in MARKS:
            assert mark not in answer, f"{mark!r} reached the page"

    def test_the_writers_marks_are_in_the_state(self, run: SimpleNamespace) -> None:
        """The fixture is one that carries them — checked, not assumed."""
        stored = json.dumps(
            {
                "arguments": run.state.identified_arguments,
                "fallacies": run.state.identified_fallacies,
                "counters": run.state.counter_arguments,
                "debate": run.state.debate_transcripts,
            },
            ensure_ascii=False,
            default=str,
        )
        assert "[quote:" in stored
        assert "[quality" in stored
        assert "Reasoning path" in stored
        assert "our reading of it" in stored

    def test_the_fallacy_shows_its_reason_without_the_trace(
        self, run: SimpleNamespace
    ) -> None:
        item = _items(run.state, "sophismes", "sophismes")[0]
        assert item["Justification"].startswith("La promesse s'appuie")
        assert "Reasoning path" not in item["Justification"]

    def test_the_fallacy_shows_the_passage_without_the_notation(
        self, run: SimpleNamespace
    ) -> None:
        item = _items(run.state, "sophismes", "sophismes")[0]
        assert "[quote:" not in item["Passage"]
        assert QUOTE_RESERVOIR in item["Passage"]


class TestTheCounterArgumentsStatement:
    """A counter-argument's « Argument » is the statement alone."""

    def test_the_statement_is_shown_not_the_echo(self, run: SimpleNamespace) -> None:
        item = _items(run.state, "contre_arguments", "contre_arguments")[0]
        assert item["Argument"] == ARG_ETUDE

    def test_the_echo_was_longer_than_the_writers_cut(self) -> None:
        """The producer's copy was cut — the fixture is one that is."""
        assert len(LONG_ECHO) > 200

    def test_a_counter_without_a_known_unit_shows_a_cut_echo(
        self, run: SimpleNamespace
    ) -> None:
        """No unit the state holds: the page says the text stops there."""
        state_writers._write_counter_argument_to_state(
            {
                "llm_counter_arguments": [
                    {
                        "counter_argument": "Un contre-argument sans cible.",
                        "target_text": LONG_ECHO,
                        "strategy_used": "evidence-based rebuttal",
                        "evaluation": {"overall_score": 0.4},
                    }
                ]
            },
            run.state,
            {},
        )
        item = _items(run.state, "contre_arguments", "contre_arguments")[-1]
        assert "[quality" not in item["Argument"]
        assert CUT_MARKER in item["Argument"]


class TestTheDebatesLabels:
    """The labels of the debate's prompt are shown by the units' words."""

    def test_no_label_reaches_the_page(self, run: SimpleNamespace) -> None:
        answer = _answer(run.state)
        for label in LABELS:
            assert label not in answer

    def test_the_argument_is_shown_by_its_words(self, run: SimpleNamespace) -> None:
        item = _items(run.state, "debat", "débats")[0]
        point = item["Échanges"][0]["Point"]
        assert ARG_RESERVOIR in point

    def test_the_fallacy_is_shown_by_its_passage(self, run: SimpleNamespace) -> None:
        item = _items(run.state, "debat", "débats")[0]
        point = item["Échanges"][0]["Point"]
        assert QUOTE_RESERVOIR in point
