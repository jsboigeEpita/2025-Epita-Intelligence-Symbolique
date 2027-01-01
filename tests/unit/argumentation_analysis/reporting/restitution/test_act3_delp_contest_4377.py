# -*- coding: utf-8 -*-
"""#4377 — Acte III tells the questions the document argues both ways, by their
two passages, and never the query the program was asked.

A defeasible query with an argument on ONE side only has no verdict to
announce: nothing was opposed to it. The witnesses pin, on synthetic programs:

* ``delp_contests``: both sides need a rule whose conditions hold; strict
  knowledge settles without a contest; ``q`` and ``~q`` are one question;
* the reader's sentence quotes the two passages and carries no query code;
* a one-sided verdict stays in the annex: the act and the writer get nothing.

Privacy: synthetic atoms and sentences only. No JVM, no LLM, no network.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any, Dict, List, Optional

import pytest

from argumentation_analysis.core.shared_state import UnifiedAnalysisState
from argumentation_analysis.orchestration.delp_derivation import (
    contest_passages,
    delp_contests,
)
from argumentation_analysis.orchestration.state_writers import _write_delp_to_state
from argumentation_analysis.reporting.restitution.act3_conclusion_plugin import (
    _delp_verdicts_finding,
)
from argumentation_analysis.reporting.restitution.act3_render_contract import (
    render_act3_uncounted_section,
)

_FOR = "Le pont tiendra encore vingt ans, disent les ingénieurs de la ville."
_AGAINST = "Le pont ne tiendra pas un hiver de plus, répond le maire."
_ASIDE = "La fanfare jouera dimanche sur la place du marché."
_DOCUMENT = f"{_FOR} {_AGAINST} {_ASIDE}"

_ARGUMENTS = [
    {
        "id": "arg1",
        "text": "Le pont tiendra encore vingt ans selon les ingénieurs.",
        "source_quote": _FOR,
    },
    {
        "id": "arg2",
        "text": "La fanfare jouera dimanche.",
        "source_quote": _ASIDE,
    },
    {
        "id": "arg3",
        "text": "Le pont ne tiendra pas un hiver de plus selon le maire.",
        "source_quote": _AGAINST,
    },
]

_PROGRAM = [
    "engineers_say(bridge).",
    "mayor_says(bridge).",
    "holds(X) -< engineers_say(X).",
    "~holds(X) -< mayor_says(X).",
]
_SOURCES = [["arg1"], ["arg3"], ["arg1"], ["arg2", "arg3"]]


def _state(
    results: List[Dict[str, Any]],
    program: Optional[List[str]] = None,
    sources: Optional[List[List[str]]] = None,
) -> SimpleNamespace:
    lines = "\n".join(_PROGRAM if program is None else program)
    real = UnifiedAnalysisState("4377 synthetic probe")
    _write_delp_to_state({"query_results": results, "program": lines}, real, {})
    return SimpleNamespace(
        raw_text=_DOCUMENT,
        identified_arguments={},
        identified_fallacies={},
        argument_quality_scores={},
        counter_arguments=[],
        dung_frameworks=real.dung_frameworks,
        formal_synthesis_reports=[
            {
                "phase_results": {
                    "delp_reasoning": {
                        "program": lines,
                        "query_results": results,
                        "program_sources": _SOURCES if sources is None else sources,
                    },
                    "extract": {"arguments": _ARGUMENTS},
                }
            }
        ],
        fol_analysis_results=[],
    )


def _asked(query: str, answer: str) -> Dict[str, str]:
    return {"query": query, "answer": answer}


class TestWhatAContestIs:
    def test_two_sides_with_their_conditions_met(self) -> None:
        (contest,) = delp_contests([_asked("holds(bridge)", "UNDECIDED")], _PROGRAM)
        assert (contest.pro, contest.con) == ((2,), (3,))
        assert contest.answer == "UNDECIDED"

    def test_an_unmet_condition_argues_nothing(self) -> None:
        """The rule against is written, but no line says its condition."""
        program = [line for line in _PROGRAM if line != "mayor_says(bridge)."]
        assert delp_contests([_asked("holds(bridge)", "YES")], program) == []

    def test_a_condition_met_through_another_rule_counts(self) -> None:
        program = _PROGRAM[:2] + [
            "sound(X) -< engineers_say(X).",
            "holds(X) -< sound(X).",
            "~holds(X) -< mayor_says(X).",
        ]
        (contest,) = delp_contests([_asked("holds(bridge)", "UNDECIDED")], program)
        assert (contest.pro, contest.con) == ((3,), (4,))

    def test_every_condition_of_a_rule_is_needed(self) -> None:
        program = _PROGRAM[:3] + ["~holds(X) -< mayor_says(X), winter(X)."]
        assert delp_contests([_asked("holds(bridge)", "YES")], program) == []

    def test_a_rule_about_another_object_argues_nothing(self) -> None:
        program = _PROGRAM[:3] + ["~holds(tower) -< mayor_says(bridge)."]
        assert delp_contests([_asked("holds(bridge)", "YES")], program) == []

    def test_strict_knowledge_leaves_no_contest(self) -> None:
        program = _PROGRAM + ["~holds(bridge) <- mayor_says(bridge)."]
        assert delp_contests([_asked("holds(bridge)", "NO")], program) == []

    def test_a_question_and_its_negation_are_one(self) -> None:
        results = [_asked("holds(bridge)", "YES"), _asked("~holds(bridge)", "NO")]
        assert len(delp_contests(results, _PROGRAM)) == 1

    @pytest.mark.parametrize("answer", ["UNKNOWN", "", "TIMEOUT"])
    def test_a_query_without_an_answer_is_no_contest(self, answer: str) -> None:
        assert delp_contests([_asked("holds(bridge)", answer)], _PROGRAM) == []


class TestThePassagesOfAContest:
    def test_the_closest_pair_comes_first(self) -> None:
        """The rule against cites two arguments and the first is off the point."""
        state = _state([_asked("holds(bridge)", "UNDECIDED")])
        raw = {"formal_synthesis_reports": state.formal_synthesis_reports}
        (contest,) = delp_contests([_asked("holds(bridge)", "UNDECIDED")], _PROGRAM)
        assert contest_passages(raw, contest) == [(_FOR, _AGAINST), (_FOR, _ASIDE)]


class TestWhatTheActTells:
    def test_the_two_passages_and_no_query(self) -> None:
        finding = _delp_verdicts_finding(_state([_asked("holds(bridge)", "UNDECIDED")]))
        assert finding is not None
        told = finding.reader_statement
        assert told is not None
        assert _FOR.rstrip(".") in told and _AGAINST.rstrip(".") in told
        assert _ASIDE.rstrip(".") not in told
        assert "holds" not in told and "bridge" not in told
        assert "Aucune des deux raisons n'est plus précise que l'autre" in told
        printed = render_act3_uncounted_section([(finding.label, told)])
        assert "dans les deux sens" in printed

    @pytest.mark.parametrize(
        "answer, closing",
        [
            ("YES", "la raison du premier est la plus précise"),
            ("NO", "la raison du second est la plus précise"),
        ],
    )
    def test_a_decided_contest_says_which_reason_won(
        self, answer: str, closing: str
    ) -> None:
        finding = _delp_verdicts_finding(_state([_asked("holds(bridge)", answer)]))
        assert finding is not None and finding.reader_statement is not None
        assert closing in finding.reader_statement
        assert "holds(bridge)" in finding.statement  # the annex keeps the verdict

    def test_a_verdict_nothing_opposed_stays_in_the_annex(self) -> None:
        """Born red: the act printed « la requête « holds(bridge) » »."""
        finding = _delp_verdicts_finding(
            _state(
                [_asked("holds(bridge)", "YES")],
                program=_PROGRAM[:3],
                sources=_SOURCES[:3],
            )
        )
        assert finding is not None
        assert finding.reader_statement == ""
        assert "holds(bridge)" in finding.statement

    def test_one_passage_cited_on_both_sides_is_not_told(self) -> None:
        finding = _delp_verdicts_finding(
            _state(
                [_asked("holds(bridge)", "YES")],
                sources=[["arg1"], ["arg1"], ["arg1"], ["arg1"]],
            )
        )
        assert finding is not None
        assert finding.reader_statement == ""

    def test_an_undecided_run_without_a_contest_yields_no_finding(self) -> None:
        state = _state(
            [_asked("holds(bridge)", "UNDECIDED")],
            program=_PROGRAM[:3],
            sources=_SOURCES[:3],
        )
        assert _delp_verdicts_finding(state) is None
