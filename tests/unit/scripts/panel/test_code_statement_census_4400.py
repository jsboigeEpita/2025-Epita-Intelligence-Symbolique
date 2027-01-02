"""Independent penalty check for the #4400 partial statement census."""

from dataclasses import replace
from types import SimpleNamespace

from argumentation_analysis.reporting.restitution.act3_conclusion_plugin import (
    _setaf_finding,
)
from argumentation_analysis.reporting.restitution.specialist_roles import RoleAssignment
from scripts.panel import code_statement_census_4400 as census
from scripts.panel.code_statement_census_4400 import (
    dung_extension_verdict,
    formal_count_verdict,
    measure,
    penalty_verdict,
    quality_percentage_verdict,
    quality_population_verdict,
    setaf_attacker_screen,
    setaf_member_verdict,
)


def test_writer_boundary_excludes_filtered_records_and_preserves_uncertainty(
    monkeypatch,
):
    from argumentation_analysis.reporting.restitution.act3_conclusion_plugin import (
        StructuredArgFinding,
    )

    view = SimpleNamespace()
    act2 = replace(
        census.build_act2_evidence(view),
        role_assignments=[
            RoleAssignment("non_discriminant", "filtered formal", ("PL",)),
            RoleAssignment("corroborant", "visible corroboration", ("a",)),
            RoleAssignment("contradictoire", "changed by labels", ("b",)),
        ],
    )
    act3 = replace(
        census.build_act3_evidence(view),
        structured_findings=[
            StructuredArgFinding("setaf_reasoning", "setaf", "internal", ""),
            StructuredArgFinding(
                "bipolar_argumentation", "bipolar", "internal", "reader text"
            ),
        ],
    )
    counts = census.writer_boundary_screen(
        act2, act3, {"act2": "visible corroboration", "act3": "reader text"}
    )
    assert counts["act2_role_non_discriminant_selected"] == 0
    assert counts["act2_role_corroborant_exact"] == 1
    assert counts["act2_role_contradictoire_unresolved"] == 1
    assert counts["act3_structured_setaf_reasoning_selected"] == 0
    assert counts["act3_structured_bipolar_argumentation_exact"] == 1
    monkeypatch.setattr(census, "global_fallacy_verdict", lambda state, unit: "false")
    visible = census.writer_boundary_screen(
        act2, act3, {"act2": "changed by labels", "act3": ""}, {}
    )
    assert visible["act2_role_contradictoire_recorded_target_false"] == 1
    hidden = census.writer_boundary_screen(act2, act3, {"act2": "", "act3": ""}, {})
    assert hidden["act2_role_contradictoire_recorded_target_false"] == 0
    monkeypatch.setattr(census, "bipolar_template", lambda statement: "pairs")
    monkeypatch.setattr(
        census, "bipolar_pairs_verdict", lambda state, statement: "false"
    )
    structured = census.writer_boundary_screen(
        act2, act3, {"act2": "", "act3": "reader text"}, {}
    )
    assert structured["act3_structured_bipolar_argumentation_recorded_pairs_false"] == 1
    assert hidden["act3_structured_bipolar_argumentation_recorded_pairs_false"] == 0


def test_global_boundary_checks_only_exact_writer_statement(monkeypatch):
    from argumentation_analysis.reporting.restitution.global_projection import (
        GlobalFinding,
    )

    view = SimpleNamespace()
    finding = GlobalFinding("convergence", "visible convergence", ("a", "sophisme"))
    act2 = replace(census.build_act2_evidence(view), global_findings=[finding])
    act3 = replace(census.build_act3_evidence(view), global_findings=[finding])
    monkeypatch.setattr(census, "global_fallacy_verdict", lambda state, unit: "false")
    counts = census.writer_boundary_screen(
        act2, act3, {"act2": "visible convergence", "act3": "renamed"}, {}
    )
    assert counts["act2_global_convergence_recorded_fallacy_false"] == 1
    assert counts["act3_global_convergence_unresolved"] == 1
    assert counts["act3_global_convergence_recorded_fallacy_false"] == 0


def test_global_boundary_tracks_relabelled_actual_prompt(monkeypatch):
    from argumentation_analysis.reporting.restitution.global_projection import (
        GlobalFinding,
    )

    view = SimpleNamespace()
    finding = GlobalFinding(
        "convergence", "arg_12 : evidence converges", ("arg_12", "sophisme")
    )
    act2 = replace(census.build_act2_evidence(view), global_findings=[finding])
    act3 = replace(census.build_act3_evidence(view), global_findings=[finding])
    prompts = {
        "act2": census.build_act2_prompt(act2),
        "act3": census.build_act3_prompt(act3),
    }
    monkeypatch.setattr(census, "global_fallacy_verdict", lambda state, unit: "false")
    counts = census.writer_boundary_screen(act2, act3, prompts, {})
    for act in ("act2", "act3"):
        assert counts[f"{act}_global_convergence_labelled"] == 1
        assert counts[f"{act}_global_convergence_recorded_fallacy_false"] == 1
    prompts["act2"] = "no statement here"
    assert (
        census.writer_boundary_screen(act2, act3, prompts, {})[
            "act2_global_convergence_unresolved"
        ]
        == 1
    )


def test_writer_boundary_tracks_real_speaker_attribution(monkeypatch):
    document = (
        "MEUNIER.\n\nLe moulin tourne depuis hier.\n\n"
        "TANTE ROSE.\n\nIl tourne à vide, personne ne l'a nourri.\n\n"
        "MEUNIER.\n\nLe grain viendra demain.\n\n"
        "TANTE ROSE.\n\nEncore une lettre pour la maison.\n"
    )
    view = SimpleNamespace()
    evidence = census.build_act2_evidence(view)
    role = RoleAssignment(
        "contradictoire",
        "A passage says « Le moulin tourne depuis hier. ».",
        ("a",),
    )
    act2 = replace(
        evidence,
        speaker=replace(evidence.speaker, document=document),
        role_assignments=[role],
    )
    act3 = census.build_act3_evidence(view)
    prompts = {"act2": census.build_act2_prompt(act2), "act3": ""}
    monkeypatch.setattr(census, "global_fallacy_verdict", lambda state, unit: "false")
    counts = census.writer_boundary_screen(act2, act3, prompts, {})
    assert counts["act2_role_contradictoire_attributed"] == 1
    assert counts["act2_role_contradictoire_recorded_target_false"] == 1
    prompts["act2"] = "no statement"
    counts = census.writer_boundary_screen(act2, act3, prompts, {})
    assert counts["act2_role_contradictoire_unresolved"] == 1
    assert counts["act2_role_contradictoire_recorded_target_false"] == 0


def test_delp_reader_passages_check_document_not_interpretation():
    statement = "un passage dit « first passage », un autre « second passage »."
    state = {"raw_text": "first passage\n\nsecond passage"}
    assert census.reader_passages_verdict(state, statement) == "true"
    assert (
        census.reader_passages_verdict({"raw_text": "first passage"}, statement)
        == "false"
    )
    assert census.reader_passages_verdict({}, statement) == "unknown"
    assert census.reader_passages_verdict(state, "« first passage »") == "unknown"
    truncated = "« first passage » et « second […] »"
    assert census.reader_passages_verdict(state, truncated) == "unknown"
    assert (
        census.reader_passages_verdict(state, truncated, allow_cut_prefix=True)
        == "true"
    )
    assert (
        census.reader_passages_verdict(
            {"raw_text": "first passage only"}, truncated, allow_cut_prefix=True
        )
        == "false"
    )
    assert (
        census.reader_passages_verdict(
            state, "« first passage » et « second… »", allow_cut_prefix=True
        )
        == "unknown"
    )


