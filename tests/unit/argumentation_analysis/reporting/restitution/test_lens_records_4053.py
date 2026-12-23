"""Provenance witnesses for lens signals (#4053)."""

from argumentation_analysis.reporting.restitution import lens_convergence as lc


def test_bipolar_records_preserve_support_edge_orientation():
    state = {"bipolar_results": [{"supports": [["a", "b"], ["a", "c"]]}]}
    signal = lc._bipolar_signals(state, {"a", "b", "c"})["a"][0]
    assert set(signal.records) == {
        ("unit:a", "unit:b", "support"),
        ("unit:a", "unit:c", "support"),
    }


def test_aspic_records_require_identified_sources():
    state = {
        "aspic_results": [
            {
                "attacks": [
                    {
                        "scope": "rebut",
                        "target": "b",
                        "attacker_premises": ["a", "unknown"],
                    }
                ],
                "aspic_undercut_decisions": [
                    {"target_unit": "b", "counter_id": "ca_3"},
                    {"target_unit": "b"},
                ],
            }
        ]
    }
    signals = lc._aspic_signals(state, {"a", "b"})["b"]
    assert signals[0].records == (("unit:a", "unit:b", "attack"),)
    assert signals[1].records == (("counter:ca_3", "unit:b", "attack"),)
    assert signals[2].records == ()


def test_dung_records_only_grounded_attackers_from_valid_native_graphs():
    frame = {
        "name": "verification_grounded",
        "arguments": ["a", "b", "c"],
        "attacks": [["a", "b"], ["b", "c"]],
        "extensions": {"all_members": ["a", "c"]},
    }
    state = lc._state_view({"dung_frameworks": {"f": frame}})
    signals = lc._dung_signals(state, {"a", "b", "c"})
    assert signals["b"][0].records == (("unit:a", "unit:b", "attack"),)
    assert "c" not in signals
    frame["extensions"] = None
    assert lc._dung_signals(state, {"a", "b", "c"}) == {}


def test_matching_requires_distinct_records_per_lens():
    r1 = ("unit:a", "unit:x", "attack")
    r2 = ("unit:b", "unit:x", "attack")
    r3 = ("unit:c", "unit:x", "attack")

    def signal(lens, *records):
        return lc.LensSignal(lens=lens, roles=(), detail="", records=records)

    competing = [signal("a", r1), signal("b", r1), signal("c", r2, r3)]
    assert len(lc._independent_signals(competing)) == 2
    assert len(lc._independent_signals([signal("a", r1, r2, r3)])) == 1
    assert (
        len(
            lc._independent_signals(
                [signal("a", r1, r2), signal("b", r1), signal("c", r3)]
            )
        )
        == 3
    )
    assert lc._independent_signals([signal("a")]) == []
