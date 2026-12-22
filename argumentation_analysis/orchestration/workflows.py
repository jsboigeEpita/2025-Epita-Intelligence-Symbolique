"""Pre-built workflow definitions for the unified pipeline.

Provides build_*_workflow() functions and the workflow catalog.

Split from unified_pipeline.py (#310).
"""

import logging
import os
from dataclasses import replace
from typing import Dict, Any, List, Optional, Sequence, Set

from argumentation_analysis.orchestration.selection import FORMAL_PRIORITY_PILLARS
from argumentation_analysis.orchestration.workflow_dsl import (
    WorkflowBuilder,
    WorkflowDefinition,
)

try:
    from argumentation_analysis.orchestration.sherlock_modern_orchestrator import (
        build_sherlock_modern_workflow,
    )
except ImportError:
    build_sherlock_modern_workflow = None  # type: ignore[assignment]

logger = logging.getLogger("UnifiedPipeline")

__all__ = [
    "build_light_workflow",
    "build_standard_workflow",
    "build_full_workflow",
    "_should_rerun_fallacy",
    "_increment_fallacy_rerun",
    "build_iterative_analysis_workflow",
    "build_nl_to_logic_workflow",
    "build_quality_gated_counter_workflow",
    "build_debate_governance_loop_workflow",
    "build_jtms_dung_loop_workflow",
    "build_neural_symbolic_fallacy_workflow",
    "build_hierarchical_fallacy_workflow",
    "build_spectacular_workflow",
    "build_formal_extended_workflow",
    "build_sherlock_modern_workflow",
    "WORKFLOW_CATALOG",
    "get_workflow_catalog",
    "reset_workflow_catalog",
    "filter_formal_extensions",
    "declare_formal_first_reading",
    "SKIP_PHASES_ENV_VAR",
    "read_skipped_phases",
    "apply_skipped_phases",
]

# ---------------------------------------------------------------------------
# #4064 — the first reading is upstream of the frame that reads it
# ---------------------------------------------------------------------------


#: #4064 — every capability whose invoke builds the AF family frame
#: (``_af_family_frame``, the one builder of ``_af_frame_pairs``), plus the
#: JTMS population. Enumerated from the call sites, not from the panel's
#: workflow: the arm is a runtime switch on ANY workflow, so a family member
#: the spectacular DAG does not carry (``aba``, ``adf``, ``dialogue``, …)
#: still reads the reading on a workflow that does carry it.
FORMAL_READING_CONSUMERS = frozenset(
    {
        "dung_extensions",
        "bipolar_argumentation",
        "aspic_plus_reasoning",
        "ranking_semantics",
        "aba_reasoning",
        "adf_reasoning",
        "belief_revision",
        "probabilistic_argumentation",
        "dialogue_protocols",
        "setaf_reasoning",
        "weighted_argumentation",
        "social_argumentation",
        "epistemic_argumentation",
        "belief_maintenance",
    }
)


def declare_formal_first_reading(
    workflow: WorkflowDefinition, arm: Optional[str]
) -> WorkflowDefinition:
    """Declare the read the ``pillars`` frame makes, only when it is armed.

    #4064 ask 5 — the frame reads ``defining_moves``, so the phase that writes
    it must be declared upstream of the phase that consumes it, or the frame
    is built from a reading that may not have run yet (the #2969 silent-empty-
    read class). The default and the fallacy-target arms return the workflow
    UNTOUCHED: not one dependency changes under them.

    A workflow without the producer keeps its phases: the arm never adds an
    unrequested model call. Its record names the absence
    (``no first reading available``) and uses the ``off`` frame, visibly.

    The definition is COPIED: the catalog hands out the same objects to every
    caller, and an in-place ``phases`` assignment would arm the DAG of an
    unrelated ``off`` run sharing this process. Dependencies are matched by
    CAPABILITY (a workflow names its phases freely) on every consumer of the
    frame — the declared edge guards the contract against a future DAG
    re-leveling, it does not re-level anything today: measured on the
    catalog, ``first_reading`` is a root phase wherever it exists.
    """
    if arm != FORMAL_PRIORITY_PILLARS:
        return workflow
    if "first_reading" not in {phase.name for phase in workflow.phases}:
        return workflow
    return replace(
        workflow,
        phases=[
            (
                replace(phase, depends_on=[*phase.depends_on, "first_reading"])
                if phase.capability in FORMAL_READING_CONSUMERS
                and "first_reading" not in phase.depends_on
                else replace(phase, depends_on=list(phase.depends_on))
            )
            for phase in workflow.phases
        ],
    )


# ---------------------------------------------------------------------------
# Formal extension filter — #905 parametric selector
# ---------------------------------------------------------------------------

# CLI short names → capability strings (all 17 Tweety extension handlers)
_EXTENSION_CAPABILITIES: Dict[str, str] = {
    "ranking": "ranking_semantics",
    "bipolar": "bipolar_argumentation",
    "aba": "aba_reasoning",
    "adf": "adf_reasoning",
    "aspic": "aspic_plus_reasoning",
    "belief_revision": "belief_revision",
    "probabilistic": "probabilistic_argumentation",
    "dialogue": "dialogue_protocols",
    "dl": "description_logic",
    "cl": "conditional_logic",
    "setaf": "setaf_reasoning",
    "weighted": "weighted_argumentation",
    "social": "social_argumentation",
    "eaf": "epistemic_argumentation",
    "delp": "defeasible_logic",
    "qbf": "qbf_reasoning",
    "asp": "asp_reasoning",
}

# Core formal phases (always present unless --formal-extension=none)
_CORE_CAPABILITIES: Set[str] = {
    "propositional_logic",
    "fol_reasoning",
    "modal_logic",
    "dung_extensions",
}

# All extension capability strings (values of _EXTENSION_CAPABILITIES)
_ALL_EXTENSION_CAPS: Set[str] = set(_EXTENSION_CAPABILITIES.values())


def filter_formal_extensions(
    workflow: WorkflowDefinition, filter_spec: str
) -> WorkflowDefinition:
    """Remove formal extension phases from *workflow* based on *filter_spec*.

    Filter is applied at workflow construction time (anti-pendule: no
    per-callable guards). Phases whose capability is filtered out are
    removed from the DAG; downstream phases that depended on them still
    work because the executor treats missing deps as SKIPPED for
    optional phases.

    :param workflow: The workflow definition to filter (mutated in-place).
    :param filter_spec: One of "all", "core", "none", or a comma-separated
        list of CLI short names (e.g. "ranking,bipolar,aspic").
    :return: The same workflow (mutated), for chaining.
    :raises ValueError: If a comma-separated list contains unknown names.
    """
    if filter_spec == "all":
        return workflow  # no-op, backward-compat

    if filter_spec == "none":
        # Remove ALL formal phases (extensions + core 4)
        remove_caps = _ALL_EXTENSION_CAPS | _CORE_CAPABILITIES
        workflow.phases = [
            p for p in workflow.phases if p.capability not in remove_caps
        ]
        logger.info(f"formal_extension=none: removed {len(remove_caps)} capabilities")
        return workflow

    if filter_spec == "core":
        # Keep core 4, remove the 17 extensions
        workflow.phases = [
            p for p in workflow.phases if p.capability not in _ALL_EXTENSION_CAPS
        ]
        logger.info("formal_extension=core: kept core 4, removed extensions")
        return workflow

    # Comma-separated list: validate and build allowed set
    requested = [s.strip() for s in filter_spec.split(",") if s.strip()]
    unknown = set(requested) - set(_EXTENSION_CAPABILITIES.keys())
    if unknown:
        raise ValueError(
            f"Unknown formal extensions: {sorted(unknown)}. "
            f"Known: {sorted(_EXTENSION_CAPABILITIES.keys())}"
        )

    # Allowed = core 4 + specifically requested extensions
    allowed_caps = _CORE_CAPABILITIES | {
        _EXTENSION_CAPABILITIES[name] for name in requested
    }
    remove_caps = _ALL_EXTENSION_CAPS - {
        _EXTENSION_CAPABILITIES[name] for name in requested
    }
    workflow.phases = [
        p
        for p in workflow.phases
        if p.capability not in _ALL_EXTENSION_CAPS or p.capability in allowed_caps
    ]
    logger.info(f"formal_extension={filter_spec}: keeping {sorted(requested)}")
    return workflow