def test_setaf_passages_checked_only_when_writer_statement_visible():
    from argumentation_analysis.reporting.restitution.act3_conclusion_plugin import (
        StructuredArgFinding,
    )

    view = SimpleNamespace()
    act2 = census.build_act2_evidence(view)
    sentence = "Contre « target words », le document avance « attacker words »."
    act3 = replace(
        census.build_act3_evidence(view),
        structured_findings=[
            StructuredArgFinding("setaf_reasoning", "setaf", "internal", sentence)
        ],
    )
    state = {"raw_text": "target words and attacker words"}
    counts = census.writer_boundary_screen(
        act2, act3, {"act2": "", "act3": sentence}, state
    )
    assert counts["act3_structured_setaf_reasoning_document_passages_true"] == 1
    state["raw_text"] = "target words"
    counts = census.writer_boundary_screen(
        act2, act3, {"act2": "", "act3": sentence}, state
    )
    assert counts["act3_structured_setaf_reasoning_document_passages_false"] == 1
    counts = census.writer_boundary_screen(act2, act3, {"act2": "", "act3": ""}, state)
    assert counts["act3_structured_setaf_reasoning_document_passages_false"] == 0


def test_quality_writer_screen_checks_recorded_base_and_presence():
    from argumentation_analysis.reporting.restitution.act3_conclusion_plugin import (
        QualityStrength,
    )

    state = {
        "identified_arguments": {"a": {"text": "first argument"}},
        "argument_quality_scores": {"a": {"scores": {"clarte": 1.0}}},
    }
    evidence = replace(
        census.build_act3_evidence(SimpleNamespace()),
        quality_strengths=[QualityStrength("clarte", 1.0, 1, 1, 1, 1)],
    )
    sentence = census.discourse_virtue_reader_sentence(evidence.quality_strengths)
    result = census.quality_writer_screen(state, evidence, sentence, sentence)
    assert result["prompt_present"] == result["historical_exact"] == 1
    assert result["record_matches"] == result["virtues_checked"] == 1
    state["argument_quality_scores"]["a"]["scores"]["clarte"] = 0.5
    assert (
        census.quality_writer_screen(state, evidence, sentence)["record_different"] == 1
    )
    assert (
        census.quality_writer_screen(state, evidence, "different")["prompt_unresolved"]
        == 1
    )
    assert census.quality_writer_screen({}, evidence, sentence)["record_unknown"] == 1
    assert (
        census.quality_writer_screen(state, evidence, sentence, "different")[
            "historical_unresolved"
        ]
        == 1
    )


def test_cross_passage_writer_screen_requires_visible_pair_and_checks_offsets():
    from argumentation_analysis.agents.core.reading.cross_passage import (
        cross_passage_note,
    )

    state = {
        "raw_text": "alpha beta",
        "cross_passage_consistency": {
            "status": "inconsistent",
            "findings": [
                {
                    "left": {"quote": "alpha", "offset": 0, "slot": "thesis"},
                    "right": {"quote": "beta", "offset": 6, "slot": "mechanism"},
                    "gap": 6,
                }
            ],
        },
    }
    view = SimpleNamespace(**state)
    evidence = replace(
        census.build_act2_evidence(view), cross_passage=cross_passage_note(view)
    )
    prompt = census.build_act2_prompt(evidence)
    result = census.cross_passage_writer_screen(state, evidence, prompt)
    assert result["prompt_present"] == result["pairs"] == 1
    assert result["quote_true"] == 2
    assert result["gap_true"] == 1
    state["raw_text"] = "alpha zeta"
    state["cross_passage_consistency"]["findings"][0]["gap"] = 8
    result = census.cross_passage_writer_screen(state, evidence, prompt)
    assert result["quote_false"] == result["gap_false"] == 1
    assert census.cross_passage_writer_screen(state, evidence, "") == {
        "prompt_unresolved": 1
    }
    evidence = replace(evidence, cross_passage="check not reached")
    assert not census.cross_passage_writer_screen(state, evidence, prompt)


def _state(applied):
    return {
        "identified_arguments": {"a": "first", "b": "second"},
        "identified_fallacies": {"f": {"target_argument_id": "a", "type": "test"}},
        "argument_quality_scores": {
            "a": {
                "overall": 0.1,
                "scores": {"clarity": 0.2},
                "fallacy_penalty": {"applied": applied, "original_score": 0.2},
            },
            "b": {"overall": 0.9, "scores": {"clarity": 0.9}},
        },
    }


def test_restored_penalised_corroboration_is_detected(monkeypatch):
    # Restore the withdrawn output at the producer boundary, even after #4398.
    restored = RoleAssignment(
        role="corroborant",
        statement="deux méthodes indépendantes s'accordent",
        cites=("a", "sophisme", "qualite"),
    )
    monkeypatch.setattr(census, "classify_specialist_roles", lambda state: [restored])
    counts = measure(_state(True))
    assert counts["said"] == 1
    assert counts["false"] == 1
    assert counts["unknown"] == 0


def test_tension_target_component_does_not_certify_interpretation(monkeypatch):
    role = RoleAssignment(role="contradictoire", statement="tension", cites=("a",))
    monkeypatch.setattr(census, "classify_specialist_roles", lambda state: [role])
    for fallacies, verdict in [
        ({"f": {"target_argument_id": "a"}}, "true"),
        ({"f": {"target_argument_id": "b"}}, "false"),
        ({"f": {}}, "unknown"),
        ({"f": "malformed"}, "unknown"),
        ({"f": {}, "g": {"target_argument_id": "a"}}, "true"),
        (None, "unknown"),
    ]:
        state = _state(False)
        state["identified_fallacies"] = fallacies
        counts = measure(state)
        assert counts[f"tension_target_{verdict}"] == 1
        assert counts["tension_unknown"] == 1


def test_unpenalised_is_not_proof_of_independence():
    counts = measure(_state(False))
    assert counts["said"] == 1
    assert counts["false"] == 0
    assert counts["unknown"] == 1


def test_missing_or_malformed_penalty_is_unknown():
    assert penalty_verdict({}, "a") == "unknown"
    assert penalty_verdict({"argument_quality_scores": {"a": {}}}, "a") == "unknown"


def test_formal_count_is_checked_against_individual_records():
    state = {
        "propositional_analysis_results": [
            {"satisfiable": True},
            {"consistent": True},
            {"satisfiable": None},
        ]
    }
    assert formal_count_verdict(state, "PL", "L'axe PL a vérifié 2 jeux") == "true"
    assert formal_count_verdict(state, "PL", "L'axe PL a vérifié 3 jeux") == "false"
    state["propositional_analysis_results"].append({"satisfiable": False})
    assert formal_count_verdict(state, "PL", "L'axe PL a vérifié 2 jeux") == "false"
    assert formal_count_verdict(state, "PL", "no readable count") == "unknown"


def test_formal_count_does_not_promote_missing_records_to_zero():
    assert formal_count_verdict({}, "FOL", "a vérifié 1 théorie") == "unknown"
    state = {"fol_analysis_results": [{"consistent": True}]}
    assert formal_count_verdict(state, "FOL", "a vérifié 1 théorie") == "true"


def test_quality_percentage_is_checked_against_original_score():
    state = _state(True)
    assert (
        quality_percentage_verdict(state, "a", "(20% du maximum applicable)") == "true"
    )
    assert (
        quality_percentage_verdict(state, "a", "(10% du maximum applicable)") == "false"
    )
    assert quality_percentage_verdict(state, "a", "no percentage") == "unknown"
    assert (
        quality_percentage_verdict({}, "a", "(20% du maximum applicable)") == "unknown"
    )


def test_quality_population_checks_both_counts_and_threshold():
    state = _state(True)
    statement = "1/1 notes mesurées sous le seuil faible"
    assert quality_population_verdict(state, statement) == "false"
    state["argument_quality_scores"].pop("b")
    assert quality_population_verdict(state, statement) == "true"
    assert quality_population_verdict(state, "2/2 notes mesurées") == "false"
    assert quality_population_verdict({}, statement) == "unknown"


