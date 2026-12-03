"""One-shot detections carry the family of the node their label names (#3773 (b)).

Each witness runs the real one-shot call path and the real state writer; only
the model's reply is doubled. The taxonomy rows are synthetic: nothing here
comes from a document.
"""

import asyncio
import csv
import json
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, create_autospec

from semantic_kernel import Kernel

from argumentation_analysis.core.shared_state import UnifiedAnalysisState
from argumentation_analysis.orchestration.invoke_callables import (
    _merge_fallacy_results,
    _walk_single_fallacy_unit,
)
from argumentation_analysis.orchestration.state_writers import (
    _write_hierarchical_fallacy_to_state,
)
from argumentation_analysis.plugins.fallacy_workflow_plugin import FallacyWorkflowPlugin
from argumentation_analysis.reporting.restitution import act2_narrative_plugin as act2
from argumentation_analysis.utils.taxonomy_name_lookup import (
    index_taxonomy_nodes,
    lookup_taxonomy_name,
)

TEXT = "Une phrase synthétique."

TAXONOMY = [
    {
        "PK": "1",
        "path": "1.1",
        "depth": "1",
        "text_fr": "Appel à l'autorité",
        "nom_vulgarisé": "Autorité",
        "Famille": "Insuffisance",
    },
    {
        "PK": "2",
        "path": "1.1.2",
        "depth": "2",
        "text_fr": "Appel à l'autorité personnelle",
        "Famille": "Insuffisance",
    },
    {
        "PK": "3",
        "path": "1.9",
        "depth": "1",
        "text_fr": "Exemple précis",
        "nom_vulgarisé": "Précis",
        "Famille": "Influence",
    },
    {
        "PK": "4",
        "path": "2.4",
        "depth": "1",
        "text_fr": "Argument d’autorité impersonnelle",
        "Famille": "Obstruction",
    },
    {
        "PK": "5",
        "path": "3.1",
        "depth": "1",
        "text_fr": "Double nom",
        "Famille": "Influence",
    },
    {
        "PK": "6",
        "path": "3.2",
        "depth": "1",
        "text_fr": "Double nom",
        "Famille": "Obstruction",
    },
]

COLUMNS = ["PK", "path", "depth", "text_fr", "nom_vulgarisé", "Famille"]


def _plugin(reply, taxonomy_file_path=None):
    plugin = FallacyWorkflowPlugin(
        master_kernel=create_autospec(Kernel, instance=True),
        llm_service=MagicMock(),
        taxonomy_data=None if taxonomy_file_path else TAXONOMY,
        taxonomy_file_path=taxonomy_file_path,
    )
    plugin.llm_service.get_chat_message_content = AsyncMock(return_value=reply)
    return plugin


async def _detections(reply, taxonomy_file_path=None):
    """The serialized detections of one one-shot run answered by ``reply``."""
    run = await _plugin(reply, taxonomy_file_path)._run_one_shot(TEXT)
    return json.loads(run)["fallacies"]


def _written(detections):
    """The state entries the pipeline writer records for ``detections``."""
    state = UnifiedAnalysisState(TEXT)
    _write_hierarchical_fallacy_to_state({"fallacies": detections}, state, {})
    return list(state.identified_fallacies.values())


def _vendored_taxonomy():
    return (
        Path(__file__).resolve().parents[4]
        / "argumentation_analysis"
        / "data"
        / "argumentum_fallacies_taxonomy.csv"
    )


async def test_reply_with_a_coherent_pk_records_that_nodes_family():
    (entry,) = _written(
        await _detections(
            json.dumps({"fallacy_name": "Exemple précis", "taxonomy_pk": "3"})
        )
    )
    assert entry["family"] == "Influence"
    assert "[taxonomy:3]" in entry["justification"]


async def test_reply_without_a_pk_gets_the_node_its_label_names():
    (entry,) = _written(
        await _detections(
            json.dumps({"fallacy_name": "Exemple précis", "taxonomy_pk": ""})
        )
    )
    assert entry["family"] == "Influence"
    assert "[taxonomy:3]" in entry["justification"]


async def test_a_pk_naming_another_node_does_not_decide_the_family():
    (entry,) = _written(
        await _detections(
            json.dumps({"fallacy_name": "Exemple précis", "taxonomy_pk": "1"})
        )
    )
    assert entry["family"] == "Influence"
    assert "[taxonomy:3]" in entry["justification"]
    assert "[taxonomy:1]" not in entry["justification"]


async def test_the_replied_pk_settles_a_name_two_rows_carry():
    (named,) = _written(
        await _detections(
            json.dumps({"fallacy_name": "Double nom", "taxonomy_pk": "6"})
        )
    )
    (unnamed,) = _written(
        await _detections(json.dumps({"fallacy_name": "Double nom", "taxonomy_pk": ""}))
    )
    assert named["family"] == "Obstruction"
    assert unnamed["family"] == "Influence"