# ---------------------------------------------------------------------------
# Phase skip switch — #3377 (the ablation arms)
# ---------------------------------------------------------------------------

#: Name of the environment variable holding the comma-separated list of phases
#: to leave OUT of the workflow this run builds. Two consumers need the same
#: mechanism with a different phase: this issue's persona arm
#: (``historian,strategist``) and #1649's paired run (``aspic_analysis``).
#: A switch hard-wired to the personas would need a second switch for that.
SKIP_PHASES_ENV_VAR = "ARGUMENTATION_SKIP_PHASES"


def read_skipped_phases(env_var: str = SKIP_PHASES_ENV_VAR) -> List[str]:
    """Read the run-time list of phases to leave out of the workflow.

    The switch is a RUN-TIME option, not a code fork: the arms of an ablation
    differ by the value of this variable, and the code is the same.

    :param env_var: The environment variable to read (default:
        ``SKIP_PHASES_ENV_VAR``).
    :return: The phase names, in the order they were written. Empty when the
        variable is unset or blank — an empty list means "no phase is left
        out", never "everything is left out".
    """
    raw = os.environ.get(env_var, "") or ""
    names: List[str] = []
    for chunk in raw.split(","):
        name = chunk.strip()
        if name and name not in names:
            names.append(name)
    return names


def apply_skipped_phases(
    workflow: WorkflowDefinition,
    skip_names: Sequence[str],
) -> WorkflowDefinition:
    """Return *workflow* without the named phases, and without the edges at them.

    The named phases LEAVE the built workflow, and so does every dependency
    edge that pointed at them: a phase that depended on a phase that is gone
    would otherwise carry a dangling edge, and the executor would read a
    dependency that no phase can satisfy.

    An unknown name is a CALLER ERROR and raises (fail loud, never a silent
    no-op): the caller believes it is leaving a phase out, and a name that
    matches no phase of this workflow means the caller is wrong about what it
    is asking for.

    :param workflow: The workflow to filter (never mutated in place).
    :param skip_names: The phase names to leave out.
    :return: A new workflow without those phases, or *workflow* itself when
        the list is empty (an empty list leaves the workflow untouched).
    :raises ValueError: If a name is not a phase of *workflow*.
    """
    names: List[str] = []
    for raw in skip_names or []:
        name = str(raw).strip()
        if name and name not in names:
            names.append(name)
    if not names:
        # Empty list: the workflow is unchanged — the very same object.
        return workflow

    known = {phase.name for phase in workflow.phases}
    unknown = [name for name in names if name not in known]
    if unknown:
        raise ValueError(
            f"Unknown phase name(s) in the skip list: {sorted(unknown)}. "
            f"Valid phases for workflow '{workflow.name}': {sorted(known)}"
        )

    skipped = set(names)
    kept = [phase for phase in workflow.phases if phase.name not in skipped]
    kept_names = {phase.name for phase in kept}

    new_phases = []
    for phase in kept:
        deps: List[str] = []
        for dep in phase.depends_on:
            if "*" in dep:
                # A wildcard dependency resolves by fragment: it stays as long
                # as it still matches a phase that remained, and leaves when
                # it only matched the phases that went out.
                fragment = dep.replace("*", "")
                if not any(fragment in name for name in kept_names):
                    continue
                deps.append(dep)
            elif dep in skipped:
                # The edge pointed at a phase that left the DAG.
                continue
            else:
                deps.append(dep)
        if deps != list(phase.depends_on):
            phase = replace(phase, depends_on=deps)
        new_phases.append(phase)

    metadata = dict(workflow.metadata)
    metadata["phases_left_out"] = list(names)
    logger.info(
        "phase skip switch: %s left out of workflow '%s'",
        names,
        workflow.name,
    )
    return replace(workflow, phases=new_phases, metadata=metadata)


# --- Pre-built workflow definitions ---


def build_light_workflow() -> WorkflowDefinition:
    """Minimal 3-phase analysis workflow with fact extraction."""
    return (
        WorkflowBuilder("light_analysis")
        .add_phase("extract", capability="fact_extraction")
        .add_phase("quality", capability="argument_quality", depends_on=["extract"])
        .add_phase(
            "counter",
            capability="counter_argument_generation",
            depends_on=["quality"],
        )
        .build()
    )


def build_standard_workflow() -> WorkflowDefinition:
    """Standard workflow with fact extraction, fallacy detection, and quality-gated counter-arguments.

    Self-hosted LLM (Tier 2) and hierarchical fallacy detection run as optional
    phases after extraction (#297). Dung/ASPIC analysis builds attack graphs
    from detected fallacies for abstract argumentation (#286).
    """
    return (
        WorkflowBuilder("standard_analysis")
        # #3395 — the first reading: ONE call over the whole document, before
        # anything is looked at through a window. Root phase on purpose (it
        # needs the text alone, so it costs no DAG level), and declared as a
        # dependency of the per-argument fallacy pass below: that pass reads
        # ``state.defining_moves`` to prefer the units overlapping a defining
        # move, so it must run after this phase wrote them, not beside it.
        .add_phase(
            "first_reading",
            capability="first_reading",
            optional=True,
            timeout_seconds=180,
        )
        # #3387 rework — same twin as spectacular: the index queries the
        # first reading over the document's own text, and its spans feed the
        # per-argument selection of the fallacy pass below. Optional on both
        # sides: a skipped index leaves the selection exactly as it was.
        .add_phase(
            "semantic_indexing",
            capability="semantic_indexing",
            depends_on=["first_reading"],
            optional=True,
        )
        .add_phase("extract", capability="fact_extraction")
        .add_phase(
            "neural_detect",
            capability="neural_fallacy_detection",
            depends_on=["extract"],
            optional=True,
        )
        # #2890 — the merged-population consumers (quality, the per-argument
        # fallacy pass, nl_to_logic) must run AFTER every producer of that
        # population. They used to sit one DAG level BESIDE text_to_kb (the
        # heuristic whole-text producer); the executor gathers a level and
        # applies state writers only after it, so these phases read a
        # population holding the LLM extract alone (measured N=1/8 where the
        # state held 95). depends_on orders them one level later; a skipped
        # text_to_kb (optional, no provider) still completes its level, so
        # the consumers keep running on whatever population exists.
        .add_phase(
            "hierarchical_fallacy",
            capability="hierarchical_fallacy_detection",
            # #3395 — the per-argument pass reads state.defining_moves to
            # examine the units that overlap a defining move first, so it must
            # run AFTER the first reading wrote them. Optional on both sides: a
            # missing reading leaves the selection exactly as it was.
            # #3387 rework — and AFTER the index wrote (or skipped, named) the
            # ``semantic_priority_spans`` its selection spends.
            depends_on=["extract", "text_to_kb", "first_reading", "semantic_indexing"],
            optional=True,
        )
        .add_phase(
            "nl_to_logic",
            capability="nl_to_logic_translation",
            depends_on=["extract", "text_to_kb"],
            optional=True,
        )
        .add_phase(
            "pl",
            capability="propositional_logic",
            depends_on=["nl_to_logic"],
            optional=True,
        )
        .add_phase(
            "fol",
            capability="fol_reasoning",
            depends_on=["nl_to_logic"],
            optional=True,
        )
        # #3432 (ask 6b) — the cross-passage consistency check, standard twin
        # of the spectacular phase: the first reading's slots feed the wired
        # propositional reasoner, which decides the contradiction between
        # distant passages. Optional on both sides.
        .add_phase(
            "cross_passage_consistency",
            capability="cross_passage_consistency",
            depends_on=["first_reading"],
            optional=True,
            timeout_seconds=300,
        )
        # Belief-set production (#506) — the golden min_belief_sets threshold
        # has tested this chain since a9dce5e26, but standard never wired the
        # only two capabilities whose writers call add_belief_set; the red was
        # masked by the requires_api skip until #1603 recorded real-key
        # cassettes (#2296). Same wiring as spectacular (afa5b3236).
        .add_phase(
            "text_to_kb",
            capability="nl_extraction",
            depends_on=["extract"],
            optional=True,
        )
        .add_phase(
            "kb_to_tweety",
            capability="kb_to_tweety",
            depends_on=["text_to_kb"],
            optional=True,
            timeout_seconds=180,
        )
        .add_phase(
            "dung_extensions",
            capability="dung_extensions",
            depends_on=["hierarchical_fallacy", "pl"],
            optional=True,
        )
        .add_phase(
            "aspic_analysis",
            capability="aspic_plus_reasoning",
            # #1649 case 5: the invoker reads the counter phase's output (the
            # inference-counter undercut lever) — declared, or it reads a key
            # that is not written yet (the #2969 silent-empty-read class).
            depends_on=["dung_extensions", "counter"],
            optional=True,
        )
        # #2890 — see the hierarchical_fallacy comment above: quality reads
        # the merged population, so it runs after text_to_kb's writer, not
        # beside the producer.
        .add_phase(
            "quality",
            capability="argument_quality",
            depends_on=["extract", "text_to_kb"],
        )
        .add_phase(
            "counter",
            capability="counter_argument_generation",
            depends_on=["quality"],
        )
        .add_phase(
            "jtms",
            capability="belief_maintenance",
            depends_on=["counter"],
            optional=True,
        )
        .add_phase(
            "governance",
            capability="governance_simulation",
            depends_on=["quality"],
            optional=True,
        )
        # #3326 — the vote's winners get the per-argument fallacy walk AFTER
        # the vote: the vote's options (quality, k=8) and the fallacy sample
        # (k=10) share a constant 3 units, and the winner fell outside the
        # sample on every measured pass. Runs one DAG level after governance
        # (the selection is frozen before the vote — measured, #3326 step 1).
        .add_phase(
            "fallacy_winner_reading",
            capability="fallacy_winner_reading",
            depends_on=["governance"],
            optional=True,
        )
        .add_phase(
            "debate",
            capability="adversarial_debate",
            depends_on=["counter"],
            optional=True,
        )
        # Narrative synthesis (#981): produce a structured narrative from all
        # analysis results. Depends on phases that populate convergence signals.
        # #3326: the declared edge on fallacy_winner_reading — the synthesis
        # reads the coverage record the targeted reading grows (the #2969
        # silent-empty-read class: declare the read, never trust the level).
        .add_phase(
            "narrative_synthesis",
            capability="narrative_synthesis",
            depends_on=[
                "quality",
                "hierarchical_fallacy",
                "counter",
                "jtms",
                "dung_extensions",
                "fallacy_winner_reading",
            ],
            optional=True,
        )
        # Local LLM offline analysis (#835 A-10) — skipped if endpoint absent
        .add_phase(
            "local_llm",
            capability="local_llm",
            depends_on=["extract"],
            optional=True,
        )
        .build()
    )


