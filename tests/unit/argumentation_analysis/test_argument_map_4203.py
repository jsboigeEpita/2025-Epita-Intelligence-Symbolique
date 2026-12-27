"""Synthetic, network-free checks of the experimental map forms."""

import pytest

from argumentation_analysis.reporting.restitution.argument_map import (
    InvalidMap,
    produce_map,
    verify_map,
)
from argumentation_analysis.reporting.restitution.acts import RestitutionActs
from argumentation_analysis.reporting.restitution.renderer import (
    render_restitution_report,
)

DOCUMENT = "Alpha grows slowly. Beta needs sunlight."


def candidate():
    return {
        "thesis": "Both plants need care.",
        "movements": [
            {
                "start_quote": "Alpha grows slowly.",
                "quote": "Alpha grows slowly.",
                "action": "Presents alpha.",
                "claim": "Alpha grows slowly.",
                "reasons": [],
            },
            {
                "start_quote": "Beta needs sunlight.",
                "quote": "Beta needs sunlight.",
                "action": "Presents beta.",
                "claim": "Beta needs sunlight.",
                "reasons": [],
            },
        ],
    }


def test_producer_reads_once_and_anchors():
    prompts = []

    def reader(prompt):
        prompts.append(prompt)
        data = candidate()
        if "<document>" in prompt:
            data["movements"] = data["movements"][:1]
        else:
            data["movements"][0]["role"] = "pilier"
            data["movements"][0]["supports"] = 2
            data["movements"][0]["unstated"] = "An assumption."
            data["movements"][0]["responds_to"] = "A different view."
        return data

    result = produce_map(DOCUMENT, reader)
    assert len(prompts) == 2 and DOCUMENT in prompts[0] and "<extrait>" in prompts[1]
    assert result.movements[0].start == 0
    assert result.movements[0].role == "pilier" and result.movements[0].supports == 2
    assert result.movements[0].unstated == "An assumption."
    assert result.movements[0].responds_to == "A different view."
    assert result.movements[1].quote == "Beta needs sunlight."


def test_refuses_unanchored_or_misplaced():
    for key, value in (("start_quote", "missing"), ("quote", "Beta needs sunlight.")):
        data = candidate()
        data["movements"][0][key] = value
        with pytest.raises(InvalidMap):
            verify_map(DOCUMENT, data)
    data = candidate()
    data["movements"].reverse()
    with pytest.raises(InvalidMap):
        verify_map(DOCUMENT, data)
    for key, value in (("role", "unknown"), ("supports", 3)):
        data = candidate()
        data["movements"][0][key] = value
        with pytest.raises(InvalidMap):
            verify_map(DOCUMENT, data)


def test_forms_default_long_and_short():
    acts = RestitutionActs(
        act1_framing="First act.",
        act2_narrative="Second act.",
        act3_conclusion="Third act.",
    )
    default = render_restitution_report(acts).markdown
    assert "Carte de l'argumentation" not in default
    with pytest.raises(TypeError, match="map_form"):
        render_restitution_report(acts, map_form="short")


