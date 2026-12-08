"""#3545 (item 94b) — the DeLP derivation, line by line.

The defect this closes
----------------------
The DeLP phase recorded, per program line, the inventory ids it was derived
from (#3845: ``program_sources``). Nothing read that join: a recorded state
could say WHICH units a rule cites, and no state could say whether the FOL
translator formalised those same units. The derivation existed in the record
and stopped there.

What the reader must hold
--------------------------
* one derivation per PROGRAM LINE — the coverage is the line's, never split
  into a premise's and a conclusion's (the record carries one source list per
  line, so a per-literal split would be invented);
* the join is by RECORDED field, never by a repair: the argument's own
  ``source_quote`` must be found verbatim in the unit's text; the unit's own
  provenance quote is the stricter control;
* an absence is named: a line with no sources, a source that joins no unit,
  a unit the FOL translator never formalised — none of them is a zero.

The witnesses
-------------
* the inventory the reader builds is the translator's own, ids for ids;
* one line yields one derivation, whatever the number of literals;
* the coverage turns on the FOL record (mutation control);
* the census prints counts and opaque ids, never a unit's text, a quote or a
  formula.
"""

from __future__ import annotations

from typing import Any, Dict, List

import pytest

from argumentation_analysis.orchestration.delp_derivation import (
    DelpCensus,
    census,
    census_table,
    line_derivations,
    read_delp_record,
)
from argumentation_analysis.orchestration.structured_arg_translator import (
    _MAX_INVENTORY,
    _build_inventory,
)


def _state(
    program: str = "p(a).\np(b) <- p(a).\n",
    program_sources: Any = None,
    arguments: Any = None,
    fol_sources: Any = None,
    fol_formulas: Any = None,
) -> Dict[str, Any]:
    """A recorded state, shaped like the c23 one, with no corpus in it."""
    if program_sources is None:
        # One list per line, in the order of the lines: the fact, then the
        # rule. Both cite the first inventory argument, whose quote is u1's.
        program_sources = [["arg1"], ["arg1"]]
    if arguments is None:
        arguments = [
            {"text": "alpha beta gamma", "source_quote": "alpha beta"},
            {"text": "delta epsilon", "source_quote": "delta epsilon"},
        ]
    if fol_sources is None:
        fol_sources = [["u1"]]
    if fol_formulas is None:
        fol_formulas = ["p(alpha)"]
    return {
        "identified_arguments": {
            "u1": "alpha beta gamma",
            "u2": "delta epsilon",
            "u3": "zeta eta theta",
        },
        "argument_provenance": {
            "u1": {"producer": "llm_extract", "source_quote": "alpha beta"},
            "u2": {"producer": "llm_extract", "source_quote": "delta epsilon"},
            "u3": {"producer": "llm_extract", "source_quote": "zeta eta"},
        },
        "formal_synthesis_reports": [
            {
                "phase_results": {
                    "extract": {"arguments": arguments},
                    "delp_reasoning": {
                        "program": program,
                        "program_sources": program_sources,
                        "query_results": [{"query": "p(a)", "answer": "YES"}],
                    },
                }
            }
        ],
        "fol_analysis_results": [
            {"formulas": fol_formulas, "formula_sources": fol_sources}
        ],
    }


class TestInventory:
    def test_ids_are_the_translator_own(self) -> None:
        """The reader's inventory is the translator's, ids for ids.

        The translator cleans (strip, drop the empty) over ALL the arguments
        and THEN caps at ``_MAX_INVENTORY``. A reader that capped first would
        number the same ids differently as soon as one argument is blank.
        """
        arguments = [
            {"text": "first argument", "source_quote": "first"},
            {"text": "   ", "source_quote": "blank"},
            {"text": "second argument", "source_quote": "second"},
        ]
        record = read_delp_record(_state(arguments=arguments))
        texts = [a["text"] for a in arguments]
        expected, _listed = _build_inventory(texts)
        assert list(record.inventory) == list(expected)

    def test_the_cap_is_the_translator_own(self) -> None:
        """More arguments than the translator keeps: the reader keeps the same
        number, and does not invent ids past it."""
        arguments = [
            {"text": f"argument number {i}", "source_quote": f"quote {i}"}
            for i in range(_MAX_INVENTORY + 5)
        ]
        record = read_delp_record(_state(arguments=arguments))
        assert len(record.inventory) == _MAX_INVENTORY
        assert record.inventory[-1] == f"arg{_MAX_INVENTORY}"


