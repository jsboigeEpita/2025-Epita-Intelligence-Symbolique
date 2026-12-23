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