def test_placement_preserves_records_and_counts_unplaced():
    from argumentation_analysis.reporting.restitution.map_findings import place_findings
    from argumentation_analysis.reporting.restitution.argument_map import render_map

    mapping = verify_map(DOCUMENT, candidate())
    original = {
        "target_argument_id": "u1",
        "justification": "kept verbatim",
        "confidence": 0.7,
        "type": "example",
        "family": "synthetic",
        "move_author": "reported",
    }
    state = {
        "argument_provenance": {
            "u1": {"offset": 0, "source_quote": "Alpha grows slowly."}
        },
        "analysis_coverage": {"fallacy_per_argument": {"unit_ids": ["u1"]}},
        "identified_fallacies": {
            "one": original,
            "two": {"target_argument_id": "missing"},
        },
        "counter_arguments": [
            {
                "original_argument": "Beta needs sunlight.",
                "counter_content": "exact counter",
                "validation": {"is_valid_attack": True},
            }
        ],
        "argument_quality_scores": {"u1": {"overall": 0.6}},
        "coverage_review": {"items": [{"offset": 0, "quote": "invented"}]},
    }
    placed = place_findings(state, DOCUMENT, mapping)
    assert placed["groups"][0]["fallacies"] == [{"id": "one", "record": original}]
    assert len(placed["unplaced"]["fallacies"]) == 1
    assert len(placed["groups"][1]["counters"]) == 1
    assert placed["examined"] == [1, 0]
    assert (
        len(placed["groups"][0]["quality"]) == 1
        and len(placed["unplaced"]["review"]) == 1
    )
    text = render_map(mapping, placed)
    assert "ne valent pas approbation" in text and "fallacies=1" in text
    assert (
        "kept verbatim" in text
        and "exact counter" in text
        and "auteur : reported" in text
    )
    limited = render_map(mapping, placed, budget=1)
    assert "kept verbatim" not in limited and "exact counter" not in limited
    assert "dépasse le budget" in limited
    state["identified_fallacies"]["three"] = {
        "target_argument_id": "u1",
        "justification": '"Beta needs sunlight."',
    }
    placed = place_findings(state, DOCUMENT, mapping)
    assert placed["groups"][1]["fallacies"][0]["id"] == "three"
    state["counter_arguments"] = {"bad": "shape"}
    with pytest.raises(ValueError, match="counter-argument"):
        place_findings(state, DOCUMENT, mapping)


def test_pipeline_forms_share_one_map_and_snapshot(tmp_path, monkeypatch):
    import json
    from scripts.panel import map_replay_4222 as adapter

    monkeypatch.setattr(
        adapter,
        "__file__",
        str(tmp_path / "scripts/panel/map_replay_4222.py"),
    )

    state = {
        "raw_text": DOCUMENT,
        "act1_framing": "First act.",
        "act2_narrative": "Second act.",
        "act3_conclusion": "Third act.",
    }
    prompts = []

    def reader(prompt):
        prompts.append(prompt)
        state["act3_conclusion"] = "Changed after snapshot."
        data = candidate()
        if "<document>" in prompt:
            data["movements"] = data["movements"][:1]
        return data

    from types import SimpleNamespace

    def frozen_render(snapshot, source_id=None):
        return SimpleNamespace(
            markdown=(
                f"### Acte I\n{snapshot['act1_framing']} {snapshot['act2_narrative']}\n"
                f"### Acte III\n### Comment se faire son avis\n{snapshot['act3_conclusion']}"
            )
        )

    monkeypatch.setattr(adapter, "render_spectacular_restitution", frozen_render)
    frozen = frozen_render(state).markdown
    serialized = adapter.build_serialized_map_state(state, reader, frozen_report=frozen)
    path = tmp_path / "argumentation_analysis/evaluation/results/map/state.json"
    adapter.save_serialized_map_state(serialized, path)
    forms = adapter.render_serialized_map_forms(
        path.read_text(encoding="utf-8"), frozen_report=frozen
    )
    with pytest.raises(FileExistsError):
        adapter.save_serialized_map_state(serialized, path)
    with pytest.raises(ValueError):
        adapter.save_serialized_map_state(serialized, tmp_path / "tracked.json")
    bad = json.loads(serialized)
    bad["argument_map_4203"]["reading"]["mouvements"][0]["citation"] = "invented"
    with pytest.raises(ValueError, match="digest"):
        adapter.render_serialized_map_forms(json.dumps(bad), frozen_report=frozen)
    assert len(prompts) == 2  # one full reading, one wide-window reading
    for report in forms.values():
        assert "Both plants need care." in report.markdown
        assert "Third act." in report.markdown
        assert "Changed after snapshot." not in report.markdown
    assert "First act." in forms["long"].markdown
    assert "First act." not in forms["short"].markdown