def test_global_dung_rejection_uses_independent_grounded_fixed_point():
    frame = {
        "name": "verification_grounded",
        "arguments": ["a", "b"],
        "attacks": [["a", "b"]],
    }
    state = {"dung_frameworks": {"frame": frame}}
    assert census.global_dung_graph_verdict(state, "b") == "true"
    frame["attacks"].append(["b", "a"])
    assert census.global_dung_graph_verdict(state, "b") == "false"
    frame.pop("attacks")
    assert census.global_dung_graph_verdict(state, "b") == "unknown"
    assert census.global_dung_graph_verdict({}, "b") == "unknown"


def test_dung_opposition_checks_recorded_edge_and_quotes():
    state = {
        "raw_text": "first passage. second passage.",
        "argument_provenance": {
            "a": {"source_quote": "first passage"},
            "b": {"source_quote": "second passage"},
        },
        "dung_frameworks": {
            "frame": {"name": "verification_grounded", "attacks": [["a", "b"]]}
        },
    }
    statement = "Graphe de Dung : l'analyse met ces deux passages en opposition : « second passage » et « first passage »."
    check = census.dung_opposition_verdict
    assert check(state, "b", statement) == "true"
    state["dung_frameworks"]["frame"]["attacks"] = [["b", "a"]]
    assert check(state, "b", statement) == "false"
    assert check({}, "b", statement) == "unknown"


def test_dung_truncated_quote_is_counted_and_not_certified(monkeypatch):
    role = RoleAssignment(role="decisif", statement="« incomplete", cites=("b",))
    monkeypatch.setattr(census, "classify_specialist_roles", lambda state: [role])
    counts = measure({})
    assert counts["dung_unbalanced_quotes"] == 1
    assert counts["dung_opposition_edge_unknown"] == 1


def test_arbitration_note_is_counted_without_certifying_its_claim():
    frame = {"name": "dung_arbitration", "extensions": {"enabled": True}, "attacks": []}
    state = {"dung_frameworks": {"arbitration": frame}}
    result = measure(state)
    assert result["arbitration_full_bundles_unknown"] == 1
    assert result["arbitration_decided_bundles_unknown"] == 0
    frame["extensions"]["enabled"] = False
    assert measure(state)["arbitration_full_bundles_unknown"] == 0


def test_appendix_arbitration_counts_only_rendered_phrase(monkeypatch):
    frame = {"name": "dung_arbitration", "extensions": {"enabled": True}, "attacks": []}
    state = {"dung_frameworks": {"arbitration": frame}}
    # The appendix deliberately omits the producer's empty-graph sentence.
    assert census.appendix_arbitration_screen(state) == {}
    frame["attacks"] = [["a", "b"]]
    frame["extensions"]["candidates_provenance"] = [
        {"id": "a", "target_argument": "unit", "fallacy_type": "one & two"},
        {"id": "b", "target_argument": "unit", "fallacy_type": "two"},
    ]
    assert census.appendix_arbitration_screen(state) == {"note_rendered": 1}
    monkeypatch.setattr(census, "render_appendix", lambda state: "nothing rendered")
    assert census.appendix_arbitration_screen(state) == {"note_unresolved": 1}
    phrase = "aucune famille rivale ne conteste"
    monkeypatch.setattr(census, "arbitration_note", lambda state, **kwargs: phrase)
    monkeypatch.setattr(census, "render_appendix", lambda state: phrase)
    assert census.appendix_arbitration_screen(state)["no_contest_false"] == 1


def test_appendix_coverage_counts_only_the_rendered_ledger(monkeypatch):
    state = {"analysis_coverage": {"quality": {"k": 1, "N": 1, "unit_ids": ["a"]}}}
    result = census.appendix_coverage_screen(state)
    assert result["line_rendered"] == 1
    assert result["said"] == 1
    assert result["true"] == 1
    state["analysis_coverage"]["quality"]["unit_ids"].append("b")
    assert census.appendix_coverage_screen(state)["false"] == 1
    monkeypatch.setattr(census, "render_appendix", lambda state, **kwargs: "")
    assert census.appendix_coverage_screen(state) == {"line_unresolved": 1}


def test_arbitration_pair_targets_use_raw_provenance():
    frame = {
        "name": "dung_arbitration",
        "extensions": {
            "enabled": True,
            "candidates_provenance": [
                {"id": "a", "target_argument": "one", "family": "first"},
                {"id": "b", "target_argument": "one", "family": "second"},
                {"id": "c", "target_argument": "two", "family": "first"},
                {"id": "d"},
            ],
        },
        "attacks": [["a", "b"], ["b", "a"], ["a", "c"], ["a", "d"]],
    }
    state = {"dung_frameworks": {"frame": frame}}
    assert census.arbitration_target_screen(state) == {
        "pairs": 3,
        "same": 1,
        "different": 1,
        "unknown": 1,
        "families_same": 1,
        "families_different": 1,
        "families_unknown": 1,
    }
    frame["extensions"]["candidates_provenance"].append(
        {"id": "b", "target_argument": "two"}
    )
    assert census.arbitration_target_screen(state)["unknown"] == 2
    frame["extensions"]["enabled"] = False
    assert census.arbitration_target_screen(state) == {}


def test_coverage_span_checks_printed_extent_against_recorded_positions():
    state = {
        "raw_text": "0123456789",
        "identified_arguments": {"a": "paraphrase"},
        "argument_provenance": {"a": {"offset": 2, "source_quote": "345"}},
        "analysis_coverage": {
            "quality": {
                "k": 1,
                "N": 1,
                "unit_ids": ["a"],
                "span_start": 0.2,
                "span_end": 0.5,
            }
        },
    }
    assert census.coverage_span_screen(state) == {"said": 1, "matches": 1}
    state["analysis_coverage"]["quality"]["span_end"] = 0.6
    assert census.coverage_span_screen(state) == {"said": 1, "different": 1}
    state["argument_provenance"] = {}
    assert census.coverage_span_screen(state) == {
        "said": 1,
        "unknown": 1,
        "unknown_unresolved": 1,
    }
    state["argument_provenance"] = {"a": {}}
    assert census.coverage_span_screen(state) == {
        "said": 1,
        "unknown": 1,
        "unknown_unpositioned": 1,
    }


def test_weighted_distribution_checks_raw_weights_not_cached_statistics():
    state = {
        "dung_frameworks": {
            "f": {
                "formalism_specific": {
                    "attack_weights": [{"weight": 0.2}, {"weight": 0.8}],
                    "weight_statistics": {
                        "min_weight": 0.2,
                        "max_weight": 0.8,
                        "avg_weight": 0.9,
                    },
                }
            }
        }
    }
    statement = "le cadre pondéré gradue 2 attaques selon leur force (poids de 0.20 à 0.80, moyenne 0.50) : 0.20, 0.80"
    assert census.weighted_distribution_verdict(state, statement) == "true"
    from types import SimpleNamespace
    from argumentation_analysis.reporting.restitution.act3_conclusion_plugin import (
        _weighted_finding,
    )

    emitted = _weighted_finding(SimpleNamespace(**state))
    assert emitted is not None
    assert census.weighted_distribution_verdict(state, emitted.statement) == "true"
    assert (
        census.weighted_distribution_verdict(state, statement.replace("0.50", "0.90"))
        == "false"
    )
    state["dung_frameworks"]["f"]["formalism_specific"]["attack_weights"][0][
        "weight"
    ] = None
    assert census.weighted_distribution_verdict(state, statement) == "unknown"


