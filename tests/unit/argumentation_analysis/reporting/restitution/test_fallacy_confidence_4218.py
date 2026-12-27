from types import SimpleNamespace

import pytest

from argumentation_analysis.reporting.restitution.fallacy_confidence import (
    is_low,
    order_known,
    parse_value,
)
from argumentation_analysis.reporting.restitution.lens_convergence import (
    _fallacy_signals,
)
from argumentation_analysis.reporting.restitution.act3_conclusion_plugin import (
    _collect_weak_points,
)
from argumentation_analysis.reporting.restitution.appendix import render_appendix
from argumentation_analysis.agents.core.synthesis.deep_synthesis_agent import (
    DeepSynthesisAgent,
)


def test_arms_and_unmeasured_position():
    assert parse_value("") == ""
    assert parse_value("ORDER") == "order"
    with pytest.raises(ValueError):
        parse_value("bogus")
    items = [{"confidence": 0.3}, {}, {"confidence": 0.8}]
    result = order_known(items, lambda item: item.get("confidence"))
    assert result == [items[2], items[1], items[0]]
    assert not is_low({})


def test_all_low_and_unmeasured_are_handled_by_consumers():
    records = {
        "a": {"type": "one", "target_argument_id": "u", "confidence": 0.2},
        "b": {"type": "two", "target_argument_id": "u", "confidence": 0.69},
    }
    state = SimpleNamespace(
        identified_fallacies=records, fallacy_confidence_armed="floor"
    )
    assert _fallacy_signals(state, {"u"}) == {}
    assert _collect_weak_points(records, {}, state=state) == []
    assert "2 détection(s) écartée(s)" in render_appendix(
        {"identified_fallacies": records, "fallacy_confidence_armed": "floor"}
    )
    records["c"] = {"type": "three", "target_argument_id": "u"}
    assert len(_fallacy_signals(state, {"u"})["u"]) == 1
    assert len(_collect_weak_points(records, {}, state=state)) == 1


def test_briefing_orders_and_floors():
    state = SimpleNamespace(
        identified_fallacies={
            "low": {"type": "one", "confidence": 0.2},
            "missing": {"type": "two"},
            "high": {"type": "three", "confidence": 0.8},
        },
        identified_arguments={},
        fallacy_confidence_armed="order",
    )
    briefing = DeepSynthesisAgent.build_artifact_briefing(state, max_items_per_field=2)
    assert "identified_fallacies.high" in briefing
    assert "identified_fallacies.missing" in briefing
    assert "identified_fallacies.low" not in briefing
    state.fallacy_confidence_armed = "floor"
    briefing = DeepSynthesisAgent.build_artifact_briefing(state)
    assert "identified_fallacies.low" not in briefing
    assert "identified_fallacies.missing" in briefing
    state.identified_fallacies = {"low": {"type": "one", "confidence": 0.2}}
    assert "identified_fallacies.low" not in DeepSynthesisAgent.build_artifact_briefing(
        state
    )


def test_act3_confidence_priority_after_claim_sort():
    from argumentation_analysis.reporting.restitution.act3_conclusion_plugin import (
        Act3Evidence,
        StructuringWeakPoint,
        _assemble_act3_prompt,
    )
    from argumentation_analysis.reporting.restitution.carrying_fallacies import (
        CarryingClaim,
        CarryingFallacyReading,
        CarryingFallacyUnit,
    )

    claim = CarryingClaim(role="thesis", index=1)
    carrying = CarryingFallacyReading(
        flagged_units=(CarryingFallacyUnit("lowunit", (claim,)),),
        claims_by_unit={"lowunit": (claim,)},
    )
    evidence = Act3Evidence(
        weak_points=[
            StructuringWeakPoint(
                source="fallacy",
                label="lowlabel",
                target_arg_id="lowunit",
                confidence=0.2,
            ),
            StructuringWeakPoint(
                source="fallacy",
                label="highlabel",
                target_arg_id="highunit",
                confidence=0.9,
            ),
        ],
        carrying_fallacies=carrying,
        fallacy_confidence_armed="order",
    )
    prompt = _assemble_act3_prompt(evidence)
    assert prompt.index("highlabel") < prompt.index("lowlabel")


def test_replay_arm_is_bookkeeping_and_env_is_resolved(monkeypatch):
    from scripts.panel.act_replay_live import BOOKKEEPING, classify, mutations
    from argumentation_analysis.orchestration.unified_pipeline import (
        _resolve_fallacy_confidence,
    )

    monkeypatch.setenv("ARGUMENTATION_FALLACY_CONFIDENCE", "floor")
    assert _resolve_fallacy_confidence(None) == "floor"
    assert _resolve_fallacy_confidence({"fallacy_confidence": "order"}) == "order"
    assert "fallacy_confidence_armed" in BOOKKEEPING
    written, reverted, unexpected = classify(
        mutations({}, {"fallacy_confidence_armed": "floor"})
    )
    assert not written and not unexpected
    assert reverted == ["fallacy_confidence_armed"]
