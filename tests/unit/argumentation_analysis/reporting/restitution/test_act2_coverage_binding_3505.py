"""#3505, #4322: what the coverage review leaves on the prompt of Act II.

The review's own sentences (the passage it named, its reason, the status of
the lens it asked) reported our instruments, and the act repeated them to the
reader. The writer no longer receives them: a review whose items kept no
fallacy leaves the prompt byte-identical, whatever the lens answered. What the
review finds IN the text still reaches the writer, as a fallacy of its unit
(``test_act2_coverage_procedes_3505``); the rest stays in the appendix.

The document and its passages are made up: no corpus text, no source name.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from argumentation_analysis.agents.core.reading.coverage_review import LENS_BY_CLASS
from argumentation_analysis.reporting.restitution.act2_narrative_plugin import (
    build_act2_evidence,
    build_act2_prompt,
)

# --- a synthetic document and its units -------------------------------------

OPENING = "Le texte ouvre sur une thèse simple."
FILLER = " ".join(
    f"Phrase de liaison numéro {index} sur le contexte du débat."
    for index in range(1, 61)
)
PASSAGE = "Trois taux sur quatre appuient la mesure, sans jamais la qualifier."
UNANCHORED = "Un passage qu'aucune unité extraite ne porte dans son span."
CLOSING = "Le document se referme sur une question ouverte."
DOCUMENT = f"{OPENING} {FILLER} {PASSAGE} {UNANCHORED} {CLOSING}"

PASSAGE_OFFSET = DOCUMENT.index(PASSAGE)
UNANCHORED_OFFSET = DOCUMENT.index(UNANCHORED)

#: The unit texts are PARAPHRASES of the passages, so a prompt-wide count of a
#: quote can only come from the coverage line that carries it.
UNITS = {
    "arg_1": "Une unité qui reformule la thèse en ses propres mots.",
    "arg_2": "Une unité qui reformule l'appui chiffré en ses propres mots.",
}
PROVENANCE = {
    "arg_1": {"producer": "llm_extract", "offset": DOCUMENT.index(OPENING)},
    "arg_2": {"producer": "llm_extract", "offset": PASSAGE_OFFSET},
}

#: arg_2 went through the fallacy walk (nothing retained) — its movement is
#: the soutiens one; its STATISTICAL question was never asked by any lens.
FALLACY_SAMPLE = {"fallacy_per_argument": {"unit_ids": ["arg_1", "arg_2"]}}


def coverage_item(
    *,
    quote: str,
    offset: int,
    kind: str = "statistical",
    unit_id: str = "",
    rank: int = 1,
    routed: dict | None = None,
) -> dict:
    """One review item in the shape ``to_state()`` persists."""
    lens = LENS_BY_CLASS[kind]
    return {
        "unit_id": unit_id,
        "quote": quote,
        "offset": offset,
        "class": kind,
        "lens": lens,
        "reason": "le manquer coûterait au lecteur sa décision",
        "conclusion": "cet argument conclut par lui-même que la mesure tient",
        "rank": rank,
        "routed": routed
        or {"lens": lens, "status": "lens_not_wired", "reason": "synthetic"},
    }


def record(*items: dict) -> dict:
    return {
        "status": "ok",
        "items": list(items),
        "examined": 2,
        "examined_by_class": {},
        "document_chars": len(DOCUMENT),
        "dropped": {},
        "reason": "",
        "basis": "coverage_review",
    }


def make_state(coverage_review: dict | None = None) -> SimpleNamespace:
    state = SimpleNamespace(
        raw_text=DOCUMENT,
        identified_arguments=dict(UNITS),
        argument_provenance={k: dict(v) for k, v in PROVENANCE.items()},
        analysis_coverage={k: dict(v) for k, v in FALLACY_SAMPLE.items()},
        identified_fallacies={},
        argument_quality_scores={},
        counter_arguments=[],
    )
    if coverage_review is not None:
        state.coverage_review = coverage_review
    return state


# --- witness (a): a non-empty review BINDS ----------------------------------


# --- the review leaves no sentence of its own on the prompt ------------------


def test_an_empty_review_leaves_the_prompt_byte_identical():
    """The same prompt a bare state renders."""
    with_empty_review = make_state(record())
    without_record = make_state()

    prompt_empty = build_act2_prompt(build_act2_evidence(with_empty_review))
    prompt_bare = build_act2_prompt(build_act2_evidence(without_record))

    assert prompt_empty == prompt_bare


_CONSISTENT = {
    "lens": "fol",
    "status": "answered",
    "finding": {
        "status": "answered",
        "verdict": "consistent_with_run_kb",
        "formula": "p => q",
        "shared_symbols": 3,
    },
}


@pytest.mark.parametrize(
    "items",
    [
        [dict(quote=PASSAGE, offset=PASSAGE_OFFSET, unit_id="arg_2")],
        [dict(quote=UNANCHORED, offset=UNANCHORED_OFFSET)],
        [dict(quote=PASSAGE, offset=PASSAGE_OFFSET, unit_id="arg_2", kind="modal")],
        [
            dict(
                quote=PASSAGE,
                offset=PASSAGE_OFFSET,
                unit_id="arg_2",
                kind="inferential",
                routed=_CONSISTENT,
            )
        ],
    ],
    ids=["lens-not-wired", "no-unit", "modal", "consistent"],
)
def test_a_review_without_a_fallacy_adds_nothing_to_the_prompt(items):
    """A named absence or a consistency verdict is a fact about our lenses."""
    state = make_state(record(*(coverage_item(**item) for item in items)))

    evidence = build_act2_evidence(state)
    assert evidence.coverage_review or any(
        argument.coverage_lines
        for movement in evidence.movements
        for argument in movement.arguments
    ), "the record itself still holds the review"
    assert build_act2_prompt(evidence) == build_act2_prompt(
        build_act2_evidence(make_state())
    )


# --- witness (c): the coverage walk's finding IS the movement ---------------


# --- what a bound line says stays what it is --------------------------------
