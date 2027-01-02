"""#4464 — a sentence is not cut at the initials of a name.

Measured by code on the raw texts of the ten recorded documents of the last
cycle: of the units this splitter cuts, 2 ended on an initial while the
sentence went on — one followed by another initial, one by a lowercase word —
and 1 held only the end of the name. The debate then read the speaker's own
quotation as « truncated »: the reader was told the speaker's words had been
cut, when the cut was ours.

The repair is by FORM, as a class: a cut after a run of initials ("U.",
"U. S.", "U.S.") is not a sentence end when the text goes on, and a piece that
is only a run of initials is the end of a name, never the label of a speaker.
No word of any corpus is consulted and no new length rule is introduced —
the class is a capital letter and a period, alone or in a row.

Where the run really ends a sentence ("... in the U.S. Then ..."), two
sentences together lose nothing: the rule already written above
``_ABBREVIATION_TAIL`` says the same of a missed abbreviation.

Invented sentences only. Deterministic: no JVM, no LLM, no corpus.
"""

from __future__ import annotations

import re

from argumentation_analysis.plugins.text_to_kb_plugin import (
    _ends_on_initial_run,
    _heuristic_extract_arguments,
    _split_sentences,
    _split_sentences_with_offsets,
)

# A unit that ends on a run of initials, and a unit that starts with one.
ENDS_ON_INITIAL = re.compile(r"\b[A-ZÀ-ÖØ-Þ]\.$")
STARTS_WITH_RUN = re.compile(r"^(?:[A-ZÀ-ÖØ-Þ]\.[ \t]*)+")

# The three witnesses of the issue: a name whose initials carry a title
# ("the U. S. Board"), a name whose initials carry a first name
# ("J. P. Harbour"), and a name whose initials are joined ("U.S.").
NAME_WITH_SPACED_INITIALS = (
    "He voted for him for the U. S. Board and everybody in the council "
    "agreed with the decision that was taken that day."
)
NAME_WITH_SPACED_NAMES = (
    "He met J. P. Harbour at the quay and they spoke together about the old "
    "harbour of the town for hours."
)
NAME_WITH_JOINED_INITIALS = (
    "The plan of the former U.S. administrations was clear and the new team "
    "kept it unchanged for a long time."
)

# The name, then a real end of sentence: the cut after the name is kept.
NAME_THEN_A_REAL_END = (
    "He voted for him for the U. S. Board. Everybody in the council agreed "
    "with the decision that was taken that day."
)

# The measured shape of the corpus: the second half of the name carries a
# marker word ("Mayor."), so the group is flushed exactly on the initial —
# the unit ends on « U. » and the next unit holds only « S. Mayor. ».
UNIT_ENDING_ON_AN_INITIAL = (
    "The council voted for him for the U. S. Mayor. Then the session was "
    "closed by the chairman of the assembly after a long debate about the "
    "harbour and the future of the town."
)

# A paragraph break inside the name: the same two halves, cut by the break.
PARAGRAPH_BREAK_INSIDE_A_NAME = (
    "The council voted for him for the U.\n\n"
    "S. Mayor and the assembly approved the plan of the harbour without a "
    "single objection from the members of the council that afternoon."
)

# A lone initial at the very end: it is the end of a name, not a turn.
LONE_INITIAL_AT_THE_END = "The council met the officer in the hall of the building. A."

# What the repair must leave alone.
TWO_SPEAKER_TURNS = (
    "MARA: The first point is clear and the council accepted it without a "
    "single objection.\n\n"
    "JON: The second point needs more work and the council will return to it "
    "next week."
)
ENUMERATION_AFTER_A_BREAK = (
    "The council had debated the plan for three hours before the vote was "
    "called by its chairman.\n\n"
    "A. The first point is clear and needs no further explanation at this "
    "stage of the debate."
)
A_KNOWN_TITLE = (
    "The report of Gen. Carter was read to the assembly and the members "
    "discussed it for an hour."
)
A_FRENCH_TITLE = (
    "Il a vu M. Dupont et ils ont parlé de la maison pendant des heures "
    "avant le dîner."
)


def _units(text: str) -> list[str]:
    return [argument.text for argument in _heuristic_extract_arguments(text)]


