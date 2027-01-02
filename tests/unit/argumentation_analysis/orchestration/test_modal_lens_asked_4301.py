"""#4301 — the modal lens is asked before its answer is told.

On the recorded panel states the modal lens answered 297 times and was never
once asked a modal question: the main workflow's ``nl_to_logic`` phase
translates propositionally (nothing sets a modal ``logic_type``), so the modal
phase re-checked up to six propositional sentences a second time. The report
then told the reader a fact about the DOCUMENT — « no modal operator
detected », « théorie modale consistante » — that the record did not hold.

Three contracts are pinned here:

  1. the PRODUCER records the phase as not asked, with the reason, instead of
     ``valid: true``;
  2. no reader tells a verdict, a consistency or an absence from a modal
     result whose base holds no modal operator — on a recorded state's shape,
     what the writers receive does not mention the modal axis at all;
  3. the counter-test: a base with one ``<>`` still reaches the record and the
     synthesis.

The honest unavailability is NOT the not-asked record: an entry that says
``unavailable:*`` (the lens ran and could not answer, #1279) is still read and
still told — its own witnesses live in ``test_track_c_modal_spass_1279``.
"""

from __future__ import annotations

import asyncio
import io
import re
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from rich.console import Console

from argumentation_analysis.agents.core.synthesis.deep_synthesis_agent import (
    DeepSynthesisAgent,
)
from argumentation_analysis.cli.output_formatter import _render_formal_logic
from argumentation_analysis.core.modal_axis import (
    has_modal_operator,
    modal_axis_asked,
    modal_axis_unavailable,
    modal_results_asked,
    modal_results_readable,
)
from argumentation_analysis.plugins.narrative_synthesis_plugin import build_narrative
from argumentation_analysis.reporting.restitution.act2_narrative_plugin import (
    build_act2_evidence,
    build_act2_prompt,
)
from argumentation_analysis.reporting.restitution.appendix import render_appendix
from argumentation_analysis.reporting.restitution.reading_record import (
    build_reading_record,
    format_reader_bounds_passage,
)
from argumentation_analysis.reporting.restitution.specialist_roles import (
    classify_specialist_roles,
)
from argumentation_analysis.reporting.restitution.state_adapter import (
    state_to_appendix_mapping,
)

MODAL_HANDLER_MOD = "argumentation_analysis.agents.core.logic.modal_handler"
TWEETY_INIT_PATH = (
    "argumentation_analysis.agents.core.logic.tweety_initializer.TweetyInitializer"
)
TWEETY_BRIDGE_PATH = (
    "argumentation_analysis.agents.core.logic.tweety_bridge.TweetyBridge"
)

# The base the main workflow hands the modal phase: the propositional
# translations of ``nl_to_logic``. No operator, so no modal question.
PROPOSITIONAL_BASE = ["type(p)", "type(q)", "p", "p => q", "q"]
# A base that really is modal.
MODAL_BASE = ["type(p)", "type(q)", "<>p", "[](p => q)", "<>q"]

_WORD = re.compile(r"modal", re.IGNORECASE)
# The Acte II prompt's fixed instruction block names « modal_kb » as an example
# of an internal identifier the prose must not copy. It is there with or
# without a modal result, so it cannot be the #4301 signal — the assertions
# below ignore that one line and count every other one.
_JARGON_LEGEND = "JARGON INTERNE INTERDIT"


def _run(coro):
    return asyncio.new_event_loop().run_until_complete(coro)


def _recorded(
    formulas,
    valid=True,
    message="SimpleMlReasoner: consistent.",
    decided_property="kb_consistency",
):
    """One modal entry in the shape ``add_modal_analysis_result`` records:
    ``id``, ``formulas``, ``valid``, ``modalities``, then ``message`` and
    ``decided_property`` when the producer gave them."""
    entry = {
        "id": "modal_1",
        "formulas": list(formulas),
        "valid": valid,
        "modalities": ["none_detected"],
    }
    if message is not None:
        entry["message"] = message
    if decided_property is not None:
        entry["decided_property"] = decided_property
    return entry


def _state(modal_records):
    """A state of the recorded shape, holding only what the readers open."""
    return SimpleNamespace(
        identified_arguments={"arg_1": "these A"},
        identified_fallacies={},
        argument_quality_scores={},
        counter_arguments=[],
        jtms_beliefs={},
        dung_frameworks={},
        propositional_analysis_results=[],
        fol_analysis_results=[],
        modal_analysis_results=list(modal_records),
        workflow_results={},
    )


# --- the readers, each returning what it hands to the reader --------------


def _act2_prompt(state):
    return build_act2_prompt(build_act2_evidence(state))


def _act2_modal_items(state):
    evidence = build_act2_evidence(state)
    carried = [f for f in evidence.formal_findings if f.kind == "modal"]
    carried += [f for f in evidence.lens_coverage if f.kind == "modal"]
    return carried


def _synthesis_briefing(state):
    return DeepSynthesisAgent.build_artifact_briefing(state)