async def test_either_apostrophe_names_the_node():
    (entry,) = _written(
        await _detections(
            json.dumps(
                {"fallacy_name": "Argument d'autorité impersonnelle", "taxonomy_pk": ""}
            )
        )
    )
    assert entry["family"] == "Obstruction"


async def test_a_name_read_from_free_text_gets_its_nodes_family():
    """No JSON object in the reply: the name is read from the raw text."""
    (entry,) = _written(
        await _detections("Le texte tient un appel à l'autorité personnelle.")
    )
    assert entry["family"] == "Insuffisance"
    assert "[taxonomy:2]" in entry["justification"]


async def test_a_label_naming_no_node_keeps_the_family_absent():
    """Nothing is invented for a label outside the taxonomy (#1019)."""
    (entry,) = _written(
        await _detections(json.dumps({"fallacy_name": "Zorblax", "taxonomy_pk": "3"}))
    )
    assert "family" not in entry
    assert "[taxonomy:3]" in entry["justification"]


async def test_a_retired_label_stays_unnamed_on_the_vendored_taxonomy():
    """No alias is reinstated for a name the resync retired (#3764, #3773)."""
    (entry,) = _written(
        await _detections(
            json.dumps({"fallacy_name": "Appel aux têtes blondes", "taxonomy_pk": ""}),
            _vendored_taxonomy(),
        )
    )
    assert "family" not in entry


async def test_a_recorded_family_survives_a_taxonomy_that_answers_otherwise(
    monkeypatch,
):
    """The grouping of a replay reads the record, not the CSV vendored later."""
    (entry,) = _written(
        await _detections(
            json.dumps({"fallacy_name": "Exemple précis", "taxonomy_pk": "3"})
        )
    )
    monkeypatch.setattr(
        act2, "_TAXONOMY_NAME_TO_FAMILY", {"exemple précis": "Obstruction"}
    )
    assert act2._reconcile_family(entry) == "Influence"
    state = {
        "raw_text": TEXT,
        "identified_arguments": {"a": TEXT},
        "identified_fallacies": {"f1": {**entry, "target_argument_id": "a"}},
        "argument_quality_scores": {},
        "counter_arguments": [],
        "analysis_coverage": {"fallacy_per_argument": {"unit_ids": ["a"]}},
    }
    themes = [movement.theme for movement in act2.build_act2_evidence(state).movements]
    assert themes == ["Influence"]


async def test_a_unit_retried_with_one_shot_after_a_timeout_records_the_family(
    tmp_path, monkeypatch
):
    """The per-argument walk: guided call over budget, one-shot retry."""
    taxonomy = tmp_path / "taxonomy.csv"
    with taxonomy.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(TAXONOMY)

    service = MagicMock()
    service.get_chat_message_content = AsyncMock(
        return_value=json.dumps({"fallacy_name": "Exemple précis", "taxonomy_pk": "3"})
    )
    real_one_shot = FallacyWorkflowPlugin._run_one_shot
    regimes = []

    async def _guided(self, argument_text, **kwargs):
        regimes.append(kwargs.get("use_one_shot", False))
        if not kwargs.get("use_one_shot"):
            raise asyncio.TimeoutError
        return await real_one_shot(self, argument_text)

    monkeypatch.setattr(FallacyWorkflowPlugin, "run_guided_analysis", _guided)

    result = await _walk_single_fallacy_unit(TEXT, "arg_1", service, str(taxonomy))
    assert regimes == [False, True]
    (entry,) = _written(result["fallacies"])
    assert entry["family"] == "Influence"


async def test_two_labels_naming_one_node_merge_as_one_detection():
    """A detection's node is its identity in the merge, as for the descent."""
    first = await _detections(
        json.dumps({"fallacy_name": "Exemple précis", "taxonomy_pk": ""})
    )
    second = await _detections(
        json.dumps({"fallacy_name": "Précis", "taxonomy_pk": ""})
    )
    merged = _merge_fallacy_results(first, second)
    assert len(merged) == 1
    assert merged[0]["detection_paths"] == ["fallacy_descent", "fallacy_per_argument"]
    assert merged[0]["family"] == "Influence"


def test_the_writer_and_the_reader_name_one_node_alike():
    """Over every vendored name and its other apostrophe: one answer."""
    path = _vendored_taxonomy()
    with path.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    nodes = index_taxonomy_nodes(rows)
    labels = [
        row[column]
        for row in rows
        for column in ("nom_vulgarisé", "text_fr")
        if row.get(column)
    ]
    assert labels
    spellings = {
        spelling
        for label in labels
        for spelling in (label, label.replace("'", "’"), label.replace("’", "'"))
    }
    for spelling in spellings:
        reader = act2._reconcile_family({"type": spelling})
        node = lookup_taxonomy_name(spelling, nodes)
        if node is None:
            assert reader == "hors taxonomie"
        else:
            assert reader == str(node.get("Famille")).strip()