class TestLineShape:
    def test_one_derivation_per_line_never_per_literal(self) -> None:
        """A rule with two literals in its body is ONE derivation.

        The record carries one source list per line; a reader that split it
        would report a coverage the record does not hold.
        """
        program = "p(b) <- p(a), p(c).\n"
        state = _state(
            program=program,
            program_sources=[["arg1", "arg2"]],
            arguments=[
                {"text": "alpha beta gamma", "source_quote": "alpha beta"},
                {"text": "delta epsilon", "source_quote": "delta epsilon"},
            ],
        )
        derivations = line_derivations(state)
        assert len(derivations) == len(program.splitlines())
        rule = derivations[0]
        assert rule.kind == "rule"
        assert rule.sources == ("arg1", "arg2")
        assert rule.units == ("u1", "u2")

    def test_a_rule_head_is_everything_before_the_arrow_3921(self) -> None:
        """A head takes two arguments as the translator writes them, ``p(a, b)``.

        #3921: the pattern ``[^ ]+`` stopped the head at the space after the
        comma, so such a rule read ``other`` with an empty arrow — and Act III's
        coverage block, which keeps the ``rule`` lines, stated 24 of c24's 30.
        """
        derivations = line_derivations(
            _state(program="p(a, b) <- q(c).\nr(a, b, c) -< s(d).\n")
        )
        assert [d.kind for d in derivations] == ["rule", "rule"]
        assert [d.arrow for d in derivations] == ["<-", "-<"]
        report = census([_state(program="p(a, b) <- q(c).\n")])
        assert report.pairs == 1
        assert report.other == 0

    def test_a_fact_admits_a_leading_negation_3921(self) -> None:
        """``~p(a).`` is a fact; a negated head still makes its rule a rule.

        Latent on c24/c25 (no instance); the translator's validator admits the
        literal, so the reader must not class it ``other``.
        """
        derivations = line_derivations(_state(program="~p(a).\n~p(a, b) -< q(c).\n"))
        assert [d.kind for d in derivations] == ["fact", "rule"]
        assert [d.arrow for d in derivations] == ["", "-<"]
        assert census([_state(program="~p(a).\n")]).facts == 1

    def test_a_line_that_is_neither_stays_other(self) -> None:
        """The repair names a head and a fact; prose still reads ``other``."""
        derivations = line_derivations(_state(program="not a delp line.\n"))
        assert [d.kind for d in derivations] == ["other"]
        assert census([_state(program="not a delp line.\n")]).other == 1

    def test_the_kind_and_the_arrow_are_read(self) -> None:
        derivations = line_derivations(
            _state(program="p(a).\np(b) <- p(a).\np(c) -< p(b).\n")
        )
        kinds = [d.kind for d in derivations]
        arrows = [d.arrow for d in derivations]
        assert kinds == ["fact", "rule", "rule"]
        assert arrows == ["", "<-", "-<"]


class TestCoverage:
    def test_all_when_every_unit_is_formalised(self) -> None:
        rule = line_derivations(_state())[1]
        assert rule.coverage == "all"
        assert rule.fol_units == ("u1",)
        assert rule.formulas == ("p(alpha)",)

    def test_some_when_one_unit_is_formalised(self) -> None:
        state = _state(
            program="p(b) <- p(a).\n",
            program_sources=[["arg1", "arg2"]],
            arguments=[
                {"text": "alpha beta gamma", "source_quote": "alpha beta"},
                {"text": "delta epsilon", "source_quote": "delta epsilon"},
            ],
            fol_sources=[["u1"]],
        )
        rule = line_derivations(state)[0]
        assert rule.coverage == "some"
        assert rule.fol_units == ("u1",)

    def test_none_when_no_unit_is_formalised(self) -> None:
        state = _state(fol_sources=[["u3"]])
        rule = line_derivations(state)[1]
        assert rule.coverage == "none"
        assert rule.fol_units == ()

    def test_unjoined_when_the_quote_finds_no_unit(self) -> None:
        state = _state(
            program_sources=[["arg2"]],
            arguments=[
                {"text": "alpha beta gamma", "source_quote": "alpha beta"},
                {"text": "delta epsilon", "source_quote": "nowhere in the unit"},
            ],
        )
        rule = line_derivations(state)[0]
        assert rule.coverage == "unjoined"
        assert rule.units == ()

    def test_unsourced_when_the_line_carries_no_source(self) -> None:
        state = _state(program_sources=[[], []])
        derivations = line_derivations(state)
        assert [d.coverage for d in derivations] == ["unsourced", "unsourced"]

    def test_the_absence_is_not_a_zero(self) -> None:
        """An empty record says so; it does not read as a measured zero."""
        record = read_delp_record({})
        assert record.derivations == ()
        assert record.has_program is False
        report = census([{}])
        assert report.documents == 1
        assert report.with_program == 0
        assert report.pairs == 0


class TestMutationControl:
    def test_the_verdict_turns_on_the_fol_record(self) -> None:
        """The same derivation, one recorded unit moved: the coverage turns.

        Without this, a reader that always answered "all" would pass every
        other witness.
        """
        state = _state(fol_sources=[["u1"]])
        assert line_derivations(state)[1].coverage == "all"

        mutated = _state(fol_sources=[["u2"]])
        assert line_derivations(mutated)[1].coverage == "none"

    def test_removing_the_sources_turns_every_line_unsourced(self) -> None:
        state = _state(program_sources=None)
        state["formal_synthesis_reports"][0]["phase_results"]["delp_reasoning"][
            "program_sources"
        ] = []
        derivations = line_derivations(state)
        assert derivations and all(d.coverage == "unsourced" for d in derivations)


class TestCensus:
    def _two_documents(self) -> List[Dict[str, Any]]:
        return [
            # One rule whose units are all formalised.
            _state(),
            # One rule whose unit is not: the coverage is "none".
            _state(
                program="p(c) -< p(b).\n",
                program_sources=[["arg2"]],
                fol_sources=[["u1"]],
            ),
        ]

    def test_the_counts_are_the_readers_own(self) -> None:
        report = census(self._two_documents())
        assert report.documents == 2
        assert report.with_program == 2
        assert report.pairs == 2
        assert report.facts == 1
        assert report.queries == 2
        assert report.pairs_all == 1
        assert report.pairs_none == 1

    def test_the_table_carries_no_content(self) -> None:
        """Counts and opaque ids only: no unit text, no quote, no formula."""
        table = census_table(census(self._two_documents()))
        for secret in (
            "alpha",
            "delta",
            "zeta",
            "p(alpha)",
            "u1",
            "u2",
            "u3",
        ):
            assert secret not in table

    def test_a_census_over_nothing_is_named(self) -> None:
        report = census([])
        assert report.documents == 0
        assert "0" in census_table(report)


if __name__ == "__main__":  # pragma: no cover
    pytest.main([__file__])