def test_synthesis_population_compares_printed_denominator():
    state = {
        "identified_arguments": {"a": "text", "b": "text"},
        "identified_fallacies": {"f": {}},
        "analysis_coverage": {
            "synthesis_args": {"k": 1, "N": 2, "unit_ids": ["a"]},
            "synthesis_fallacies": {"k": 1, "N": 2, "unit_ids": ["f"]},
        },
    }
    assert census.coverage_population_screen(state) == {
        "synthesis_args_said": 1,
        "synthesis_args_matches": 1,
        "synthesis_fallacies_said": 1,
        "synthesis_fallacies_different": 1,
    }
    del state["identified_fallacies"]
    assert census.coverage_population_screen(state)["synthesis_fallacies_unknown"] == 1
    state["analysis_coverage"]["counter"] = {"k": 1, "N": 2, "unit_ids": ["a"]}
    assert census.coverage_population_screen(state)["counter_matches"] == 1
    state["identified_arguments"] = {}
    assert census.coverage_population_screen(state)["counter_unknown"] == 1


def test_per_argument_span_resolves_reconstructed_anchor(monkeypatch):
    from types import SimpleNamespace

    monkeypatch.setattr(census, "merged_population_units", lambda state: [])
    monkeypatch.setattr(
        census,
        "anchored_units_for_named_moves",
        lambda state, population: [
            SimpleNamespace(
                unit_id="reading_0", offset=2, source_quote="abc", text="abc"
            )
        ],
    )
    state = {
        "raw_text": "0123456789",
        "identified_arguments": {},
        "argument_provenance": {},
        "analysis_coverage": {
            "fallacy_per_argument": {
                "k": 1,
                "N": 1,
                "unit_ids": ["reading_0"],
                "span_start": 0.2,
                "span_end": 0.5,
            }
        },
    }
    assert census.coverage_span_screen(state) == {"said": 1, "matches": 1}
    state["identified_arguments"] = {"a": "text"}
    assert census.coverage_population_screen(state)["fallacy_per_argument_matches"] == 1
    state["analysis_coverage"]["fallacy_per_argument"]["N"] = 2
    assert (
        census.coverage_population_screen(state)["fallacy_per_argument_different"] == 1
    )
    state["analysis_coverage"]["fallacy_per_argument"]["span_end"] = 0.6
    assert census.coverage_span_screen(state) == {"said": 1, "different": 1}
    state["analysis_coverage"]["fallacy_per_argument"]["unit_ids"] = ["missing"]
    assert census.coverage_span_screen(state)["unknown_unresolved"] == 1


def test_synthesis_span_uses_fallacy_ids_and_target_positions():
    state = {
        "raw_text": "0123456789",
        "identified_arguments": {"a": "argument"},
        "argument_provenance": {"a": {"offset": 2, "source_quote": "123456"}},
        "identified_fallacies": {
            "f": {"target_argument_id": "a", "justification": "abc"}
        },
        "analysis_coverage": {
            "synthesis_fallacies": {
                "k": 1,
                "N": 1,
                "unit_ids": ["f"],
                "span_start": 0.2,
                "span_end": 0.5,
            }
        },
    }
    assert census.coverage_span_screen(state) == {"said": 1, "matches": 1}
    state["identified_fallacies"]["g"] = {"target_argument_id": "missing"}
    state["analysis_coverage"]["synthesis_fallacies"]["unit_ids"].append("g")
    assert census.coverage_span_screen(state) == {"said": 1, "matches": 1}
    state["analysis_coverage"]["synthesis_fallacies"]["span_end"] = 0.8
    assert census.coverage_span_screen(state) == {"said": 1, "different": 1}
    state["identified_fallacies"] = {}
    assert census.coverage_span_screen(state)["unknown_unresolved"] == 1


def test_arbitration_partition_checks_recorded_candidate_bookkeeping():
    frame = {
        "name": "dung_arbitration",
        "extensions": {
            "enabled": True,
            "candidates_provenance": [{"id": "a"}, {"id": "b"}],
            "surviving_ids": ["a"],
            "eliminated_ids": {"b": "reason"},
        },
    }
    state = {"dung_frameworks": {"frame": frame}}
    assert census.arbitration_partition_screen(state) == {"frames": 1, "matches": 1}
    frame["extensions"]["eliminated_ids"] = {"a": "reason"}
    assert census.arbitration_partition_screen(state) == {"frames": 1, "different": 1}
    frame["extensions"]["candidates_provenance"].append({"id": "a"})
    assert census.arbitration_partition_screen(state) == {"frames": 1, "unknown": 1}
    frame["extensions"]["enabled"] = False
    assert census.arbitration_partition_screen(state) == {}


def test_arbitration_grounded_check_uses_graph_not_recorded_survivors():
    frame = {
        "name": "dung_arbitration",
        "arguments": ["a", "b", "c"],
        "attacks": [["a", "b"], ["b", "c"]],
        "extensions": {"enabled": True, "surviving_ids": ["a", "c"]},
    }
    state = {"dung_frameworks": {"frame": frame}}
    assert census.arbitration_grounded_screen(state) == {"frames": 1, "matches": 1}
    frame["extensions"]["surviving_ids"] = ["a"]
    assert census.arbitration_grounded_screen(state) == {"frames": 1, "different": 1}
    frame["attacks"].append(["missing", "a"])
    assert census.arbitration_grounded_screen(state) == {"frames": 1, "unknown": 1}
    frame["extensions"]["enabled"] = False
    assert census.arbitration_grounded_screen(state) == {}


def test_map_blockquotes_are_checked_against_recorded_document():
    report = (
        "### Le document, mouvement par mouvement\n\n"
        "> « alpha beta »\n\n> « absent »\n\n"
        "### Another section\n\n> « unrelated »\n"
    )
    assert census.map_quote_screen({"raw_text": "alpha\n beta"}, report) == {
        "sections": 1,
        "said": 2,
        "true": 1,
        "false": 1,
    }
    assert census.map_quote_screen({}, report) == {
        "sections": 1,
        "said": 2,
        "unknown": 2,
    }
    assert census.map_quote_screen({"raw_text": "alpha"}, "other") == {"sections": 0}


def test_map_heading_quotes_check_exact_punctuation_and_grouped_headings():
    report = (
        "### Le document, mouvement par mouvement\n"
        "**1. « alpha beta […] »**\n"
        "**2 à 3. « gamma delta […] » — « epsilon, zeta […] »**\n"
        "**4. «  […] »**\n"
        "### Another section\n**5. « ignored […] »**\n"
    )
    state = {"raw_text": "alpha\n beta gamma delta epsilon. zeta"}
    assert census.map_heading_quote_screen(state, report) == {
        "said": 4,
        "true": 2,
        "false": 1,
        "unknown": 1,
    }
    assert census.map_heading_quote_screen({}, report) == {"said": 4, "unknown": 4}
    assert census.map_heading_quote_screen(state, "**1. « ignored […] »**") == {}


def test_map_movement_count_checks_recorded_reading_only():
    report = "**Ce que cette carte ne dit pas.** Le texte compte 2 mouvements."
    state = {"argument_map_reading": {"mouvements": [{}, {}]}}
    assert census.map_movement_count_screen(state, report) == {"said": 1, "true": 1}
    state["argument_map_reading"]["mouvements"].pop()
    assert census.map_movement_count_screen(state, report) == {"said": 1, "false": 1}
    assert census.map_movement_count_screen({}, report) == {"said": 1, "unknown": 1}
    assert (
        census.map_movement_count_screen(state, "Le texte compte 2 mouvements.") == {}
    )


