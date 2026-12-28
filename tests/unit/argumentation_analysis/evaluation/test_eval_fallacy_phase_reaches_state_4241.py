"""#4241 — the fallacies the evaluation harness detects must reach the state.

``argumentation_analysis/evaluation/capability_eval.py`` builds its workflow
from ``EVAL_WORKFLOW_PHASES`` and runs it with
``state_writers=CAPABILITY_STATE_WRITERS``. A phase's output reaches the
analysis state only through the writer keyed on the phase's capability.

Measured on ``main`` (``3345d623e``): eleven of the twelve rows name a
capability a state writer answers; ``("fallacy", "fallacy_detection")`` names
an alias TWO providers answer with TWO output shapes
(``hierarchical_fallacy_detector`` returns ``{"fallacies": [...]}``,
``self_hosted_fallacy_detector`` returns ``{"detected_fallacies": {...}}``), so
no writer can be keyed on it. The phase ran, spent its budget, produced its
result — and ``state.identified_fallacies`` stayed empty. The cell then handed
the judge a snapshot from which the detections were missing.

The repair names the producer, as #4237 did for the bridge: the row asks
``hierarchical_fallacy_detection`` — one provider, one output shape, one writer.

The capability name is also the filter key: ``FilteredRegistry`` lets a
provider through when its capability is in the config's list. Renaming one
side alone makes the phase unreachable in every cell that lists it, silently —
the agreement guard below reads both directions.

Stub route only: the producer is recorded at the registry level as production
records it (same name, both capability names); the real executor, the real
state writers and the real state persist its output. No LLM, no JVM, no
network; the text is synthetic (privacy HARD).
"""

from __future__ import annotations

from typing import Any, Dict, List, Tuple

import pytest

from argumentation_analysis.core.capability_registry import (
    CapabilityRegistry,
    ComponentType,
)
from argumentation_analysis.evaluation.capability_eval import (
    EVAL_WORKFLOW_PHASES,
    PRESET_CONFIGS,
    _build_eval_workflow,
    run_single_cell,
)
from argumentation_analysis.evaluation.judge import JudgeScore
from argumentation_analysis.orchestration.registry_setup import setup_registry
from argumentation_analysis.orchestration.state_writers import (
    CAPABILITY_STATE_WRITERS,
)
from argumentation_analysis.orchestration.workflow_dsl import WorkflowExecutor

#: The phase of ``EVAL_WORKFLOW_PHASES`` that asks for the fallacies.
FALLACY_PHASE = "fallacy"

#: The producer the row must name: one provider, one output shape, one writer
#: (``_write_hierarchical_fallacy_to_state`` reads ``output["fallacies"]``).
FALLACY_CAPABILITY = "hierarchical_fallacy_detection"
FALLACY_PRODUCER = "hierarchical_fallacy_detector"

#: The alias two providers answer with two output shapes: a writer keyed on it
#: could honour only one of them — the other would die silently.
ALIAS = "fallacy_detection"

SYNTHETIC_TEXT = "Texte synthétique pour le témoin."
SYNTHETIC_FALLACIES = (
    {"type": "pente-glissante", "explanation": "Le texte conclut sans soutien."},
    {
        "type": "attaque-personnelle",
        "explanation": "Le texte vise l'auteur, pas sa thèse.",
    },
)


def _fallacy_row() -> Tuple[str, str]:
    """The ``(phase name, capability)`` pair of the fallacy row."""
    rows = [row[:2] for row in EVAL_WORKFLOW_PHASES if row[0] == FALLACY_PHASE]
    assert len(rows) == 1, f"the eval table must carry one '{FALLACY_PHASE}' row"
    return rows[0]


# =============================================================================
# Guard — every row of the table has a state writer, and a name that has one
# producer
# =============================================================================


def test_every_eval_phase_has_a_state_writer() -> None:
    """The preventive half of the DoD (born red on ``main``).

    A row whose capability no state writer answers runs, costs its budget, and
    leaves nothing: the cell snapshots an analysis from which that axis is
    missing, and the judge scores it.
    """
    _, fallacy_capability = _fallacy_row()
    assert fallacy_capability, "the table is read: the fallacy row names a capability"

    without = sorted(
        capability
        for _, capability, _ in EVAL_WORKFLOW_PHASES
        if capability not in CAPABILITY_STATE_WRITERS
    )
    assert without == [], (
        "the eval workflow asks for capabilities no state writer answers: "
        f"{without} — their output would never reach the state the cell snapshots"
    )


def test_the_fallacy_row_names_one_producer() -> None:
    """The name must name ONE producer, and that producer is the hierarchical one.

    Two providers under one name means two output shapes, and the writer keyed
    on that name can only honour one of them.
    """
    _, fallacy_capability = _fallacy_row()
    providers = setup_registry().find_for_capability(fallacy_capability)
    names = [provider.name for provider in providers]
    assert names == [FALLACY_PRODUCER], (
        f"the fallacy row asks for '{fallacy_capability}', served by {names}: "
        "two producers under one name means two output shapes, and only one "
        "of them could be written"
    )