class TestARunOfInitialsIsNotASentenceEnd:
    """The witness of the issue: the name is one sentence."""

    def test_the_spaced_initials_of_a_title_are_not_an_end(self) -> None:
        assert _split_sentences(NAME_WITH_SPACED_INITIALS) == [
            NAME_WITH_SPACED_INITIALS,
        ]

    def test_the_spaced_initials_of_a_name_are_not_an_end(self) -> None:
        assert _split_sentences(NAME_WITH_SPACED_NAMES) == [NAME_WITH_SPACED_NAMES]

    def test_the_joined_initials_are_not_an_end(self) -> None:
        assert _split_sentences(NAME_WITH_JOINED_INITIALS) == [
            NAME_WITH_JOINED_INITIALS,
        ]

    def test_the_real_end_after_the_name_is_kept(self) -> None:
        """The repair must not merge everything: the end of the sentence that
        follows the name is still an end."""
        assert _split_sentences(NAME_THEN_A_REAL_END) == [
            "He voted for him for the U. S. Board.",
            "Everybody in the council agreed with the decision that was taken "
            "that day.",
        ]

    def test_the_end_of_the_text_is_still_an_end(self) -> None:
        assert _split_sentences("He met J. P.") == ["He met J. P."]

    def test_the_class_is_read_by_form(self) -> None:
        def ends_on(text: str) -> bool:
            return _ends_on_initial_run(text, len(text))

        assert ends_on("He voted for the U.")
        assert ends_on("He met J. P.")
        assert ends_on("the former U.S.")
        assert not ends_on("He saw M.")
        assert not ends_on("The council agreed.")
        assert not ends_on("MARA.")


class TestTheUnitNoLongerEndsOnAnInitial:
    """The shape the corpus showed, reproduced with invented sentences."""

    def test_the_unit_does_not_end_on_an_initial(self) -> None:
        units = _units(UNIT_ENDING_ON_AN_INITIAL)
        assert len(units) == 1
        assert not any(ENDS_ON_INITIAL.search(unit.strip()) for unit in units)

    def test_no_unit_holds_only_the_end_of_a_name(self) -> None:
        units = _units(UNIT_ENDING_ON_AN_INITIAL)
        assert not any(STARTS_WITH_RUN.match(unit.strip()) for unit in units)

    def test_a_paragraph_break_inside_a_name_does_not_cut_it(self) -> None:
        units = _units(PARAGRAPH_BREAK_INSIDE_A_NAME)
        assert len(units) == 1
        assert not any(ENDS_ON_INITIAL.search(unit.strip()) for unit in units)
        assert not any(STARTS_WITH_RUN.match(unit.strip()) for unit in units)

    def test_a_lone_initial_at_the_end_joins_the_sentence_before(self) -> None:
        """The end of a name is not a turn of its own: it must not become a
        unit alone."""
        units = _units(LONE_INITIAL_AT_THE_END)
        assert len(units) == 1
        assert not any(
            unit.strip() == "A." for unit in units
        ), "a lone initial must not stand as a unit of its own"


class TestWhatTheRepairLeavesAlone:
    def test_a_speaker_label_still_opens_its_turn(self) -> None:
        sentences = _split_sentences(TWO_SPEAKER_TURNS)
        assert len(sentences) == 2
        assert sentences[0].startswith("MARA:")
        assert sentences[1].startswith("JON:")

    def test_an_enumeration_after_a_break_still_cuts(self) -> None:
        sentences = _split_sentences(ENUMERATION_AFTER_A_BREAK)
        assert len(sentences) == 2
        assert sentences[1].startswith("A.")

    def test_a_title_the_corpus_uses_joins_the_name(self) -> None:
        """« Gen. » is the one title the ten documents of the cycle use: the
        period is not a sentence end."""
        assert _split_sentences(A_KNOWN_TITLE) == [A_KNOWN_TITLE]

    def test_a_french_title_keeps_its_reading(self) -> None:
        assert _split_sentences(A_FRENCH_TITLE) == [A_FRENCH_TITLE]

    def test_the_positions_are_unchanged(self) -> None:
        """#2973 — a sentence carries the offset of its first character."""
        text = "  " + NAME_THEN_A_REAL_END
        for sentence, at in _split_sentences_with_offsets(text):
            assert text[at] == sentence[0]
            assert text[at : at + len(sentence)] == sentence

    def test_no_word_is_lost(self) -> None:
        """#2982 — every word of the text survives into some sentence."""
        for text in (
            NAME_WITH_SPACED_INITIALS,
            NAME_WITH_SPACED_NAMES,
            NAME_WITH_JOINED_INITIALS,
            NAME_THEN_A_REAL_END,
            UNIT_ENDING_ON_AN_INITIAL,
            PARAGRAPH_BREAK_INSIDE_A_NAME,
            LONE_INITIAL_AT_THE_END,
        ):
            assert " ".join(_split_sentences(text)).split() == text.split()