def test_map_unexamined_checks_recorded_unit_placement():
    report = (
        "**Ce que cette carte ne dit pas.** Le texte compte 2 mouvements. "
        "Aucun passage n'a été examiné un par un pour les sophismes dans le mouvement 2."
    )
    state = {
        "argument_map_reading": {"mouvements": [{"start": 0}, {"start": 20}]},
        "analysis_coverage": {"fallacy_per_argument": {"unit_ids": ["a"]}},
        "argument_provenance": {"a": {"offset": 2, "source_quote": "abcd"}},
        "identified_arguments": {},
    }
    assert census.map_unexamined_screen(state, report) == {"said": 1, "true": 1}
    state["argument_provenance"]["a"]["offset"] = 25
    assert census.map_unexamined_screen(state, report) == {"said": 1, "false": 1}
    del state["analysis_coverage"]
    assert census.map_unexamined_screen(state, report) == {"said": 1, "unknown": 1}


def test_coverage_count_checks_recorded_ids_not_phase_execution():
    entry = {"k": 2, "N": 5, "unit_ids": ["a", "b"]}
    state = {"analysis_coverage": {"quality": entry}}
    assert census.coverage_count_screen(state) == {
        "said": 1,
        "true": 1,
        "phase_quality_said": 1,
        "phase_quality_true": 1,
    }
    entry["k"] = 1
    assert census.coverage_count_screen(state) == {
        "said": 1,
        "false": 1,
        "phase_quality_said": 1,
        "phase_quality_false": 1,
    }
    entry.pop("unit_ids")
    assert census.coverage_count_screen(state) == {
        "said": 1,
        "unknown": 1,
        "phase_quality_said": 1,
        "phase_quality_unknown": 1,
    }
    assert census.coverage_count_screen({}) == {}
    state = {
        "analysis_coverage": {"unexpected label": {"k": 1, "N": 1, "unit_ids": ["a"]}}
    }
    assert census.coverage_count_screen(state)["phase_other_true"] == 1
    assert all(
        "unexpected label" not in key for key in census.coverage_count_screen(state)
    )


def test_coverage_phase_counts_partition_multiple_verdicts():
    state = {
        "analysis_coverage": {
            "quality": {"k": 2, "N": 5, "unit_ids": ["a", "b"]},
            "debate": {"k": 2, "N": 5, "unit_ids": ["a"]},
            "stakes": {"k": 1, "N": 5},
        }
    }
    result = census.coverage_count_screen(state)
    assert result["phase_quality_true"] == 1
    assert result["phase_debate_false"] == 1
    assert result["phase_stakes_unknown"] == 1
    for verdict in ("said", "true", "false", "unknown"):
        assert result[verdict] == sum(
            result[f"phase_{phase}_{verdict}"]
            for phase in (*census.COVERAGE_PHASES, "other")
        )


def test_anchor_count_checks_provenance_without_assuming_missing_data():
    state = {
        "analysis_coverage": {"anchor_census": {"k": 1, "N": 2}},
        "argument_provenance": {"a": {"offset": 0}, "b": {"offset": None}},
    }
    assert census.anchor_count_screen(state) == {"said": 1, "true": 1}
    state["analysis_coverage"]["anchor_census"]["k"] = 2
    assert census.anchor_count_screen(state) == {"said": 1, "false": 1}
    del state["argument_provenance"]
    assert census.anchor_count_screen(state) == {"said": 1, "unknown": 1}
    assert census.anchor_count_screen({}) == {}


def test_extension_decodability_is_not_graph_decodability():
    frame = {"name": "verification_grounded", "extensions": {"all_members": ["a"]}}
    state = {"dung_frameworks": {"one": frame}}
    assert dung_extension_verdict(state, "Dung grounded") == "false"
    counts = measure(state)
    assert counts["dung_extension_said"] == 0
    frame["extensions"] = {}
    assert dung_extension_verdict(state, "Dung grounded") == "true"
    counts = measure(state)
    assert counts["dung_extension_said"] == 1
    assert counts["dung_extension_true"] == 1
    state["dung_frameworks"]["two"] = frame.copy()
    assert dung_extension_verdict(state, "Dung grounded") == "unknown"


def test_aspic_scope_counts_exclude_report_authored_attacks():
    state = {
        "aspic_results": [
            {
                "attacks": [
                    {"scope": "rebut", "attacker_premises": ["doc"]},
                    {"scope": "rebut", "attacker_premises": ["wk_ca_1"]},
                    {"scope": "other"},
                ]
            }
        ]
    }
    statement = "le cadre ASPIC+ qualifie des attaques : 1 « rebut » ; 1 « unresolved »"
    assert census.aspic_template(statement) == "attack_scopes"
    assert census.aspic_scope_verdict(state, statement) == "true"
    assert (
        census.aspic_scope_verdict(
            state, statement.replace("1 « rebut »", "2 « rebut »")
        )
        == "false"
    )
    assert census.aspic_scope_verdict({}, statement) == "unknown"
    state["aspic_results"].append({})
    assert census.aspic_scope_verdict(state, statement) == "unknown"
    state["aspic_results"].pop()
    state["aspic_results"][0]["attacks"].append(None)
    assert census.aspic_scope_verdict(state, statement) == "unknown"


def test_delp_coverage_checks_rule_line_numbers_not_coverage():
    state = {
        "formal_synthesis_reports": [
            {
                "phase_results": {
                    "delp_reasoning": {"program": "fact.\na <- b.\nc -< d."}
                }
            }
        ]
    }
    check = census.delp_rule_lines_verdict
    statement = (
        "chaque ligne de règle : ligne 2 (règle stricte) ; ligne 3 (règle défaisable)"
    )
    assert check(state, statement) == "true"
    assert check(state, statement.replace("ligne 3", "ligne 1")) == "false"
    assert check(state, statement.replace("ligne 3", "ligne 4")) == "false"
    assert check({}, statement) == "unknown"


def test_delp_source_presence_is_not_a_coverage_join():
    phase = {"program_sources": [[], ["source"]]}
    state = {"formal_synthesis_reports": [{"phase_results": {"delp_reasoning": phase}}]}
    check = census.delp_sources_verdict
    statement = "ligne 1 (règle stricte) — « unsourced » ; ligne 2 (règle défaisable) — « unjoined »"
    assert check(state, statement) == "true"
    phase["program_sources"][1] = []
    assert check(state, statement) == "false"
    phase["program_sources"] = []
    assert check(state, statement) == "unknown"


def test_delp_text_coverage_checks_join_and_fraction():
    phase = {
        "delp_reasoning": {"program_sources": [["arg1"]]},
        "extract": {"arguments": [{"text": "claim", "source_quote": "phrase"}]},
    }
    state = {
        "formal_synthesis_reports": [{"phase_results": phase}],
        "identified_arguments": {"u1": "a phrase here", "u2": "another phrase"},
        "fol_analysis_results": [{"formulas": ["p"], "formula_sources": [["u1"]]}],
    }
    statement = "ligne 1 (règle stricte) — « some », certaines unités : 1/2"
    check = census.delp_coverage_verdict
    assert check(state, statement) == "true"
    assert check(state, statement.replace("1/2", "2/2")) == "false"
    assert check(state, statement.replace("some", "all")) == "false"
    strict_statement = (
        statement
        + " ; jointure stricte « partial_join » (une source rejoint plusieurs unités, ou aucune)"
    )
    assert check(state, strict_statement, strict=True) == "true"
    state["argument_provenance"] = {"u1": {"source_quote": "phrase"}}
    assert check(state, strict_statement, strict=True) == "false"
    assert check(state, statement.replace("some", "all"), strict=True) == "true"
    assert check({}, statement) == "unknown"


def test_delp_named_answers_check_records_not_dialectic():
    answers = [{"query": "a", "answer": "YES"}, {"query": "b", "answer": "NO"}]
    state = {
        "dung_frameworks": {"frame": {"extensions": {"delp_query_results": answers}}}
    }
    statement = "1 requête ressort garantie (« a ») et 1 requête est renversée (« b »)"
    check = census.delp_recorded_answers_verdict
    assert check(state, statement) == "true"
    answers[0]["query"] = "a(x)"
    statement = statement.replace("« a »", "« a(x) »")
    assert check(state, statement) == "true"
    answers[0]["answer"] = "NO"
    assert check(state, statement) == "false"
    answers.append({"query": "a(x)", "answer": "YES"})
    assert check(state, statement) == "unknown"
    assert check({}, statement) == "unknown"
    assert check(state, "no named answers") == "unknown"