def build_full_workflow() -> WorkflowDefinition:
    """Full pipeline traversing all 12 capabilities with LLM extraction.

    Includes Dung/ASPIC abstract argumentation phases that build attack
    graphs from detected fallacies (#286).
    """
    return (
        WorkflowBuilder("full_analysis")
        .add_phase(
            "transcribe",
            capability="speech_transcription",
            optional=True,
        )
        # #3387 rework — full gains the first reading its index needs as a
        # query: without it the index skipped with ``no_reading_query`` on
        # every run (measured on the PR head), so the spans never existed
        # here either. Root phase like its standard/spectacular twins.
        .add_phase(
            "first_reading",
            capability="first_reading",
            optional=True,
            timeout_seconds=180,
        )
        # #3387 rework — the index moves BEFORE the fallacy pass (it used to
        # sit after ``counter``: the spans arrived once the per-argument
        # selection was already spent) and reads the first reading as its
        # query instead of skipping for want of one.
        .add_phase(
            "index",
            capability="semantic_indexing",
            depends_on=["first_reading"],
            optional=True,
        )
        .add_phase("extract", capability="fact_extraction")
        .add_phase("quality", capability="argument_quality", depends_on=["extract"])
        .add_phase(
            "neural_fallacy",
            capability="neural_fallacy_detection",
            depends_on=["extract"],
            optional=True,
        )
        .add_phase(
            "hierarchical_fallacy",
            capability="hierarchical_fallacy_detection",
            # #3387 rework — the per-argument selection spends
            # ``semantic_priority_spans``: the ``index`` phase below must run
            # (or skip, named) BEFORE this phase, or the spans arrive once
            # the selection is already spent — the full workflow's old shape
            # (index after counter) guaranteed the skip.
            depends_on=["extract", "first_reading", "index"],
            optional=True,
        )
        .add_phase(
            "counter",
            capability="counter_argument_generation",
            depends_on=["quality"],
        )
        .add_phase(
            "jtms",
            capability="belief_maintenance",
            depends_on=["counter"],
            optional=True,
        )
        .add_phase(
            "governance",
            capability="governance_simulation",
            depends_on=["quality"],
            optional=True,
        )
        # #3326 — see the standard builder: the cited winners get the walk
        # after the vote (in this workflow the fallacy pass sits one level
        # below governance already).
        .add_phase(
            "fallacy_winner_reading",
            capability="fallacy_winner_reading",
            depends_on=["governance"],
            optional=True,
        )
        .add_phase(
            "debate",
            capability="adversarial_debate",
            depends_on=["counter"],
            optional=True,
        )
        .add_phase(
            "nl_to_logic",
            capability="nl_to_logic_translation",
            depends_on=["extract"],
            optional=True,
        )
        .add_phase(
            "pl",
            capability="propositional_logic",
            depends_on=["nl_to_logic"],
            optional=True,
        )
        .add_phase(
            "fol",
            capability="fol_reasoning",
            depends_on=["nl_to_logic"],
            optional=True,
        )
        # #3432 (ask 6b) — the cross-passage consistency check, full twin of
        # the spectacular/standard phases: the first reading's slots feed the
        # wired propositional reasoner. Optional on both sides.
        .add_phase(
            "cross_passage_consistency",
            capability="cross_passage_consistency",
            depends_on=["first_reading"],
            optional=True,
            timeout_seconds=300,
        )
        .add_phase(
            "dung_extensions",
            capability="dung_extensions",
            depends_on=["hierarchical_fallacy", "pl"],
            optional=True,
        )
        .add_phase(
            "aspic_analysis",
            capability="aspic_plus_reasoning",
            # #1649 case 5: the invoker reads the counter phase's output (the
            # inference-counter undercut lever) — declared, or it reads a key
            # that is not written yet (the #2969 silent-empty-read class).
            depends_on=["dung_extensions", "counter"],
            optional=True,
        )
        # Convergence synthesis (II #698): compute the 5-signal convergence
        # metric in-run on the sequential `full` path too (previously only
        # build_spectacular_workflow ran it). Depends on every phase that
        # populates a convergence signal: hierarchical_fallacy (sophisme),
        # quality (qualité faible), counter (contre-argument), jtms (JTMS
        # rétracté), dung_extensions (rejet Dung).
        # #3326: fallacy_winner_reading declared — the synthesis reads the
        # coverage record the targeted reading grows.
        .add_phase(
            "narrative_synthesis",
            capability="narrative_synthesis",
            depends_on=[
                "quality",
                "hierarchical_fallacy",
                "counter",
                "jtms",
                "dung_extensions",
                "fallacy_winner_reading",
            ],
            optional=True,
        )
        # Local LLM offline analysis (#835 A-10) — skipped if endpoint absent
        .add_phase(
            "local_llm",
            capability="local_llm",
            depends_on=["extract"],
            optional=True,
        )
        .build()
    )


def _should_rerun_fallacy(context: Dict[str, Any]) -> bool:
    """Check whether the fallacy detection phase should be re-run after JTMS.

    Returns True when JTMS retracted beliefs AND we haven't exceeded the
    maximum number of fallacy reruns (2). This prevents infinite loops while
    allowing iterative enrichment when formal analysis invalidates beliefs.

    Args:
        context: Workflow execution context containing phase outputs.

    Returns:
        True if a fallacy re-run is warranted.
    """
    # Check rerun count limit
    rerun_count = context.get("_fallacy_rerun_count", 0)
    if rerun_count >= 2:
        return False

    # Check if JTMS phase produced retracted beliefs
    jtms_output = context.get("phase_jtms_output", {})
    if not isinstance(jtms_output, dict):
        return False

    # Method 1: explicit undermined_count field
    undermined = jtms_output.get("undermined_count", 0)
    if undermined > 0:
        return True

    # Method 2: scan beliefs dict for invalid entries
    beliefs = jtms_output.get("beliefs", {})
    if isinstance(beliefs, dict):
        retracted = [
            name
            for name, bdata in beliefs.items()
            if isinstance(bdata, dict) and bdata.get("valid") is False
        ]
        if retracted:
            return True

    return False