def test_the_preset_lists_and_the_phase_table_agree_on_every_capability() -> None:
    """The trap of the repair: the capability name is also the filter key.

    ``FilteredRegistry`` keeps a provider when its capability is in the
    config's list. A preset naming a capability no phase asks for is refused at
    startup (#2760); a phase no preset names is unreachable in every cell.
    """
    phase_capabilities = {capability for _, capability, _ in EVAL_WORKFLOW_PHASES}
    preset_capabilities = {
        capability
        for config in PRESET_CONFIGS.values()
        for capability in config.capabilities
    }
    assert phase_capabilities, "the table is read: it names capabilities"
    assert preset_capabilities <= phase_capabilities, (
        "a preset asks for a capability no phase serves: "
        f"{sorted(preset_capabilities - phase_capabilities)}"
    )
    assert phase_capabilities <= preset_capabilities, (
        "a phase is named by no preset, so it is unreachable in every cell: "
        f"{sorted(phase_capabilities - preset_capabilities)}"
    )
    # ``full`` says "All available capabilities".
    assert set(PRESET_CONFIGS["full"].capabilities) == phase_capabilities


# =============================================================================
# Witness — a cell leaves in the state what its config asks for
# =============================================================================


class _RecordingJudge:
    """Stands in for the LLM judge: records the snapshot it is handed."""

    def __init__(self) -> None:
        self.snapshots: List[Dict[str, Any]] = []

    async def evaluate(
        self, input_text: str, workflow_name: str, analysis_results: Dict[str, Any]
    ) -> JudgeScore:
        self.snapshots.append(dict(analysis_results))
        return JudgeScore(
            completeness=4.0,
            accuracy=4.0,
            depth=4.0,
            coherence=4.0,
            actionability=4.0,
            overall=4.0,
            reasoning="stub",
            judge_model="stub",
        )


def _registry(calls: List[str], states: List[Any]) -> CapabilityRegistry:
    """The fallacy producer, recorded as production records it
    (``registry_setup.py``): its name and BOTH capability names."""
    registry = CapabilityRegistry()

    async def _fallacies(text: str, ctx: Dict[str, Any]) -> Dict[str, Any]:
        calls.append(FALLACY_PHASE)
        # The executor hands every phase the state it writes to.
        states.append(ctx.get("_state_object"))
        return {"fallacies": [dict(finding) for finding in SYNTHETIC_FALLACIES]}

    registry.register(
        name=FALLACY_PRODUCER,
        component_type=ComponentType.SERVICE,
        capabilities=[FALLACY_CAPABILITY, ALIAS],
        invoke=_fallacies,
        metadata={},
    )
    return registry


@pytest.mark.asyncio
@pytest.mark.parametrize("preset", sorted(PRESET_CONFIGS))
async def test_an_eval_cell_leaves_in_the_state_what_its_config_asks_for(
    preset: str,
) -> None:
    """The positive half of the DoD, on every preset (born red on ``main`` for
    the three presets that activate the fallacy phase; a control for the six
    others, which must keep passing).

    A cell whose config carries the fallacy capability runs the producer and
    leaves the fallacies in the state — the state the cell snapshots and the
    judge reads. A cell whose config does not carry it runs no fallacy phase.
    """
    _, fallacy_capability = _fallacy_row()
    asks_for_fallacies = fallacy_capability in PRESET_CONFIGS[preset].capabilities
    calls: List[str] = []
    states: List[Any] = []
    judge = _RecordingJudge()
    registry = _registry(calls, states)

    cell = await run_single_cell(
        config=PRESET_CONFIGS[preset],
        document_text=SYNTHETIC_TEXT,
        document_name="doc_A",
        document_index=0,
        full_registry=registry,
        judge=judge,
        workflow=_build_eval_workflow(),
        executor=WorkflowExecutor(registry),
    )

    (snapshot,) = judge.snapshots
    assert cell.phases_failed == 0, f"{preset}: a phase failed ({cell})"
    if not asks_for_fallacies:
        # Control: the filter blocks the producer, the state stays empty.
        assert calls == [], f"{preset} does not list the fallacy capability"
        assert not snapshot.get("identified_fallacies"), preset
        assert cell.phases_run == 0, f"{preset}: {cell}"
        return

    assert calls == [FALLACY_PHASE], (
        f"{preset}: the fallacy phase never ran its producer (calls: {calls}) — "
        "the row asks for a capability the filter does not let through"
    )
    assert cell.phases_run == 1, f"{preset}: {cell}"
    assert cell.phases_skipped == len(EVAL_WORKFLOW_PHASES) - 1, f"{preset}: {cell}"

    (state,) = states
    assert state.identified_fallacies, (
        f"{preset}: the fallacies never reached the state — the phase ran, and "
        f"no state writer answers the capability it asked for"
    )
    types = {record.get("type") for record in state.identified_fallacies.values()}
    assert types == {finding["type"] for finding in SYNTHETIC_FALLACIES}

    judged = snapshot.get("identified_fallacies") or {}
    judged_types = {record.get("type") for record in judged.values()}
    assert (
        judged_types == types
    ), f"{preset}: the judge was handed a snapshot without the fallacies"
