"""The endpoint's thinking vocabulary is model-specific (#3658 item 46i)."""

import pytest

from argumentation_analysis.services.llm_cache import anthropic_thinking_override


def test_haiku_accepts_disabled(monkeypatch):
    monkeypatch.setenv("LLM_ANTHROPIC_THINKING", "disabled")
    monkeypatch.delenv("LLM_ANTHROPIC_THINKING_BUDGET", raising=False)
    assert anthropic_thinking_override("claude-haiku-5-5") == {"type": "disabled"}


def test_enabled_requires_budget(monkeypatch):
    monkeypatch.setenv("LLM_ANTHROPIC_THINKING", "enabled")
    monkeypatch.delenv("LLM_ANTHROPIC_THINKING_BUDGET", raising=False)
    with pytest.raises(ValueError, match="requires a measured budget"):
        anthropic_thinking_override("claude-haiku-5-5")


def test_haiku_rejects_sonnet_only_value(monkeypatch):
    monkeypatch.setenv("LLM_ANTHROPIC_THINKING", "between_tools")
    with pytest.raises(ValueError, match="claude-haiku-5-5"):
        anthropic_thinking_override("claude-haiku-5-5")


def test_the_refusal_names_the_measured_accepted_values(monkeypatch):
    """#3658 item 57 — the refusal says what was MEASURED accepted.

    « accepted: disabled, enabled » read as the endpoint's whole accepted
    set. On Haiku the probe measured the other modes at 400; on Sonnet the
    entry rests on two modes tried. « measured accepted: … » says exactly
    what was established, on both models — and promises nothing about the
    hidden share (on Haiku, ``enabled`` with a budget is measured accepted
    and the budget is not honoured: R1224, one draw per arm).
    """
    monkeypatch.setenv("LLM_ANTHROPIC_THINKING", "between_tools")

    with pytest.raises(ValueError) as excinfo:
        anthropic_thinking_override("claude-haiku-5-5")

    message = str(excinfo.value)
    assert "measured accepted: disabled, enabled" in message
    assert "; accepted:" not in message


def test_unmeasured_model_names_probe(monkeypatch):
    monkeypatch.setenv("LLM_ANTHROPIC_THINKING", "disabled")
    with pytest.raises(ValueError, match="scripts/.*thinking"):
        anthropic_thinking_override("claude-unmeasured")


def test_budget_is_carried_and_recorded(monkeypatch):
    from argumentation_analysis.evaluation.env_manifest import environment_manifest

    monkeypatch.setattr(
        "argumentation_analysis.evaluation.env_manifest._route_state",
        lambda: {"anthropic": True},
    )
    monkeypatch.setenv("LLM_ANTHROPIC_THINKING", "enabled")
    monkeypatch.setenv("LLM_ANTHROPIC_THINKING_BUDGET", "1024")
    assert anthropic_thinking_override("claude-haiku-5-5") == {
        "type": "enabled",
        "budget_tokens": 1024,
    }
    assert (
        environment_manifest()["overrides"]["pinned_overrides"][
            "LLM_ANTHROPIC_THINKING_BUDGET"
        ]
        == "1024"
    )


@pytest.mark.parametrize(
    "route,mode",
    [
        ({"anthropic": False}, "enabled"),
        ({"anthropic": True}, "disabled"),
        ({"resolution_error": "refused"}, "enabled"),
    ],
)
def test_manifest_names_budget_not_applied(monkeypatch, route, mode):
    from argumentation_analysis.evaluation.env_manifest import _probe_overrides

    monkeypatch.setattr(
        "argumentation_analysis.evaluation.env_manifest._route_state", lambda: route
    )
    monkeypatch.setenv("LLM_ANTHROPIC_THINKING", mode)
    monkeypatch.setenv("LLM_ANTHROPIC_THINKING_BUDGET", "1024")
    budget = _probe_overrides()["pinned_overrides"]["LLM_ANTHROPIC_THINKING_BUDGET"]
    assert budget["value"] == "1024"
    assert (
        "not applied" in budget["verdict"] or "route not resolved" in budget["verdict"]
    )


@pytest.mark.parametrize("budget", ["0", "-1", "invalid"])
def test_invalid_budget_is_refused(monkeypatch, budget):
    monkeypatch.setenv("LLM_ANTHROPIC_THINKING", "enabled")
    monkeypatch.setenv("LLM_ANTHROPIC_THINKING_BUDGET", budget)
    with pytest.raises(ValueError, match="LLM_ANTHROPIC_THINKING_BUDGET"):
        anthropic_thinking_override("claude-haiku-5-5")
