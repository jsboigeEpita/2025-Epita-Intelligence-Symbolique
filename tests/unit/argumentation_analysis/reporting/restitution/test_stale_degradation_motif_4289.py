"""#4289 — an act rewritten without a motif leaves no motif of the failed pass behind.

Night of 28/12, engine ``conversational`` (cycle d9): the three acts failed at
22:04Z (0 character, status ``unavailable``, one degradation motif each) and
were woven again at 00:57Z (4 216 / 6 873 / 5 936 characters, three answers
200). The state kept the first pass's "unavailable" motif: the reader was told
an act was degraded while its text was thousands of characters long.

The rule: **the entry of an act IS that act's motifs** — it is written when
the act records some, and removed when a woven act records none. The two lanes
(pipeline and conversational) keep the same semantics; the agreement is pinned
here, not by shared code.
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from argumentation_analysis.reporting.restitution.act1_framing_plugin import Act1Result
from argumentation_analysis.reporting.restitution.act2_narrative_plugin import (
    Act2Result,
)
from argumentation_analysis.reporting.restitution.act3_conclusion_plugin import (
    Act3Result,
)
from argumentation_analysis.reporting.restitution.conversational_adapter import (
    _persist_act,
    generate_and_render_for_conversational_state,
)

_MOTIF = {"act2_narrative": "Axe qualité non concluable ici — vertus tues, fail-loud."}
_MOTIF_TEXT = "vertus tues"
_ACT2 = (
    "### Le mouvement ad hominem\n\nLe premier mouvement disqualifie l'adversaire "
    "plutôt que sa position; le solveur confirme l'inconsistance."
)


def _stub_state(**fields: object) -> SimpleNamespace:
    base = dict(
        act1_framing="",
        act2_narrative="",
        act3_conclusion="",
        source_metadata={},
        identified_arguments={},
        identified_fallacies={},
        argument_quality_scores={},
        counter_arguments=[],
        dung_frameworks={},
        propositional_analysis_results=[],
        fol_analysis_results=[],
        narrative_synthesis="",
        restitution_acts_degraded={},
    )
    base.update(fields)
    return SimpleNamespace(**base)


def _builders(act2_degraded: dict[str, str] | None):
    """The three act builders; only Acte II carries a motif when asked."""
    return (
        patch(
            "argumentation_analysis.reporting.restitution.conversational_adapter."
            "build_act1_framing",
            new=AsyncMock(return_value=Act1Result(narrative="Acte I", status="woven")),
        ),
        patch(
            "argumentation_analysis.reporting.restitution.conversational_adapter."
            "build_act2_narrative",
            new=AsyncMock(
                return_value=Act2Result(
                    narrative=_ACT2,
                    status="woven",
                    degraded=dict(act2_degraded or {}),
                )
            ),
        ),
        patch(
            "argumentation_analysis.reporting.restitution.conversational_adapter."
            "build_act3_conclusion",
            new=AsyncMock(
                return_value=Act3Result(narrative="Acte III", status="woven")
            ),
        ),
    )


class TestConversationalLane:
    def test_the_motif_of_the_rewritten_act_is_removed(self):
        """The direct regression: the entry of an act IS that act's motifs."""
        state = _stub_state()
        _persist_act(state, "act2_narrative", "", "unavailable", dict(_MOTIF))
        assert state.restitution_acts_degraded == {"act2_narrative": _MOTIF}

        # the act is woven again, and records no motif of its own
        _persist_act(state, "act2_narrative", _ACT2, "woven", {})
        assert "act2_narrative" not in state.restitution_acts_degraded

    def test_the_other_acts_are_untouched(self):
        state = _stub_state()
        _persist_act(state, "act1_framing", "Acte I", "woven", {"act1_framing": "x"})
        _persist_act(state, "act2_narrative", "", "unavailable", dict(_MOTIF))
        _persist_act(
            state, "act3_conclusion", "Acte III", "woven", {"act3_conclusion": "y"}
        )

        _persist_act(state, "act2_narrative", _ACT2, "woven", {})

        assert state.restitution_acts_degraded == {
            "act1_framing": {"act1_framing": "x"},
            "act3_conclusion": {"act3_conclusion": "y"},
        }

    def test_a_failed_act_keeps_what_it_said(self):
        """The twin's rule: only a woven act removes the entry.

        An act that failed again still has no reason of its own — the reason
        of the earlier failure is still true, and the reader is told the act
        is degraded.
        """
        state = _stub_state()
        _persist_act(state, "act2_narrative", "", "unavailable", dict(_MOTIF))
        _persist_act(state, "act2_narrative", "", "unavailable", {})
        assert state.restitution_acts_degraded == {"act2_narrative": _MOTIF}

    async def test_the_reader_no_longer_sees_the_degradation(self):
        """End-to-end: the report of the rewritten act carries no motif."""
        state = _stub_state(source_metadata={"corpus_id": "doc_A"})
        p1, p2, p3 = _builders(_MOTIF)
        with p1, p2, p3:
            first = await generate_and_render_for_conversational_state(
                state, "ignored", llm_callable=AsyncMock(return_value="ok")
            )
        assert _MOTIF_TEXT in first.markdown
        assert state.restitution_acts_degraded == {"act2_narrative": _MOTIF}

        p1, p2, p3 = _builders(None)
        with p1, p2, p3:
            second = await generate_and_render_for_conversational_state(
                state, "ignored", llm_callable=AsyncMock(return_value="ok")
            )
        assert state.restitution_acts_degraded == {}
        assert _MOTIF_TEXT not in second.markdown


