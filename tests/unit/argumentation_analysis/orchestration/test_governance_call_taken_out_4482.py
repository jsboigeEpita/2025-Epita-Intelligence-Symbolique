# -*- coding: utf-8 -*-
"""#4482 — the governance phase calls no model; the decision names the vote.

The phase used to ask a model for a seven-field assessment. One of its fields
was read — the recommended method, stored as the decision's ``method`` — and
that name was a method the model recommended, never the vote that ran. The
call leaves with the fields only it wrote: the assessment, the recommended
method, the consensus potential, the stakeholders' influences, the model's
resolution strategy and the note that said « méthode de vote recommandée par
le modèle ».

The witnesses were born red on the code that still called. No JVM, no model,
synthetic opaque inputs only (privacy HARD).
"""

from __future__ import annotations

import asyncio
from io import StringIO
from typing import Any, Dict

from unittest.mock import patch

from argumentation_analysis.core.shared_state import UnifiedAnalysisState
from argumentation_analysis.orchestration.invoke_callables import _invoke_governance
from argumentation_analysis.orchestration.state_writers import (
    _write_governance_to_state,
)

TEXT = "4482 synthetic neutral text"

# The expected tokens, written here and not imported from the code under
# measure: a witness that reads its expectation in the code proves nothing.
VOTE_AGGREGATE_METHOD = "formal-aggregation"
NO_VOTE_METHOD = "degraded"
VOTE_NAME = "agrégation formelle"
NO_VOTE_SAID = "aucun vote n'a pu être calculé"

# Three arguments, three virtues: arg_2 is ranked first by two electors.
QUALITY: Dict[str, Any] = {
    "per_argument_scores": {
        "arg_1": {
            "scores_par_vertu": {"clarte": 9.0, "pertinence": 4.0, "structure": 3.0}
        },
        "arg_2": {
            "scores_par_vertu": {"clarte": 5.0, "pertinence": 8.0, "structure": 7.0}
        },
        "arg_3": {
            "scores_par_vertu": {"clarte": 2.0, "pertinence": 6.0, "structure": 5.0}
        },
    }
}

# One evaluated argument: no collective choice can be derived from it.
ONE_ARGUMENT_QUALITY: Dict[str, Any] = {
    "per_argument_scores": {
        "arg_1": {"scores_par_vertu": {"clarte": 9.0, "pertinence": 4.0}}
    }
}

# Two positions that conflict: the phase detects their conflict and mediates.
CONFLICTING = [
    {"text": "Première position synthétique sur le budget."},
    {"text": "Seconde position détaillée sur la fiscalité."},
]

# One position: the phase's conflict detector counts one conflict for every
# pair of positions that differ, so a single position means none.
ONE_POSITION = [{"text": "Une position synthétique sur le budget."}]

# What a full upstream looks like: every payload the call used to read.
FULL_UPSTREAM: Dict[str, Any] = {
    "phase_extract_output": {"arguments": [dict(unit) for unit in CONFLICTING]},
    "phase_quality_output": QUALITY,
    "phase_debate_output": {"llm_debate_assessment": {"winner": "arg_1"}},
    "phase_counter_output": {"llm_counter_arguments": [{"counter_argument": "c"}]},
    "phase_hierarchical_fallacy_output": {"fallacies": [{"type": "ad_hominem"}]},
    "phase_jtms_output": {"beliefs": {"b1": {"valid": True}}},
}

#: The payload keys the call alone wrote, or that fed its prompt alone.
CALL_ONLY_KEYS = (
    "llm_governance_assessment",
    "recommended_method",
    "consensus_potential",
    "extraction_method",
    "deliberation_window_chars",
    "deliberation_source_length",
    "fallacy_types_considered",
    "fallacy_types_total",
)


def _context(state: Any = None, **overrides: Any) -> Dict[str, Any]:
    context = {key: value for key, value in FULL_UPSTREAM.items()}
    context.update(overrides)
    context["_state_object"] = state
    return context


def _run(context: Dict[str, Any]) -> Dict[str, Any]:
    """The phase on the context, hermetic: the completion is a stand-in, so
    the code that still called reached a mock and never a network."""
    with patch(
        "argumentation_analysis.orchestration.invoke_callables._guarded_chat_completion"
    ):
        return asyncio.run(_invoke_governance(TEXT, context))