def test_delp_named_strict_exclusion_checks_heads_independently():
    phase = {"program": "q(b).\np(a) -< q(b)."}
    state = {"formal_synthesis_reports": [{"phase_results": {"delp_reasoning": phase}}]}
    statement = "1 requête ressort garantie (« p(a) »)"
    check = census.delp_strict_exclusion_verdict
    assert check(state, statement) == "true"
    phase["program"] += "\n~p(X) <- q(X)."
    assert check(state, statement) == "false"
    phase["program"] = "nested(f(a))."
    assert check(state, statement) == "unknown"
    assert check(state, "1 requête ressort garantie (« p(…) »)") == "unknown"
    assert check({}, statement) == "unknown"


def test_bipolar_templates_are_classified_without_a_truth_verdict():
    assert (
        census.bipolar_template("« a » se soutient lui-même (autorité circulaire)")
        == "cycle"
    )
    assert (
        census.bipolar_template(
            "« a » et « b » se soutiennent mutuellement — « c » soutient « a »"
        )
        == "cycle"
    )
    assert (
        census.bipolar_template("« a », « b », « c » forment un cycle de soutien")
        == "cycle"
    )
    assert (
        census.bipolar_template("2 arguments s'appuient sur ce passage")
        == "multi_dependent"
    )
    assert census.bipolar_template("« a » appuie « b »") == "pairs"
    assert census.bipolar_template("unrecognised") == "other"


def test_bipolar_pairs_are_checked_against_recorded_edges():
    entry = {"argument_labels": {"a": "first", "b": "second"}, "supports": [["a", "b"]]}
    state = {"bipolar_results": [entry]}
    check = census.bipolar_pairs_verdict
    assert check(state, "« first » appuie « second »") == "true"
    assert check(state, "« second » appuie « first »") == "false"
    assert check({}, "« first » appuie « second »") == "unknown"
    assert check(state, "unrecognised") == "unknown"
    entry["argument_labels"]["a"] = "first\ncontinued"
    assert check(state, "« first\ncontinued » appuie « second »") == "true"
    assert check(state, "« first […] » appuie « second »") == "true"
    assert check(state, "« wrong […] » appuie « second »") == "false"
    entry["supports"].append(["incomplete"])
    assert check(state, "« wrong […] » appuie « second »") == "unknown"
    assert check(state, "« first […] » appuie « second »") == "true"
    entry["supports"].pop()
    state["bipolar_results"].append({})
    assert check(state, "« wrong […] » appuie « second »") == "unknown"


def test_bipolar_multi_checks_an_edge_in_the_correct_direction():
    entry = {
        "argument_labels": {"a": "first", "b": "second", "c": "third"},
        "supports": [["a", "b"]],
    }
    state = {"bipolar_results": [entry]}
    statement = "« first » : au moins un argument parmi « second », « third » s'appuie sur ce passage"
    assert census.bipolar_multi_verdict(state, statement) == "true"
    entry["supports"] = [["b", "a"]]
    assert census.bipolar_multi_verdict(state, statement) == "false"
    assert census.bipolar_multi_verdict({}, statement) == "unknown"


def test_bipolar_cycle_screen_counts_incoming_edges_not_anchors():
    entry = {
        "support_cycles": [["a", "b"]],
        "supports": [["a", "b"], ["b", "a"], ["c", "a"]],
    }
    state = {"bipolar_results": [entry]}
    assert census.bipolar_cycle_screen(state) == {"groups": 1, "external_in": 1}
    entry["supports"] = [["a", "b"], ["b", "a"]]
    assert census.bipolar_cycle_screen(state) == {"groups": 1}
    entry.pop("supports")
    assert census.bipolar_cycle_screen(state) == {"groups": 1, "unreadable": 1}


def test_setaf_screen_counts_repeated_members_without_claiming_emission():
    attacks = [
        {"attackers": ["a", "a"], "target": "b"},
        {"attackers": ["a", "b"], "target": "c"},
    ]
    state = {
        "dung_frameworks": {"frame": {"formalism_specific": {"set_attacks": attacks}}}
    }
    assert setaf_attacker_screen(state) == {"attacks": 2, "repeated": 1}
    assert setaf_attacker_screen({}) == {}


def test_setaf_emitted_member_count_checks_distinct_raw_members():
    attacks = [{"attackers": ["a", "a"], "target": "b"}]
    state = {
        "dung_frameworks": {"frame": {"formalism_specific": {"set_attacks": attacks}}}
    }
    false_statement = "une coalition de 2 arguments (« a », « a ») renverse « b » qu'aucun ne renverse seul"
    assert setaf_member_verdict(state, false_statement) == "false"
    emitted = _setaf_finding(SimpleNamespace(**state))
    if emitted is not None:  # After #4407 the producer may correctly suppress it.
        assert setaf_member_verdict(state, emitted.statement) == "false"
    attacks[0]["attackers"] = ["a", "c"]
    true_statement = "une coalition de 2 arguments (« a », « c ») renverse « b » qu'aucun ne renverse seul"
    assert setaf_member_verdict(state, true_statement) == "true"
    assert census.setaf_component_verdict(state, true_statement, "singletons") == "true"
    attacks.append({"attackers": ["a"], "target": "b"})
    assert (
        census.setaf_component_verdict(state, true_statement, "singletons") == "false"
    )
    attacks[-1]["target"] = "elsewhere"
    assert census.setaf_component_verdict(state, true_statement, "singletons") == "true"
    assert setaf_member_verdict(state, false_statement) == "unknown"
    assert (
        setaf_member_verdict(state, true_statement + "; une coalition de ?")
        == "unknown"
    )


def test_setaf_recorded_proper_subset_is_separate_from_singletons():
    attacks = [
        {"attackers": ["a", "b", "c"], "target": "d"},
        {"attackers": ["a", "b"], "target": "d"},
    ]
    state = {
        "dung_frameworks": {"frame": {"formalism_specific": {"set_attacks": attacks}}}
    }
    statement = "une coalition de 3 arguments (« a », « b », « c ») renverse « d »"
    assert census.setaf_component_verdict(state, statement, "singletons") == "true"
    assert census.setaf_component_verdict(state, statement, "subsets") == "false"
    attacks[1]["target"] = "elsewhere"
    assert census.setaf_component_verdict(state, statement, "subsets") == "true"
    attacks.append({"target": "d", "attackers": None})
    assert census.setaf_component_verdict(state, statement, "subsets") == "unknown"
    assert census.setaf_component_verdict(state, statement, "singletons") == "unknown"
    attacks.append({"target": "d", "attackers": ["a"]})
    assert census.setaf_component_verdict(state, statement, "singletons") == "false"
    attacks[-1]["target"] = "elsewhere"
    attacks[-2]["target"] = "elsewhere"
    assert census.setaf_component_verdict(state, statement, "subsets") == "true"
    attacks.append({"attackers": ["a"]})
    assert census.setaf_component_verdict(state, statement, "subsets") == "unknown"


def test_global_components_check_target_and_penalty_independently(monkeypatch):
    monkeypatch.setattr(census, "classify_specialist_roles", lambda state: [])
    monkeypatch.setattr(census, "_collect_structured_arg_findings", lambda state: [])
    monkeypatch.setattr(
        census,
        "project_global_findings",
        lambda state: [SimpleNamespace(cites=("a", "sophisme", "qualite faible"))],
    )
    counts = measure(_state(True))
    assert counts["global_fallacy_true"] == 1
    assert counts["global_quality_false"] == 1
    assert counts["global_quality_fraction_true"] == 1
    state = _state(False)
    state["identified_fallacies"] = {}
    counts = measure(state)
    assert counts["global_fallacy_false"] == 1
    assert counts["global_quality_unknown"] == 1
    assert census.global_fallacy_verdict({}, "a") == "unknown"
    assert census.global_quality_fraction_verdict({}, "a") == "unknown"
    state["argument_quality_scores"].pop("b")
    assert census.global_quality_fraction_verdict(state, "a") == "false"


