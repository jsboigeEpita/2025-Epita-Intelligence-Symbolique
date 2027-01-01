"""#4284 — what the map cannot situate is named, and what it can is situated.

Synthetic texts only. Two things the reader of c30 was told wrongly: that 64
objections had no place, when each of them answers a fallacy and most of those
stand in the text; and, of the findings that truly have none, a number.
"""

import pytest

from argumentation_analysis.reporting.restitution.reference_map import (
    UNPLACED,
    UNPLACED_NAMED,
    fill,
    join,
    render_map,
    whose_move,
)

HARBOUR = "The harbour was closed by order of the council before the storm came. "
MARKET = "Every merchant knows the market would have burned without our guards. "
DOC = HARBOUR * 4 + MARKET * 4
HEAD = "**Ce que nous relevons sans savoir dire à quel endroit du texte.**"


def _reading(roles=("pilier", "pilier")):
    return {
        "mouvements": [
            {"start": 0, "debut": HARBOUR, "role": roles[0], "fait": "Ferme le port."},
            {
                "start": len(HARBOUR) * 4,
                "debut": MARKET,
                "role": roles[1],
                "fait": "Loue les gardes.",
            },
        ]
    }


def _state(fallacies, counters=()):
    return {
        "raw_text": DOC,
        "identified_arguments": {"arg_1": HARBOUR.strip()},
        "argument_provenance": {
            "arg_1": {"offset": 0, "source_quote": HARBOUR.strip()}
        },
        "identified_fallacies": fallacies,
        "counter_arguments": list(counters),
    }


def _fallacy(name="Cause unique", **more):
    return {
        "type": name,
        "family": "Insuffisance",
        "confidence": 0.6,
        "justification": f"Raison de {name}.",
        **more,
    }


def _objection(content="Une objection.", **more):
    return {"counter_content": content, "objection_aim": "speaker", **more}


def _block(text):
    assert HEAD in text
    return text[text.index(HEAD) :]


# --- the objections ----------------------------------------------------------


def test_an_objection_without_a_target_stands_where_its_fallacy_stands():
    state = _state(
        {"fallacy_1": _fallacy(problematic_quote=MARKET.strip())},
        [
            _objection(
                source_fallacy_id="fallacy_1",
                original_argument="our reading of it [Cause unique]: une raison",
            )
        ],
    )
    movements, lost, _, unplaced = join(state, _reading())
    assert [len(m["counters"]) for m in movements] == [0, 1]
    assert lost["counter"] == 0 and unplaced["counter"] == []
    assert unplaced["via"]["counter_fallacy"] == 1


def test_the_target_of_an_objection_outranks_its_fallacy():
    state = _state(
        {"fallacy_1": _fallacy(problematic_quote=MARKET.strip())},
        [_objection(source_fallacy_id="fallacy_1", target_arg_id="arg_1")],
    )
    movements, _, _, unplaced = join(state, _reading())
    assert [len(m["counters"]) for m in movements] == [1, 0]
    assert unplaced["via"]["counter_fallacy"] == 0


@pytest.mark.parametrize("source", ["fallacy_1", "fallacy_9", None])
def test_an_objection_to_a_fallacy_without_a_place_has_none(source):
    state = _state({"fallacy_1": _fallacy()}, [_objection(source_fallacy_id=source)])
    _, lost, _, unplaced = join(state, _reading())
    assert lost["counter"] == 1 and len(unplaced["counter"]) == 1


def test_our_own_sentence_is_not_the_passage_an_objection_answers():
    """The record of such an objection quotes our reading, in our language: it
    shares words with the objection that the document never said."""
    ours = "le marchand invoque la peur pour justifier la garde payée par tous"
    state = _state(
        {"fallacy_1": _fallacy(problematic_quote=MARKET.strip())},
        [
            _objection(
                f"En vérité {ours}.",
                source_fallacy_id="fallacy_1",
                original_argument=f"our reading of it [Cause unique]: {ours}",
            ),
            _objection("Market guards are paid by every merchant.", target_arg_id="m"),
        ],
    )
    state["identified_arguments"]["m"] = MARKET.strip()
    state["argument_provenance"]["m"] = {
        "offset": len(HARBOUR) * 4,
        "source_quote": MARKET.strip(),
    }
    movements, _, _, _ = join(state, _reading())
    assert movements[1]["counter_passages"] == [MARKET.strip(), MARKET.strip()]
    assert movements[1]["objection"] == 1


