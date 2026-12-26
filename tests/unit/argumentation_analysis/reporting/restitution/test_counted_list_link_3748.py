"""#3748 — a weakness line says where the record lists what its passage counts.

The writers reported a list as absent from the text while the record held it,
several units away from the passage judged weak. The link is the counted noun:
the passage states « four bridges », another unit states it and names them.

All texts here are invented.
"""

from types import SimpleNamespace

from argumentation_analysis.reporting.restitution.act2_narrative_plugin import (
    build_act2_evidence,
    build_act2_prompt,
)
from argumentation_analysis.reporting.restitution.act3_conclusion_plugin import (
    _collect_weak_points,
)
from argumentation_analysis.reporting.restitution.counted_list_link import (
    counted_list_link,
    counted_list_note,
)

_WEAK = "I rebuilt four bridges, and no mayor before me did that."
_LIST = (
    "In one year I rebuilt four bridges. This includes the North Bridge, "
    "the Mill Bridge, the Old Bridge, and the Iron Bridge. Nobody expected it."
)


def _units(**extra: str) -> dict:
    return {"arg_1": _WEAK, "arg_2": "The harbour is busy again.", **extra}


class TestTheLink:
    def test_the_unit_that_lists_the_counted_things_is_named(self):
        link = counted_list_link(_WEAK, _units(arg_9=_LIST), "arg_1")
        assert link is not None
        assert link.unit_id == "arg_9"
        assert link.phrase == "four bridges"
        assert link.excerpt.startswith("This includes the North Bridge")
        assert "the Iron Bridge" in link.excerpt

    def test_the_excerpt_is_verbatim_text_of_that_unit(self):
        link = counted_list_link(_WEAK, _units(arg_9=_LIST), "arg_1")
        assert link is not None
        assert link.excerpt in _LIST

    def test_a_french_count_with_an_adjective_before_the_noun(self):
        listing = (
            "Nous avons mené cinq grandes réformes, à savoir l'école, l'hôpital, "
            "la police, la justice et l'impôt."
        )
        link = counted_list_link(
            "Cinq réformes, et personne ne les voit.",
            {"arg_4": listing},
            "arg_1",
        )
        assert link is not None
        assert link.unit_id == "arg_4"
        assert link.phrase == "cinq grandes réformes"


class TestTheWindow:
    def test_the_list_may_open_two_sentences_after_the_count(self):
        listing = (
            "I rebuilt four bridges. Every one of them had been closed for years. "
            "This includes the North Bridge, the Mill Bridge, and the Old Bridge."
        )
        link = counted_list_link(_WEAK, {"arg_9": listing}, "arg_1")
        assert link is not None
        assert link.excerpt.startswith("This includes the North Bridge")

    def test_a_list_three_sentences_later_is_not_linked(self):
        listing = (
            "I rebuilt four bridges. It was hard. The budget was thin. "
            "Now the schools. This includes the North, the East, and the West."
        )
        assert counted_list_link(_WEAK, {"arg_9": listing}, "arg_1") is None


class TestNoLink:
    def test_the_passage_already_gives_its_list(self):
        assert counted_list_link(_LIST, _units(arg_9=_LIST), "arg_1") is None

    def test_the_count_is_repeated_without_a_list(self):
        repeated = "I rebuilt four bridges, in one year, on time, under budget."
        assert counted_list_link(_WEAK, _units(arg_9=repeated), "arg_1") is None

    def test_a_list_of_something_else_after_the_count(self):
        # The list must follow an introducer: a run of short clauses after the
        # count is not the enumeration of the things counted.
        run = "Four bridges later, we won, we built, we hired, we grew."
        assert counted_list_link(_WEAK, _units(arg_9=run), "arg_1") is None

    def test_another_count_or_another_noun(self):
        other_count = _LIST.replace("four bridges", "five bridges")
        other_noun = _LIST.replace("four bridges", "four schools")
        assert counted_list_link(_WEAK, _units(arg_9=other_count), "arg_1") is None
        assert counted_list_link(_WEAK, _units(arg_9=other_noun), "arg_1") is None

    def test_a_quantity_of_time_or_money_is_not_a_list(self):
        listing = "We lost seven months. These are May, June, July, and August."
        assert (
            counted_list_link("Seven months were lost.", {"arg_9": listing}, "arg_1")
            is None
        )

    def test_a_passage_without_a_count(self):
        assert counted_list_link("Bridges matter.", _units(arg_9=_LIST), "a") is None


def _state() -> SimpleNamespace:
    return SimpleNamespace(
        identified_arguments=_units(arg_9=_LIST),
        identified_fallacies={
            "f1": {
                "type": "Vantardise",
                "family": "Influence",
                "justification": "The claim of being first is asserted, not shown.",
                "target_argument_id": "arg_1",
                "problematic_quote": "no mayor before me did that",
            }
        },
    )


class TestTheWriterLines:
    def test_the_note_names_the_unit_and_quotes_the_list(self):
        state = _state()
        note = counted_list_note(state, state.identified_fallacies["f1"])
        assert "dans l'unité arg_9" in note
        assert "the Mill Bridge" in note

    def test_a_detection_outside_the_units_links_from_its_quoted_span(self):
        note = counted_list_note(
            _state(),
            {"target_argument_id": "reading_2", "problematic_quote": _WEAK},
        )
        assert "dans l'unité " in note

    def test_the_conclusion_line_carries_the_note(self):
        state = _state()
        points = _collect_weak_points(state.identified_fallacies, {}, 0, 0, state=state)
        assert "arg_9" in points[0].detail_link

    def test_the_conclusion_point_is_unchanged_without_a_link(self):
        state = _state()
        del state.identified_arguments["arg_9"]
        points = _collect_weak_points(state.identified_fallacies, {}, 0, 0, state=state)
        assert points[0].detail_link == ""

    def test_the_second_act_procede_line_carries_the_note(self):
        prompt = build_act2_prompt(build_act2_evidence(_state()))
        line = next(row for row in prompt.splitlines() if "Procédé : " in row)
        assert "the Mill Bridge" in line
        # The act relabels unit ids (#3296): the letter on the line is the one
        # the legend gives the listing unit.
        letter = line.split("dans l'unité ")[1].split(" :")[0]
        assert f"• {letter} : In one year I rebuilt four bridges." in prompt
