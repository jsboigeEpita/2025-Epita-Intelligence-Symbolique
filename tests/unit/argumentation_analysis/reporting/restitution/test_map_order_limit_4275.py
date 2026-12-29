"""#4275 — the map fills the text's own content first, up to 1.5 times the acts.

Measured on c29a: the map of today printed none of the 29 to 82 reasons the
text gives, on six of nine documents. The order kept on #4275 prints what the
arguing movements say, want admitted and give as reasons, then what they
answer, then the first fallacy of each movement, then the same content for the
narrative movements, then everything else in today's order; the unsaid premise
stays in the state and is not printed; the map may run to 1.5 times the length
of the acts.
"""

from argumentation_analysis.reporting.restitution.reference_map import (
    MAP_LIMIT_FACTOR,
    candidates,
    fill,
    join,
    map_budget,
    render_map,
)

FIRST = "Le premier passage affirme que la mesure protège les foyers modestes."
SECOND = "Le second passage répond que le coût retombe sur les mêmes foyers."


def _state_and_reading():
    document = f"{FIRST} {SECOND}"
    b = len(FIRST) + 1
    reading = {
        "mouvements": [
            {
                "start": 0,
                "debut": FIRST,
                "role": "recit",
                "fait": "Raconte l'histoire de la mesure.",
                "these": "Le récit veut faire admettre que la mesure est ancienne.",
                "raisons": ["Le récit invoque une raison."],
                "non_dit": "Ce que le récit suppose sans le dire.",
            },
            {
                "start": b,
                "debut": SECOND,
                "role": "pilier",
                "fait": "La mesure protège les foyers modestes.",
                "these": "La mesure protège les foyers modestes.",
                "raisons": ["Une raison que le texte donne pour la mesure."],
                "repond_a": "Le récit.",
            },
        ]
    }
    state = {
        "raw_text": document,
        "identified_arguments": {"arg_1": FIRST, "arg_2": SECOND},
        "argument_provenance": {
            "arg_1": {"offset": 0, "source_quote": FIRST},
            "arg_2": {"offset": b, "source_quote": SECOND},
        },
        "identified_fallacies": {
            "f1": {
                "target_argument_id": "arg_2",
                "type": "exemple",
                "family": "famille",
                "confidence": 0.8,
                "justification": "Une justification.",
            }
        },
        "argument_quality_scores": {"arg_2": {"overall": 1.6}},
        "counter_arguments": [
            {
                "target_arg_id": "arg_2",
                "attacked_component": "premise",
                "counter_content": "Une objection sur la prémisse.",
                "validation": {"is_valid_attack": True},
                "score": 0.8,
            }
        ],
    }
    return state, reading


def test_the_map_may_run_to_one_and_a_half_times_the_length_of_the_acts():
    assert MAP_LIMIT_FACTOR == 1.5
    assert map_budget(1000) == 1500
    assert map_budget(3) == 4


def test_a_tight_budget_prints_what_the_text_says_before_our_own_findings():
    """The arguing movement's content first; the narrative's and our own
    findings wait."""
    state, reading = _state_and_reading()
    movements, _, _, unplaced = join(state, reading)
    c = candidates(movements)
    assert [x[0] for x in c[:3]] == ["fait", "these", "raisons"]
    assert all(movements[x[1]].get("role") == "pilier" for x in c[:3])
    part_first = render_map(reading, movements, set(c[:3]), unplaced)
    text, _, kinds = fill(reading, movements, unplaced, len(part_first))
    assert text == part_first
    assert (
        "Ce qu'il veut faire admettre : La mesure protège les foyers modestes." in text
    )
    assert (
        "Raisons que le texte donne : Une raison que le texte donne pour la mesure."
        in text
    )
    assert "Le récit veut faire admettre" not in text
    assert "Raconte l'histoire de la mesure." not in text
    assert kinds["fal"] == [0, 1]


def test_the_order_of_candidates_is_the_one_kept():
    """Arguing content, then the answer, then the first fallacy, then the
    narrative content; everything else after."""
    state, reading = _state_and_reading()
    movements, _, _, unplaced = join(state, reading)
    c = candidates(movements)
    kinds = [x[0] for x in c]
    assert kinds[:8] == [
        "fait",
        "these",
        "raisons",
        "repond",
        "fal",
        "fait",
        "these",
        "raisons",
    ]
    assert c[:3] == [("fait", 1, 0), ("these", 1, 0), ("raisons", 1, 0)]
    assert c[3] == ("repond", 1, 0)
    assert c[4] == ("fal", 1, 0)
    assert c[5:8] == [("fait", 0, 0), ("these", 0, 0), ("raisons", 0, 0)]
    assert kinds.index("obj") > 7
    assert "qual" not in kinds


def test_the_unsaid_premise_stays_in_the_state_and_is_not_printed():
    state, reading = _state_and_reading()
    movements, _, _, unplaced = join(state, reading)
    assert all(x[0] != "nondit" for x in candidates(movements))
    text, _, _ = fill(reading, movements, unplaced, 100000)
    assert "suppose sans le dire" not in text
    assert (
        reading["mouvements"][0]["non_dit"] == "Ce que le récit suppose sans le dire."
    )


def test_the_card_gets_one_and_a_half_times_the_acts_length(monkeypatch):
    from scripts.dataset.render_campaign_reading_folder import argument_map_card

    state, reading = _state_and_reading()
    state["argument_map_reading"] = reading
    acts_text = (
        "### Acte I\n"
        + "Un acte." * 100
        + "\n### Acte III\n### Comment décider\nFin.\n"
    )
    acts = acts_text.index("### Acte I"), acts_text.index("### Comment décider")
    acts_length = acts[1] - acts[0]
    seen = {}

    def fake_render_card(st, r, budget):
        seen["budget"] = budget
        return "carte"

    monkeypatch.setattr(
        "argumentation_analysis.reporting.restitution.reference_map.render_card",
        fake_render_card,
    )
    assert argument_map_card(state, acts_text) == "carte"
    assert seen["budget"] == map_budget(acts_length)