def test_serialized_forms_preserve_rich_object_report(monkeypatch):
    import json

    from argumentation_analysis.core.shared_state import UnifiedAnalysisState
    from scripts.panel import map_replay_4222 as adapter
    from argumentation_analysis.reporting.restitution.act3_refused_annex import (
        REFUSED_ANNEX_TITLE,
    )

    state = UnifiedAnalysisState(DOCUMENT)
    state.act1_framing = "First act."
    state.act2_narrative = "Second act."
    state.act3_conclusion = "Third act."
    state.identified_fallacies = {
        "f1": {"fallacy_type": "ad hominem", "justification": "Both plants need care."}
    }
    state.bipolar_results = [
        {
            "id": "bipolar_1",
            "framework_type": "necessity",
            "arguments": ["arg_7", "arg_8"],
            "supports": [["arg_7", "arg_8"]],
        }
    ]
    state.reading_window_status = {
        "fallacy_per_argument": {
            "status": "completed",
            "units": 1,
            "unit_total": 2,
            "window": 12,
        }
    }
    state.analysis_coverage = {"total_units": 2, "analyzed_units": 1}

    def reader(prompt):
        data = candidate()
        if "<document>" in prompt:
            data["movements"] = data["movements"][:1]
        return data

    from types import SimpleNamespace

    baseline = adapter.render_spectacular_restitution(state).markdown
    frozen = (
        "### Acte I\nFirst act.\n### Acte III\n### Comment se faire son avis\nThird act.\n"
        + baseline
    )
    monkeypatch.setattr(
        adapter,
        "render_spectacular_restitution",
        lambda snapshot, source_id=None: SimpleNamespace(markdown=frozen),
    )
    serialized = adapter.build_serialized_map_state(state, reader, frozen_report=frozen)
    snapshot = json.loads(serialized)
    assert snapshot["raw_text"] == DOCUMENT
    actual = adapter.render_serialized_map_forms(serialized, frozen_report=frozen)
    for form in ("long", "short"):
        assert REFUSED_ANNEX_TITLE in baseline
        assert "arg_7" in baseline
        assert "détection de sophismes — lecture par argument" in baseline
        assert actual[form].markdown.endswith(baseline)
        assert actual[form].verdict.band == "WARN"


@pytest.mark.parametrize("bad", [{1, 2}, (1, 2), float("nan"), {1: "value"}])
def test_non_json_state_is_refused_before_reader(bad):
    from argumentation_analysis.core.shared_state import UnifiedAnalysisState
    from scripts.panel.map_replay_4222 import build_serialized_map_state

    state = UnifiedAnalysisState(DOCUMENT)
    state.bipolar_results = [{"nested": bad}]
    calls = []
    with pytest.raises(ValueError, match="JSON"):
        build_serialized_map_state(
            state, lambda prompt: calls.append(prompt), frozen_report=""
        )
    assert calls == []


def test_budget_groups_only_untouched_narrative_and_preserves_counts():
    from argumentation_analysis.reporting.restitution.argument_map import (
        ArgumentMap,
        Movement,
        render_map,
    )

    movements = tuple(
        Movement(
            i * 10,
            (i + 1) * 10,
            f"quote{i}",
            "important " + "x" * 80 if i == 3 else "narrative " + "y" * 90,
            "",
            (),
            "pilier" if i == 3 else "recit",
        )
        for i in range(4)
    )
    mapping = ArgumentMap("Thesis", movements, 40)
    groups = [
        {
            "units": [f"u{i}"],
            "fallacies": [],
            "counters": [],
            "quality": [],
            "review": [],
        }
        for i in range(4)
    ]
    placement = {"groups": groups, "examined": [1, 0, 1, 1], "unplaced": {"units": []}}
    outputs = [render_map(mapping, placement, budget=n) for n in range(400, 1400)]
    grouped = [
        x
        for x in outputs
        if "1 à 3. Mouvements" in x
        and "important " in x
        and "dépasse le budget" not in x
    ]
    assert grouped
    assert "3 passage(s)" in grouped[0]
    assert "Passages examinés pour les sophismes : 2" in grouped[0]
    assert "ne valent pas approbation" in grouped[0]
    full = render_map(mapping, placement)
    assert "regroupés" not in full
    assert all(f"narrative {'y' * 90}" in full for _ in range(1))