def _calls_the_model(context: Dict[str, Any]) -> bool:
    """True when the phase asked for a model client or made a completion."""
    with patch(
        "argumentation_analysis.orchestration.invoke_callables._get_openai_client"
    ) as getter, patch(
        "argumentation_analysis.orchestration.invoke_callables._guarded_chat_completion"
    ) as completion:
        asyncio.run(_invoke_governance(TEXT, context))
    return bool(getter.call_count or completion.call_count)


def _decided_state(**overrides: Any) -> UnifiedAnalysisState:
    """A real state, with the decision the phase and its writer produce."""
    state = UnifiedAnalysisState(TEXT)
    result = _run(_context(state, **overrides))
    _write_governance_to_state(result, state, {"phase": "governance"})
    return state


class TestThePhaseCallsNoModel:
    def test_the_phase_asks_for_no_model_client(self) -> None:
        """A model client is the first step of a call: the phase must not
        even ask for one, whatever the upstream carries."""
        assert _calls_the_model(_context()) is False

    def test_the_vote_is_decided(self) -> None:
        """The control of the file: taking the call out took no vote away."""
        result = _run(_context())
        assert result["governance_decided_firsthand"] is True
        assert result["vote_result"]["winner"] == "arg_2"
        assert result["vote_result"]["method"] == VOTE_AGGREGATE_METHOD
        assert result["governance_verdict"]["n_methods_decided"] >= 3

    def test_the_payload_carries_nothing_the_call_wrote(self) -> None:
        result = _run(_context())
        for key in CALL_ONLY_KEYS:
            assert key not in result, key


class TestTheDecisionNamesTheVote:
    def test_the_method_is_the_vote_that_ran(self) -> None:
        decision = _decided_state().governance_decisions[-1]
        assert decision["method"] == VOTE_AGGREGATE_METHOD
        assert decision["winner"] == "arg_2"
        assert decision["winner_provenance"] == "vote_aggregate"
        for absent in ("method_provenance", "stakeholder_scores", "extraction_method"):
            assert absent not in decision, absent

    def test_a_model_assessment_in_the_payload_writes_nothing(self) -> None:
        """A recorded payload still carries an assessment (older states): none
        of it reaches a decision."""
        result = _run(_context())
        result["llm_governance_assessment"] = {
            "recommended_method": "borda",
            "stakeholder_analysis": [{"agent": "parti_A", "influence": 0.7}],
            "recommended_resolution": "compromise",
        }
        result["recommended_method"] = "borda"
        result["extraction_method"] = "llm"
        state = UnifiedAnalysisState(TEXT)
        _write_governance_to_state(result, state, {})
        decision = state.governance_decisions[-1]
        assert decision["method"] == VOTE_AGGREGATE_METHOD
        assert decision["winner"] == "arg_2"
        assert decision["winner_provenance"] == "vote_aggregate"
        assert "stakeholder_scores" not in decision
        assert "method_provenance" not in decision
        assert "extraction_method" not in decision

    def test_where_no_vote_can_be_computed_the_decision_says_so(self) -> None:
        """One position and one evaluated argument: no conflict, and no
        collective choice is possible. The decision is written and says so,
        instead of borrowing the model's recommended resolution for a
        winner."""
        state = _decided_state(
            phase_extract_output={"arguments": [dict(unit) for unit in ONE_POSITION]},
            phase_quality_output=ONE_ARGUMENT_QUALITY,
        )
        assert len(state.governance_decisions) == 1
        decision = state.governance_decisions[-1]
        assert decision["method"] == NO_VOTE_METHOD
        assert decision["winner"] == "N/A"
        assert decision["winner_provenance"] == "unresolved"
        for absent in ("winners", "support_by_option", "n_methods_decided"):
            assert absent not in decision, absent

    def test_a_mediation_is_not_a_vote(self) -> None:
        """Conflicts were detected and mediated, and no vote could be
        computed: the mediation keeps its own origin and no vote is claimed."""
        state = _decided_state(phase_quality_output=ONE_ARGUMENT_QUALITY)
        assert len(state.governance_decisions) == 1
        decision = state.governance_decisions[-1]
        assert decision["method"] == NO_VOTE_METHOD
        assert decision["winner_provenance"] == "conflict_resolution"
        for absent in ("winners", "support_by_option", "n_methods_decided"):
            assert absent not in decision, absent


