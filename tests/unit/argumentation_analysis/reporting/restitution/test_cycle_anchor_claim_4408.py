# -*- coding: utf-8 -*-
"""#4408 — a support cycle does not prove that nothing anchors it.

The bipolar projection named the support cycle (« autorité circulaire ») and,
in the same breath, asserted that the cycle had **no external anchor**
(« sans ancrage externe »). That second claim is not what the cycle shows: a
recorded support coming from OUTSIDE the cycle contradicts it, and the absence
of a recorded support is not proof that no anchor exists. The sentence went
into the Act III prompt — the writers were handed a claim the record does not
support.

The repair states the cycle and nothing more, and names the recorded external
support when the record holds one (a recorded fact, read from the edges).

Synthetic atoms only (privacy HARD): no corpus text, no LLM, no JVM.
"""

from __future__ import annotations

from argumentation_analysis.reporting.restitution.act3_conclusion_plugin import (
    build_act3_evidence,
    build_act3_prompt,
)

from .test_act3_conclusion_plugin import _bipolar_state

_ABSENCE = "sans ancrage externe"


def _state(supports, support_cycles):
    """The bipolar fixture, with the units the reader can quote.

    The passages are long enough for the citation rule (six words, twenty-four
    characters) — a shorter one is not quotable, and the reader would print
    nothing to compare.
    """
    state = _bipolar_state(supports, support_cycles=support_cycles)
    state.identified_arguments = {
        "prop_alpha": "Premier passage, celui qui pose la these du debat.",
        "prop_beta": "Second passage, celui qui repond et reprend la these.",
        "prop_gamma": "Troisieme passage, celui qui appuie le premier des deux.",
    }
    state.raw_text = (
        "Premier passage, celui qui pose la these du debat. "
        "Second passage, celui qui repond et reprend la these. "
        "Troisieme passage, celui qui appuie le premier des deux."
    )
    state.argument_provenance = {
        "prop_alpha": {
            "source_quote": "Premier passage, celui qui pose la these du debat."
        },
        "prop_beta": {
            "source_quote": "Second passage, celui qui repond et reprend la these."
        },
        "prop_gamma": {
            "source_quote": "Troisieme passage, celui qui appuie le premier des deux."
        },
    }
    return state


def _finding(supports, support_cycles):
    (finding,) = build_act3_evidence(
        _state(supports, support_cycles)
    ).structured_findings
    return finding


class TestTheCycleClaimsNoAbsence:
    def test_a_recorded_external_support_is_not_denied(self) -> None:
        """Born red on main: the frame records prop_gamma supporting
        prop_alpha, and the statement still claimed no external anchor."""
        finding = _finding(
            [
                ["prop_alpha", "prop_beta"],
                ["prop_beta", "prop_alpha"],
                ["prop_gamma", "prop_alpha"],
            ],
            [["prop_alpha", "prop_beta"]],
        )
        assert _ABSENCE not in finding.statement
        assert "prop_gamma" in finding.statement

    def test_the_absence_of_a_recorded_support_is_not_proof(self) -> None:
        """Born red on main: no incoming edge was recorded, and the statement
        still asserted the absence of an anchor."""
        finding = _finding(
            [["prop_alpha", "prop_beta"], ["prop_beta", "prop_alpha"]],
            [["prop_alpha", "prop_beta"]],
        )
        assert _ABSENCE not in finding.statement
        assert "autorité circulaire" in finding.statement

    def test_missing_support_data_claims_nothing(self) -> None:
        """Born red on main: no support was recorded at all, and the statement
        still asserted the absence of an anchor."""
        finding = _finding([], [["prop_alpha", "prop_beta"]])
        assert _ABSENCE not in finding.statement
        assert "autorité circulaire" in finding.statement

    def test_the_reader_sentence_claims_no_absence_either(self) -> None:
        """The reader's sentence is a separate surface: it states the recorded
        relation and stops there."""
        finding = _finding(
            [["prop_alpha", "prop_beta"], ["prop_beta", "prop_alpha"]],
            [["prop_alpha", "prop_beta"]],
        )
        assert _ABSENCE not in finding.reader_statement
        assert "Premier passage" in finding.reader_statement

    def test_the_prompt_carries_no_absence_claim(self) -> None:
        """The structured statement reaches the writers: the prompt must not
        carry the claim the record does not support. Here the cycle is held
        (prop_gamma supports prop_alpha), so the statement reaches the writers
        without the figure (review of #4416)."""
        prompt = build_act3_prompt(
            build_act3_evidence(
                _state(
                    [
                        ["prop_alpha", "prop_beta"],
                        ["prop_beta", "prop_alpha"],
                        ["prop_gamma", "prop_alpha"],
                    ],
                    [["prop_alpha", "prop_beta"]],
                )
            )
        )
        assert _ABSENCE not in prompt
        assert "autorité circulaire" not in prompt
        assert "se soutiennent mutuellement" in prompt
        assert "prop_gamma" in prompt


_FIGURE = "autorité circulaire"
_MUTUAL = "se soutiennent mutuellement"


class TestAHeldCycleIsNotACircularAuthority:
    """Review of #4416 — « A et B se soutiennent mutuellement (autorité
    circulaire), C soutient A » named a circular authority and, in the same
    breath, what holds it. A cycle the record shows held by an outside
    support is a support cycle: the words are left out. They stay when no
    outside support is recorded, and their absence is never a claim that
    there is none."""

    def test_the_words_are_absent_when_an_outside_support_is_recorded(self) -> None:
        finding = _finding(
            [
                ["prop_alpha", "prop_beta"],
                ["prop_beta", "prop_alpha"],
                ["prop_gamma", "prop_alpha"],
            ],
            [["prop_alpha", "prop_beta"]],
        )
        assert _FIGURE not in finding.statement
        assert _MUTUAL in finding.statement
        assert "prop_gamma" in finding.statement

    def test_the_words_are_present_when_no_outside_support_is_recorded(self) -> None:
        finding = _finding(
            [["prop_alpha", "prop_beta"], ["prop_beta", "prop_alpha"]],
            [["prop_alpha", "prop_beta"]],
        )
        assert _FIGURE in finding.statement
        assert _MUTUAL in finding.statement

    def test_the_words_are_present_when_no_support_is_recorded(self) -> None:
        """No edge at all: nothing holds the cycle in the record, and the
        phrase does not turn that into the absence of a holder."""
        finding = _finding([], [["prop_alpha", "prop_beta"]])
        assert _FIGURE in finding.statement

    def test_the_held_form_reaches_the_writers_without_the_words(self) -> None:
        prompt = build_act3_prompt(
            build_act3_evidence(
                _state(
                    [
                        ["prop_alpha", "prop_beta"],
                        ["prop_beta", "prop_alpha"],
                        ["prop_gamma", "prop_alpha"],
                    ],
                    [["prop_alpha", "prop_beta"]],
                )
            )
        )
        assert _FIGURE not in prompt
        assert _MUTUAL in prompt

    def test_the_figure_reaches_the_writers_when_nothing_is_recorded(self) -> None:
        prompt = build_act3_prompt(
            build_act3_evidence(
                _state(
                    [["prop_alpha", "prop_beta"], ["prop_beta", "prop_alpha"]],
                    [["prop_alpha", "prop_beta"]],
                )
            )
        )
        assert _FIGURE in prompt