def test_counter_presence_is_not_evidence_of_discrimination():
    check = census.global_counter_presence_verdict
    assert check({}, "a") == "unknown"
    assert check({"counter_arguments": []}, "a") == "false"
    assert check({"counter_arguments": [{"target_arg_id": "a"}]}, "a") == "unknown"
    assert check({"counter_arguments": [{}]}, "a") == "unknown"
    assert check({"counter_arguments": ["malformed"]}, "a") == "unknown"


def test_counter_sample_checks_recorded_coverage_not_independence():
    state = {
        "counter_arguments": [{"target_arg_id": "a"}],
        "analysis_coverage": {"counter": {"unit_ids": ["a", "b"]}},
    }
    check = census.global_counter_sample_verdict
    assert check(state, "a") == "true"
    state["counter_arguments"].append({"target_arg_id": "b"})
    assert check(state, "a") == "false"
    state["counter_arguments"][1]["objection_aim"] = "reported"
    assert check(state, "a") == "true"
    state["counter_arguments"].append({})
    assert check(state, "a") == "unknown"
    state["counter_arguments"].pop()
    state["analysis_coverage"] = {}
    assert check(state, "a") == "unknown"


def test_structured_findings_are_counted_but_not_certified(monkeypatch):
    monkeypatch.setattr(census, "classify_specialist_roles", lambda state: [])
    monkeypatch.setattr(census, "project_global_findings", lambda state: [])
    monkeypatch.setattr(
        census,
        "_collect_structured_arg_findings",
        lambda state: [
            SimpleNamespace(capability="delp_fol_coverage", statement="unrecognised"),
            SimpleNamespace(capability="unexpected"),
        ],
    )
    counts = measure({})
    assert counts["structured_delp_fol_coverage_unknown"] == 1
    assert counts["structured_other_unknown"] == 1


def test_modal_count_excludes_unasked_propositional_bases():
    state = {
        "modal_analysis_results": [
            {"formulas": ["p"], "valid": True},
            {"formulas": ["[]p"], "valid": True},
            {"formulas": ["<>q"], "valid": None},
        ]
    }
    assert formal_count_verdict(state, "modal", "a vérifié 1 théorie") == "true"
    assert formal_count_verdict(state, "modal", "a vérifié 2 théories") == "false"


def test_empty_arbitration_graph_only_checks_recorded_attacks():
    check = census.arbitration_empty_graph_verdict
    frame = {"name": "dung_arbitration", "attacks": []}
    state = {"dung_frameworks": {"frame": frame}}
    assert check(state) == "true"
    frame["attacks"] = [["a", "b"]]
    assert check(state) == "false"
    frame["attacks"] = [["a"]]
    assert check(state) == "unknown"
    del frame["attacks"]
    assert check(state) == "unknown"
    assert check({}) == "unknown"


def test_direct_reading_inventory_has_one_falsifier_per_variant():
    assert set(census.DIRECT_READING_FALSIFIERS) == {
        "bipolar_support",
        "bipolar_cycle",
        "jtms",
        "aspic",
        "fallacy",
        "other",
        "delp_warranted",
        "delp_defeated",
        "delp_undecided",
        "delp_mixed",
        "delp_contested",
    }
    assert all(census.DIRECT_READING_FALSIFIERS.values())


def test_direct_convergence_screen_does_not_certify_presence(monkeypatch):
    signals = [SimpleNamespace(lens="bipolar", roles=(census.ROLE_PORTEUR,))]
    candidates = [SimpleNamespace(unit_id="a", signals=signals)]
    monkeypatch.setattr(
        census,
        "build_act2_evidence",
        lambda state: SimpleNamespace(lens_convergences=candidates),
    )
    monkeypatch.setattr(
        census,
        "apply_convergence_sentences",
        lambda text, evidence, state: (text + " composed", ""),
    )
    monkeypatch.setattr(
        census, "_sentence_and_anchor", lambda *args: ("composed", "anchor")
    )
    state = {
        "act2_narrative": "existing",
        "raw_text": "source",
        "identified_arguments": {"a": "source"},
    }
    assert census.direct_convergence_screen(state) == {
        "candidates": 1,
        "present_unverified": 1,
        "bipolar_edge_unknown": 1,
        "reading_bipolar_support_unknown": 1,
        "anchor_document_unknown": 1,
        "already_present": 0,
        "newly_inserted": 1,
    }
    monkeypatch.setattr(
        census, "_sentence_and_anchor", lambda *args: ("composed", "source […]")
    )
    counts = census.direct_convergence_screen(state)
    assert counts["anchor_document_true"] == 1
    assert counts["present_unverified"] == 1
    assert census.direct_convergence_screen(state, "composed")["page_present"] == 1
    assert (
        census.direct_convergence_screen(state, "not present")["page_unresolved"] == 1
    )
    candidates[0].signals = [SimpleNamespace(lens="delp", kind="warranted", records=())]
    assert (
        census.direct_convergence_screen(state)["reading_delp_warranted_unknown"] == 1
    )
    candidates[0].signals = [
        SimpleNamespace(lens="delp", kind="unexpected", records=())
    ]
    assert (
        census.direct_convergence_screen(state)["reading_delp_contested_unknown"] == 1
    )
    candidates[0].signals = [SimpleNamespace(lens=census.LENS_DUNG)]
    assert census.direct_convergence_screen(state) == {
        "candidates": 1,
        "dung_unclassified": 1,
        "present_unverified": 0,
        "already_present": 0,
        "newly_inserted": 0,
    }
    assert census.direct_convergence_screen({}) == {"missing_narrative": 1}


def test_direct_bipolar_edge_checks_direction_and_incomplete_data():
    check = census.direct_bipolar_edge_verdict
    state = {"bipolar_results": [{"supports": [["a", "b"]]}]}
    assert check(state, "a") == "true"
    assert check(state, "b") == "false"
    state["bipolar_results"][0]["supports"].append(["incomplete"])
    assert check(state, "b") == "unknown"
    assert check({}, "a") == "unknown"


def test_direct_delp_opposed_heads_only_checks_recorded_syntax():
    phase = {"program": "p(a) -< q(b).\n~p(a) -< r(b)."}
    state = {"formal_synthesis_reports": [{"phase_results": {"delp_reasoning": phase}}]}
    records = [("delp:p(a)", "unit:a", "verdict")]
    check = census.direct_delp_opposed_heads_verdict
    assert check(state, records) == "true"
    phase["program"] = "p(a) -< q(b)."
    assert check(state, records) == "unknown"
    assert check({}, records) == "unknown"
    assert check(state, []) == "unknown"


def test_direct_delp_strict_exclusion_checks_program_heads():
    phase = {"program": "q(b).\np(a) -< q(b)."}
    state = {"formal_synthesis_reports": [{"phase_results": {"delp_reasoning": phase}}]}
    records = [("delp:p(a)", "unit:a", "verdict")]
    check = census.direct_delp_strict_exclusion_verdict
    assert check(state, records) == "true"
    phase["program"] += "\n~p(X) <- q(X)."
    assert check(state, records) == "false"
    assert check({}, records) == "unknown"
    assert check(state, []) == "unknown"