class TestTheTraceNamesWhatThePhaseRead:
    def test_reacts_to_names_the_two_payloads_read(self) -> None:
        """The debate, the counter-arguments, the fallacies and the belief
        network are in the context and are no longer read: the trace must not
        claim them."""
        state = UnifiedAnalysisState(TEXT)
        result = _run(_context(state))
        assert result["conflict_count"] > 0, "the trace is written on conflicts"
        entries = [
            entry
            for entry in state.analysis_trace
            if entry.get("phase") == "governance"
        ]
        assert len(entries) == 1
        assert entries[0]["reacts_to"] == ["extract", "quality"]

    def test_no_conflict_no_trace_entry(self) -> None:
        """The trace's second reason — the deliberation window the model call
        read through — left with the call: a run without a conflict writes
        none, while its decision is written."""
        state = UnifiedAnalysisState(TEXT)
        result = _run(
            _context(
                state,
                phase_extract_output={
                    "arguments": [dict(unit) for unit in ONE_POSITION]
                },
            )
        )
        assert result["conflict_count"] == 0
        assert result["governance_decided_firsthand"] is True
        governance = [
            entry
            for entry in state.analysis_trace
            if entry.get("phase") == "governance"
        ]
        assert governance == []


class TestTheReadersNameTheVote:
    """The console and the Spectacular tab say which vote ran."""

    @staticmethod
    def _console_line(state: UnifiedAnalysisState) -> str:
        from rich.console import Console

        from argumentation_analysis.cli.output_formatter import _render_debate

        console = Console(file=StringIO(), width=200, legacy_windows=False)
        _render_debate(
            console, {"governance_decisions": list(state.governance_decisions)}
        )
        return console.file.getvalue()

    @staticmethod
    def _tab_item(state: UnifiedAnalysisState) -> Dict[str, Any]:
        from api.spectacular_service import _read_vote

        items = _read_vote(state)["décisions"]
        assert len(items) == 1
        return items[0]

    def test_the_console_names_the_vote_that_ran(self) -> None:
        line = self._console_line(_decided_state())
        assert f"Governance ({VOTE_NAME}): arg_2" in line
        assert "désigné par le vote de la délibération" in line

    def test_the_tab_names_the_vote_that_ran(self) -> None:
        state = _decided_state()
        state.identified_arguments["arg_2"] = (
            "La seconde position, retenue par le vote."
        )
        item = self._tab_item(state)
        assert item["vote"] == VOTE_NAME
        assert item["vainqueur"] == "La seconde position, retenue par le vote."
        assert item["origine"] == "le vote de la délibération"

    def test_an_older_record_is_read_by_its_provenance(self) -> None:
        """A state recorded before the call left kept the model's recommended
        method as ``method``. The vote that ran is what the provenance says."""
        state = UnifiedAnalysisState(TEXT)
        state.add_governance_decision(
            method="agent_based",
            winner="arg_2",
            scores={},
            winner_provenance="vote_aggregate",
        )
        assert self._tab_item(state)["vote"] == VOTE_NAME
        assert f"Governance ({VOTE_NAME}): arg_2" in self._console_line(state)

    def test_the_console_and_the_tab_say_when_no_vote_ran(self) -> None:
        state = _decided_state(
            phase_extract_output={"arguments": [dict(unit) for unit in ONE_POSITION]},
            phase_quality_output=ONE_ARGUMENT_QUALITY,
        )
        line = self._console_line(state)
        assert NO_VOTE_SAID in line
        assert "Governance (" not in line, "no method is named for no vote"
        item = self._tab_item(state)
        assert item == {"vote": NO_VOTE_SAID}

    def test_a_mediated_document_says_no_vote_and_names_the_mediation(self) -> None:
        state = _decided_state(phase_quality_output=ONE_ARGUMENT_QUALITY)
        item = self._tab_item(state)
        assert item["vote"] == NO_VOTE_SAID
        assert item["origine"] == "une médiation de conflit"
