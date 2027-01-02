"""#4464 — a sentence is not cut at the initials of a name.

Measured by code on the raw texts of the ten recorded documents of the last
cycle: of the units this splitter cuts, 2 ended on an initial while the
sentence went on — one followed by another initial, one by a lowercase word —
and 1 held only the end of the name. The debate then read the speaker's own
quotation as « truncated »: the reader was told the speaker's words had been
cut, when the cut was ours.

The repair is by FORM, as a class: a cut after a run of initials ("U.",
"U. S.", "U.S.") is not a sentence end when the run stands INSIDE a sentence —
a word stands before it, or a title that precedes a name ("Mr. J. Harbour").
A run that OPENS a sentence ("... was long. J. P. Harbour ...") has the form
of a label, and the label path reads it as it always did: the cut before it
stays, and an interview written with initials keeps its turns. No word of any
corpus is consulted and no new length rule is introduced — the class is a
capital letter and a period, alone or in a row.

Where the run really ends a sentence ("... in the U.S. Then ..."), two
sentences together lose nothing: the rule already written above
``_ABBREVIATION_TAIL`` says the same of a missed abbreviation.

The rule reads walking back from the cut, never from the start of the text:
what a cut costs does not grow with the length of what precedes it.

Invented sentences only. Deterministic: no JVM, no LLM, no corpus.
"""

from __future__ import annotations

import re
import time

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

# The two shapes the first version of the repair got wrong (review of 02/01).
# An interview written with initials: the turns are cut one by one, on `main`
# and here; the first version joined three of them.
INTERVIEW_WITH_INITIALS = (
    "Q. Did you see it? A. No. Q. Was it dark? A. Yes, it was very dark in there."
)

# A run that OPENS a sentence: the label path glues it to what follows, and
# the cut before it must stay.
RUN_OPENING_A_SENTENCE = (
    "The vote was long. J. P. Harbour did not think the plan would hold for long."
)

# The initials that follow a title are inside the sentence.
NAME_AFTER_A_TITLE = (
    "He met Mr. J. Harbour at the quay and they spoke about the old harbour "
    "of the town for hours."
)
# The same form on a capital that is not the initial of a name: the sentence
# goes on, and the two sentences together lose nothing.
LETTER_OF_A_PLAN = (
    "They chose plan B. It failed two years later and nobody spoke of it again."
)

# A single initial after a sentence end, with nothing after it: by its form a
# label that opens a turn with nothing in it. It closes no sentence (#3623).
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


# One paragraph of the long text, and the long text itself: at least a
# million characters, the length of a whole document handed to the splitter.
LONG_PARAGRAPH = " ".join(
    (
        NAME_WITH_SPACED_INITIALS,
        NAME_WITH_SPACED_NAMES,
        NAME_WITH_JOINED_INITIALS,
        " ",
    )
)
LONG_TEXT_REPEATS = 1_000_000 // len(LONG_PARAGRAPH) + 1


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
        assert not ends_on("1964A.")

    def test_a_run_that_opens_a_sentence_is_not_inside_one(self) -> None:
        """The cut before the run stays, and so does the one inside it: the
        label path reads the whole run."""

        def ends_on(text: str, piece: str) -> bool:
            at = text.index(piece)
            return any(_ends_on_initial_run(text, at + n) for n in range(1, len(piece)))

        assert not ends_on(RUN_OPENING_A_SENTENCE, "J. P.")
        assert not ends_on(INTERVIEW_WITH_INITIALS, "A. No.")
        assert not ends_on(INTERVIEW_WITH_INITIALS, "Q. Was")

    def test_a_break_between_two_initials_is_still_one_name(self) -> None:
        text = PARAGRAPH_BREAK_INSIDE_A_NAME
        assert text.count("\n\n") == 1 and "U.\n\nS. Mayor" in text
        at_break = text.index("\n\n")
        after_second_initial = text.index("S. Mayor") + len("S.")
        assert _ends_on_initial_run(text, at_break)
        assert _ends_on_initial_run(text, after_second_initial)

    def test_the_initials_after_a_title_are_inside_the_sentence(self) -> None:
        assert _ends_on_initial_run("He met Mr. J.", len("He met Mr. J."))
        assert _ends_on_initial_run("He met Mme. J.", len("He met Mme. J."))
        assert _ends_on_initial_run("(Dr. J.)", len("(Dr. J."))

    def test_a_word_that_ends_like_a_title_is_not_one(self) -> None:
        """« letter. », « calendar. »: the letters of a title at the end of a
        longer word do not make one."""
        assert not _ends_on_initial_run(
            "He read the letter. J.", len("He read the letter. J.")
        )
        assert not _ends_on_initial_run("He met mister. J.", len("He met mister. J."))

    def test_a_closing_quote_may_stand_between_the_end_and_the_run(self) -> None:
        assert not _ends_on_initial_run("He left.” J.", len("He left.” J."))
        assert not _ends_on_initial_run("He left). J.", len("He left). J."))
        assert _ends_on_initial_run("He said: “J.", len("He said: “J."))
        assert _ends_on_initial_run("He said: “J. P.", len("He said: “J. P."))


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

    def test_a_lone_initial_at_the_end_closes_no_sentence(self) -> None:
        """A single initial after a sentence end is, by its form, a label that
        opens a turn with nothing in it: it stays alone, as every label does
        (#3623), and the sentence before it is left as it was cut."""
        assert _split_sentences(LONE_INITIAL_AT_THE_END) == [
            "The council met the officer in the hall of the building.",
            "A.",
        ]
        units = [unit.strip() for unit in _units(LONE_INITIAL_AT_THE_END)]
        assert [unit for unit in units if ENDS_ON_INITIAL.search(unit)] == ["A."]
        assert "The council met the officer in the hall of the building." in units