def test_real_pipeline_opt_in(tmp_path, monkeypatch):
    import asyncio
    from argumentation_analysis.core.capability_registry import CapabilityRegistry
    from argumentation_analysis.core.shared_state import UnifiedAnalysisState
    from argumentation_analysis.orchestration.workflow_dsl import WorkflowBuilder
    from argumentation_analysis.orchestration.unified_pipeline import (
        run_unified_analysis,
    )
    from scripts.panel import map_replay_4222 as adapter

    monkeypatch.setattr(
        adapter,
        "__file__",
        str(tmp_path / "scripts/panel/map_replay_4222.py"),
    )
    state = UnifiedAnalysisState(DOCUMENT)
    state.act1_framing = "First act."
    state.act2_narrative = "Second act."
    state.act3_conclusion = "Third act."
    frozen = adapter.render_spectacular_restitution(state).markdown
    assert "## Acte I — Mise en situation" in frozen
    assert "### Comment " not in frozen
    path = tmp_path / "argumentation_analysis/evaluation/results/map/state.json"
    calls = []

    def reader(prompt):
        calls.append(prompt)
        data = candidate()
        if "<document>" in prompt:
            data["movements"] = data["movements"][:1]
        return data

    workflow = (
        WorkflowBuilder("test")
        .add_phase("missing", capability="not_registered", optional=True)
        .build()
    )
    result = asyncio.run(
        run_unified_analysis(
            DOCUMENT,
            registry=CapabilityRegistry(),
            custom_workflow=workflow,
            state=state,
            render_restitution=True,
            context={
                "argument_map_reader": reader,
                "argument_map_state_path": str(path),
            },
        )
    )
    assert len(calls) == 2 and not path.exists()
    report = result["restitution_report"].markdown
    assert "argument_map_reports" not in result
    assert "Both plants need care." in report
    assert report.index("## Le document, mouvement par mouvement") < report.index(
        "## Acte I"
    )
    assert "First act." in report and "Second act." in report and "Third act." in report
    assert result["argument_map_status"] == "completed"
    assert result["argument_map_windows_failed"] == 0


def test_failed_window_is_reported_as_degraded():
    import asyncio
    from argumentation_analysis.core.capability_registry import CapabilityRegistry
    from argumentation_analysis.core.shared_state import UnifiedAnalysisState
    from argumentation_analysis.orchestration.workflow_dsl import WorkflowBuilder
    from argumentation_analysis.orchestration.unified_pipeline import (
        run_unified_analysis,
    )

    state = UnifiedAnalysisState(DOCUMENT)
    state.act1_framing = "First act."
    state.act2_narrative = "Second act."
    state.act3_conclusion = "Third act."
    calls = []

    def reader(prompt):
        calls.append(prompt)
        if "<document>" in prompt:
            data = candidate()
            data["movements"] = data["movements"][:1]
            return data
        return {"mouvements": []}

    workflow = (
        WorkflowBuilder("test")
        .add_phase("missing", capability="not_registered", optional=True)
        .build()
    )
    result = asyncio.run(
        run_unified_analysis(
            DOCUMENT,
            registry=CapabilityRegistry(),
            custom_workflow=workflow,
            state=state,
            render_restitution=True,
            context={"argument_map_reader": reader},
        )
    )
    assert len(calls) == 3
    assert result["argument_map_status"] == "degraded"
    assert result["argument_map_windows_failed"] == 1
    assert (
        "## Le document, mouvement par mouvement"
        in result["restitution_report"].markdown
    )


