"""#4320 — the lines of the map speak of the document, not of our instruments.

On the nine argumentative texts of c29b, 174 of the 353 lines printed under the
movements told the reader about our instruments, and four of them said the
fallacy lens had found nothing on a passage where it had recorded a fallacy: the
map read ``finding.message``, that lens writes ``finding.fallacies``.
"""

import copy

from argumentation_analysis.reporting.restitution.reference_map import (
    candidates,
    fill,
    group_entry,
    join,
)

CLAIM = "La cantine gratuite réglera à elle seule les retards des élèves."
STORY = "L'an dernier, la cantine a ouvert un mois plus tôt que prévu."
CLOSE = "Il faut donc voter la cantine gratuite dès la prochaine séance."
KEY = "Personne dans la commune ne pense le contraire."

ABOUT_US = (
    "lentille",
    "aucun constat",
    "Non détaillés ici",
    "aucun examiné",
    "rien relevé",
    "Note de qualité",
    "consistent",
    "formule",
)


def _found(**extra):
    row = {
        "fallacy_type": "Appel à la popularité",
        "family": "Influence",
        "confidence": 0.7,
        "explanation": "L'accord de tous tient lieu de raison. | Reasoning path: a; b",
        "move_author": "speaker",
        "taxonomy_path": "2.1",
    }
    return {**row, **extra}


def _case(finding=None, status="answered", quote=KEY, lens="fallacy_descent"):
    document = f"{CLAIM} {KEY} {STORY} {CLOSE}"
    at = {x: document.index(x) for x in (CLAIM, KEY, STORY, CLOSE)}
    reading = {
        "mouvements": [
            {
                "start": at[CLAIM],
                "debut": CLAIM,
                "role": "these_centrale",
                "fait": "Pose la thèse.",
                "citation": CLAIM,
                "quote_at": at[CLAIM],
            },
            {
                "start": at[STORY],
                "debut": STORY,
                "role": "recit",
                "fait": "Raconte l'an dernier.",
                "citation": STORY,
                "quote_at": at[STORY],
            },
            {
                "start": at[CLOSE],
                "debut": CLOSE,
                "role": "exhortation",
                "fait": "Appelle au vote.",
                "citation": CLOSE,
                "quote_at": at[CLOSE],
            },
        ]
    }
    routed = {"lens": lens, "status": status}
    if finding is not None:
        routed["finding"] = finding
    state = {
        "raw_text": document,
        "argument_provenance": {
            "u1": {"offset": at[CLAIM], "source_quote": CLAIM},
            "u2": {"offset": at[STORY], "source_quote": STORY},
            "u3": {"offset": at[CLOSE], "source_quote": CLOSE},
        },
        "analysis_coverage": {"fallacy_per_argument": {"unit_ids": ["u1", "u2"]}},
        "counter_arguments": [
            {
                "target_arg_id": "u3",
                "counter_content": "La prochaine séance ne laisse pas chiffrer la cantine.",
            }
        ],
        "argument_quality_scores": {"u1": {"overall": 2.5}},
        "coverage_review": {
            "items": [
                {
                    "offset": at[KEY],
                    "quote": quote,
                    "class": "persuasion",
                    "lens": lens,
                    "reason": "L'unanimité est affirmée, jamais montrée.",
                    "routed": routed,
                }
            ]
        },
    }
    return state, reading


def _text(state, reading, budget=100000):
    reading = copy.deepcopy(reading)
    movements, _, _, unplaced = join(state, reading)
    return fill(reading, movements, unplaced, budget)[0]


def test_a_fallacy_found_by_the_coverage_review_is_printed_like_the_others():
    text = _text(*_case({"status": "answered", "fallacies": [_found()]}))
    assert "- Sophisme relevé — Appel à la popularité (famille Influence ;" in text
    assert "L'accord de tous tient lieu de raison." in text
    assert "Reasoning path" not in text
    assert "aucun constat" not in text


def test_a_fallacy_already_recorded_on_the_movement_is_printed_once():
    state, reading = _case({"status": "answered", "fallacies": [_found()]})
    state["identified_fallacies"] = {
        "f1": {
            "target_argument_id": "u1",
            "type": "appel à la popularité",
            "family": "Influence",
            "confidence": 0.8,
            "justification": "Tous seraient d'accord.",
        }
    }
    text = _text(state, reading)
    assert text.lower().count("appel à la popularité") == 1


def test_no_line_under_a_movement_speaks_of_our_instruments():
    for finding, status in (
        (None, "lens_no_finding"),
        ({"status": "lens_no_finding", "untranslatable": True}, "lens_no_finding"),
        ({"status": "answered", "fallacies": []}, "answered"),
        (
            {
                "verdict": "consistent_with_run_kb",
                "message": "FOL consistency check (EProver): consistent",
                "formula": "Votes(commune)",
            },
            "answered",
        ),
    ):
        text = _text(*_case(finding, status))
        body, end = text.split("**Ce que cette carte ne dit pas.**")
        for words in ABOUT_US:
            assert words not in body, (words, status)
        assert f"« {KEY} » — L'unanimité est affirmée, jamais montrée." in body
        assert "3 mouvements" in end


def test_a_passage_that_contradicts_the_record_is_said_in_plain_words():
    text = _text(
        *_case(
            {"verdict": "contradicts_run_kb", "formula": "!Votes(commune)"},
            lens="fol",
        )
    )
    assert "ce passage contredit ce que l'analyse a enregistré" in text
    assert "Votes(" not in text


def test_what_was_not_examined_is_said_once_after_the_last_movement():
    text = _text(*_case({"status": "answered", "fallacies": [_found()]}))
    end = text[text.index("**Ce que cette carte ne dit pas.**") :]
    assert "pour les sophismes dans le mouvement 3." in end
    assert "sans que rien soit relevé dans le mouvement 2." in end
    assert "Cela ne vaut pas approbation de ces passages." in end
    assert "Enregistrés et non repris ici : 1 note de qualité." in end
    assert text.index("Appelle au vote.") < text.index("**Ce que cette carte")


def test_a_quotation_already_printed_is_not_repeated():
    state, reading = _case(None, "lens_no_finding", quote=CLAIM)
    text = _text(state, reading)
    # the opening words of the movement are cut; the whole sentence comes once
    assert text.count(f"« {CLAIM} »") == 1
    assert "- À lire de près : L'unanimité est affirmée, jamais montrée." in text


def test_the_carrying_sentence_of_an_arguing_movement_comes_before_our_objections():
    state, reading = _case(None, "lens_no_finding")
    movements, _, _, _ = join(state, copy.deepcopy(reading))
    order = candidates(movements)
    assert order.index(("cite", 0, 0)) < order.index(("rev", 0, 0))
    assert order.index(("cite", 2, 0)) < order.index(("obj", 2, 0))
    assert order.index(("cite", 1, 0)) > order.index(("obj", 2, 0))
    # a passage to read closely comes after what is said against the text
    assert order.index(("rev", 0, 0)) > order.index(("obj", 2, 0))


def test_a_run_of_narrative_movements_prints_its_heading_alone():
    state, reading = _case(None, "lens_no_finding")
    movements, _, _, _ = join(state, copy.deepcopy(reading))
    lines = [x for x in group_entry(movements, 1, 2) if x]
    assert len(lines) == 1 and "2 mouvements" in lines[0]