def _increment_fallacy_rerun(context: Dict[str, Any]) -> None:
    """Increment the fallacy rerun counter in context."""
    context["_fallacy_rerun_count"] = context.get("_fallacy_rerun_count", 0) + 1


def build_iterative_analysis_workflow() -> WorkflowDefinition:
    """Iterative workflow with JTMS-driven fallacy re-analysis (#305).

    Runs the standard pipeline phases, then conditionally re-runs
    hierarchical_fallacy after JTMS if beliefs were retracted. This
    implements the PM re-prompting mechanism for the sequential pipeline:
    formal analysis findings feed back into informal analysis.

    Flow:
        extract → hierarchical_fallacy → quality → counter → jtms
        → [if retractions] fallacy_reanalysis → governance → debate
    """

    def _fallacy_rerun_condition(ctx: Dict[str, Any]) -> bool:
        """Condition for the fallacy re-analysis phase."""
        should_rerun = _should_rerun_fallacy(ctx)
        if should_rerun:
            _increment_fallacy_rerun(ctx)
            logger.info(
                "Iterative workflow: JTMS retracted beliefs detected, "
                "re-running fallacy detection (rerun #%d)",
                ctx.get("_fallacy_rerun_count", 1),
            )
        return should_rerun

    return (
        WorkflowBuilder("iterative_analysis")
        # Phase 1: extraction
        .add_phase("extract", capability="fact_extraction")
        # Phase 2: initial fallacy detection
        .add_phase(
            "hierarchical_fallacy",
            capability="hierarchical_fallacy_detection",
            depends_on=["extract"],
            optional=True,
        )
        # Phase 3: quality evaluation
        .add_phase("quality", capability="argument_quality", depends_on=["extract"])
        # Phase 4: counter-argument generation
        .add_phase(
            "counter",
            capability="counter_argument_generation",
            depends_on=["quality"],
        )
        # Phase 5: JTMS belief maintenance
        .add_phase(
            "jtms",
            capability="belief_maintenance",
            depends_on=["counter"],
            optional=True,
        )
        # Phase 6: CONDITIONAL fallacy re-analysis after JTMS
        .add_conditional_phase(
            "fallacy_reanalysis",
            capability="hierarchical_fallacy_detection",
            condition=_fallacy_rerun_condition,
            depends_on=["jtms"],
            optional=True,
        )
        # Phase 7: governance (depends on quality + optional reanalysis)
        .add_phase(
            "governance",
            capability="governance_simulation",
            depends_on=["quality"],
            optional=True,
        )
        # Phase 8: debate
        .add_phase(
            "debate",
            capability="adversarial_debate",
            depends_on=["counter"],
            optional=True,
        ).build()
    )


def build_nl_to_logic_workflow() -> WorkflowDefinition:
    """NL-to-formal-logic pipeline: extract → translate → validate → reason (#173).

    Bridges informal NL analysis and formal reasoning by translating
    extracted arguments into propositional/FOL formulas with Tweety validation.
    """
    return (
        WorkflowBuilder("nl_to_logic_analysis")
        .add_phase("extract", capability="fact_extraction")
        .add_phase(
            "nl_to_logic",
            capability="nl_to_logic_translation",
            depends_on=["extract"],
        )
        .add_phase(
            "pl",
            capability="propositional_logic",
            depends_on=["nl_to_logic"],
            optional=True,
        )
        .add_phase(
            "fol",
            capability="fol_reasoning",
            depends_on=["nl_to_logic"],
            optional=True,
        )
        .build()
    )


def build_quality_gated_counter_workflow() -> WorkflowDefinition:
    """Quality-gated counter-argument with iterative refinement (Loop 3)."""

    def quality_gate(ctx: Dict[str, Any]) -> bool:
        """Only generate counter-argument if quality score > 3.0."""
        output = ctx.get("phase_quality_output")
        if not output or not isinstance(output, dict):
            return True  # proceed if no quality data
        return bool(output.get("note_finale", 0) > 3.0)

    def counter_quality_convergence(prev: Any, curr: Any) -> bool:
        """Converge when counter-argument quality stops improving."""
        if not isinstance(prev, dict) or not isinstance(curr, dict):
            return False
        prev_score = prev.get("note_finale", 0)
        curr_score = curr.get("note_finale", 0)
        return bool(curr_score >= prev_score)  # stop when no improvement

    return (
        WorkflowBuilder("quality_gated_counter")
        .add_phase("extract", capability="fact_extraction")
        .add_phase("quality", capability="argument_quality", depends_on=["extract"])
        .add_conditional_phase(
            "counter",
            capability="counter_argument_generation",
            condition=quality_gate,
            depends_on=["quality"],
        )
        .add_loop(
            "quality_recheck",
            capability="argument_quality",
            max_iterations=3,
            convergence_fn=counter_quality_convergence,
            depends_on=["counter"],
            input_transform=lambda inp, ctx: str(
                ctx.get("phase_counter_output", {})
                .get("suggested_strategy", {})
                .get("strategy_name", inp)
            ),
        )
        .build()
    )


def build_debate_governance_loop_workflow() -> WorkflowDefinition:
    """Debate-Governance vote-contest-debate-revote loop (Loop 1). STUB."""
    return (
        WorkflowBuilder("debate_governance_loop")
        .add_phase(
            "governance_vote",
            capability="governance_simulation",
            optional=True,
        )
        .add_phase(
            "debate",
            capability="adversarial_debate",
            depends_on=["governance_vote"],
            optional=True,
        )
        .add_phase(
            "governance_revote",
            capability="governance_simulation",
            depends_on=["debate"],
            optional=True,
        )
        .build()
    )


def build_jtms_dung_loop_workflow() -> WorkflowDefinition:
    """JTMS-Dung belief retraction/extension recalc loop (Loop 2).

    Builds attack graph from arguments and detected fallacies, computes
    Dung extensions (grounded, preferred, stable), then feeds results
    back into JTMS for belief revision.
    """
    return (
        WorkflowBuilder("jtms_dung_loop")
        .add_phase(
            "jtms_beliefs",
            capability="belief_maintenance",
            optional=True,
        )
        .add_phase(
            "dung_extensions",
            capability="dung_extensions",
            depends_on=["jtms_beliefs"],
            optional=True,
        )
        .add_phase(
            "aspic_analysis",
            capability="aspic_plus_reasoning",
            depends_on=["dung_extensions"],
            optional=True,
        )
        .build()
    )


def build_neural_symbolic_fallacy_workflow() -> WorkflowDefinition:
    """Neural-Symbolic-Hierarchical fallacy fusion (Loop 4).

    Three complementary fallacy detection approaches:
    - Neural: Self-hosted LLM with function calling (#297, replaces CamemBERT)
    - Hierarchical: Taxonomy-guided iterative deepening (precise, explainable)
    - Quality baseline: argument quality evaluation for context
    """
    return (
        WorkflowBuilder("neural_symbolic_fallacy")
        .add_phase(
            "neural_detect",
            capability="neural_fallacy_detection",
            optional=True,
        )
        .add_phase(
            "hierarchical_detect",
            capability="hierarchical_fallacy_detection",
            optional=True,
        )
        .add_phase("quality_baseline", capability="argument_quality")
        .build()
    )


def build_hierarchical_fallacy_workflow() -> WorkflowDefinition:
    """Hierarchical taxonomy-guided fallacy detection workflow (#84).

    Dedicated workflow for the master-slave iterative deepening approach:
    1. Extract facts/arguments (provides context for fallacy detection)
    2. Hierarchical fallacy detection via taxonomy navigation
    3. Quality evaluation for cross-validation
    """
    return (
        WorkflowBuilder("hierarchical_fallacy")
        .add_phase("extract", capability="fact_extraction")
        .add_phase(
            "hierarchical_fallacy",
            capability="hierarchical_fallacy_detection",
            depends_on=["extract"],
        )
        .add_phase(
            "quality",
            capability="argument_quality",
            depends_on=["extract"],
            optional=True,
        )
        .build()
    )


