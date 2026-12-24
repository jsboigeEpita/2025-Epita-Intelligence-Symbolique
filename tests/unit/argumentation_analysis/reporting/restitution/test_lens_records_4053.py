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


def test_resolver_excludes_shared_and_unidentified_records():
    lenses = (lc.LENS_ASPIC, lc.LENS_DELP, lc.LENS_DUNG)
    routes = {name: lc.LensRoute(name, lc.ROUTE_OWN_FORM, 1, 1) for name in lenses}
    r1 = ("unit:a", "unit:x", "attack")
    r2 = ("delp:q", "unit:x", "verdict")
    r3 = ("unit:b", "unit:x", "attack")

    def sig(lens, *records):
        return lc.LensSignal(lens, (lc.ROLE_FRAGILE,), "", records=records)

    shared = [sig(lenses[0], r1), sig(lenses[1], r2, r3), sig(lenses[2], r1)]
    assert lc.resolve_convergences({}, routes, signals={"x": shared}) == []
    independent = [sig(lenses[0], r1), sig(lenses[1], r2), sig(lenses[2], r3)]
    assert len(lc.resolve_convergences({}, routes, signals={"x": independent})) == 1
    assert (
        lc.resolve_convergences(
            {}, routes, signals={"x": independent[:2] + [sig(lenses[2])]}
        )
        == []
    )


def test_convergence_depends_on_shared_record_table(monkeypatch):
    lenses = (lc.LENS_DELP, lc.LENS_DUNG, lc.LENS_FALLACY)
    routes = {name: lc.LensRoute(name, lc.ROUTE_OWN_FORM, 1, 1) for name in lenses}
    signals = [
        lc.LensSignal(lens, (lc.ROLE_FRAGILE,), "", records=((source, "unit:x", kind),))
        for lens, source, kind in (
            (lc.LENS_DELP, "delp:q", "verdict"),
            (lc.LENS_DUNG, "unit:a", "attack"),
            (lc.LENS_FALLACY, "fallacy:f", "detection"),
        )
    ]
    assert len(lc.resolve_convergences({}, routes, signals={"x": signals})) == 1
    monkeypatch.setattr(lc, "lens_record_table", lambda _: ({}, {}))
    assert lc.resolve_convergences({}, routes, signals={"x": signals}) == []


def test_record_table_retains_shared_readers_and_missing_emitted_signals():
    record = ("unit:a", "unit:b", "attack")
    signals = {
        "b": [
            lc.LensSignal(lc.LENS_DUNG, (), "", records=(record,)),
            lc.LensSignal(lc.LENS_ASPIC, (), "", records=(record,)),
            lc.LensSignal(lc.LENS_JTMS, (), ""),
        ]
    }
    readers, unidentified = lc.lens_record_table(signals)
    assert readers == {record: {lc.LENS_DUNG, lc.LENS_ASPIC}}
    assert unidentified == {lc.LENS_JTMS: 1}


def test_aspic_and_dung_same_attack_is_one_record_but_counter_is_distinct():
    frame = {
        "name": "verification_grounded",
        "arguments": ["a", "b"],
        "attacks": [["a", "b"]],
        "extensions": {"all_members": ["a"]},
    }
    state = lc._state_view(
        {
            "dung_frameworks": {"f": frame},
            "aspic_results": [
                {
                    "attacks": [
                        {"scope": "rebut", "target": "b", "attacker_premises": ["a"]}
                    ],
                    "aspic_undercut_decisions": [
                        {"target_unit": "b", "counter_id": "ca_3"},
                        {"target_unit": "b", "counter_id": "ca_3"},
                    ],
                }
            ],
        }
    )
    signals = (
        lc._dung_signals(state, {"a", "b"})["b"]
        + lc._aspic_signals(state, {"a", "b"})["b"]
    )
    table, unidentified = lc.lens_record_table({"b": signals})
    assert table == {
        ("unit:a", "unit:b", "attack"): {lc.LENS_DUNG, lc.LENS_ASPIC},
        ("counter:ca_3", "unit:b", "attack"): {lc.LENS_ASPIC},
    }
    assert unidentified == {}


def test_fallacy_sourced_undercut_is_not_independent_of_detection():
    from argumentation_analysis.orchestration.invoke_callables import _pl_atom

    counter = {
        "id": "ca_1",
        "target_arg_id": "a",
        "counter_content": "an invented objection",
        "original_argument": "[FALLACY: example] an invented justification",
    }
    state = {
        "identified_fallacies": {
            "f1": {
                "type": "example",
                "justification": "an invented justification",
                "target_argument_id": "a",
            }
        },
        "counter_arguments": [counter],
        "aspic_results": [
            {
                "aspic_undercut_decisions": [
                    {
                        "target_unit": "a",
                        "counter_atom": _pl_atom(
                            counter["counter_content"], prefix="wk_ca"
                        ),
                        "counter_id": "#0",
                    }
                ]
            }
        ],
    }
    fallacy = lc._fallacy_signals(state, {"a"})["a"][0]
    aspic = lc._aspic_signals(state, {"a"})["a"][0]
    delp = lc.LensSignal(
        lc.LENS_DELP, (lc.ROLE_FRAGILE,), "", records=(("delp:q", "unit:a", "verdict"),)
    )
    routes = {
        name: lc.LensRoute(name, lc.ROUTE_OWN_FORM, 1, 1)
        for name in (lc.LENS_ASPIC, lc.LENS_FALLACY, lc.LENS_DELP)
    }
    assert aspic.records == fallacy.records
    second_fallacy = lc.LensSignal(
        lc.LENS_FALLACY,
        (lc.ROLE_FRAGILE,),
        "",
        records=(("fallacy:f2", "unit:a", "detection"),),
    )
    readers, _ = lc.lens_record_table({"a": [aspic, fallacy, second_fallacy, delp]})
    assert lc.LENS_ASPIC in readers[aspic.records[0]]
    assert not lc.resolve_convergences(
        {}, routes, signals={"a": [aspic, fallacy, second_fallacy, delp]}
    )
    assert not lc.resolve_convergences(
        {}, routes, signals={"a": [aspic, fallacy, delp]}
    )
    counter["original_argument"] = "an unrelated argument"
    aspic = lc._aspic_signals(state, {"a"})["a"][0]
    assert (
        len(
            lc.resolve_convergences(
                {}, routes, signals={"a": [aspic, fallacy, second_fallacy, delp]}
            )
        )
        == 1
    )
    counter["source_fallacy_id"] = "f1"
    assert lc._aspic_signals(state, {"a"})["a"][0].records == fallacy.records
    counter["source_fallacy_id"] = "missing"
    assert not lc._aspic_signals(state, {"a"})["a"][0].records
    del counter["source_fallacy_id"]
    counter["original_argument"] = "[FALLACY: example] an invented justification"
    state["identified_fallacies"]["f2"] = dict(state["identified_fallacies"]["f1"])
    assert not lc._aspic_signals(state, {"a"})["a"][0].records
    del state["identified_fallacies"]["f2"]
    state["counter_arguments"].append(dict(counter, id="ca_2"))
    assert not lc._aspic_signals(state, {"a"})["a"][0].records


def test_missing_fallacy_identity_is_unidentified():
    state = {
        "identified_arguments": {"a": {}},
        "identified_fallacies": {
            None: {"target_argument_id": "a"},
            "": {"target_argument_id": "a"},
        },
    }
    signals = lc.lens_signals(state)
    _, unidentified = lc.lens_record_table(signals)
    assert len(signals["a"]) == 2
    assert all(not signal.records for signal in signals["a"])
    assert unidentified[lc.LENS_FALLACY] == 2