def _synthesis_modal_findings(state):
    return [
        f
        for f in DeepSynthesisAgent._build_formal_findings(state)
        if f.logic_type == "Modal"
    ]


def _narrative(state):
    return build_narrative(state)


def _roles(state):
    return [role.statement for role in classify_specialist_roles(state)]


def _reading_bounds(state):
    return format_reader_bounds_passage(build_reading_record(state))


def _appendix(state):
    return render_appendix(state_to_appendix_mapping(state))


def _cli(state):
    buffer = io.StringIO()
    console = Console(file=buffer, width=200, no_color=True)
    _render_formal_logic(console, vars(state))
    return buffer.getvalue()


READERS = {
    "act2 prompt": _act2_prompt,
    "act2 modal items": _act2_modal_items,
    "synthesis briefing": _synthesis_briefing,
    "synthesis findings": _synthesis_modal_findings,
    "narrative": _narrative,
    "specialist roles": _roles,
    "reading bounds": _reading_bounds,
    "appendix": _appendix,
    "cli": _cli,
}


# --- 1. the predicate -------------------------------------------------------


class TestThePredicate:
    """One predicate, reading the FORMULAS — never a new field."""

    def test_a_propositional_base_is_not_a_modal_base(self):
        assert has_modal_operator(PROPOSITIONAL_BASE) is False
        assert has_modal_operator(MODAL_BASE) is True

    def test_a_word_is_not_an_operator(self):
        # « necessarily » is an atom's name for the modal parser: the base
        # stays propositional.
        assert has_modal_operator(["necessarily p"]) is False

    def test_the_predicate_reads_the_formulas_not_a_new_field(self):
        entry = _recorded(PROPOSITIONAL_BASE)
        entry["modal_status"] = "decided"  # a field the predicate never reads
        assert modal_axis_asked(entry) is False
        assert modal_axis_asked(_recorded(MODAL_BASE)) is True

    def test_the_populations_split_the_asked_from_the_unavailable(self):
        asked = _recorded(MODAL_BASE)
        unavailable = {
            "formulas": [],
            "valid": None,
            "message": "unavailable:no-translation — nothing to formalise",
        }
        assert modal_results_asked([asked, unavailable]) == [asked]
        assert modal_results_readable([asked, unavailable]) == [asked, unavailable]
        assert modal_axis_unavailable(unavailable) is True
        assert modal_axis_unavailable(asked) is False


# --- 2. the producer --------------------------------------------------------


class TestTheProducerRecordsNotAsked:
    """The phase records the question as NOT ASKED, with the reason."""

    def test_a_base_without_a_modal_operator_is_recorded_as_not_asked(self):
        from argumentation_analysis.orchestration.invoke_callables import (
            _invoke_modal_logic,
        )

        result = _run(
            _invoke_modal_logic(
                "ignored",
                {"formulas": ["type(p)", "type(q)", "p", "p => q"]},
            )
        )
        assert result["modal_status"] == "not-asked:no-modal-operator"
        assert result["valid"] is None
        assert result["solver"] == "not-asked"
        assert "no modal operator" in result["message"]

    def test_no_solver_is_driven_when_nothing_was_asked(self):
        from argumentation_analysis.orchestration.invoke_callables import (
            _invoke_modal_logic,
        )

        with (
            patch(
                MODAL_HANDLER_MOD + ".ModalHandler",
                side_effect=AssertionError("the modal solver was driven"),
            ) as handler,
            patch(
                TWEETY_INIT_PATH,
                side_effect=AssertionError("the modal solver was driven"),
            ),
            patch(
                TWEETY_BRIDGE_PATH,
                side_effect=AssertionError("the modal solver was driven"),
            ),
        ):
            result = _run(
                _invoke_modal_logic("ignored", {"formulas": ["type(p)", "p"]})
            )
        handler.assert_not_called()
        assert result["modal_status"] == "not-asked:no-modal-operator"

    def test_a_modal_base_is_still_decided(self):
        """The counter-test at the producer: a base with one ``<>`` is asked."""
        from argumentation_analysis.core.config import ModalSolverChoice, settings
        from argumentation_analysis.orchestration.invoke_callables import (
            _invoke_modal_logic,
        )

        prev = settings.modal_solver
        prev_prefer = settings.modal_prefer_spass_when_available
        settings.modal_solver = ModalSolverChoice.TWEETY
        object.__setattr__(settings, "modal_prefer_spass_when_available", False)
        try:
            with (
                patch(
                    MODAL_HANDLER_MOD + ".ModalHandler",
                    side_effect=AssertionError("the modal solver was driven"),
                ),
                patch(TWEETY_INIT_PATH, side_effect=AssertionError("no solver")),
                patch(TWEETY_BRIDGE_PATH, side_effect=AssertionError("no solver")),
            ):
                result = _run(
                    _invoke_modal_logic("ignored", {"formulas": ["<>p", "[](p => q)"]})
                )
        finally:
            settings.modal_solver = prev
            object.__setattr__(
                settings, "modal_prefer_spass_when_available", prev_prefer
            )
        # The gate did NOT fire: the solver was reached and failed loudly.
        assert result["modal_status"] == "unavailable:no-solver"


