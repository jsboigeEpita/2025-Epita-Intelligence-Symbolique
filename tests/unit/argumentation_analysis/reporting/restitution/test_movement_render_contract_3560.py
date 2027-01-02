"""#3560 — the render contract: a movement the act leaves aside is recorded.

The panel's tracer measured that every movement reaches the Act II prompt, and
between that prompt and the reader stands the writer's discretion alone: no
post-weave check verified that what the prompt carried was treated.

The act used to end with a count (« 3 mouvements remis au rédacteur, 1 traité
ici »), and the writer was asked to state one. Since #4322 the writer receives
the document only: no review item, no count to give, and the act prints none —
the reader has no writer to be told about. The measure stays:

* a stubbed writer that treats ONE movement of three leaves its text untouched,
  and the motif in ``degraded`` says how many are missing, in counts only;
* a prose that carries every movement files nothing (positive control: the
  contract never fires speculatively);
* the predicate reads a review item through a treated ATTACK movement's beat —
  TREATED when its unit's movement is treated, untreated on another movement's
  beat, and NOT treated through a non-attack movement's beat (« soutiens »
  names no single unit) — so the reading is not "any overlap";
* the prompt holds all three movement blocks: the witness starts from data that
  is provably present.

The document and its passages are made up: no corpus text, no source name.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

from argumentation_analysis.agents.core.reading.coverage_review import LENS_BY_CLASS
from argumentation_analysis.reporting.restitution.act2_narrative_plugin import (
    build_act2_evidence,
    build_act2_narrative,
    build_act2_prompt,
)

# --- a synthetic document and its units ---------------------------------------

OPENING = "Speaker_A ouvre le débat sur une thèse simple."
FILLER = " ".join(
    f"Phrase de contexte numéro {index} pour installer le débat."
    for index in range(1, 31)
)
QUOTE = "Trois chiffres sur quatre appuient la mesure, sans jamais la qualifier."
CLOSING = "Le document se referme sur une question ouverte."
DOCUMENT = f"{OPENING} {FILLER} {QUOTE} {CLOSING}"
QUOTE_OFFSET = DOCUMENT.index(QUOTE)

UNITS = {
    # Three arguments, three fallacy families: three movements.
    "arg_1": "Un cas unique est monté en règle pour justifier la mesure.",
    "arg_2": "Le camp rival est disqualifié par sa personne plutôt que par ses idées.",
    "arg_3": "Deux voies seulement sont offertes à l'auditoire du débat.",
}
FALLACIES = {
    "f_1": {
        "target_argument_id": "arg_1",
        "family": "Erreur de raisonnement",
        "type": "Généralisation hâtive",
        "justification": "Un cas unique ne fonde pas une règle générale.",
    },
    "f_2": {
        "target_argument_id": "arg_2",
        "family": "Influence",
        "type": "Appel à la peur",
        "justification": "Le rival est rejeté par l'effroi plutôt que discuté.",
    },
    "f_3": {
        "target_argument_id": "arg_3",
        "family": "Tricherie",
        "type": "Faux dilemme",
        "justification": "Deux options seulement sont offertes là où il y en a d'autres.",
    },
}

#: One review item, named on a passage NO extracted unit carries — the
#: block's own material (the issue's review-item kind, the severe one at
#: cycle 10). No retained fallacy: its only anchor is its quote.
_REVIEW_ITEM = {
    "unit_id": "",
    "quote": QUOTE,
    "offset": QUOTE_OFFSET,
    "class": "statistical",
    "lens": LENS_BY_CLASS["statistical"],
    "reason": "le manquer coûterait au lecteur sa décision",
    "conclusion": "cet argument conclut par lui-même que la mesure tient",
    "rank": 1,
    "routed": {
        "lens": LENS_BY_CLASS["statistical"],
        "status": "lens_not_wired",
        "reason": "synthetic",
    },
}
_COVERAGE_REVIEW = {
    "status": "ok",
    "items": [dict(_REVIEW_ITEM)],
    "examined": 1,
    "examined_by_class": {},
    "document_chars": len(DOCUMENT),
    "dropped": {},
    "reason": "",
    "basis": "coverage_review",
}

#: Coordinator finding (14/11): a review item whose quote is ENGLISH on a
#: FRENCH act — the 4-word run is language-bound and can never witness the
#: treatment. Its unit is ``arg_2``, so the movement's beat carries it
#: whenever the prose treats that movement.
EN_QUOTE = "The timber of this argument is the analogy it keeps carrying."
_BOUND_EN_ITEM = {
    "unit_id": "arg_2",
    "quote": EN_QUOTE,
    "offset": 0,
    "class": "persuasion",
    "lens": LENS_BY_CLASS["persuasion"],
    "reason": "le passage porte l'essentiel du cadrage",
    "conclusion": "cet argument conclut que la comparaison suffit",
    "rank": 1,
    "routed": {
        "lens": LENS_BY_CLASS["persuasion"],
        "status": "lens_not_wired",
        "reason": "synthetic",
    },
}

#: Treats the SECOND movement (arg_2's) and nothing else; the bound item's
#: English quote shares no 4-word run with it, and its French conclusion is
#: not quoted either — only the movement binding can make it TREATED.
_BEAT_TWO = (
    "### Le mouvement de la peur\n\n"
    "Un appel à la peur disqualifie le rival par sa personne plutôt que par "
    "ses idées ; le procédé ferme la discussion."
)

#: A fourth unit with no fallacy: with the per-argument sample recorded it
#: lands in the canonical NON-ATTACK movement « soutiens », whose beat states
#: a fact about a whole population and names no single unit.
_SUPPORT_UNIT = "Une réserve prudente accompagne la mesure sans la refuser."
_SUPPORT_ITEM = {
    "unit_id": "arg_4",
    "quote": EN_QUOTE,
    "offset": 0,
    "class": "statistical",
    "lens": LENS_BY_CLASS["statistical"],
    "reason": "le passage porte une réserve que le lecteur doit entendre",
    "conclusion": "cet argument conclut que la réserve tempère la mesure",
    "rank": 1,
    "routed": {
        "lens": LENS_BY_CLASS["statistical"],
        "status": "lens_not_wired",
        "reason": "synthetic",
    },
}

#: Treats the « soutiens » movement (its theme and its unit's description),
#: and nothing the item itself carries: the item's only witness would be the
#: binding — which must not count for a non-attack movement.
_SUPPORTS_BEAT = (
    "### Les soutiens qui tiennent\n\n"
    "Le texte rassemble des soutiens qui tiennent : la réserve prudente "
    "accompagne la mesure, et rien dans le fil ne la retire."
)


def _support_state() -> SimpleNamespace:
    state = _state()
    units = dict(UNITS, arg_4=_SUPPORT_UNIT)
    state.identified_arguments = units
    state.analysis_coverage = {"fallacy_per_argument": {"unit_ids": list(units)}}
    state.coverage_review = dict(_COVERAGE_REVIEW, items=[dict(_SUPPORT_ITEM)])
    return state


def _state() -> SimpleNamespace:
    return SimpleNamespace(
        raw_text=DOCUMENT,
        identified_arguments=dict(UNITS),
        identified_fallacies={k: dict(v) for k, v in FALLACIES.items()},
        argument_quality_scores={},
        counter_arguments=[],
        analysis_coverage={
            "fallacy_per_argument": {"unit_ids": list(UNITS)},
        },
        coverage_review=dict(_COVERAGE_REVIEW, items=[dict(_REVIEW_ITEM)]),
    )


def _llm(text: str):
    async def _call(_prompt: str) -> str:
        return text

    return _call


def _run(coro):
    return asyncio.get_event_loop().run_until_complete(coro)


# --- the stubbed writers -------------------------------------------------------

#: Treats ONE movement of three (names its finding), none of the review
#: items, states no count: the exact shape the issue's witness asks for.
_TREAT_ONE = (
    "### Le mouvement de la généralisation\n\n"
    "Le discours ouvre sur une généralisation hâtive : un cas isolé devient "
    "la règle du récit. Le procédé raccourcit le raisonnement et la lecture "
    "reste provisoire ; le récit suit ce fil d'abord."
)

#: Same prose, with a WRONG movement count (1 measured drop is 2).
_TREAT_ONE_WRONG_COUNT = (
    _TREAT_ONE + "\n\n(1 mouvement non traité sur 3 ; 1 constat de couverture non "
    "repris sur 1.)"
)

#: Same prose, with the EXACT counts: the writer counted, the contract
#: holds, nothing is appended.
_TREAT_ONE_COUNTED = (
    _TREAT_ONE + "\n\n(2 mouvements non traités sur 3 ; 1 constat de couverture non "
    "repris sur 1.)"
)

#: Carries everything: all three movements by their finding names, and the
#: review item by its passage.
_TREAT_ALL = (
    "### Le mouvement de la généralisation\n\n"
    "Le discours ouvre sur une généralisation hâtive : un cas isolé devient "
    "la règle du récit.\n\n"
    "### Le mouvement de la peur\n\n"
    "Un appel à la peur disqualifie le rival par sa personne plutôt que par "
    "ses idées.\n\n"
    "### Le mouvement du dilemme\n\n"
    "Un faux dilemme n'offre que deux chemins à l'auditoire.\n\n"
    "### Le battement de clôture\n\n"
    "La revue de couverture relève enfin que trois chiffres sur quatre "
    "appuient la mesure, sans jamais la qualifier."
)

#: Anchor words that must NEVER appear in a motif — it carries counts only
#: (#3249): the motif is a closed producer vocabulary.
_ANCHOR_WORDS = (
    "généralisation",
    "hâtive",
    "peur",
    "dilemme",
    "chiffres sur quatre",
)


# --- the issue's positive control: the data is provably present ---------------


def test_the_prompt_holds_the_three_movements_and_asks_for_no_count():
    """The witness starts from data the prompt provably carries. A review item
    stays with the pipeline, and so does the count (#4322)."""
    prompt = build_act2_prompt(build_act2_evidence(_state()))
    assert prompt.count("MOUVEMENT «") == 3
    for family in ("Erreur de raisonnement", "Influence", "Tricherie"):
        assert f"MOUVEMENT « {family} »" in prompt
    for absent in (QUOTE, "non traité", "non repris", "constats de couverture"):
        assert absent not in prompt, absent


# --- ask 1: a movement left aside is recorded ---------------------------------


def test_an_act_that_treats_one_movement_keeps_the_writers_text():
    """Two movements of three are missing: the act says nothing of it, the
    reader has no writer to be told about."""
    result = _run(build_act2_narrative(_state(), llm_callable=_llm(_TREAT_ONE)))

    assert result.status == "woven"
    assert result.narrative == _TREAT_ONE


def test_the_missing_movements_are_recorded_in_counts_only():
    """The drop is filed in ``degraded``: how many, of how many, and never a
    word of the act."""
    result = _run(build_act2_narrative(_state(), llm_callable=_llm(_TREAT_ONE)))

    assert "act2_render_contract" in result.degraded
    motif = result.degraded["act2_render_contract"]
    assert "2 mouvements absents du récit sur 3 remis" in motif
    for anchor in _ANCHOR_WORDS:
        assert anchor not in motif, f"the motif quotes the act: {anchor!r}"


# --- ask 2: the reading of the review's items ----------------------------------


def test_an_item_no_beat_carries_reads_untreated_and_unproven():
    """Coordinator finding (14/11), ask 2: the item channel is measured, and its
    measure is not proven. No count of it is told to anybody."""
    from argumentation_analysis.reporting.restitution.movement_render_contract import (
        read_render_contract,
    )

    reading = read_render_contract(_TREAT_ONE, build_act2_evidence(_state()), _state())
    assert reading.items_total == 1
    assert reading.items_treated == 0
    assert reading.items_measured is False

    result = _run(build_act2_narrative(_state(), llm_callable=_llm(_TREAT_ONE)))
    assert "constat de couverture" not in result.degraded["act2_render_contract"]


def test_a_bound_item_reads_treated_through_its_movements_beat():
    """Coordinator finding (14/11), ask 1: the quote is English, the act
    French — the 4-word run is language-bound and cannot witness the
    treatment. The item's unit (``arg_2``) is carried by a movement the prose
    treats, so that beat is the item's home (#3505): the item is TREATED.
    Red on the head before the predicate read the binding."""
    from argumentation_analysis.reporting.restitution.movement_render_contract import (
        read_render_contract,
    )

    state = _state()
    state.coverage_review = dict(_COVERAGE_REVIEW, items=[dict(_BOUND_EN_ITEM)])
    evidence = build_act2_evidence(state)

    reading = read_render_contract(_BEAT_TWO, evidence, state)
    assert reading.items_total == 1
    assert reading.items_treated == 1
    assert reading.items_untreated == 0

    # Not "any overlap": the SAME item on another movement's beat stays
    # untreated — the witness is the binding, not prose in general.
    control = read_render_contract(_TREAT_ONE, evidence, state)
    assert control.items_treated == 0


def test_an_item_in_a_non_attack_movement_is_not_treated_by_binding():
    """Coordinator ask (14/11, third round): a non-attack movement's beat
    states a fact about a whole population (« soutiens », « non examinés » —
    each carrying more units than any attack movement) and names no single
    unit; its binding cannot witness an item. Red on ``30c3ce2b5``, where
    the binding ignored the theme."""
    from argumentation_analysis.reporting.restitution.movement_render_contract import (
        read_render_contract,
    )

    state = _support_state()
    reading = read_render_contract(_SUPPORTS_BEAT, build_act2_evidence(state), state)

    assert reading.movements_treated == 1, "the non-attack movement is treated"
    assert reading.items_total == 1
    assert reading.items_treated == 0, "the non-attack binding is not a witness"


# --- the positive control: the contract never fires speculatively --------------


def test_a_prose_that_carries_everything_files_nothing():
    result = _run(build_act2_narrative(_state(), llm_callable=_llm(_TREAT_ALL)))

    assert result.status == "woven"
    assert result.narrative == _TREAT_ALL
    assert "act2_render_contract" not in result.degraded


# --- the verdict object, on the measure itself --------------------------------


def test_the_verdict_reddens_on_a_missing_count_and_passes_on_an_exact_one():
    """The deterministic check in isolation — the instrument the motif and
    the count line are computed from."""
    from argumentation_analysis.reporting.restitution.movement_render_contract import (
        check_render_contract,
        read_render_contract,
    )

    evidence = build_act2_evidence(_state())
    state = _state()

    missing = read_render_contract(_TREAT_ONE, evidence, state)
    assert missing.movements_total == 3
    assert missing.movements_treated == 1
    assert missing.movements_untreated == 2
    assert missing.items_total == 1
    assert missing.items_untreated == 1
    assert missing.stated_movement_drops is None
    assert check_render_contract(missing).band == "FAIL"

    wrong = read_render_contract(_TREAT_ONE_WRONG_COUNT, evidence, state)
    assert wrong.stated_movement_drops == 1
    assert check_render_contract(wrong).band == "FAIL"

    counted = read_render_contract(_TREAT_ONE_COUNTED, evidence, state)
    assert counted.stated_movement_drops == 2
    assert counted.stated_item_drops == 1
    assert check_render_contract(counted).band == "PASS"

    complete = read_render_contract(_TREAT_ALL, evidence, state)
    assert complete.movements_untreated == 0
    assert complete.items_untreated == 0
    assert check_render_contract(complete).band == "PASS"


def test_a_movement_named_by_its_theme_alone_counts_as_treated():
    """The movement's title is thematic (the consigne asks for it): naming
    the family is treating the beat, even without the finding's leaf name."""
    from argumentation_analysis.reporting.restitution.movement_render_contract import (
        read_render_contract,
    )

    prose = (
        "Le mouvement d'influence marque le second temps du texte, et le "
        "mouvement de tricherie le troisième ; la généralisation hâtive "
        "ouvre le récit, et trois chiffres sur quatre appuient la mesure "
        "pour clore."
    )
    reading = read_render_contract(prose, build_act2_evidence(_state()), _state())
    assert reading.movements_untreated == 0
    assert reading.items_untreated == 0
