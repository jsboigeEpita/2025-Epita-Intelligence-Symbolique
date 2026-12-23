"""Controls for the private-state paired JTMS seating replay."""

from types import SimpleNamespace

import pytest

from scripts.panel import jtms_support_seats_replay as instrument


def test_support_counts_distinguish_gains_losses_and_displaced_units():
    pairs = {("a", "b"), ("b", "c"), ("c", "d"), ("a", "missing")}
    result = instrument.support_counts(
        {"a", "b", "c", "d"}, pairs, {"a", "b"}, {"b", "c", "d"}
    )
    assert result == {
        "eligible": 3,
        "old_kept": 1,
        "new_kept": 2,
        "gained": 2,
        "lost": 1,
        "old_units_out": 1,
    }


def test_only_true_to_non_true_drops_are_counted():
    events = [
        ("a", {"a": (True, False), "b": (True, None), "c": (None, False)}),
        ("d", {"b": (None, True), "d": (True, False)}),
    ]
    assert instrument.transition_counts(events, {"a", "b", "d"}) == {
        "retractions": 2,
        "trigger_drops": 2,
        "other_belief_drops": 1,
        "other_argument_drops": 1,
    }


def test_missing_phase_ranks_use_all_stored_records():
    state = {
        "identified_fallacies": {
            "x": {"phase_index": 1, "target_argument_id": "a"},
            "y": {"phase_index": 4, "target_argument_id": "b"},
        }
    }
    context, order = instrument.reconstructed_context(state)
    assert "unavailable" in order
    assert [
        f["target_argument"]
        for f in context["phase_hierarchical_fallacy_output"]["fallacies"]
    ] == ["a", "b"]


async def test_same_context_and_only_selection_changes(monkeypatch):
    units = [SimpleNamespace(unit_id=str(i)) for i in range(35)]
    monkeypatch.setattr(
        instrument.replay,
        "_selection",
        lambda: SimpleNamespace(merged_population_units=lambda _: units),
    )
    seen = []
    original_selector = lambda _state, population, n, *_args: SimpleNamespace(
        selected=population[:n]
    )
    original_support = lambda _state, population, n, _pairs, *_args, **_kw: (
        SimpleNamespace(selected=population[-n:]),
        {},
    )
    monkeypatch.setattr(instrument.ic, "formal_lens_selection", original_selector)
    monkeypatch.setattr(instrument.ic, "jtms_support_selection", original_support)

    async def invoke(_text, context):
        seen.append(context["phase_hierarchical_fallacy_output"])
        state = context["_state_object"]
        baseline = instrument.ic.formal_lens_selection(state, units, 30, "")
        instrument.ic.jtms_support_selection(state, units, 30, [], baseline=baseline)
        return {}

    monkeypatch.setattr(instrument.ic, "_invoke_jtms", invoke)
    original_validity = instrument.JTMS.set_belief_validity
    state = {
        "identified_fallacies": {"x": {"phase_index": 3, "target_argument_id": "a"}}
    }
    result = await instrument.replay_one(state)
    assert result["status"] == "paired"
    assert (result["old_seats"], result["new_seats"]) == (10, 30)
    assert seen[0] == seen[1]
    assert instrument.ic.formal_lens_selection is original_selector
    assert instrument.JTMS.set_belief_validity is original_validity


async def test_real_jtms_cascade_is_seen_in_both_columns(monkeypatch):
    units = [SimpleNamespace(unit_id="a"), SimpleNamespace(unit_id="b")]
    monkeypatch.setattr(
        instrument.replay,
        "_selection",
        lambda: SimpleNamespace(merged_population_units=lambda _: units),
    )
    monkeypatch.setattr(
        instrument.ic,
        "formal_lens_selection",
        lambda _state, population, _n, *_args: SimpleNamespace(selected=population),
    )

    async def invoke(_text, context):
        instrument.ic.formal_lens_selection(context["_state_object"], units, 10, "")
        jtms = instrument.JTMS()
        jtms.add_belief("a:source")
        jtms.add_belief("b:derived")
        jtms.add_justification(["a:source"], [], "b:derived")
        jtms.set_belief_validity("a:source", True)
        jtms.enable_tracing()
        jtms.set_belief_validity("a:source", False)
        return {}

    monkeypatch.setattr(instrument.ic, "_invoke_jtms", invoke)
    result = await instrument.replay_one({})
    assert result["old_drops"]["other_argument_drops"] == 1
    assert result["new_drops"]["other_argument_drops"] == 1


async def test_hooks_restore_on_exception(monkeypatch):
    monkeypatch.setattr(
        instrument.replay,
        "_selection",
        lambda: SimpleNamespace(
            merged_population_units=lambda _: [SimpleNamespace(unit_id="a")]
        ),
    )
    original_selector = instrument.ic.formal_lens_selection
    original_validity = instrument.JTMS.set_belief_validity

    async def fail(*_args):
        raise RuntimeError("synthetic failure")

    monkeypatch.setattr(instrument.ic, "_invoke_jtms", fail)
    with pytest.raises(RuntimeError, match="synthetic failure"):
        await instrument.replay_one({})
    assert instrument.ic.formal_lens_selection is original_selector
    assert instrument.JTMS.set_belief_validity is original_validity
