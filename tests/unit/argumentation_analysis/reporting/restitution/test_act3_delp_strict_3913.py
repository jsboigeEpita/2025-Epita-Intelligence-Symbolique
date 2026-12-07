# -*- coding: utf-8 -*-
"""#3913 — Acte III says what the DEFEASIBLE dialectic decided, not what the
program states.

A query that strict knowledge settles is not a dialectical decision: its
literal — or its complement — heads a fact or a ``<-`` rule, so it is
warranted by construction and no defeasible argument forms against it. The
verdicts finding's head reads « la dialectique défaisable a tranché »; a
strict fact must therefore not be named among the decisions it announces.

The issue allows two forms: say the strict fact as the program states it, or
leave it out. The choice here is removal (no sentence is added for a
decision that was not made), and the witnesses pin it:

* a program with a strict fact AND a defeasible rule: the sentence names the
  defeasible decision and never the strict fact — on the pre-#3913 code the
  strict fact is named, so this witness is born red;
* the test is the DeLP lens's own (:func:`strict_knowledge_decides`, #3912):
  the complement of a strict head decides as well, uppercase arguments
  unify;
* a ``-<`` head settles nothing: the query stays the dialectic's;
* without a recorded program there is no test to run and the verdicts stand
  as recorded;
* when every decided query is strict-decided, Acte III yields no finding —
  the same honest absence as an all-UNDECIDED run;
* the ``(sur N requêtes)`` count follows the defeasible set.

Privacy: opaque synthetic atoms only. No JVM, no LLM, no network.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any, Dict, List

from argumentation_analysis.core.shared_state import UnifiedAnalysisState
from argumentation_analysis.orchestration.delp_derivation import (
    delp_literal,
    strict_knowledge_decides,
    strict_program_heads,
)
from argumentation_analysis.orchestration.state_writers import _write_delp_to_state
from argumentation_analysis.reporting.restitution.act3_conclusion_plugin import (
    _delp_verdicts_finding,
)

#: One strict FACT and one DEFEASIBLE rule over it. ``note_stricte`` heads a
#: fact, so a query on it is settled by construction; ``charge_defaisable``
#: heads only a ``-<`` rule, so its verdict is the dialectic's.
_PROGRAM = "note_stricte.\ncharge_defaisable -< note_stricte."


def _state(program: str, results: List[Dict[str, Any]]) -> SimpleNamespace:
    """The writer builds the native leaf; the phase payload carries the program.

    ``_write_delp_to_state`` writes ``extensions["delp_query_results"]`` and
    the sidecar, never the phase results: the program a run records lives in
    ``formal_synthesis_reports[0]["phase_results"]["delp_reasoning"]``, which
    is the leaf :func:`program_lines` reads. The stub grafts exactly that.
    """
    real = UnifiedAnalysisState("3913 synthetic probe")
    _write_delp_to_state({"query_results": results, "program": program}, real, {})
    return SimpleNamespace(
        identified_arguments={},
        identified_fallacies={},
        argument_quality_scores={},
        counter_arguments=[],
        dung_frameworks=real.dung_frameworks,
        formal_synthesis_reports=[
            {"phase_results": {"delp_reasoning": {"program": program}}}
        ],
        fol_analysis_results=[],
    )


class TestTheSentenceNamesOnlyWhatTheDialecticDecided:
    """The finding's own surface — head, body, count."""

    def test_a_strict_fact_is_not_named_among_the_decisions(self) -> None:
        """Born red on the pre-#3913 code, which named ``note_stricte``."""
        state = _state(
            _PROGRAM,
            [
                {"query": "note_stricte", "answer": "YES"},
                {"query": "charge_defaisable", "answer": "NO"},
            ],
        )
        finding = _delp_verdicts_finding(state)
        assert finding is not None
        assert "charge_defaisable" in finding.statement  # the dialectic decided it
        assert "note_stricte" not in finding.statement  # the program states it
        assert "la dialectique défaisable a tranché" in finding.statement

    def test_the_complement_of_a_strict_head_decides_as_well(self) -> None:
        """Polarity is not compared (#3912): a query on ``~note_stricte`` is
        settled by the same fact, and is left out too."""
        state = _state(
            _PROGRAM,
            [
                {"query": "~note_stricte", "answer": "YES"},
                {"query": "charge_defaisable", "answer": "NO"},
            ],
        )
        finding = _delp_verdicts_finding(state)
        assert finding is not None
        assert "note_stricte" not in finding.statement

    def test_all_strict_decisions_yield_no_finding(self) -> None:
        """Nothing defeasible was decided: the head would claim a dialectic
        that weighed nothing. Same honest absence as an all-UNDECIDED run."""
        state = _state(_PROGRAM, [{"query": "note_stricte", "answer": "YES"}])
        assert _delp_verdicts_finding(state) is None

    def test_the_count_follows_the_defeasible_set(self) -> None:
        """Four defeasible decisions exceed the cap of three; the strict fact
        is not one of them, so the count says four, not five."""
        results: List[Dict[str, Any]] = [
            {"query": f"charge_{index}", "answer": "YES"} for index in range(4)
        ]
        results.append({"query": "note_stricte", "answer": "YES"})
        finding = _delp_verdicts_finding(_state(_PROGRAM, results))
        assert finding is not None
        assert "(sur 4 requêtes)" in finding.statement
        assert "(sur 5 requêtes)" not in finding.statement

    def test_without_a_recorded_program_the_verdicts_stand(self) -> None:
        """No program, no test: the filter is inert, never guessed."""
        state = _state("", [{"query": "note_stricte", "answer": "YES"}])
        finding = _delp_verdicts_finding(state)
        assert finding is not None
        assert "note_stricte" in finding.statement


class TestTheSharedStrictTest:
    """The one implementation both readers call (lens #3912, Acte III #3913)."""

    def test_a_strict_head_is_a_fact_or_a_strict_rule(self) -> None:
        heads = strict_program_heads(
            ["note_stricte.", "~note_autre <- base.", "charge -< note_stricte."]
        )
        assert [head[1:] for head in heads] == [
            ("note_stricte", ()),
            ("note_autre", ()),
        ]
        assert heads[1][0] is True  # the negation survives the parse

    def test_a_defeasible_head_alone_decides_nothing(self) -> None:
        heads = strict_program_heads(["charge -< note_stricte."])
        assert not strict_knowledge_decides("charge", heads)
        assert strict_knowledge_decides(
            "note_stricte", strict_program_heads(_PROGRAM.splitlines())
        )

    def test_an_uppercase_argument_unifies(self) -> None:
        heads = strict_program_heads(["compte(X)."])
        assert strict_knowledge_decides("compte(registre)", heads)

    def test_another_predicate_is_not_settled(self) -> None:
        heads = strict_program_heads(_PROGRAM.splitlines())
        assert delp_literal("charge_defaisable") is not None
        assert not strict_knowledge_decides("charge_defaisable", heads)