@pytest.mark.parametrize("failure", ["reader", "renderer"])
def test_map_failure_keeps_ordinary_report(monkeypatch, failure):
    import asyncio
    from argumentation_analysis.core.capability_registry import CapabilityRegistry
    from argumentation_analysis.core.shared_state import UnifiedAnalysisState
    from argumentation_analysis.orchestration.workflow_dsl import WorkflowBuilder
    from argumentation_analysis.orchestration.unified_pipeline import (
        run_unified_analysis,
    )
    from argumentation_analysis.reporting.restitution import (
        pipeline_adapter,
        reference_reading,
    )

    state = UnifiedAnalysisState(DOCUMENT)
    state.act1_framing = "First act."
    state.act2_narrative = "Second act."
    state.act3_conclusion = "Third act."
    original = pipeline_adapter.render_spectacular_restitution
    ordinary = []

    def read(*args):
        if failure == "reader":
            raise ValueError("synthetic reading failure")
        return {"mouvements": []}

    def render(*args, **kwargs):
        if kwargs.get("reference_reading") is not None:
            raise ValueError("synthetic map rendering failure")
        rendered = original(*args, **kwargs)
        ordinary.append(rendered.markdown)
        return rendered

    monkeypatch.setattr(reference_reading, "read_reference", read)
    monkeypatch.setattr(pipeline_adapter, "render_spectacular_restitution", render)
    workflow = (
        WorkflowBuilder("test")
        .add_phase("missing", capability="not_registered", optional=True)
        .build()
    )
    result = asyncio.run(
        run_unified_analysis(
            DOCUMENT,
            registry=CapabilityRegistry(),
            custom_workflow=workflow,
            state=state,
            render_restitution=True,
            context={"argument_map_reader": lambda _: {}},
        )
    )
    assert result["argument_map_status"] == "failed"
    assert len(ordinary) == 1
    assert result["restitution_report"].markdown == ordinary[0]


def test_budget_role_order_and_interleaved_finding(monkeypatch):
    from argumentation_analysis.reporting.restitution.argument_map import (
        ArgumentMap,
        Movement,
        render_map,
    )
    from argumentation_analysis.reporting.restitution import map_findings

    roles = [
        "concession",
        "reponse_adversaire",
        "accusation",
        "exhortation",
        "pilier",
        "these_centrale",
    ]
    movements = tuple(
        Movement(i * 10, (i + 1) * 10, "quote", f"action{i}", "", (), role)
        for i, role in enumerate(roles)
    )
    mapping = ArgumentMap("Thesis", movements, 60)
    groups = [
        {k: [] for k in ("units", "fallacies", "counters", "quality", "review")}
        for _ in roles
    ]
    placement = {"groups": groups, "examined": None, "unplaced": {}}
    details = [
        {"fallacies": [], "review": [], "types": "", "objection": "", "quality": ""}
        for _ in roles
    ]
    details[5]["fallacies"] = [(-0.9, "finding")]
    monkeypatch.setattr(map_findings, "finding_candidates", lambda _: details)
    outputs = [render_map(mapping, placement, n) for n in range(500, 3000)]
    sequence = [
        "action5",
        "finding",
        "action4",
        "action3",
        "action2",
        "action1",
        "action0",
    ]
    thresholds = [
        next(n for n, text in enumerate(outputs, 500) if token in text)
        for token in sequence
    ]
    assert thresholds == sorted(thresholds)


def test_grouped_details_and_best_objection():
    from argumentation_analysis.reporting.restitution.argument_map import (
        ArgumentMap,
        Movement,
        render_map,
    )

    movement = Movement(
        0, 10, "quote", "Action", "", ("reason-one", "reason-two"), "pilier"
    )
    mapping = ArgumentMap("Thesis", (movement,), 10)
    group = {k: [] for k in ("units", "fallacies", "counters", "quality", "review")}
    group["counters"] = [
        {
            "score": 0.1,
            "counter_content": "weak objection",
            "validation": {"is_valid_attack": True},
        },
        {
            "score": 0.9,
            "counter_content": "best objection",
            "validation": {"is_valid_attack": True},
        },
    ]
    group["quality"] = [
        {"unit": "u1", "record": {"overall": 0.3}},
        {"unit": "u2", "record": {"overall": 0.8}},
    ]
    placement = {"groups": [group], "examined": None, "unplaced": {}}
    for budget in range(1, 900):
        text = render_map(mapping, placement, budget)
        assert ("reason-one" in text) == ("reason-two" in text)
        assert ("u1 0.3" in text) == ("u2 0.8" in text)
        assert "weak objection" not in text
    full = render_map(mapping, placement)
    assert all(
        x in full
        for x in ("best objection", "reason-one", "reason-two", "u1 0.3", "u2 0.8")
    )


