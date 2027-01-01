"""#3572 item 105 — a restatement is printed beside the span it restates.

Measured on c23a (nine states carrying an act, free reads): the Act III
evidence builder gave the writer a model restatement of a sentence a record
holds verbatim and never printed that sentence — 54 fallacy lines, 11 of
them restating a held span that appeared nowhere in a 37–65 k prompt. The
writer kept the restatement's reading.

Decision (R1265, State on #3572): fix the evidence, not the prompt's wording.
Wherever the builder prints a restatement of a sentence a record holds, it
prints that record's own span on the SAME line:

* a fallacy's ``justification`` beside its ``problematic_quote``;
* a claim's text beside its extract's ``source_quote``
  (``argument_provenance[uid]``);
* the first reading's one-line reading beside its quote — already joined by
  ``first_reading_note``, pinned here so the three sites stay told alike.

No record, no line: a unit whose record carries no span prints nothing, and
a document where no record carries one keeps its prompt free of the marker.
Invented texts only — no corpus sentence.
"""

from __future__ import annotations

from types import SimpleNamespace

from argumentation_analysis.reporting.restitution.cited_units import (
    CITED_UNIT_TEXT_CAP,
)
from argumentation_analysis.reporting.restitution.act3_conclusion_plugin import (
    build_act3_evidence,
    build_act3_prompt,
)

MARK = "passage cité : «"


def _state(**fields) -> SimpleNamespace:
    base = dict(
        identified_arguments={},
        identified_fallacies={},
        argument_quality_scores={},
        counter_arguments=[],
        dung_frameworks={},
        fol_analysis_results=[],
        propositional_analysis_results=[],
        modal_analysis_results=[],
        narrative_synthesis="",
        governance_decisions=[],
        debate_transcripts=[],
        raw_text="",
        argument_provenance={},
    )
    base.update(fields)
    return SimpleNamespace(**base)


JUSTIFICATION = "L'orateur conclut que la réserve est vide sans avoir cité de relevé."
QUOTE = "la réserve n'a pas été recomptée depuis l'hiver"


def _fallacy_state(quote: str = QUOTE) -> SimpleNamespace:
    record = {
        "type": "généralisation hâtive",
        "family": "induction",
        "justification": JUSTIFICATION,
        "target_argument_id": "arg_1",
        "move_author": "speaker",
        "confidence": 0.4,
    }
    if quote:
        record["problematic_quote"] = quote
    return _state(
        # #4284 — a span is cited when the document carries it.
        raw_text=f"Un propos inventé, tenu une fois : {quote}.",
        identified_arguments={"arg_1": "La réserve est vide, donc l'hiver a été doux."},
        identified_fallacies={"fallacy_1": record},
    )


def _claim_state(source_quote: str = QUOTE) -> SimpleNamespace:
    prov = {"offset": 0, "move_author": "speaker"}
    if source_quote:
        prov["source_quote"] = source_quote
    return _state(
        raw_text="Un propos inventé, tenu une fois.",
        identified_arguments={"arg_1": "L'hiver fut doux, dit-on, et la réserve vide."},
        argument_provenance={"arg_1": prov},
    )


def _lines(prompt: str):
    return prompt.splitlines()


class TestTheFallacyLineCarriesItsSpan:
    def test_evidence_carries_the_record_span(self):
        ev = build_act3_evidence(_fallacy_state())
        assert [wp.quote for wp in ev.weak_points] == [QUOTE]

    def test_line_holds_the_restatement_and_the_span_together(self):
        prompt = build_act3_prompt(build_act3_evidence(_fallacy_state()))
        hits = [ln for ln in _lines(prompt) if MARK in ln]
        assert len(hits) == 1
        line = hits[0]
        # The same physical line: the restatement travels with its span.
        assert JUSTIFICATION in line
        assert QUOTE in line

    def test_no_span_no_marker(self):
        prompt = build_act3_prompt(build_act3_evidence(_fallacy_state(quote="")))
        assert MARK not in prompt

    def test_the_span_is_capped(self):
        long_quote = "mot " * (CITED_UNIT_TEXT_CAP + 50)
        ev = build_act3_evidence(_fallacy_state(quote=long_quote))
        assert ev.weak_points[0].quote
        assert len(ev.weak_points[0].quote) < len(long_quote)


class TestTheClaimLineCarriesItsExtractSpan:
    def test_evidence_carries_the_provenance_span(self):
        ev = build_act3_evidence(_claim_state())
        assert ev.claim_source_quotes == {"arg_1": QUOTE}

    def test_line_holds_the_claim_and_the_span_together(self):
        prompt = build_act3_prompt(build_act3_evidence(_claim_state()))
        hits = [ln for ln in _lines(prompt) if MARK in ln]
        assert len(hits) == 1
        # The writer's prompt reads unit ids as letters (#3296): the claim's
        # own text is what must sit beside the span, not the opaque id.
        assert "L'hiver fut doux, dit-on, et la réserve vide." in hits[0]
        assert QUOTE in hits[0]

    def test_no_recorded_quote_no_marker(self):
        prompt = build_act3_prompt(build_act3_evidence(_claim_state(source_quote="")))
        assert MARK not in prompt

    def test_a_quote_outside_the_printed_claims_never_rides(self):
        """The map is keyed on the printed population: a unit the block's cap
        leaves out keeps no line for its span (and the cap says so)."""
        args = {f"arg_{i}": f"Revendication inventée numéro {i}." for i in range(1, 9)}
        prov = {
            f"arg_{i}": {"offset": 0, "move_author": "speaker", "source_quote": "span"}
            for i in range(1, 9)
        }
        ev = build_act3_evidence(
            _state(identified_arguments=args, argument_provenance=prov)
        )
        printed = {uid for uid, _ in ev.claim_excerpts}
        assert set(ev.claim_source_quotes) <= printed


class TestTheFirstReadingStaysJoined:
    """The third site was already joined by its own producer; this pins it so
    a later edit cannot unjoin it while the two others are told alike."""

    def test_move_line_holds_reading_and_quote(self):
        state = _state(
            raw_text="Le geste inventé ouvre le propos, puis le poursuit.",
            defining_moves={
                "status": "ok",
                "read_scope": {"whole_document": True},
                "moves": [
                    {
                        "slot": "thesis",
                        "kind": "thesis",
                        "reading": "Le propos s'ouvre sur un geste inventé.",
                        "quote": "Le geste inventé ouvre le propos",
                        "offset": 0,
                        "anchor": "",
                    }
                ],
            },
        )
        prompt = build_act3_prompt(build_act3_evidence(state))
        hits = [
            ln
            for ln in _lines(prompt)
            if "geste inventé" in ln and "« Le geste inventé ouvre le propos »" in ln
        ]
        assert len(hits) == 1