def test_a_quotation_the_document_does_not_carry_is_no_passage():
    state = _state(
        {
            "fallacy_1": _fallacy(
                target_argument_id="arg_1",
                problematic_quote="Words nobody ever said in this document at all.",
            )
        },
        [
            _objection(
                source_fallacy_id="fallacy_1",
                original_argument="our reading of it [Cause unique]: une raison",
            )
        ],
    )
    movements, _, _, _ = join(state, _reading())
    assert movements[0]["counter_passages"] == [""]
    assert movements[0]["objection"] is None


# --- the findings without a place --------------------------------------------


def _many(count):
    return {
        f"fallacy_{n}": _fallacy(f"Type {n}", confidence=0.5 + n / 100)
        for n in range(1, count + 1)
    }


def _map(state, budget, reading=None):
    reading = reading or _reading()
    movements, _, _, unplaced = join(state, reading)
    return fill(reading, movements, unplaced, budget)[0]


def test_the_surest_findings_are_told_and_the_others_numbered():
    block = _block(_map(_state(_many(8)), 20000))
    told = [line for line in block.splitlines() if "Sophisme relevé —" in line]
    assert [line.split("— ")[1].split(" (")[0] for line in told] == [
        "Type 8",
        "Type 7",
        "Type 6",
        "Type 5",
        "Type 4",
    ]
    assert len(told) == UNPLACED_NAMED
    assert all("Raison de Type" in line for line in told)
    assert "- Relevé aussi, sans détail : 3 autres sophismes." in block


def test_a_finding_without_room_is_still_named():
    block = _block(_map(_state(_many(6)), 0))
    assert (
        "- Relevé, sans détail : Type 6 ; Type 5 ; Type 4 ; Type 3 ; Type 2 ; "
        "1 autre sophisme." in block
    )
    assert "Raison de Type" not in block


def test_what_the_reader_can_go_and_read_is_told_first():
    """A limit with room for one finding gives it to the one that has a place."""
    state = _state(
        {
            "fallacy_1": _fallacy("Sans lieu", confidence=0.9),
            "fallacy_2": _fallacy("Situé", problematic_quote=MARKET.strip()),
        }
    )
    roomy = _map(state, 20000)
    assert "Raison de Sans lieu" in roomy and "Raison de Situé" in roomy
    tight = _map(state, len(roomy) - 1)
    assert "Raison de Situé" in tight and "Raison de Sans lieu" not in tight
    assert "- Relevé, sans détail : Sans lieu." in tight


def test_no_block_when_everything_has_a_place():
    assert HEAD not in _map(
        _state({"fallacy_1": _fallacy(target_argument_id="arg_1")}), 20000
    )


@pytest.mark.parametrize(
    "count, said",
    [
        (1, "1 objection de l'analyse, faute de savoir à quel endroit du texte la"),
        (2, "2 objections de l'analyse, faute de savoir à quel endroit du texte les"),
    ],
)
def test_the_objections_left_aside_say_why(count, said):
    state = _state({}, [_objection() for _ in range(count)])
    assert f"- Nous ne reprenons pas {said} rattacher." in _block(_map(state, 20000))


def test_a_finding_without_a_place_opens_no_movement():
    """Its rank is not a movement's: the first movements stay grouped."""
    reading = _reading(("recit", "recit"))
    movements, _, _, unplaced = join(_state(_many(1)), reading)
    grouped = render_map(reading, movements, {(UNPLACED, 0, 0)}, unplaced, True)
    assert "**1 à 2." in grouped
    assert "Raison de Type 1" in grouped


# --- whose move --------------------------------------------------------------


@pytest.mark.parametrize(
    "author, name, said",
    [
        ("speaker", "", ""),
        (None, "", ""),
        ("reported", "", "procédé que le texte prête à un tiers"),
        (
            "reported",
            "the council",
            "procédé que le texte prête à un tiers (the council)",
        ),
        (
            "character",
            "Mara",
            "procédé que le texte prête à un de ses personnages (Mara)",
        ),
        ("audience", "", "procédé du public"),
        ("editorial", "", "procédé d'une note ajoutée au texte"),
    ],
)
def test_the_line_says_whose_move_it_is(author, name, said):
    assert whose_move({"move_author": author, "move_author_label": name}) == said