def test_finding_details_keep_confidence_order_and_unanswered_reviews():
    from argumentation_analysis.reporting.restitution.map_findings import (
        finding_candidates,
    )

    group = {k: [] for k in ("units", "fallacies", "counters", "quality", "review")}
    group["fallacies"] = [
        {"record": {"confidence": 0.6, "type": "low", "justification": "low detail"}},
        {"record": {"confidence": 0.9, "type": "high", "justification": "high detail"}},
        {
            "record": {
                "confidence": 0.2,
                "type": "provisional",
                "justification": "not posed",
            }
        },
    ]
    group["review"] = [
        {
            "class": "gap",
            "lens": "formal",
            "reason": "check",
            "routed": {"status": "failed"},
        }
    ]
    result = finding_candidates({"groups": [group]})[0]
    assert len(result["fallacies"]) == 2
    assert "high detail" in result["fallacies"][0][1]
    assert "low detail" in result["fallacies"][1][1]
    assert "provisional" in result["types"]
    assert "aucun constat rendu" in result["review"][0]


def test_undetailed_types_follow_selected_occurrences_at_every_budget():
    from argumentation_analysis.reporting.restitution.argument_map import (
        ArgumentMap,
        Movement,
        render_map,
    )
    from argumentation_analysis.reporting.restitution.map_findings import (
        finding_candidates,
    )

    movement = Movement(0, 10, "quote", "Action", "", (), "pilier")
    mapping = ArgumentMap("Thesis", (movement,), 10)
    group = {k: [] for k in ("units", "fallacies", "counters", "quality", "review")}
    group["fallacies"] = [
        {
            "id": "a",
            "record": {
                "confidence": 0.9,
                "type": "same",
                "justification": "first detail",
            },
        },
        {
            "id": "b",
            "record": {
                "confidence": 0.8,
                "type": "same",
                "justification": "second detail",
            },
        },
        {
            "id": "c",
            "record": {
                "confidence": 0.2,
                "type": "other",
                "justification": "third detail",
            },
        },
    ]
    placement = {"groups": [group], "examined": None, "unplaced": {}}
    entries = finding_candidates(placement)[0]["type_entries"]
    seen = set()
    for budget in range(250, 1200):
        text = render_map(mapping, placement, budget)
        if "carte minimale dépasse" not in text:
            assert len(text) <= budget
        first, second = "first detail" in text, "second detail" in text
        type_lines = [
            line for line in text.splitlines() if "Types enregistrés :" in line
        ]
        if type_lines:
            types = type_lines[0]
            assert (entries[0] in types) is not first
            assert (entries[1] in types) is not second
            assert entries[2] in types
            seen.add((first, second))
    assert (True, False) in seen and (True, True) in seen
    full = render_map(mapping, placement)
    assert entries[0] not in full and entries[1] not in full and entries[2] in full


def test_types_disappear_when_all_occurrences_are_detailed():
    from argumentation_analysis.reporting.restitution.argument_map import (
        ArgumentMap,
        Movement,
        render_map,
    )

    mapping = ArgumentMap(
        "Thesis", (Movement(0, 10, "quote", "Action", "", (), "pilier"),), 10
    )
    group = {k: [] for k in ("units", "fallacies", "counters", "quality", "review")}
    group["fallacies"] = [
        {"record": {"confidence": 0.9, "type": "same", "justification": "one"}},
        {"record": {"confidence": 0.8, "type": "same", "justification": "two"}},
    ]
    text = render_map(mapping, {"groups": [group], "examined": None, "unplaced": {}})
    assert "one" in text and "two" in text
    assert "Types enregistrés :" not in text
