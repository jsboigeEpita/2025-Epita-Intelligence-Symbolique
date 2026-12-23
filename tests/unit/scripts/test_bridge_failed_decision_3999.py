"""A failure diagnostic is not an analytical verdict (#3999)."""

import inspect
import socket

import pytest

from argumentation_analysis.core.capability_registry import CapabilityRegistry
from argumentation_analysis.orchestration.hierarchical import orchestrator
from scripts import compare_orchestration_modes as compare


@pytest.mark.asyncio
async def test_real_bridge_required_phase_failure_does_not_decide(monkeypatch):
    attempted = []

    def no_network(*args, **kwargs):
        attempted.append(True)
        raise AssertionError("network forbidden in this witness")

    monkeypatch.setattr(socket.socket, "connect", no_network)
    monkeypatch.setattr(socket.socket, "connect_ex", no_network)
    original_find = CapabilityRegistry.find_for_capability
    injected = []

    def fail_at_execution(registry, capability):
        caller = inspect.currentframe().f_back
        if (
            capability == "fact_extraction"
            and caller.f_code.co_name == "_execute_phase"
        ):
            phase = caller.f_locals["phase"]
            injected.append(phase.optional)
            return []
        return original_find(registry, capability)

    monkeypatch.setattr(CapabilityRegistry, "find_for_capability", fail_at_execution)
    original = orchestrator.run_hierarchical_analysis
    captured = {}

    async def record(*args, **kwargs):
        result = await original(*args, **kwargs)
        captured.update(result)
        return result

    monkeypatch.setattr(orchestrator, "run_hierarchical_analysis", record)
    result = await compare.run_hierarchical_bridge_mode(
        "Une proposition synthétique et une objection.",
        "synthetic",
        max_wall_seconds=None,
    )
    assert not attempted, "the engine attempted a network connection"
    assert injected == [False]
    assert captured["summary"]["failed"] == 1
    assert captured["summary"]["completed"] == 0
    assert captured["conclusion"]
    assert result.phases_completed == 0
    assert not compare._compute_decides(result)
    assert result.extra_metrics["bridge_diagnostic"] == captured["conclusion"]


@pytest.mark.asyncio
@pytest.mark.parametrize("summary", [{"completed": 1, "failed": 1}, {}])
async def test_productive_or_unmeasured_bridge_is_not_erased(monkeypatch, summary):
    async def synthetic_bridge(**kwargs):
        return {"summary": summary, "conclusion": "A substantive conclusion."}

    monkeypatch.setattr(orchestrator, "run_hierarchical_analysis", synthetic_bridge)
    result = await compare.run_hierarchical_bridge_mode(
        "Texte synthétique.", "synthetic", max_wall_seconds=None
    )
    assert compare._compute_decides(result)
    assert result.extra_metrics["verdict_artifact"] == "A substantive conclusion."