def test_direct_delp_undecided_requires_unique_recorded_answer():
    check = census.direct_delp_undecided_verdict
    record = [("delp:p", "unit:a", "verdict")]
    rows = [{"query": "p", "answer": "UNDECIDED"}]
    state = {"dung_frameworks": {"frame": {"extensions": {"delp_query_results": rows}}}}
    assert check(state, record) == "true"
    rows.append({"query": "~p", "answer": "YES"})
    assert check(state, record) == "unknown"
    rows.pop()
    rows.append({"answer": "UNDECIDED"})
    assert check(state, record) == "unknown"
    rows.pop()
    rows[0]["answer"] = "YES"
    assert check(state, record) == "unknown"
    assert check(state, []) == "unknown"
    assert check({}, record) == "unknown"


def test_direct_aspic_decision_is_only_a_recorded_component():
    check = census.direct_aspic_decision_verdict
    assert check({}, "a") == "unknown"
    assert check({"aspic_results": [{"attacks": []}]}, "a") == "unknown"
    assert (
        check(
            {"aspic_results": [{"aspic_undercut_decisions": [{"target_unit": "a"}]}]},
            "a",
        )
        == "true"
    )
    assert (
        check(
            {"aspic_results": [{"aspic_undercut_decisions": [{"target_unit": "b"}]}]},
            "a",
        )
        == "unknown"
    )


def test_direct_aspic_counter_join_refuses_index_and_ambiguity():
    decision = {"target_unit": "a", "counter_id": "c"}
    counter = {
        "id": "c",
        "target_unit_id": "a",
        "attacked_component": "inference",
        "validation": {"is_valid_attack": True},
    }
    state = {
        "aspic_results": [{"aspic_undercut_decisions": [decision]}],
        "counter_arguments": [counter],
    }
    check = census.direct_aspic_counter_verdict
    assert check(state, "a") == "true"
    counter["attacked_component"] = "premise"
    assert check(state, "a") == "false"
    counter.pop("attacked_component")
    assert check(state, "a") == "unknown"
    decision["counter_id"] = "#0"
    assert check(state, "a") == "unknown"
    decision["counter_id"] = "c"
    state["counter_arguments"].append(counter.copy())
    assert check(state, "a") == "unknown"


def test_direct_fallacy_requires_explicit_cited_speaker():
    record = {"target_argument_id": "a", "move_author": "speaker"}
    state = {"identified_fallacies": {"f": record}}
    link = (("fallacy:f", "unit:a", "detection"),)
    check = census.direct_fallacy_author_verdict
    assert check(state, "a", link) == "true"
    record.pop("move_author")
    assert check(state, "a", link) == "unknown"
    record["move_author"] = "other"
    assert check(state, "a", link) == "unknown"
    assert check(state, "b", link) == "unknown"
    assert check(state, "a", ()) == "unknown"


def test_writer_source_presence_does_not_infer_truncation_from_absence():
    state = {
        "identified_fallacies": {
            "f": {"justification": "A reason. [taxonomy:1] | Reasoning path: trace"}
        },
        "counter_arguments": [{"counter_content": "A complete objection."}],
    }
    counts = census.writer_source_presence_screen(
        state,
        {"act2": "A\nreason. A complete objection.", "act3": "A reason. A complete"},
    )
    assert counts["act2_reason_whole_present"] == 1
    assert counts["act2_objection_whole_present"] == 1
    assert counts["act3_objection_not_found"] == 1
    assert counts["act3_reason_whole_present"] == 1
    assert census.writer_source_presence_screen({}, {}) == {
        "reason_missing_records": 1,
        "objection_missing_records": 1,
    }


def test_selected_act2_reasons_follow_ids_and_detect_changes():
    row = {"justification": "A complete reason. [trace:x] | Reasoning path: trace"}
    item = SimpleNamespace(fallacy_id="f", justification="A complete reason.")
    evidence = SimpleNamespace(
        movements=[SimpleNamespace(arguments=[SimpleNamespace(fallacies=[item])])],
        unattached_findings=[],
    )
    state = {"identified_fallacies": {"f": row}}
    check = census.selected_act2_reasons_screen
    assert check(state, evidence, "A complete reason.") == {
        "selected": 1,
        "whole_in_prompt": 1,
    }
    item.justification = "A complete […]"
    assert check(state, evidence, "A complete […]") == {
        "selected": 1,
        "different_or_absent": 1,
    }
    assert check({}, evidence, "A complete […]") == {"selected": 1, "unknown": 1}


def test_selected_act3_reasons_require_unique_source_and_respect_cap():
    point = SimpleNamespace(source="fallacy", target_arg_id="a", detail="A reason.")
    evidence = SimpleNamespace(weak_points=[point], carrying_fallacies=None)
    row = {"justification": "A reason. [trace:x]"}
    check = census.selected_act3_reasons_screen
    assert check({"identified_fallacies": {"f": row}}, evidence, "A reason.") == {
        "selected": 1,
        "whole_in_prompt": 1,
    }
    assert check(
        {"identified_fallacies": {"f": row, "g": row}}, evidence, "A reason."
    ) == {
        "selected": 1,
        "unknown": 1,
    }
    evidence.weak_points = [point] * 9
    assert (
        check({"identified_fallacies": {"f": row}}, evidence, "A reason.")["selected"]
        == 8
    )


def test_selected_act2_objections_follow_movement_arguments():
    row = {"target_arg_id": "a", "counter_content": "A complete objection."}
    item = SimpleNamespace(target_arg_id="a", snippet="A complete objection.")
    evidence = SimpleNamespace(
        movements=[SimpleNamespace(arguments=[SimpleNamespace(counter_args=[item])])]
    )
    assert census.selected_act2_objections_screen(
        {"counter_arguments": [row]}, evidence, "A complete objection."
    ) == {"selected": 1, "whole_in_prompt": 1}


def test_selected_act3_objections_compare_unique_source_and_prompt():
    row = {"target_arg_id": "a", "counter_content": "A complete objection."}
    evidence = SimpleNamespace(
        counter_strategies=[
            SimpleNamespace(
                target_arg_id="a", snippet="A complete objection.", reply_note=""
            )
        ]
    )
    check = census.selected_act3_objections_screen
    assert check({"counter_arguments": [row]}, evidence, "A complete objection.") == {
        "selected": 1,
        "whole_in_prompt": 1,
    }
    assert check({"counter_arguments": [row]}, evidence, "Absent") == {
        "selected": 1,
        "not_whole_or_absent": 1,
    }
    evidence.counter_strategies[0].snippet = "A complete […]"
    assert check({"counter_arguments": [row]}, evidence, "A complete […]") == {
        "selected": 1,
        "not_whole_or_absent": 1,
    }
    assert check({"counter_arguments": [row, row]}, evidence, "A complete […]") == {
        "selected": 1,
        "unknown": 1,
    }


def test_standalone_fallacy_span_replay_checks_document_not_justification(monkeypatch):
    state = {
        "raw_text": "A real statement appears here.",
        "identified_fallacies": {
            "f": {
                "type": "example",
                "justification": "This is the generated explanation.",
                "problematic_quote": "A real statement",
            }
        },
    }
    # The repaired producer withholds this too-short passage; it is not said.
    assert census.standalone_fallacy_span_screen(state) == {"withheld": 1}
    diagnosis = SimpleNamespace(
        fallacy_id="f", textual_span="This is the generated explanation."
    )
    monkeypatch.setattr(
        census.DeepSynthesisAgent,
        "_build_fallacy_diagnoses",
        lambda _: [diagnosis],
    )
    assert census.standalone_fallacy_span_screen(state) == {
        "said": 1,
        "not_in_document": 1,
    }
    diagnosis.textual_span = "A real statement"
    assert census.standalone_fallacy_span_screen(state) == {"said": 1, "in_document": 1}
    state["raw_text"] = ""
    assert census.standalone_fallacy_span_screen(state) == {"said": 1, "unknown": 1}
    diagnosis.textual_span = ""
    assert census.standalone_fallacy_span_screen(state) == {"withheld": 1}