def build_spectacular_workflow() -> WorkflowDefinition:
    """Full-chain spectacular analysis composing every available capability.

    Designed to maximise UnifiedAnalysisState field coverage (target ≥28/32).
    Phases are arranged in a DAG so formal logic, fallacy detection, and
    quality evaluation run in parallel after extraction; downstream phases
    (Dung, ASPIC, JTMS, ATMS, debate, governance, synthesis) aggregate
    results from earlier stages.

    DAG levels (approximate):
        L0  first_reading | extract
        L1  quality | nl_to_logic | neural_detect | hierarchical_fallacy
        L2  pl | fol | modal                     (from nl_to_logic)
        L3  dung_extensions                       (from fallacy + pl)
        L3b ranking                               (from dung)
        L3c bipolar                               (from counter)
        L3d probabilistic                         (from fallacy)
        L4  aspic_analysis                        (from dung)
        L5  counter                               (from quality)
        L6  jtms | debate                         (from counter)
        L6b belief_revision                       (from jtms + dung)
        L7  atms                                  (from extract + fallacy + quality)
        L8  governance | formal_synthesis         (aggregation)
        L9  synthesis                               (terminal aggregation)
    """
    return (
        WorkflowBuilder("spectacular_analysis")
        # L0 — the first reading (#3395, R1142): ONE whole-document call
        # before any lens. The panel runs THIS workflow
        # (``run_corpus_batch.py``'s default, and every cycle-0 fiche says
        # so), so the producer lives here or cycle 1 measures nothing: every
        # spectacular state carries the field, and without the phase the
        # synthesis briefing would print the ``no_llm`` absence note — the
        # exact inverse of the M1 gap this producer repairs. Root phase like
        # its standard-workflow twin (the text alone, no DAG level paid).
        .add_phase(
            "first_reading",
            capability="first_reading",
            optional=True,
            timeout_seconds=180,
        )
        # #3387 rework — the semantic index: its query is the first reading's
        # thesis+mechanism and its corpus is the document's own text, so it
        # runs right after the reading; its spans are spent by the
        # per-argument selection below (hierarchical_fallacy), which is why
        # that phase declares it below. Optional on BOTH sides (#3395's
        # pattern): a skipped index (no embedding route, no reading) leaves
        # the selection exactly as it was — the named skips travel in the
        # phase output.
        .add_phase(
            "semantic_indexing",
            capability="semantic_indexing",
            depends_on=["first_reading"],
            optional=True,
        )
        # L0 — extraction
        .add_phase("extract", capability="fact_extraction")
        # L1 — parallel after extraction
        # #2890 — quality / nl_to_logic / hierarchical_fallacy read the MERGED
        # population (LLM extract + text_to_kb's heuristic whole-text units).
        # They used to sit here, one level BESIDE text_to_kb (declared below):
        # the executor gathers a level and applies state writers only after
        # it, so each read a population holding the LLM extract alone
        # (measured on the paid-run document: N=8, 1 band of 3, span
        # 0.00–0.05). Ordered after the producer, they select stratified over
        # the whole text. A skipped text_to_kb (optional, no provider) still
        # completes its level — the consumers keep running on whatever
        # population exists.
        .add_phase(
            "quality",
            capability="argument_quality",
            # #2969: the evaluator reads hierarchical_fallacy for the #289
            # penalty — declared, or the executor gathers the level before
            # the fallacy phase has written and the penalty never applies
            # (measured on doc_A: 0 of 8 scored units carried it).
            depends_on=["extract", "text_to_kb", "hierarchical_fallacy"],
        )
        .add_phase(
            "nl_to_logic",
            capability="nl_to_logic_translation",
            # #3377: the translator reads the historian's situation, so the KB
            # is built by a reader that knows what period and what place the
            # text belongs to — not by one that reads it as if it were written
            # nowhere. Declared, or the note is read before it is written (the
            # #2969 silent-empty-read class).
            depends_on=["extract", "text_to_kb", "historian"],
            optional=True,
        )
        .add_phase(
            "neural_detect",
            capability="neural_fallacy_detection",
            depends_on=["extract"],
            optional=True,
        )
        .add_phase(
            "hierarchical_fallacy",
            capability="hierarchical_fallacy_detection",
            # #3395 (R1142) — the per-argument pass reads
            # ``state.defining_moves`` to examine the units overlapping a
            # defining move first, so it must run AFTER the first reading
            # wrote them. Optional on both sides: a missing reading leaves
            # the selection exactly as it was.
            # #3387 rework — same declaration for the index: the per-argument
            # selection spends ``semantic_priority_spans``, so the phase runs
            # AFTER the index wrote them (or skipped, named). Before this,
            # the spans had no reader on any real run: the phase was absent
            # from the panel's workflow entirely.
            depends_on=[
                "extract",
                "text_to_kb",
                "first_reading",
                "semantic_indexing",
            ],
            optional=True,
        )
        # L2 — formal logic (parallel, from nl_to_logic)
        .add_phase(
            "pl",
            capability="propositional_logic",
            depends_on=["nl_to_logic"],
            optional=True,
            # #705 Track LL: the 2-pass coordinated generator now runs on the DAG
            # path too (pass1 + per-arg pass2 + whole-text ≈ 12 LLM calls), so the
            # old 180s ceiling timed the phase out (→ failed_phases). Time is not
            # a constraint here; give the formal phases room to finish.
            timeout_seconds=420,
        )
        .add_phase(
            "fol",
            capability="fol_reasoning",
            depends_on=["nl_to_logic"],
            optional=True,
            # #705 Track LL: FOL 2-pass + per-formula Tweety isolation is the
            # slowest formal phase; 180s was the cause of the DAG fol collapse
            # (failed_phases=['fol'] on A/C). Raised so it completes.
            timeout_seconds=600,
        )
        # #3432 (ask 6b) — the cross-passage consistency check: the thesis's
        # own passages (the first reading's slots) feed the wired propositional
        # reasoner, which decides whether two distant passages contradict one
        # another. Depends on the first reading alone (its KB is the moves,
        # not the extraction window); the paired L2 formal phase so the lens
        # runs where the other lenses run. Optional on both sides: a missing
        # reading leaves the check in its named absence.
        .add_phase(
            "cross_passage_consistency",
            capability="cross_passage_consistency",
            depends_on=["first_reading"],
            optional=True,
            timeout_seconds=300,
        )
        .add_phase(
            "modal",
            capability="modal_logic",
            depends_on=["nl_to_logic"],
            optional=True,
            # #1234: align the modal ceiling with pl(420)/fol(600). #705 raised
            # those two but left modal at 180, so a decidable modal KB (or the
            # 2-pass nl_to_logic generator feeding it) could be timed out → the
            # phase failed (the "error" matrix cell) instead of deciding. The
            # OOM itself is fixed by ACTIVATING SPASS (the SOTA modal prover):
            # SimpleMlReasoner enumerates Kripke models and OOMs at ~12 atoms
            # (FP-16 #1231), whereas SPASS decides by saturation without that
            # explosion (see scripts/solvers/spass_eml_adapter.sh). This ceiling
            # bump is the secondary alignment (anti-pendule: it does NOT exist to
            # "let an OOM finish" — an OOM is exponential and never finishes — only
            # to give a genuinely-decidable phase the same room pl/fol already got).
            timeout_seconds=420,
        )
        # L2c — external solver routing: FOL→EProver/Prover9 (#504)
        .add_phase(
            "fol_solver",
            capability="external_fol_solving",
            depends_on=["fol"],
            optional=True,
            timeout_seconds=180,
        )
        # L2d — external solver routing: Modal→SPASS (#504)
        .add_phase(
            "modal_solver",
            capability="external_modal_solving",
            depends_on=["modal"],
            optional=True,
            timeout_seconds=180,
        )
        # L2e — #2928: the Dung-arbitration stage, wired as a STATEMENT, never
        # a filter (coordinator decision 13/11: 8 of 9 cycle-6 documents carry
        # contested detections). The stage joins spectacular WITHOUT the neural
        # tier — its only source is the hierarchical pass's per-argument
        # detections, and the verdict it files never touches the report's
        # detections: the state writer records a ``dung_arbitration`` framework
        # and Act II renders which detections a rival family contests on the
        # same unit, and which contests the stage leaves undecided. The
        # ``parameters`` overlay (#2928) is what turns the selector ON for
        # THIS phase's invoke only — the callable's default stays OFF, so no
        # other workflow's invocation of the capability changes behavior.
        .add_phase(
            "dung_arbitration",
            capability="dung_arbitration",
            depends_on=["hierarchical_fallacy"],
            optional=True,
            parameters={"dung_arbitration": True},
            timeout_seconds=60,
        )
        # L3 — Dung extensions (from fallacy + PL results)
        .add_phase(
            "dung_extensions",
            capability="dung_extensions",
            depends_on=["hierarchical_fallacy", "pl"],
            optional=True,
            timeout_seconds=300,
        )
        # L3b — Ranking semantics (score arguments after Dung)
        .add_phase(
            "ranking",
            capability="ranking_semantics",
            depends_on=["dung_extensions"],
            optional=True,
            timeout_seconds=180,
        )
        # L3c — Bipolar argumentation (support + attack)
        .add_phase(
            "bipolar",
            capability="bipolar_argumentation",
            depends_on=["counter"],
            optional=True,
            timeout_seconds=180,
        )
        # L3d — Probabilistic acceptance (confidence-weighted fallacies)
        .add_phase(
            "probabilistic",
            capability="probabilistic_argumentation",
            depends_on=["hierarchical_fallacy"],
            optional=True,
            timeout_seconds=180,
        )
        # L4 — ASPIC+ structured argumentation
        .add_phase(
            "aspic_analysis",
            capability="aspic_plus_reasoning",
            # #1649 case 5: the invoker reads the counter phase's output (the
            # inference-counter undercut lever) — declared here so the
            # spectacular DAG writes phase_counter_output before ASPIC runs
            # (the #2969 silent-empty-read class).
            depends_on=["dung_extensions", "counter"],
            optional=True,
            timeout_seconds=180,
        )
        # L4b — Additional Dung-family / logic reasoners (#1169 W1 + #1178 fixes).
        # These capabilities have state-writers but were only exercised by
        # ``formal_extended``; wiring them into spectacular closes the
        # workflow-completeness gap. Each is ``optional=True`` so a phase
        # failure (JVM/env) does not break the run; the invoke callables
        # fail-loud on genuine unavailability (#1019, no fabricated output).
        # W1 (#1169) wired setaf/aba/delp/dialogue/dl after verifying their
        # input contracts; #1178 fixed the 4 deeper handler-level Tweety API
        # bugs (weighted/social/qbf/cl) that W1 had documented out-of-scope.
        .add_phase(
            "setaf_reasoning",
            capability="setaf_reasoning",
            depends_on=["dung_extensions"],
            optional=True,
            timeout_seconds=180,
        )
        .add_phase(
            "aba_reasoning",
            capability="aba_reasoning",
            depends_on=["dung_extensions"],
            optional=True,
            timeout_seconds=180,
        )
        .add_phase(
            "delp_reasoning",
            capability="defeasible_logic",
            depends_on=["pl"],
            optional=True,
            timeout_seconds=180,
        )
        .add_phase(
            "dl_reasoning",
            capability="description_logic",
            depends_on=["extract"],
            optional=True,
            timeout_seconds=180,
        )
        .add_phase(
            "dialogue_reasoning",
            capability="dialogue_protocols",
            depends_on=["aspic_analysis", "counter"],
            optional=True,
            timeout_seconds=180,
        )
        # #1178 — Extended Tweety reasoners whose handler API bugs were fixed
        # (file-disjoint from W1's setaf/aba/delp/dl/dialogue wiring).
        # Each optional=True so a per-reasoner gap cannot break the run; the
        # state-writers already exist for these capabilities.
        # Weighted AF (FuzzySemiring-typed framework + grounded extensions).
        .add_phase(
            "weighted_reasoning",
            capability="weighted_argumentation",
            depends_on=["dung_extensions"],
            optional=True,
            timeout_seconds=180,
        )
        # Social AF (ISS reasoner over (pos,neg) votes — social strength ranking).
        .add_phase(
            "social_reasoning",
            capability="social_argumentation",
            depends_on=["dung_extensions"],
            optional=True,
            timeout_seconds=180,
        )
        # QBF (quantified boolean formulas — formal verification of properties).
        .add_phase(
            "qbf_reasoning",
            capability="qbf_reasoning",
            depends_on=["pl"],
            optional=True,
            timeout_seconds=180,
        )
        # Conditional logic (System-Z / SimpleCReasoner default reasoning).
        .add_phase(
            "cl_reasoning",
            capability="conditional_logic",
            depends_on=["pl"],
            optional=True,
            timeout_seconds=180,
        )
        # L5 — counter-argument generation.
        # timeout_seconds=420 (#708, anti-pendulum): the counter sweep is the
        # only LLM-heavy phase that scales with the upstream argument count;
        # generous enough never to bite a healthy run, but a finite wall-clock
        # bound so a degenerate upstream cannot run away for hours.
        .add_phase(
            "counter",
            capability="counter_argument_generation",
            depends_on=["quality"],
            timeout_seconds=420,
        )
        # L5b — Stakes & stakeholders extraction (Track TT #723)
        .add_phase(
            "stakes",
            capability="stakes_extraction",
            depends_on=["quality"],
            optional=True,
            timeout_seconds=120,
        )
        # L5c — the two personas that read the SITUATION before the microscope
        # (#3377, Epic #3374). Both are model knowledge, labelled as such, and
        # both have a production consumer downstream: the historian feeds the
        # NL→KB translator (declared on ``nl_to_logic`` below), the strategist
        # feeds Acte I (declared on ``act1_framing``). A producer nobody reads
        # is the ``act1_framing`` defect this issue repairs, so the two
        # ``depends_on`` below are the point of the phases, not bookkeeping.
        .add_phase(
            "historian",
            capability="historical_context",
            # #3377 — extract only: dating and situating needs the metadata and
            # the text, not the extracted arguments. Declaring `stakes` here
            # would push the whole formal branch (nl_to_logic depends on the
            # historian) one level later for an enrichment the prompt treats as
            # best-effort — the DAG pays for what it can use.
            depends_on=["extract"],
            optional=True,
            # #3658 item 46h — the historian's persona call carries the shared
            # ``PHASE_MAX_TOKENS`` (8 192). A call that runs to that cap takes
            # ~40 s at c22's 205 tok/s plus 46b's 12 s of prompt handling, and
            # 120 s composes an attempt deadline of only
            # ``min(90, (120 - 10 - 10) / 2)`` = 50 s: the attempt would expire
            # before the cap, be re-issued by tenacity (billed and discarded)
            # and could leave the phase empty. 180 s composes 80 s, the same
            # attempt deadline every other persona phase and the acts carry —
            # one arithmetic for the workflow. The population witness
            # (tests/unit/argumentation_analysis/test_completion_cap_census_3658.py)
            # reads this value from here, not from a copy.
            timeout_seconds=180,
        )
        .add_phase(
            "strategist",
            capability="strategic_read",
            depends_on=["quality", "stakes"],
            optional=True,
            timeout_seconds=180,
        )
        # L6 — JTMS belief tracking + adversarial debate
        .add_phase(
            "jtms",
            capability="belief_maintenance",
            # #2969: the invoker also reads pl/fol outputs for its
            # formal-consistency axis (#285) — that read only worked by the
            # accident of levels (fol/pl happened to run earlier). Declared.
            # #3547: the invoker also reads the bipolar supports recorded on
            # the state (bipolar_results) to seed its justification edges —
            # both phases shared a level, so the pairs never reached jtms on
            # a first run. Declared here, same as fol/pl above.
            depends_on=["counter", "fol", "pl", "bipolar"],
            optional=True,
        )
        .add_phase(
            "debate",
            capability="adversarial_debate",
            # #2969: the debate reads jtms beliefs (the "RETRACTED BELIEFS"
            # block) — declared, or both run in the same level and the
            # block reads an output that has not been written.
            depends_on=["counter", "jtms"],
            optional=True,
        )
        # L7 — ATMS multi-context. #1650: the producer (_invoke_atms) reads
        # extract (arguments/claims), hierarchical_fallacy (detected fallacies)
        # and quality (per-argument scores) — NOT jtms_beliefs. The previous
        # depends_on=["jtms"] + "(from JTMS beliefs)" comment declared a data
        # link the producer never realized. Declared here are the phases the
        # producer actually consumes context from (anti-pendule: declare the
        # real inputs rather than zero, so the DAG stays ordered).
        .add_phase(
            "atms",
            capability="atms_reasoning",
            depends_on=["extract", "hierarchical_fallacy", "quality"],
            optional=True,
        )
        # L8 — governance + formal synthesis (terminal aggregation)
        .add_phase(
            "governance",
            capability="governance_simulation",
            # #2969: the vote that designates "the leading argument"
            # aggregates the axes — counter, debate, jtms (plus quality and
            # hierarchical_fallacy it reads directly). Declared at ["quality"]
            # alone, governance ran beside counter and before debate/jtms:
            # the vote ran with none of the axes it aggregates.
            depends_on=["quality", "hierarchical_fallacy", "counter", "debate", "jtms"],
            optional=True,
        )
        # #3326 — the cited winners get the walk after the vote (in this
        # workflow the vote is the LAST aggregation, so the targeted reading
        # lands after it and before the synthesis chain that renders it).
        .add_phase(
            "fallacy_winner_reading",
            capability="fallacy_winner_reading",
            depends_on=["governance"],
            optional=True,
        )
        .add_phase(
            "formal_synthesis",
            capability="formal_synthesis",
            # #3906: delp_reasoning declared — the phase results this phase
            # records are where the DeLP derivation is read (#3855: the
            # program, its per-line sources, the answers), by Act III's
            # coverage and by the convergence's DeLP lens. Before, DeLP was
            # there by level order only (the #2969 class).
            depends_on=["fol", "modal", "aspic_analysis", "delp_reasoning"],
            optional=True,
        )
        # NOTE (#1115): the template `narrative_synthesis` phase was REMOVED from
        # the spectacular workflow. Its `build_narrative()` prose was an f-string
        # over state counts (N arguments, M fallacies...) -> near-identical prose
        # regardless of model -> a determinization residue (#1109) that killed
        # richness AND variance. The canonical spectacular deliverable is the
        # LLM-conducted `deep_synthesis` 9-section report (Section 9 fail-loud per
        # FB-31 #1108). Removal is by subtraction (anti-pendule): the LLM path is
        # now the only narrative path on spectacular. The capability stays wired in
        # the standard (L243) and full (L358) workflows for non-spectacular runs.
        # L1b — KB extraction from extracted facts (#506)
        .add_phase(
            "text_to_kb",
            capability="nl_extraction",
            depends_on=["extract"],
            optional=True,
        )
        # L2b — KB → Tweety formula translation (#506)
        .add_phase(
            "kb_to_tweety",
            capability="kb_to_tweety",
            depends_on=["text_to_kb"],
            optional=True,
            timeout_seconds=180,
        )
        # L9b — Interpret all formal results as NL (#506)
        .add_phase(
            "tweety_interpretation",
            capability="formal_result_interpretation",
            depends_on=["fol", "modal", "dung_extensions", "aspic_analysis", "ranking"],
            optional=True,
        )
        # L6b — Belief revision (Dalal/Levi distance under contradictions) (#507)
        .add_phase(
            "belief_revision",
            capability="belief_revision",
            depends_on=["jtms", "dung_extensions"],
            optional=True,
            timeout_seconds=180,
        )
        # L10 — Deep synthesis: grounded 9-section markdown report (#534).
        # Depends on belief_revision + stakes (the meaningful predecessors).
        # The previous L9 "analysis_synthesis" aggregation phase (#508) was
        # removed in #1625 (R759): zero prod reader, zero LLM call, the cost
        # was the orchestration step itself. Anti-pendule — depend_on must
        # not reference a phase that no longer exists.
        .add_phase(
            "deep_synthesis",
            capability="deep_synthesis",
            # #3326: fallacy_winner_reading declared — the synthesis reads
            # the coverage record the targeted reading grows (declared read,
            # never a level-order accident — the #2969 class).
            depends_on=[
                "belief_revision",
                "stakes",
                "fallacy_winner_reading",
            ],
            optional=False,
            timeout_seconds=180,
        )
        # #3492 — the coverage reviewer: AFTER the deep phases (deep_synthesis
        # is the L10 aggregator; the lenses ran at L1/L2) and BEFORE the acts
        # that read it. One whole-document pass names at most three supports or
        # qualifiers of the thesis that NO lens examined — the examined set is
        # ``analysis_coverage[*]["unit_ids"]``, never the acts — and routes
        # each to the lens its class points at. Optional: no reading, no LLM or
        # no candidate leaves the acts' prompt byte-identical.
        .add_phase(
            "coverage_review",
            capability="coverage_review",
            depends_on=["first_reading", "deep_synthesis"],
            optional=True,
            timeout_seconds=300,
        )
        # L11a — Acte I framing (Epic #1134 / R2 #1136). Mise en situation:
        # genre, enjeux, derived expected fallacy spectrum, game-theoretic read.
        # LLM-conducted + fail-loud, produced BEFORE the microscope (the only
        # act that may anticipate, spec §1.1). Depends on extract (metadata) +
        # stakes (enjeux/game-theoretic) — NOT on the analysis phases, which are
        # Acte II's domain. Robust: fail-loud when the LLM is unavailable.
        .add_phase(
            "act1_framing",
            capability="act1_framing",
            # #3377 (item 4 of the mandate): the act CONSUMES the strategist's
            # read instead of producing its own. Before this, the game-theoretic
            # read was born inside the act and died there — no phase depended on
            # it, so it oriented nothing. Declared, or the act reads an
            # ``strategic_read`` that has not been written yet.
            depends_on=["extract", "stakes", "strategist"],
            optional=False,
            timeout_seconds=180,
        )
        # L11 — Acte II dialectical narrative (Epic #1134 / R3 #1137). Cut by
        # argumentative movement, woven per spec §4, LLM-conducted + fail-loud
        # (no template — #1108/#405). Depends on deep_synthesis so the full
        # analysis state (args, fallacies, quality, counters, PL/FOL/Dung) is
        # populated before weaving. Robust: returns empty + status when the LLM
        # is unavailable (never raises) — the renderer reports the gap honestly.
        .add_phase(
            "act2_narrative",
            capability="act2_narrative",
            # #3492 — declared read of the coverage review: the act renders
            # the named unexamined supports (``coverage_review_note``), so the
            # phase must have run (or skipped, named) before it weaves.
            # #3906 — declared read of the formal synthesis: the convergence's
            # DeLP lens reads the derivation from its phase results.
            depends_on=["deep_synthesis", "coverage_review", "formal_synthesis"],
            optional=False,
            timeout_seconds=180,
        )
        # L12 — Acte III actionable conclusion (Epic #1134 / R4 #1138). The
        # reader's payoff: gated verdict (G1–G4, #1008 §3 + band adapted from
        # #1008 §2), balanced appréciations, and que-faire (contrer / weak
        # points / game-theoretic what-next). LLM-conducted + fail-loud (no
        # template — #1108/#405). Depends on act2_narrative so the conclusion
        # closes the narrative (framing → récit → conclusion), making it the
        # spectacular terminal phase. Robust: returns empty + status when the LLM
        # is unavailable (never raises) — the renderer reports the gap honestly.
        .add_phase(
            "act3_conclusion",
            capability="act3_conclusion",
            depends_on=["act2_narrative"],
            optional=False,
            timeout_seconds=180,
        )
        .build()
    )


