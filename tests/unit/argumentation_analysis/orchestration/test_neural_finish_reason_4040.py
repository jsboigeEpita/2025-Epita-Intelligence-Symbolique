"""Self-hosted fallacy attempt accounting uses provider metadata, not token guesses."""

import asyncio
import logging
from types import SimpleNamespace

import pytest

from argumentation_analysis.orchestration.invoke_callables import (
    _summarize_neural_finish_reasons,
)
from argumentation_analysis.orchestration.state_writers import _write_camembert_to_state
from argumentation_analysis.plugins.fallacy_workflow_plugin import FallacyWorkflowPlugin


@pytest.mark.asyncio
async def test_attempts_record_reasons_errors_and_cancellation():
    plugin = object.__new__(FallacyWorkflowPlugin)
    plugin.finish_reason_events = []
    plugin.logger = logging.getLogger(__name__)
    plugin._cap_state = {}

    async def response(_):
        return [
            SimpleNamespace(
                finish_reason="length",
                inner_content=SimpleNamespace(model="served-model"),
            ),
            SimpleNamespace(
                finish_reason=None, inner_content=SimpleNamespace(model=None)
            ),
        ]

    async def failed(_):
        raise ValueError("synthetic failure")

    async def cancelled(_):
        raise asyncio.CancelledError()

    await plugin._llm_call_with_cap_refusal(response, None, "one-shot")
    with pytest.raises(ValueError):
        await plugin._llm_call_with_cap_refusal(failed, None, "one-shot")
    with pytest.raises(asyncio.CancelledError):
        await plugin._llm_call_with_cap_refusal(cancelled, None, "wide-net")

    assert plugin.finish_reason_events[0]["served_models"] == ["served-model", None]
    counts = _summarize_neural_finish_reasons(plugin.finish_reason_events)
    assert counts["one-shot"] == {
        "attempts": 2,
        "statuses": {"response": 1, "error": 1},
        "reasons": {"length": 1, "unknown": 1},
        "models": {"served-model": 1, "unknown": 1},
    }
    assert counts["wide-net"] == {
        "attempts": 1,
        "statuses": {"cancelled": 1},
        "reasons": {},
        "models": {},
    }


def test_multiple_choices_count_model_once_per_attempt():
    events = [
        {
            "phase": "one-shot",
            "status": "response",
            "finish_reasons": ["stop", "stop"],
            "served_models": ["served-model", "served-model"],
        }
    ]
    counts = _summarize_neural_finish_reasons(events)["one-shot"]
    assert counts["reasons"] == {"stop": 2}
    assert counts["models"] == {"served-model": 1}


def test_writer_keeps_observations_even_without_detections():
    events = [{"phase": "one-shot", "status": "response", "finish_reasons": ["stop"]}]
    counts = _summarize_neural_finish_reasons(events)
    state = SimpleNamespace()
    _write_camembert_to_state(
        {
            "detected_fallacies": {},
            "finish_reason_events": events,
            "finish_reason_counts": counts,
        },
        state,
        {},
    )
    assert state.neural_finish_reason_events == events
    assert state.neural_finish_reason_counts == counts


def test_state_snapshot_carries_both_records():
    from argumentation_analysis.core.shared_state import UnifiedAnalysisState

    state = UnifiedAnalysisState("synthetic text")
    events = [{"phase": "one-shot", "status": "response", "finish_reasons": ["length"]}]
    counts = _summarize_neural_finish_reasons(events)
    _write_camembert_to_state(
        {
            "detected_fallacies": {},
            "finish_reason_events": events,
            "finish_reason_counts": counts,
        },
        state,
        {},
    )
    snapshot = state.get_state_snapshot()
    assert snapshot["neural_finish_reason_events"] == events
    assert snapshot["neural_finish_reason_counts"] == counts


@pytest.mark.parametrize("reason", ["stop", "length", "tool_calls", None])
def test_cache_roundtrip_preserves_finish_reason(reason):
    import json
    from semantic_kernel.contents import ChatMessageContent
    from argumentation_analysis.services.llm_cache import (
        _deserialize_response,
        _serialize_response,
    )

    original = ChatMessageContent(
        role="assistant", content="synthetic", finish_reason=reason
    )
    payload = json.loads(json.dumps(_serialize_response([original])))
    restored = _deserialize_response(payload)[0]
    assert restored.finish_reason == original.finish_reason


def test_cache_roundtrip_preserves_served_model_without_configured_fallback():
    import json
    from semantic_kernel.contents import ChatMessageContent
    from argumentation_analysis.services.llm_cache import (
        _deserialize_response,
        _serialize_response,
    )

    original = ChatMessageContent(
        role="assistant",
        content="synthetic",
        inner_content=SimpleNamespace(model="served-model"),
    )
    restored = _deserialize_response(
        json.loads(json.dumps(_serialize_response([original])))
    )[0]
    assert restored.metadata["cached_served_model"] == "served-model"
    old = _deserialize_response([{"role": "assistant", "content": "synthetic"}])[0]
    assert "cached_served_model" not in (old.metadata or {})


@pytest.mark.asyncio
@pytest.mark.parametrize("served", ["served-model", None])
async def test_cached_model_is_consumed_by_plugin(served):
    import json
    from semantic_kernel.contents import ChatMessageContent
    from argumentation_analysis.services.llm_cache import (
        _deserialize_response,
        _serialize_response,
    )

    original = ChatMessageContent(
        role="assistant",
        content="synthetic",
        inner_content=SimpleNamespace(model=served),
    )
    restored = _deserialize_response(
        json.loads(json.dumps(_serialize_response([original])))
    )
    plugin = object.__new__(FallacyWorkflowPlugin)
    plugin.finish_reason_events = []
    plugin.logger = logging.getLogger(__name__)
    plugin._cap_state = {}

    async def cached_response(_):
        return restored

    await plugin._llm_call_with_cap_refusal(cached_response, None, "one-shot")
    assert plugin.finish_reason_events[0]["served_models"] == [served]
    counts = _summarize_neural_finish_reasons(plugin.finish_reason_events)
    assert counts["one-shot"]["models"] == {served or "unknown": 1}


def test_old_cache_entry_has_unknown_finish_reason():
    from argumentation_analysis.services.llm_cache import _deserialize_response

    restored = _deserialize_response([{"role": "assistant", "content": "synthetic"}])
    assert restored[0].finish_reason is None
