"""#3505 part 2: a fallacy the coverage walk retained reaches the writer as a fallacy.

The review's labels once rode at the tail of a long sentence about the review
and were never named in the prose, while the deep detections were, through
their own « Procédé : » lines. Each retained fallacy got its own line on its
argument: same label producer (``fallacy_taxonomy_label``), same standing rule
(``detector_confidence_note``), and its explanation. #4322 took out of that
line the name of the step that found it, and out of the prompt the sentence
about the review: the writer reads one kind of fallacy line.

Witnesses:

* (a) an argument with a deep detection of family A and a coverage-retained
  fallacy of family B carries one « Procédé : » line for each;
* (b) an item with no retained fallacy adds no line;
* (c) an empty review leaves the prompt byte-identical (the #3492 control,
  kept);
* a fallacy on a passage no argument carries stays in the record.

The document and its passages are made up: no corpus text, no source name.
"""

from __future__ import annotations

from types import SimpleNamespace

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
PASSAGE = "Ce retournement du chiffre vise l'émotion, jamais la mesure."
UNANCHORED = "Un passage qu'aucune unité extraite ne porte dans son span."
CLOSING = "Le document se referme sur une question ouverte."
DOCUMENT = f"{OPENING} {FILLER} {PASSAGE} {UNANCHORED} {CLOSING}"

PASSAGE_OFFSET = DOCUMENT.index(PASSAGE)
UNANCHORED_OFFSET = DOCUMENT.index(UNANCHORED)

UNITS = {
    "arg_1": "Une unité qui reformule la thèse en ses propres mots.",
    "arg_2": "Une unité qui reformule l'appui retourné en ses propres mots.",
}
PROVENANCE = {
    "arg_1": {"producer": "llm_extract", "offset": DOCUMENT.index(OPENING)},
    "arg_2": {"producer": "llm_extract", "offset": PASSAGE_OFFSET},
}

FALLACY_SAMPLE = {"fallacy_per_argument": {"unit_ids": ["arg_1", "arg_2"]}}

#: A deep detection of family A on arg_2 — the shape the state writer persists.
DEEP_TYPE = "Attaque indirecte"
DEEP_FAMILY = "Pertinence"
DEEP_FALLACIES = {
    "fall_1": {
        "target_argument_id": "arg_2",
        "type": DEEP_TYPE,
        "family": DEEP_FAMILY,
        "justification": "la phase profonde fonde sa lecture sur ce détour",
        "confidence": 0.8,
    }
}

#: A fallacy the coverage walk retained on the same argument — family B, the
#: ``IdentifiedFallacy`` dict the descent returns under ``finding.fallacies``.
WALK_TYPE = "Appel à la peur"
WALK_FAMILY = "Émotionnel"
WALK_EXPLANATION = "la marche retient ce que le chiffre doit à l'inquiétude"


def walk_fallacy() -> dict:
    return {
        "fallacy_type": WALK_TYPE,
        "family": WALK_FAMILY,
        "taxonomy_path": "",
        "confidence": 0.6,
        "explanation": WALK_EXPLANATION,
        "move_author": "speaker",
        "problematic_quote": PASSAGE[:60],
    }


def coverage_item(
    *,
    quote: str,
    offset: int,
    kind: str = "persuasion",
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
        or {
            "lens": lens,
            "status": "answered",
            "finding": {"status": "answered", "fallacies": [walk_fallacy()]},
        },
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


def make_state(
    coverage_review: dict | None = None,
    identified_fallacies: dict | None = None,
) -> SimpleNamespace:
    state = SimpleNamespace(
        raw_text=DOCUMENT,
        identified_arguments=dict(UNITS),
        argument_provenance={k: dict(v) for k, v in PROVENANCE.items()},
        analysis_coverage={k: dict(v) for k, v in FALLACY_SAMPLE.items()},
        identified_fallacies=dict(identified_fallacies or {}),
        argument_quality_scores={},
        counter_arguments=[],
    )
    if coverage_review is not None:
        state.coverage_review = coverage_review
    return state


def movement_block_of(prompt: str, unit_text: str) -> str:
    """The movement block whose bullets carry the unit's text.

    #3296 relabels every ``arg_N`` to a Greek letter before the prompt leaves
    ``build_act2_prompt``, so ids cannot be searched; the unit's own text
    appears in exactly one movement block.
    """
    for block in prompt.split("\n\n"):
        if unit_text in block:
            return block
    return ""


#: The attribution the record's line carries; the writer receives « Procédé : ».
ATTRIBUTION = "Procédé relevé par la revue de couverture : "
WALK_LINE = f"Procédé : « {WALK_TYPE} » (famille {WALK_FAMILY})"


# --- witness (a): the review's fallacy reaches the procédé channel ----------


def test_a_walk_fallacy_gets_its_own_procede_line():
    """Deep A keeps its line; the review's B gets one beside it."""
    bound = coverage_item(quote=PASSAGE, offset=PASSAGE_OFFSET, unit_id="arg_2")
    state = make_state(record(bound), identified_fallacies=DEEP_FALLACIES)

    prompt = build_act2_prompt(build_act2_evidence(state))
    block = movement_block_of(prompt, UNITS["arg_2"])

    assert block.count("Procédé : ") == 2
    assert f"Procédé : « {DEEP_TYPE} »" in block
    # The review's fallacy: its OWN line, the label the writer names for deep
    # detections, the standing rule, the explanation.
    assert WALK_LINE in block
    assert "confiance du détecteur" in block
    assert WALK_EXPLANATION in block
    # The writer is not told which of our steps found it, and reads it once.
    assert ATTRIBUTION not in prompt
    assert "Examen de couverture" not in prompt
    assert prompt.count(f"« {WALK_TYPE} »") == 1


# --- witness (b): no retained fallacy, no procédé line ----------------------


def test_an_item_without_retained_fallacies_adds_no_procede_line():
    """The channel carries findings, not passages: nothing retained, no line."""
    routed = {
        "lens": "fallacy_descent",
        "status": "answered",
        "finding": {"status": "answered", "fallacies": []},
    }
    bound = coverage_item(
        quote=PASSAGE, offset=PASSAGE_OFFSET, unit_id="arg_2", routed=routed
    )

    prompt = build_act2_prompt(build_act2_evidence(make_state(record(bound))))

    assert prompt == build_act2_prompt(build_act2_evidence(make_state()))


# --- witness (c): an empty review stays byte-identical ----------------------


def test_an_empty_review_leaves_the_prompt_byte_identical():
    """The #3492 control, kept: nothing named, nothing added anywhere."""
    with_empty_review = make_state(record())
    without_record = make_state()

    prompt_empty = build_act2_prompt(build_act2_evidence(with_empty_review))
    prompt_bare = build_act2_prompt(build_act2_evidence(without_record))

    assert prompt_empty == prompt_bare
    assert ATTRIBUTION not in prompt_empty


# --- a fallacy on a passage no argument carries ------------------------------


def test_a_fallacy_no_argument_carries_stays_in_the_record():
    """The review's block keeps the label; the writer has no unit to tell it on."""
    routed = {
        "lens": "fallacy_descent",
        "status": "answered",
        "finding": {"status": "answered", "fallacies": [walk_fallacy()]},
    }
    orphan = coverage_item(
        quote=UNANCHORED, offset=UNANCHORED_OFFSET, unit_id="", rank=2, routed=routed
    )
    evidence = build_act2_evidence(make_state(record(orphan)))

    assert f"« {WALK_TYPE} »" in evidence.coverage_review
    assert WALK_TYPE not in build_act2_prompt(evidence)