def build_formal_extended_workflow() -> WorkflowDefinition:
    """Extended formal analysis chaining all Tweety extensions (#480).

    Chains: extract → nl_to_logic → pl → fol → modal → dung_extensions
    → aspic → aba → adf → bipolar → ranking → probabilistic → dialogue
    → belief_revision → tweety_interpretation

    Inspired by CoursIA notebooks 5/6/7a/7b (Belief-Revision, Abstract-Arg,
    Structured-Arg, Extended-Frameworks).

    All phases except extract are optional so the workflow degrades
    gracefully when JVM or specific handlers are unavailable.
    """
    return (
        WorkflowBuilder("formal_extended")
        # L0 — extract facts from text
        .add_phase("extract", capability="fact_extraction")
        # L1 — NL to formal logic
        .add_phase(
            "nl_to_logic",
            capability="nl_to_logic_translation",
            depends_on=["extract"],
            optional=True,
        )
        # L2 — propositional logic
        .add_phase(
            "pl",
            capability="propositional_logic",
            depends_on=["nl_to_logic"],
            optional=True,
        )
        # L3 — first-order logic
        .add_phase(
            "fol",
            capability="fol_reasoning",
            depends_on=["nl_to_logic"],
            optional=True,
        )
        # L4 — modal logic
        .add_phase(
            "modal",
            capability="modal_logic",
            depends_on=["nl_to_logic"],
            optional=True,
        )
        # L5 — Dung argumentation frameworks (11 semantics)
        .add_phase(
            "dung_extensions",
            capability="dung_extensions",
            depends_on=["pl"],
            optional=True,
        )
        # L6 — ASPIC+ structured argumentation
        .add_phase(
            "aspic",
            capability="aspic_plus_reasoning",
            depends_on=["dung_extensions"],
            optional=True,
        )
        # L7 — Assumption-Based Argumentation
        .add_phase(
            "aba",
            capability="aba_reasoning",
            depends_on=["dung_extensions"],
            optional=True,
        )
        # L8 — Abstract Dialectical Frameworks
        .add_phase(
            "adf",
            capability="adf_reasoning",
            depends_on=["dung_extensions"],
            optional=True,
        )
        # L8b — ASP stable-extension cross-check (#1604): the run's Dung AF
        # re-encoded as the standard ASP program, decided by clingo, compared
        # with Tweety's stable extensions. Two independent solvers, same
        # framework (#1735 differential). Without an AF in state the phase is
        # skipped with a named reason — the analysed text is never parsed as
        # ASP. ``--formal-extension=asp`` now selects something real.
        .add_phase(
            "asp_reasoning",
            capability="asp_reasoning",
            depends_on=["dung_extensions"],
            optional=True,
            timeout_seconds=180,
        )
        # L9 — Bipolar argumentation (support + attack)
        .add_phase(
            "bipolar",
            capability="bipolar_argumentation",
            depends_on=["dung_extensions"],
            optional=True,
        )
        # L10 — Ranking semantics
        .add_phase(
            "ranking",
            capability="ranking_semantics",
            depends_on=["dung_extensions"],
            optional=True,
        )
        # L11 — Probabilistic argumentation
        .add_phase(
            "probabilistic",
            capability="probabilistic_argumentation",
            depends_on=["ranking"],
            optional=True,
        )
        # L12 — Dialogue protocols
        .add_phase(
            "dialogue",
            capability="dialogue_protocols",
            depends_on=["aspic"],
            optional=True,
        )
        # L13 — Belief revision
        .add_phase(
            "belief_revision",
            capability="belief_revision",
            depends_on=["fol", "modal"],
            optional=True,
        )
        # L14 — Interpret formal results as NL
        .add_phase(
            "tweety_interpretation",
            capability="formal_result_interpretation",
            depends_on=[
                "dung_extensions",
                "fol",
                "aspic",
                "ranking",
                "belief_revision",
            ],
            optional=True,
        ).build()
    )


