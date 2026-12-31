"""#4350 — the two readings the « Spectacular » tab shares with the report.

The tab draws what a run wrote. Two notations of the writers travel in the
state and must not travel to the page:

- a unit is stored as ``{statement} [quote: "{quote}"]``
  (``state_writers._write_fact_extraction_to_state``): the tab shows the
  statement, and the passage beside it;
- a justification carries the state's marks (``[taxonomy:…]``,
  ``[trace:…]``): they are the RUN's words, not the detector's.

Both readings have **one home**, shared with the report's own readers:
``reporting.restitution.cited_units.unit_statement_and_quote`` and
``core.detection_placement.justification_without_tags``. A notation that
changes changes there, and every reader follows.

Invented text throughout: no corpus sentence.
"""

from __future__ import annotations

from argumentation_analysis.core.detection_placement import (
    justification_without_tags,
)
from argumentation_analysis.reporting.restitution.cited_units import (
    unit_statement_and_quote,
)

_STATEMENT = "Les bibliothèques de quartier devraient rester ouvertes le soir."
_QUOTE = "Les bibliothèques de quartier devraient rester ouvertes le soir"


class TestTheUnitIsSplitApart:
    """A stored unit is a statement and the passage it quotes."""

    def test_the_notation_is_split(self) -> None:
        statement, quote = unit_statement_and_quote(f'{_STATEMENT} [quote: "{_QUOTE}"]')
        assert statement.strip() == _STATEMENT
        assert quote == _QUOTE

    def test_a_text_without_the_notation_is_a_statement(self) -> None:
        assert unit_statement_and_quote(_STATEMENT) == (_STATEMENT, "")

    def test_the_split_is_at_the_last_notation(self) -> None:
        """A statement may itself hold the notation: the LAST one is the
        passage, the first belongs to the statement."""
        text = f'Il dit " [quote: "{_QUOTE}"] [quote: "le soir"]'
        statement, quote = unit_statement_and_quote(text)
        assert statement.strip() == f'Il dit " [quote: "{_QUOTE}"]'
        assert quote == "le soir"

    def test_nothing_gives_nothing(self) -> None:
        assert unit_statement_and_quote(None) == ("", "")
        assert unit_statement_and_quote("") == ("", "")


class TestTheJustificationIsUnmarked:
    """The state's marks are the run's words: they do not travel."""

    def test_the_taxonomy_and_the_trace_are_removed(self) -> None:
        assert (
            justification_without_tags(
                "La promesse s'appuie sur le rang du locuteur. [taxonomy:1.2.3] [trace:racine>autorite]"
            )
            == "La promesse s'appuie sur le rang du locuteur."
        )

    def test_a_justification_without_marks_is_untouched(self) -> None:
        assert justification_without_tags("Rien à retirer.") == "Rien à retirer."

    def test_nothing_gives_nothing(self) -> None:
        assert justification_without_tags(None) == ""
        assert justification_without_tags("") == ""

    def test_only_the_marks_are_removed(self) -> None:
        """The detector's own text is handed back as it was written: the
        passage search reads exactly what it read before (#4284). A reader
        that wants it trimmed trims it on its side."""
        assert justification_without_tags("  Le texte.  ") == "  Le texte.  "
