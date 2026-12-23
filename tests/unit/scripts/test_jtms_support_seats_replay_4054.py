"""Controls for the private-state JTMS support-seat replay."""

from scripts.panel.jtms_support_seats_replay import (
    belief_control,
    canonical_chain,
    support_counts,
    transition_counts,
)


def test_support_counts_distinguish_gains_losses_and_displaced_units():
    pairs = {("a", "b"), ("b", "c"), ("c", "d"), ("a", "missing")}
    result = support_counts({"a", "b", "c", "d"}, pairs, {"a", "b"}, {"b", "c", "d"})
    assert result == {
        "eligible": 3,
        "old_kept": 1,
        "new_kept": 2,
        "gained": 2,
        "lost": 1,
        "old_units_out": 1,
    }


def test_belief_control_matches_names_and_keeps_none_distinct_from_false():
    recorded = {
        "stored_1": {"name": "a", "valid": None},
        "stored_2": {"name": "other", "valid": True},
    }
    assert belief_control(recorded, {"a": {"valid": None}}) == {
        "status": "ok",
        "missing": 0,
        "changed": 0,
        "other_recorded": 1,
    }
    assert belief_control(recorded, {"a": {"valid": False}})["status"] == "FAILED"
    assert belief_control(recorded, {"missing": {"valid": True}})["missing"] == 1
    recorded["stored_3"] = {"name": "a", "valid": None}
    assert belief_control(recorded, {"a": {"valid": None}})["status"] == "uncitable"
    assert (
        belief_control({"x": {"name": "a"}}, {"a": {"valid": None}})["status"]
        == "uncitable"
    )
    assert (
        belief_control({"x": {"name": "a", "valid": 0}}, {"a": {"valid": False}})[
            "status"
        ]
        == "uncitable"
    )
    assert (
        belief_control({"x": {"name": "a", "valid": None}}, {"a": {}})["status"]
        == "uncitable"
    )


def test_transition_counts_preserve_each_event_not_only_final_state():
    events = [
        ("a", {"a": (True, False), "b": (True, None)}),
        ("c", {"b": (None, True), "c": (True, False)}),
    ]
    assert transition_counts(events) == {
        "assignments": 2,
        "transitions": 4,
        "other_belief_transitions": 2,
    }


def test_chain_comparison_ignores_prose_but_not_triggers_or_cascades():
    left = [{"trigger": "a", "cascaded": ["c", "b"], "reason": "x"}]
    right = [{"trigger": "a", "cascaded": ["b", "c"], "reason": "y"}]
    assert canonical_chain(left) == canonical_chain(right)
    right[0]["trigger"] = "b"
    assert canonical_chain(left) != canonical_chain(right)


async def test_replay_refuses_missing_historical_records_and_restores_hooks(
    monkeypatch,
):
    from types import SimpleNamespace
    from scripts.panel import jtms_support_seats_replay as instrument

    unit = SimpleNamespace(unit_id="a")
    selection = SimpleNamespace(selected=[unit])
    monkeypatch.setattr(
        instrument.replay,
        "_selection",
        lambda: SimpleNamespace(merged_population_units=lambda _: [unit]),
    )
    monkeypatch.setattr(instrument.replay, "_jtms_context", lambda _: ({}, None))
    monkeypatch.setattr(instrument.replay, "recorded_ids", lambda *_: ["a"])
    original_selector = lambda *_args, **_kwargs: selection
    monkeypatch.setattr(instrument.ic, "formal_lens_selection", original_selector)
    monkeypatch.setattr(
        instrument.ic, "jtms_support_selection", lambda *_args: (selection, {})
    )
    result = {
        "beliefs": {"a": {"valid": True}},
        "applied_fallacy_indexes": [],
        "retraction_chain": [],
        "counterfactual_withdrawals": [],
    }
    namespace = {"formal_lens_selection": original_selector}

    async def before(*_args):
        namespace["formal_lens_selection"]()
        return result

    async def after(*_args):
        instrument.ic.formal_lens_selection()
        return result

    monkeypatch.setattr(instrument.ic, "_invoke_jtms", after)
    saved_method = instrument.JTMS.set_belief_validity
    state = {"jtms_beliefs": {"x": {"name": "a", "valid": True}}}
    measured = await instrument.replay_one(state, namespace, before)
    assert measured["status"] == "uncitable"
    assert measured["controls"]["chain"] is False
    assert measured["controls"]["withdrawals"] is False
    assert measured["new_transitions"] is None
    assert instrument.ic.formal_lens_selection is original_selector
    assert instrument.JTMS.set_belief_validity is saved_method
    state.update(jtms_retraction_chain=[], jtms_counterfactual_withdrawals=[])
    measured = await instrument.replay_one(state, namespace, before)
    assert measured["status"] == "controlled"
    assert measured["chain_changed"] is False