WORKFLOW_CATALOG: Dict[str, WorkflowDefinition] = {}


def get_workflow_catalog() -> Dict[str, WorkflowDefinition]:
    """Get the catalog of pre-built workflows (lazy-initialized)."""
    global WORKFLOW_CATALOG
    if not WORKFLOW_CATALOG:
        WORKFLOW_CATALOG = {
            "light": build_light_workflow(),
            "standard": build_standard_workflow(),
            "full": build_full_workflow(),
            "iterative": build_iterative_analysis_workflow(),
            "quality_gated": build_quality_gated_counter_workflow(),
            "debate_governance": build_debate_governance_loop_workflow(),
            "jtms_dung": build_jtms_dung_loop_workflow(),
            "neural_symbolic": build_neural_symbolic_fallacy_workflow(),
            "hierarchical_fallacy": build_hierarchical_fallacy_workflow(),
            "nl_to_logic": build_nl_to_logic_workflow(),
            "spectacular": build_spectacular_workflow(),
            "formal_extended": build_formal_extended_workflow(),
        }
        # Collaborative multi-agent debate (#175)
        try:
            from argumentation_analysis.orchestration.collaborative_debate import (
                build_collaborative_analysis_workflow,
            )

            WORKFLOW_CATALOG["collaborative"] = build_collaborative_analysis_workflow()  # type: ignore[no-untyped-call]
        except Exception as e:
            logger.warning(f"Collaborative workflow not registered: {e}")
        # Macro workflows (Track D)
        try:
            from argumentation_analysis.workflows.democratech import (
                build_democratech_workflow,
            )
            from argumentation_analysis.workflows.debate_tournament import (
                build_debate_tournament_workflow,
            )
            from argumentation_analysis.workflows.fact_check_pipeline import (
                build_fact_check_workflow,
            )

            WORKFLOW_CATALOG["democratech"] = build_democratech_workflow()
            WORKFLOW_CATALOG["debate_tournament"] = build_debate_tournament_workflow()
            WORKFLOW_CATALOG["fact_check"] = build_fact_check_workflow()
        except Exception as e:
            logger.warning(f"Macro workflows not registered: {e}")
        # Formal workflows (Track A plugins + orchestration)
        try:
            from argumentation_analysis.workflows.formal_debate import (
                build_formal_debate_workflow,
            )
            from argumentation_analysis.workflows.belief_dynamics import (
                build_belief_dynamics_workflow,
            )
            from argumentation_analysis.workflows.argument_strength import (
                build_argument_strength_workflow,
            )

            WORKFLOW_CATALOG["formal_debate"] = build_formal_debate_workflow()
            WORKFLOW_CATALOG["belief_dynamics"] = build_belief_dynamics_workflow()
            WORKFLOW_CATALOG["argument_strength"] = build_argument_strength_workflow()
        except Exception as e:
            logger.warning(f"Formal workflows not registered: {e}")
        # Formal verification pipeline (#71)
        try:
            from argumentation_analysis.workflows.formal_verification import (
                build_formal_verification_workflow,
            )

            WORKFLOW_CATALOG["formal_verification"] = (
                build_formal_verification_workflow()
            )
        except Exception as e:
            logger.warning(f"Formal verification workflow not registered: {e}")
        # Comprehensive analysis (LLM-only, benchmark-optimized)
        try:
            from argumentation_analysis.workflows.comprehensive_analysis import (
                build_comprehensive_analysis_workflow,
            )

            WORKFLOW_CATALOG["comprehensive"] = build_comprehensive_analysis_workflow()
        except Exception as e:
            logger.warning(f"Comprehensive workflow not registered: {e}")
        # Sherlock Modern investigation (#357)
        try:
            from argumentation_analysis.orchestration.sherlock_modern_orchestrator import (
                build_sherlock_modern_workflow,
            )

            wf = build_sherlock_modern_workflow()  # type: ignore[no-untyped-call]
            if wf is not None:  # builder returns None on failure (review #382)
                WORKFLOW_CATALOG["sherlock_modern"] = wf
            else:
                logger.warning("Sherlock modern workflow builder returned None")
        except Exception as e:
            logger.warning(f"Sherlock modern workflow not registered: {e}")
    return WORKFLOW_CATALOG


def reset_workflow_catalog() -> None:
    """
    Reset the global workflow catalog to an empty state.

    This is primarily useful for testing to ensure that tests don't pollute
    each other's state through the global WORKFLOW_CATALOG variable.

    After calling this function, the next call to get_workflow_catalog() will
    re-initialize the catalog with all available workflows.
    """
    global WORKFLOW_CATALOG
    WORKFLOW_CATALOG = {}
    logger.debug("Workflow catalog reset to empty state")