class TestARunInsideASentenceAndARunThatOpensOne:
    """The defect exists only when the run stands INSIDE a sentence. The two
    shapes the first version of the repair got wrong."""

    def test_an_interview_written_with_initials_keeps_its_turns(self) -> None:
        assert _split_sentences(INTERVIEW_WITH_INITIALS) == [
            "Q. Did you see it?",
            "A. No.",
            "Q. Was it dark?",
            "A. Yes, it was very dark in there.",
        ]

    def test_an_interview_that_opens_the_text_keeps_its_first_turn(self) -> None:
        """The text begins with the run: nothing stands before it, so the run
        opens the first turn, and the cut right after its first initial stays."""
        assert _split_sentences("Q. Did you see it?\nA. No") == [
            "Q. Did you see it?",
            "A. No",
        ]

    def test_a_lone_initial_that_opens_the_text_is_a_label(self) -> None:
        """A lone initial, then a paragraph break, then the first turn: by its
        form a label that opens the turn. The rule keeps the cut — nothing
        stands before the run — and the label path reads it: the turn comes
        out whole, without the break inside it. Measured on 02/01: with that
        case read the other way, the break is left inside the turn
        (« Q.\\n\\nDid you see it? »)."""
        text = "Q.\n\nDid you see it? A. No"

        assert _split_sentences(text) == ["Q. Did you see it?", "A. No"]
        assert not any("\n" in unit for unit in _units(text))

    def test_a_run_that_opens_a_sentence_is_read_by_the_label_path(self) -> None:
        assert _split_sentences(RUN_OPENING_A_SENTENCE) == [
            "The vote was long.",
            "J. P. Harbour did not think the plan would hold for long.",
        ]

    def test_the_initials_after_a_title_are_one_name(self) -> None:
        assert _split_sentences(NAME_AFTER_A_TITLE) == [NAME_AFTER_A_TITLE]

    def test_a_capital_that_is_not_an_initial_is_read_the_same_way(self) -> None:
        """« plan B. »: the same form, read the same way."""
        assert _split_sentences(LETTER_OF_A_PLAN) == [LETTER_OF_A_PLAN]


class TestTheCostDoesNotGrowWithWhatPrecedes:
    """The panel holds a document of 179,000 characters, and ``unit_cut.py``
    hands whole blocks to the splitter. The first version of the rule gave the
    whole prefix to ``search`` at every sentence end, so its cost grew with
    the square of the length: measured on 02/01, twice the length took four
    times longer. The rule now walks back from the cut."""

    def test_a_million_characters_are_read_in_under_thirty_seconds(self) -> None:
        text = LONG_PARAGRAPH * LONG_TEXT_REPEATS
        assert len(text) >= 1_000_000
        started = time.perf_counter()
        sentences = _split_sentences(text)
        elapsed = time.perf_counter() - started
        assert elapsed < 30, f"a million characters took {elapsed:.1f} s"
        assert len(sentences) == 3 * LONG_TEXT_REPEATS

    def test_no_word_of_the_long_text_is_lost(self) -> None:
        text = LONG_PARAGRAPH * LONG_TEXT_REPEATS
        assert " ".join(_split_sentences(text)).split() == text.split()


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
            INTERVIEW_WITH_INITIALS,
            RUN_OPENING_A_SENTENCE,
            NAME_AFTER_A_TITLE,
            LETTER_OF_A_PLAN,
            LONE_INITIAL_AT_THE_END,
        ):
            assert " ".join(_split_sentences(text)).split() == text.split()