# --- 3. what the readers receive --------------------------------------------


class TestWhatTheReadersReceive:
    """No reader speaks of a modal result whose base holds no operator."""

    @pytest.mark.parametrize("reader", sorted(READERS))
    @pytest.mark.parametrize("valid", [True, False])
    def test_an_un_asked_result_reads_like_no_result_at_all(self, reader, valid):
        """The strongest form of « aucune section n'en dit rien »: the reader
        receives exactly what it would receive if the result had never been
        recorded."""
        read = READERS[reader]
        without = read(_state([]))
        with_entry = read(_state([_recorded(PROPOSITIONAL_BASE, valid=valid)]))
        assert with_entry == without

    def test_the_synthesis_writer_receives_no_modal_word(self):
        """The synthesis writer's briefing has no « modal » / « modale » at
        all — the words themselves, on a recorded state's shape."""
        briefing = _synthesis_briefing(_state([_recorded(PROPOSITIONAL_BASE)]))
        assert not _WORD.search(briefing), briefing

    def test_the_act2_writer_receives_no_modal_result(self):
        """The Acte II writer receives no modal finding and no modal line.
        The one « modal » left in the prompt is the fixed jargon legend,
        which names « modal_kb » as an identifier the prose must not copy —
        it is there with or without a modal result."""
        state = _state([_recorded(PROPOSITIONAL_BASE)])
        assert _act2_modal_items(state) == []
        prompt = _act2_prompt(state)
        lines = [
            line
            for line in prompt.splitlines()
            if _WORD.search(line) and _JARGON_LEGEND not in line
        ]
        assert lines == [], lines

    def test_a_base_with_one_diamond_is_still_recorded_and_told(self):
        """The counter-test: a modal base is still told, by the synthesis. The
        writer of Act II no longer receives it: a consistent theory separates
        nothing in the text (#4322)."""
        state = _state([_recorded(MODAL_BASE)])
        (finding,) = _act2_modal_items(state)
        assert not finding.separates
        assert "logique modale" not in _act2_prompt(state)
        briefing = _synthesis_briefing(state)
        assert "modal_analysis_results" in briefing
        assert _synthesis_modal_findings(state)

    def test_an_unavailable_axis_is_still_told(self):
        """The honest unavailability is not the not-asked record: the lens ran
        and could not answer (#1279), and that absence is still told."""
        from argumentation_analysis.reporting.restitution.act2_narrative_plugin import (
            _collect_formal_findings,
        )

        state = _state(
            [
                {
                    "formulas": [],
                    "valid": None,
                    "message": "unavailable:no-translation — nothing to formalise",
                }
            ]
        )
        findings = _collect_formal_findings(state)
        modal = [f for f in findings if f.kind == "modal"]
        assert modal, "the honest unavailability must still be surfaced"
        assert "indisponible" in modal[0].verdict.lower()

    def test_the_not_asked_record_is_never_told_as_unavailable(self):
        from argumentation_analysis.reporting.restitution.act2_narrative_plugin import (
            _collect_formal_findings,
        )

        state = _state(
            [
                {
                    "formulas": list(PROPOSITIONAL_BASE),
                    "valid": None,
                    "message": (
                        "not-asked:no-modal-operator — the base holds no modal "
                        "operator ([] / <>), so no modal question was asked."
                    ),
                }
            ]
        )
        findings = _collect_formal_findings(state)
        assert not [f for f in findings if f.kind == "modal"]


# --- 4. one predicate, not seven conditions --------------------------------


READER_MODULES = (
    "argumentation_analysis/agents/core/synthesis/deep_synthesis_agent.py",
    "argumentation_analysis/reporting/restitution/act2_narrative_plugin.py",
    "argumentation_analysis/plugins/narrative_synthesis_plugin.py",
    "argumentation_analysis/reporting/restitution/appendix.py",
    "argumentation_analysis/reporting/restitution/specialist_roles.py",
    "argumentation_analysis/reporting/restitution/reading_record.py",
    "argumentation_analysis/cli/output_formatter.py",
    "argumentation_analysis/orchestration/conversational_orchestrator.py",
)


class TestOneSharedPredicate:
    """The readers share the predicate instead of re-deciding it locally."""

    def test_every_reader_imports_the_shared_predicate(self):
        from pathlib import Path

        root = Path(__file__).resolve().parents[4]
        for relative in READER_MODULES:
            source = (root / relative).read_text(encoding="utf-8")
            assert "argumentation_analysis.core.modal_axis import" in source, relative

    def test_no_reader_declares_its_own_operator_test(self):
        """A reader that re-tests ``[]`` / ``<>`` locally is a second
        condition — the drift the issue forbids."""
        import ast
        from pathlib import Path

        root = Path(__file__).resolve().parents[4]
        for relative in READER_MODULES:
            tree = ast.parse((root / relative).read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if not isinstance(node, ast.Constant):
                    continue
                if node.value in ("[]", "<>"):
                    raise AssertionError(
                        f"{relative} re-tests the modal operator locally"
                    )