class TestPipelineLane:
    """The twin (``state_writers._persist_act_degraded_reasons``) must agree."""

    def test_the_motif_of_the_rewritten_act_is_removed(self):
        from argumentation_analysis.orchestration.state_writers import (
            _persist_act_degraded_reasons,
        )

        state = _stub_state()
        _persist_act_degraded_reasons(
            state,
            "act2_narrative",
            {
                "act2_narrative": "",
                "status": "unavailable",
                "degraded_reasons": dict(_MOTIF),
            },
        )
        assert state.restitution_acts_degraded == {"act2_narrative": _MOTIF}

        _persist_act_degraded_reasons(
            state,
            "act2_narrative",
            {"act2_narrative": _ACT2, "status": "woven", "degraded_reasons": {}},
        )
        assert "act2_narrative" not in state.restitution_acts_degraded

    def test_a_failed_act_keeps_what_it_said(self):
        from argumentation_analysis.orchestration.state_writers import (
            _persist_act_degraded_reasons,
        )

        state = _stub_state()
        _persist_act_degraded_reasons(
            state,
            "act2_narrative",
            {
                "act2_narrative": "",
                "status": "unavailable",
                "degraded_reasons": dict(_MOTIF),
            },
        )
        _persist_act_degraded_reasons(
            state,
            "act2_narrative",
            {"act2_narrative": "", "status": "unavailable", "degraded_reasons": {}},
        )
        assert state.restitution_acts_degraded == {"act2_narrative": _MOTIF}


class TestTheTwoLanesAgree:
    def test_the_same_rewrite_leaves_the_same_mapping(self):
        """The property the two lanes share — #1618's twin test, extended."""
        from argumentation_analysis.orchestration.state_writers import (
            _persist_act_degraded_reasons,
        )

        conv = _stub_state()
        _persist_act(conv, "act2_narrative", "", "unavailable", dict(_MOTIF))
        _persist_act(conv, "act2_narrative", _ACT2, "woven", {})

        pipe = _stub_state()
        _persist_act_degraded_reasons(
            pipe,
            "act2_narrative",
            {
                "act2_narrative": "",
                "status": "unavailable",
                "degraded_reasons": dict(_MOTIF),
            },
        )
        _persist_act_degraded_reasons(
            pipe,
            "act2_narrative",
            {"act2_narrative": _ACT2, "status": "woven", "degraded_reasons": {}},
        )

        assert conv.restitution_acts_degraded == pipe.restitution_acts_degraded == {}
