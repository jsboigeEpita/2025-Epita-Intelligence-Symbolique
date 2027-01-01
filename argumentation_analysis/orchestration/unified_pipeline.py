"""
Unified pipeline wiring all integrated student components via CapabilityRegistry.

Provides:
- setup_registry(): register all available components (agents, services, adapters)
- Pre-built workflow definitions (light, standard, full, custom)
- run_unified_analysis(): convenience function for end-to-end analysis

This module ties together the Lego architecture built in Phases 0-4:
- CapabilityRegistry (core/capability_registry.py)
- WorkflowDSL (orchestration/workflow_dsl.py)
- All integrated student project components

Refactored in #310: implementation split into sub-modules.
This file is the public facade — all symbols are re-exported for
backward compatibility.
"""

import asyncio
import concurrent.futures
import contextvars
import logging
import threading
import time
from dataclasses import replace
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from argumentation_analysis.core.capability_registry import (
    CapabilityRegistry,
    ServiceDiscovery,
    ComponentType,
)
from argumentation_analysis.orchestration.workflow_dsl import (
    WorkflowBuilder,
    WorkflowDefinition,
    WorkflowExecutor,
    PhaseResult,
    PhaseStatus,
)

# ── Re-export all symbols from sub-modules for backward compatibility ──

# Invoke callables (40+ functions)
from argumentation_analysis.orchestration.invoke_callables import *  # noqa: F401,F403
from argumentation_analysis.plugins.unit_cut import unit_cut_state_value
from argumentation_analysis.plugins.widenet_occurrences import state_arm_value

# State writers
from argumentation_analysis.orchestration.state_writers import *  # noqa: F401,F403

# Registry setup
from argumentation_analysis.orchestration.registry_setup import (  # noqa: F401
    setup_registry,
    _declare_tweety_slots,
)

# Workflow definitions
from argumentation_analysis.orchestration.workflows import *  # noqa: F401,F403

logger = logging.getLogger("UnifiedPipeline")


def _resolve_skipped_phases(context: Optional[Dict[str, Any]]) -> List[str]:
    """The phases this run leaves out of the workflow (#3377).

    The caller's explicit list wins (``context["skip_phases"]``); otherwise the
    environment variable is read. Both are the same run-time switch — the
    environment is what the ablation arms use, the context is what a test or
    an embedding caller uses.

    An empty list means "no phase is left out" (the default run).
    """
    if context:
        raw = context.get("skip_phases")
        if raw:
            if isinstance(raw, str):
                chunks: List[str] = raw.split(",")
            else:
                chunks = [str(item) for item in raw]
            names: List[str] = []
            for chunk in chunks:
                name = str(chunk).strip()
                if name and name not in names:
                    names.append(name)
            if names:
                return names
    from argumentation_analysis.orchestration.workflows import read_skipped_phases

    return read_skipped_phases()


def _resolve_rests_on(context: Optional[Dict[str, Any]]) -> bool:
    """The rests-on arm this run runs (#3511, 2n).

    The caller's explicit value wins (``context["rests_on"]`` — a bool, or
    the same strings the environment accepts); otherwise the environment
    variable is read. Resolved ONCE, HERE, BEFORE the DAG — the same place
    ``_resolve_skipped_phases`` resolves its own switch (#3377): an
    unrecognised value raises at setup, never mid-phase, where the error
    would only kill the per-argument pass while the run still spent its
    cycle (a third, meaningless paid arm — PR #3621 review, point 1).

    The resolved value is recorded on the state (``rests_on_armed``); the
    selection seam reads it there and never re-reads the environment.
    """
    from argumentation_analysis.orchestration.invoke_callables import (
        parse_rests_on_value,
        rests_on_enabled,
    )

    if context:
        raw = context.get("rests_on")
        if raw is not None:
            if isinstance(raw, bool):
                return raw
            return parse_rests_on_value(str(raw))
    return rests_on_enabled()


def _resolve_widenet_occurrences(context: Optional[Dict[str, Any]]) -> str:
    """Resolve the occurrence arm before the DAG, with an explicit override.

    #4066 — read ONCE here, never mid-branch: an unknown value refuses the run
    before any phase spends, instead of killing one funnel call mid-DAG. The
    resolved name rides the state (``widenet_occurrences_armed``) and is echoed
    in the run's summary; the plugin constructors receive the context value.
    """
    from argumentation_analysis.plugins.widenet_occurrences import (
        parse_widenet_occurrences_value,
        widenet_occurrences_from_env,
    )

    if context and context.get("widenet_occurrences") is not None:
        return parse_widenet_occurrences_value(str(context["widenet_occurrences"]))
    return widenet_occurrences_from_env()


def _resolve_unit_cut(context: Optional[Dict[str, Any]]) -> str:
    """Resolve the arm that cuts the whole-text units, with an explicit override.

    #4093 — read ONCE here, like the arms above: the writer of the units wraps
    its call in a broad ``except``, so an unknown value read there would leave
    the run with no whole-text unit and one warning line. The name rides the
    state (``unit_cut_armed``) when the arm is not the control.
    """
    from argumentation_analysis.plugins.unit_cut import (
        parse_unit_cut_value,
        unit_cut_from_env,
    )

    if context and context.get("unit_cut") is not None:
        return parse_unit_cut_value(str(context["unit_cut"]))
    return unit_cut_from_env()


def _resolve_formal_priority(context: Optional[Dict[str, Any]]) -> str:
    """The formal-priority arm this run runs (#3903).

    The caller's explicit value wins (``context["formal_priority"]`` — an
    arm's name, or one of its accepted spellings); otherwise the environment
    variable is read. Resolved ONCE, HERE, BEFORE the DAG, like
    ``_resolve_rests_on``. The resolved name is recorded on the state
    (``formal_priority_armed``); the three formal selection sites read it
    there and never re-read the environment.
    """
    from argumentation_analysis.orchestration.invoke_callables import (
        formal_priority_from_env,
        parse_formal_priority_value,
    )

    if context:
        raw = context.get("formal_priority")
        if raw is not None:
            return parse_formal_priority_value(str(raw))
    return formal_priority_from_env()


def _resolve_carrying_fallacies(context: Optional[Dict[str, Any]]) -> str:
    """The central-claim fallacy arm this run runs (#4079).

    Same convention as ``_resolve_formal_priority``: an explicit context value
    wins, otherwise the environment is read; an unknown value raises here, at
    setup. The resolved arm rides the state as ``carrying_fallacies_armed``.
    """
    from argumentation_analysis.reporting.restitution.carrying_fallacies import (
        carrying_fallacies_from_env,
        parse_carrying_fallacies_value,
    )

    if context:
        raw = context.get("carrying_fallacies")
        if raw is not None:
            return parse_carrying_fallacies_value(str(raw))
    return carrying_fallacies_from_env()


def _resolve_budget_priority(context: Optional[Dict[str, Any]]) -> str:
    """The budgeted sites' central-claims priority this run runs (#4081).

    Resolved ONCE, HERE, at setup, beside ``_resolve_carrying_fallacies``: an
    explicit ``context["budget_priority"]`` wins, otherwise the environment is
    read. An unknown value raises before any phase spends. The resolved arm
    rides the state (``budget_priority_armed``) and the run's summary; the
    selection seam reads it there, never from the environment mid-phase.
    """
    from argumentation_analysis.orchestration.selection import (
        budget_priority_from_env,
        parse_budget_priority_value,
    )

    if context:
        raw = context.get("budget_priority")
        if raw is not None:
            return parse_budget_priority_value(str(raw))
    return budget_priority_from_env()


def _resolve_opening_check(context: Optional[Dict[str, Any]]) -> str:
    """Whether this run checks what its acts place at the opening (#4090).

    Same convention: ``context["opening_check"]`` wins, otherwise the
    environment is read, and an unknown value raises at setup.
    """
    from argumentation_analysis.reporting.restitution.opening_check import (
        opening_check_from_env,
        parse_opening_check_value,
    )

    if context:
        raw = context.get("opening_check")
        if raw is not None:
            return parse_opening_check_value(str(raw))
    return opening_check_from_env()


def _resolve_speaker_party_check(context: Optional[Dict[str, Any]]) -> str:
    """Whether this run asks the document who speaks and whom it names (#3556).

    Same convention: ``context["speaker_party_check"]`` wins, otherwise the
    environment is read, and an unknown value raises at setup.
    """
    from argumentation_analysis.agents.core.context.speaker_party_check import (
        check_from_env,
        parse_check_value,
    )

    if context:
        raw = context.get("speaker_party_check")
        if raw is not None:
            return parse_check_value(str(raw))
    return check_from_env()


def _resolve_read_first(context: Optional[Dict[str, Any]]) -> str:
    """Whether this run opens its report on the passages to be wary of (#4138).

    Same convention: ``context["read_first"]`` wins, otherwise the environment
    is read, and an unknown value raises at setup.
    """
    from argumentation_analysis.agents.core.reading.read_first import (
        parse_read_first_value,
        read_first_from_env,
    )

    if context:
        raw = context.get("read_first")
        if raw is not None:
            return parse_read_first_value(str(raw))
    return read_first_from_env()


def _resolve_argument_map(context: Optional[Dict[str, Any]]) -> str:
    """Whether this run builds the argument map's reader itself (#4203).

    Same convention: ``context["argument_map"]`` wins, otherwise the
    environment is read, and an unknown value raises at setup. An explicit
    ``context["argument_map_reader"]`` needs no setting.
    """
    from argumentation_analysis.reporting.restitution.reference_reading import (
        argument_map_from_env,
        parse_argument_map_value,
    )

    if context:
        raw = context.get("argument_map")
        if raw is not None:
            return parse_argument_map_value(str(raw))
    return argument_map_from_env()


def _off_the_loop(
    func: Callable[..., Any], *args: Any
) -> "concurrent.futures.Future[Any]":
    """Run one synchronous reader in a daemon thread and hand back its future.

    Not ``asyncio.to_thread``: the loop's default executor is joined at
    ``asyncio.run``'s teardown, so a reading cut by its limit would still hold
    the document until its call ends. Measured on this seat (Python 3.10): a
    reader blocked 30 s holds a run cut at 0.5 s for 30.01 s through
    ``to_thread``, and for 0.51 s through this bridge (#4257).
    """
    future: "concurrent.futures.Future[Any]" = concurrent.futures.Future()
    context = contextvars.copy_context()

    def _run() -> None:
        if not future.set_running_or_notify_cancel():
            return
        try:
            future.set_result(context.run(func, *args))
        except BaseException as exc:  # noqa: B036 — handed to the awaiting side
            future.set_exception(exc)

    threading.Thread(target=_run, name="argument-map-reading", daemon=True).start()
    return future


async def read_argument_map(
    state: Any,
    map_reader: Optional[Callable[[str], Any]] = None,
    window_reader: Optional[Callable[[str], Any]] = None,
    limit: Optional[float] = None,
) -> Dict[str, Any]:
    """Read the card on the pipeline route (#4203). Never raises.

    One reading path, two clocks. ``run_unified_analysis`` calls it when it
    renders a report; a caller that bounds its run takes the card itself once
    that bound no longer applies (#4257 — the panel batch does), so a slow
    reading cannot cost a finished analysis its outcome.

    With ``limit`` (seconds) the reading has its own time: no call outlives it
    and an answer arriving later is abandoned. Returns the keys the run
    reports — ``argument_map_reading`` (also placed on the state),
    ``argument_map_status`` and ``argument_map_windows_failed`` — or, when the
    reading failed, ``argument_map_status`` = ``"failed"`` and
    ``argument_map_cause``, named by type and status, never by a passage.
    """
    try:
        from argumentation_analysis.reporting.restitution.reference_reading import (
            NoRoute,
            failure_cause,
            read_reference,
        )

        deadline = time.monotonic() + limit if limit is not None else None
        if map_reader is None:
            from argumentation_analysis.orchestration.invoke_callables import (
                _make_argument_map_readers,
            )

            readers = _make_argument_map_readers(deadline=deadline)
            if readers is None:
                raise NoRoute("no LLM route is configured")
            map_reader, window_reader = readers
        # The calls are synchronous: keep the event loop free.
        reading_future = asyncio.wrap_future(
            _off_the_loop(read_reference, state.raw_text, map_reader, window_reader)
        )
        if limit is None:
            reading = await reading_future
        else:
            reading = await asyncio.wait_for(reading_future, timeout=limit)
        # The reading travels with the state: the judged text is built from
        # the state alone, and the panel's replay finds the card there.
        state.argument_map_reading = reading
        failed_windows = reading.get("_meta", {}).get("windows_failed", 0)
        return {
            "argument_map_reading": reading,
            "argument_map_windows_failed": failed_windows,
            "argument_map_status": "degraded" if failed_windows else "completed",
        }
    except Exception as exc:  # noqa: BLE001 — a failed reading is named, never raised
        cause = failure_cause(exc)
        logger.warning("Argument map not read: %s", cause)
        return {"argument_map_status": "failed", "argument_map_cause": cause}


def _resolve_document_reply(context: Optional[Dict[str, Any]]) -> str:
    """Whether this run asks if the text replies to its objections (#4176).

    Same convention: ``context["document_reply"]`` wins, otherwise the
    environment is read, and an unknown value raises at setup.
    """
    from argumentation_analysis.agents.core.counter_argument.document_reply import (
        document_reply_from_env,
        parse_document_reply_value,
    )

    if context:
        raw = context.get("document_reply")
        if raw is not None:
            return parse_document_reply_value(str(raw))
    return document_reply_from_env()


def _resolve_objection_aim(context: Optional[Dict[str, Any]]) -> str:
    """Whether this run asks whom each counter-argument is aimed at (#4176).

    Same convention: ``context["objection_aim"]`` wins, otherwise the
    environment is read; an unknown value raises here, at setup.
    """
    from argumentation_analysis.agents.core.counter_argument.objection_aim import (
        objection_aim_from_env,
        parse_objection_aim_value,
    )

    if context:
        raw = context.get("objection_aim")
        if raw is not None:
            return parse_objection_aim_value(str(raw))
    return objection_aim_from_env()


def _resolve_blind_spot_check(context: Optional[Dict[str, Any]]) -> str:
    """The personas' blind-spot check this run runs (#3748).

    Same convention as ``_resolve_carrying_fallacies``: an explicit
    ``context["blind_spot_check"]`` wins, otherwise the environment is read,
    and an unknown value raises here, at setup. The arm rides the state as
    ``blind_spot_check_armed``, where Act III's invoker reads it.
    """
    from argumentation_analysis.agents.core.context.blind_spot_check import (
        blind_spot_check_from_env,
        parse_blind_spot_check_value,
    )

    if context:
        raw = context.get("blind_spot_check")
        if raw is not None:
            return parse_blind_spot_check_value(str(raw))
    return blind_spot_check_from_env()


def _shield_verdict(state: Any) -> Optional[Dict[str, Any]]:
    """The AI Shield's verdict for this run, read from the state (#2095 item 5).

    `state.ai_shield_results` was written by `_invoke_ai_shield` and read by
    nobody in production — the verdict the shield reached never reached the
    caller, so a `blocked` input was visible only in the log line. This is the
    reader, and it is READ-ONLY: it never appends, so a shield phase invoked
    twice in one workflow leaves exactly the entries the invoker wrote.
    Copying the writer would have doubled them on every run.

    Returns the LATEST entry — entries are appended in run order, so the last
    one is the verdict the pipeline acted on. None when the shield never ran
    (phase absent, or skipped for want of a provider).
    """
    results = getattr(state, "ai_shield_results", None)
    if not isinstance(results, list) or not results:
        return None
    latest = results[-1]
    if not isinstance(latest, dict):
        return None
    return {
        "blocked": latest.get("blocked"),
        "overall_score": latest.get("overall_score"),
        "reason": latest.get("reason"),
        "error_types": [
            layer.get("error_type")
            for layer in latest.get("layer_results", [])
            if isinstance(layer, dict) and layer.get("error_type")
        ],
    }


def _inject_shield_phase(workflow: WorkflowDefinition) -> WorkflowDefinition:
    """Gate every root of ``workflow`` behind a ``shield`` phase (#896, #2095).

    The barrier is structural, not notional: each ROOT phase (empty
    ``depends_on``) is copied with ``depends_on=["shield"]``, so the
    executor's level computation puts ``shield`` alone at level 0 and every
    original root one level later. A ``blocked`` verdict then reaches the
    roots through the terminal-dependency skip branch (#2095 item 4). Before
    this gate the shield was a root sibling — the original roots started in
    the SAME level, so it "validated input before any LLM call" only in a
    comment, and a verdict could not stop phases that had already started.
    Non-roots need no edge: they already wait on a root, which now waits on
    the shield.

    The phase stays ``optional=True``: without a provider it is SKIPPED, a
    skip is not terminal, and the roots still run (#2095). Roots are COPIED
    (``dataclasses.replace``), never mutated — the workflow handed in keeps
    its own graph, which may be a shared pre-built definition.
    """
    builder = WorkflowBuilder("shielded_" + workflow.name)
    builder.add_phase(
        name="shield",
        capability="input_validation",
        optional=True,
    )
    for phase in workflow.phases:
        if phase.depends_on:
            builder._phases.append(phase)
        else:
            builder._phases.append(replace(phase, depends_on=["shield"]))
    return builder.build()


def _analysis_outcome(phase_results: Dict[str, Any]) -> Dict[str, str]:
    """Normalize the foundational analysis outcome from the extraction contract."""
    extraction = next(
        (
            result
            for result in phase_results.values()
            if result.capability == "fact_extraction"
        ),
        None,
    )
    if extraction is None:
        return {"status": "ok"}

    output = extraction.output if isinstance(extraction.output, dict) else {}
    extraction_status = output.get("extraction_status")
    explicit_failure = isinstance(
        extraction_status, str
    ) and extraction_status.startswith("failed:")
    # #1909: ``terminal`` alone no longer decides failure — a terminal
    # COMPLETED extraction is the valid non-argumentative stop; only a FAILED
    # status or an explicit ``failed:`` producer status is a failure (#1913).
    if extraction.status == PhaseStatus.FAILED or explicit_failure:
        reason = extraction_status if explicit_failure else extraction.error
        return {
            "status": "failed",
            "phase": extraction.phase_name,
            "reason": str(reason or "unknown"),
        }
    if extraction.status == PhaseStatus.SKIPPED:
        blocked = any(
            result.status == PhaseStatus.COMPLETED
            and isinstance(result.output, dict)
            and result.output.get("blocked") is True
            for result in phase_results.values()
        )
        return {
            "status": "blocked" if blocked else "skipped",
            "phase": extraction.phase_name,
            "reason": str(extraction.error or "unknown"),
        }
    if extraction_status == "non_argumentative" or (
        extraction.terminal and extraction.status == PhaseStatus.COMPLETED
    ):
        return {"status": "non_argumentative", "phase": extraction.phase_name}
    return {"status": "ok"}


def _collect_degraded_capabilities(
    phase_results: Dict[str, Any],
    state: Any,
    capabilities_used: List[str],
) -> Tuple[List[str], List[str]]:
    """Collect capabilities that ran degraded (#1355 / #1608).

    Two independent sources, reconciled into ``capabilities_degraded``:

    * the honest ``structured_arg_status`` registry — formal/logic axes
      (ASPIC+/SetAF/weighted/Dung) whose translator raised, was unconfigured,
      or stayed honestly absent (populated by ``_record_structured_arg_status``
      with ``degraded=True``);
    * the phase-output ``degraded`` canon — non-formal phases (governance,
      external solvers, and the three restitution acts) that mark
      ``output["degraded"] = True`` (BO-2 #1472 / GE-4 #1462).

    #1608 — the restitution acts return ``degraded`` as a *dict of motifs*
    (``ActNResult.degraded``), so the act invokers now surface it as a BOOL
    ``output["degraded"]`` (feeds this ``is True`` predicate) AND a
    ``degraded_reasons`` dict (persisted to state by the act writers). A dict
    is never ``is True`` — before the raccord the acts structurally could not
    feed this list (7 declaration sites, 0 readers).

    Returns ``(capabilities_degraded, capabilities_used)`` with degraded caps
    removed from ``capabilities_used`` so a degraded capability surfaces as
    degraded, NOT as ``used`` (anti-theater #1019). Additive: phases/axes
    without a degraded marker are unaffected.
    """
    degraded_caps: set[str] = set()
    if state is not None:
        structured = getattr(state, "structured_arg_status", None) or {}
        degraded_caps = {
            cap
            for cap, info in structured.items()
            if isinstance(info, dict) and info.get("degraded")
        }
    for pr in phase_results.values():
        if pr.status != PhaseStatus.COMPLETED:
            continue
        out = getattr(pr, "output", None)
        if isinstance(out, dict) and out.get("degraded") is True:
            degraded_caps.add(pr.capability)
    capabilities_degraded = sorted(degraded_caps)
    capabilities_used = [c for c in capabilities_used if c not in degraded_caps]
    return capabilities_degraded, capabilities_used


async def run_unified_analysis(
    text: str,
    workflow_name: str = "standard",
    registry: Optional[CapabilityRegistry] = None,
    custom_workflow: Optional[WorkflowDefinition] = None,
    context: Optional[Dict[str, Any]] = None,
    state: Optional[Any] = None,
    create_state: bool = True,
    checkpoint_callback: Optional[Any] = None,
    resume_from: Optional[Set[str]] = None,
    render_restitution: bool = False,
    deanonymized: bool = True,
    source_metadata: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    """
    Run a unified analysis pipeline on input text.

    Args:
        text: The text to analyze.
        workflow_name: Name of pre-built workflow ("light", "standard", "full").
        registry: CapabilityRegistry to use. If None, creates one via setup_registry().
        custom_workflow: If provided, use this workflow instead of a named one.
        context: Additional context passed to each phase (e.g. kernel, config).
        state: Optional UnifiedAnalysisState instance. If provided, phase results
               are written to it via state writers.
        create_state: If True and no state provided, automatically create an
                      UnifiedAnalysisState. Set to False to disable state tracking.
        checkpoint_callback: Optional callable passed to WorkflowExecutor for
              per-level checkpointing.  Signature: ``(results, ctx) -> None``.
        resume_from: Optional set of phase names to skip on resume.
        render_restitution: If True (and state tracking is enabled), assemble the
              readable 3-act restitution report from the completed state and add it
              to the result as ``restitution_report`` (a ``RenderedReport`` with
              ``markdown`` + gate ``verdict``). This is the R6-final wiring (#1140):
              it replaces the unreadable dimensional dump as the default report a
              reader meets first. Honest on non-spectacular states (missing acts
              are named, not fabricated — #1019/#369).
        deanonymized: Epic #1258 / Track 1 #1259. If True (default for CLI/local),
              the working state carries REAL source metadata and the restitution
              prompt builders DROP the opaque-ID directives, so the readable report
              names the real speaker/arena. If False, the opaque-ID discipline is
              restored verbatim (git/dashboard/API paths). The export BOUNDARY
              guard (sanitize_state) is Track 3, orthogonal to this flag.
        source_metadata: Epic #1258 / Track 1 #1259. Optional dict of real
              source-level metadata (speaker, arena, epoch...) threaded into
              ``state.source_metadata``. Only short metadata fields — no
              ``raw_text``/``full_text`` (privacy HARD).

    Returns:
        Dict with keys:
            - workflow_name: Name of the executed workflow
            - phases: Dict[str, PhaseResult] — per-phase results
            - summary: Dict with completed/failed/skipped counts
            - capabilities_used: List of capabilities that were successfully resolved
            - capabilities_missing: List of capabilities with no provider, or
              whose phase did nothing (#4419): it failed, it declared in its
              output that it had nothing to do, or it waited on a phase that
              did not complete
            - auto_routing_error: present only when ``workflow_name="auto"``
              fell back to the standard workflow; the error that caused it
            - unified_state: UnifiedAnalysisState (if state tracking enabled)
            - state_snapshot: Dict snapshot of the state (if state tracking enabled)
            - restitution_report: RenderedReport (if render_restitution=True) — the
                  readable 3-act Markdown + gate-lisibilité verdict
            - argument_map_reading, argument_map_status, argument_map_cause,
                  argument_map_windows_failed: the card the report carries
                  (#4203), when one was read. A run that renders no report
                  reads none: a caller that bounds the run takes the card
                  itself with ``read_argument_map``, after its bound (#4257).
    """
    if registry is None:
        registry = setup_registry()

    # Create or use provided state
    if state is None and create_state:
        try:
            from argumentation_analysis.core.shared_state import UnifiedAnalysisState

            state = UnifiedAnalysisState(text)
        except ImportError:
            logger.warning(
                "Could not import UnifiedAnalysisState; state tracking disabled"
            )
            state = None

    # Epic #1258 / Track 1 #1259 — thread the deanonymization switch + real
    # source metadata onto the working state. Threaded via ``state`` because the
    # ``build_actN_*`` / stakes / strategic prompt builders cannot see ``context``
    # (#1259). Applied to both the freshly-created state and any externally
    # provided state. ``getattr`` fallback keeps the defaults safe if a caller
    # passes a minimal state object lacking the attribute.
    if state is not None:
        try:
            state.deanonymized = bool(deanonymized)
            if source_metadata is not None:
                if hasattr(state, "set_source_metadata"):
                    state.set_source_metadata(source_metadata)
                else:
                    state.source_metadata = dict(source_metadata)
        except Exception as e:
            logger.warning("Failed to thread deanonymized/source_metadata: %s", e)

    auto_routing_error: Optional[str] = None
    if custom_workflow is not None:
        workflow = custom_workflow
    elif workflow_name == "auto":
        try:
            from argumentation_analysis.orchestration.router import TextAnalysisRouter

            router = TextAnalysisRouter(registry=registry)  # type: ignore[no-untyped-call]
            workflow = await router.analyze_and_route_async(text, registry=registry)
        except Exception as e:
            logger.warning("Auto-routing failed, falling back to standard: %s", e)
            auto_routing_error = f"{type(e).__name__}: {e}"
            catalog = get_workflow_catalog()
            workflow = catalog["standard"]
    elif workflow_name == "conversational":
        # Special mode: use ConversationalOrchestrator (#208-L)
        try:
            from argumentation_analysis.orchestration.conversational_orchestrator import (
                run_conversational_analysis,
            )

            conv_result = await run_conversational_analysis(text, spectacular=True)

            # Result already contains summary, capabilities_used, workflow_name (#363)
            return conv_result
        except Exception as e:
            logger.warning(
                f"Conversational mode failed ({e}), falling back to standard"
            )
            catalog = get_workflow_catalog()
            workflow = catalog["standard"]
    else:
        catalog = get_workflow_catalog()
        if workflow_name not in catalog:
            raise ValueError(
                f"Unknown workflow '{workflow_name}'. "
                f"Available: {list(catalog.keys()) + ['conversational']}"
            )
        workflow = catalog[workflow_name]

    # #905: Apply formal extension filter before execution
    formal_filter = context.get("formal_extension_filter", "all") if context else "all"
    if formal_filter != "all":
        from argumentation_analysis.orchestration.workflows import (
            filter_formal_extensions,
        )

        workflow = filter_formal_extensions(
            replace(workflow, phases=list(workflow.phases)), formal_filter
        )

    # #3377 — the ablation switch. A run-time list of phases to leave out of
    # the workflow this run builds: this issue's persona arm
    # (``historian,strategist``), #1649's paired run (``aspic_analysis``).
    # The named phases leave the DAG and so does every edge that pointed at
    # them; an unknown name raises (a caller error, never a silent no-op).
    # The list is recorded on the state, so a reader — and the judges' tracer
    # — can tell an ablation arm from a full run.
    phases_left_out = _resolve_skipped_phases(context)
    if phases_left_out:
        from argumentation_analysis.orchestration.workflows import (
            apply_skipped_phases,
        )

        workflow = apply_skipped_phases(workflow, phases_left_out)
    if state is not None:
        try:
            state.phases_left_out = list(phases_left_out)
        except Exception as e:  # noqa: BLE001 — the record is best-effort
            logger.warning("Could not record the skipped phases on the state: %s", e)

    # #3511 (2n) — the rests-on arm switch, resolved ONCE here like the
    # phase-skip switch above and BEFORE the DAG runs: mid-phase, a typo
    # would only kill the per-argument pass while the run still spent its
    # cycle — a third, meaningless paid arm (PR #3621 review, point 1).
    # The resolved arm rides the state (``rests_on_armed``) so the
    # selection seam never re-reads the environment, and an archived
    # state — or the judges' tracer — can tell the arms of the paired
    # draw apart (review, point 2).
    rests_on = _resolve_rests_on(context)
    # #4066 — the arm is resolved HERE so an unknown value fails before the DAG.
    # The state and the result name it only when it ran ("" is the control):
    # under ``off`` both keep every byte they had before the arm existed.
    widenet_occurrences = _resolve_widenet_occurrences(context)
    widenet_armed = state_arm_value(widenet_occurrences)
    if context is not None:
        context["widenet_occurrences"] = widenet_occurrences
    # #4093 — same rule for the arm that cuts the whole-text units.
    unit_cut = _resolve_unit_cut(context)
    unit_cut_armed = unit_cut_state_value(unit_cut)
    if context is not None:
        context["unit_cut"] = unit_cut
    if state is not None:
        try:
            state.widenet_occurrences_armed = widenet_armed
        except Exception as e:  # noqa: BLE001 — the record is best-effort
            logger.warning("Could not record the occurrence arm on the state: %s", e)
        try:
            state.unit_cut_armed = unit_cut_armed
        except Exception as e:  # noqa: BLE001 — the record is best-effort
            logger.warning("Could not record the unit-cut arm on the state: %s", e)
        try:
            state.rests_on_armed = rests_on
        except Exception as e:  # noqa: BLE001 — the record is best-effort
            logger.warning("Could not record the rests-on arm on the state: %s", e)

    # #3903 — the formal lenses' priority arm, resolved ONCE here, before the
    # DAG, for the same reasons: a typo raises at setup instead of killing
    # one formal phase mid-run, and the resolved arm rides the state
    # (``formal_priority_armed``) so the selection seam never re-reads the
    # environment.
    formal_priority = _resolve_formal_priority(context)
    if state is not None:
        try:
            state.formal_priority_armed = formal_priority
        except Exception as e:  # noqa: BLE001 — the record is best-effort
            logger.warning(
                "Could not record the formal-priority arm on the state: %s", e
            )

    # #4079 — the central-claim fallacy arm, resolved once, before the DAG.
    from argumentation_analysis.reporting.restitution.carrying_fallacies import (
        carrying_fallacies_state_value,
    )

    carrying_fallacies = _resolve_carrying_fallacies(context)
    if state is not None:
        try:
            state.carrying_fallacies_armed = carrying_fallacies_state_value(
                carrying_fallacies
            )
        except Exception as e:  # noqa: BLE001 — the record is best-effort
            logger.warning(
                "Could not record the carrying-fallacies arm on the state: %s", e
            )

    # #4081 — the budgeted sites' central-claims arm, resolved once here.
    # A run may not arm this AND the formal lenses' priority: the two write
    # different priority sets into the same budgeted selection, and a silent
    # precedence would make the paid comparison measure whichever arm the
    # wiring happened to keep. The refusal names BOTH settings.
    budget_priority = _resolve_budget_priority(context)
    if budget_priority != "off" and formal_priority not in ("", "off"):
        from argumentation_analysis.orchestration.selection import (
            BUDGET_PRIORITY_ENV_VAR,
        )

        raise ValueError(
            f"#4081 — {BUDGET_PRIORITY_ENV_VAR}={budget_priority!r} and "
            f"ARGUMENTATION_FORMAL_PRIORITY={formal_priority!r} cannot both "
            "be armed: one priority set per budgeted selection. Drop one of "
            "the two settings (context keys ``budget_priority`` and "
            "``formal_priority``) and re-run."
        )
    if state is not None:
        try:
            from argumentation_analysis.orchestration.selection import (
                budget_priority_state_value,
            )

            # "" is the control, as for the #4079 occurrence arm: a control
            # run's summary keeps every byte it had before the arm existed.
            state.budget_priority_armed = budget_priority_state_value(budget_priority)
        except Exception as e:  # noqa: BLE001 — the record is best-effort
            logger.warning(
                "Could not record the budget-priority arm on the state: %s", e
            )

    # #3748 — the blind-spot check's arm, resolved once here, before the DAG.
    from argumentation_analysis.agents.core.context.blind_spot_check import (
        blind_spot_check_state_value,
    )

    blind_spot_check = _resolve_blind_spot_check(context)
    if state is not None:
        try:
            state.blind_spot_check_armed = blind_spot_check_state_value(
                blind_spot_check
            )
        except Exception as e:  # noqa: BLE001 — the record is best-effort
            logger.warning(
                "Could not record the blind-spot-check arm on the state: %s", e
            )

    # #3556 — the check of speaker, parties and place, resolved once here.
    speaker_party_check = _resolve_speaker_party_check(context)
    if state is not None:
        state.speaker_party_check_armed = speaker_party_check

    # #4090 — the check on the acts' openings, resolved once here, before the DAG.
    from argumentation_analysis.reporting.restitution.opening_check import (
        opening_check_state_value,
    )

    opening_check = opening_check_state_value(_resolve_opening_check(context))
    if state is not None:
        state.opening_check_armed = opening_check

    # #4138 — the pass on what to read first, same convention.
    from argumentation_analysis.agents.core.reading.read_first import (
        read_first_state_value,
    )

    read_first = read_first_state_value(_resolve_read_first(context))
    if state is not None:
        state.read_first_armed = read_first

    # #4176 — the reply to the best objections, same convention.
    from argumentation_analysis.agents.core.counter_argument.document_reply import (
        document_reply_state_value,
    )

    document_reply = document_reply_state_value(_resolve_document_reply(context))
    if state is not None:
        state.document_reply_armed = document_reply

    # #4176 — the objection-aim check, resolved once, before the DAG.
    from argumentation_analysis.agents.core.counter_argument.objection_aim import (
        objection_aim_state_value,
    )

    objection_aim = objection_aim_state_value(_resolve_objection_aim(context))
    if state is not None:
        state.objection_aim_armed = objection_aim

    # #4203 — read here so that an unknown value refuses before any spend; the
    # map itself is read at render time, after the DAG.
    argument_map = _resolve_argument_map(context)
    # An explicit reader that cannot be used refuses here too, not after the run.
    map_reader = context.get("argument_map_reader") if context else None
    if map_reader is not None and (
        not render_restitution or state is None or not callable(map_reader)
    ):
        raise ValueError(
            "argument map requires restitution, state and a callable reader"
        )

    # JPype warmup: eagerly initialise JVM + Tweety classes before DAG
    # execution to eliminate the race condition where multiple parallel
    # phases call asyncio.to_thread() → TweetyInitializer concurrently
    # (root cause of the ~20% timeout rate observed in #529).
    _jpype_phases = {
        "pl",
        "fol",
        "modal",
        "dung_extensions",
        "ranking",
        "bipolar",
        "probabilistic",
        "aspic_analysis",
        "fol_solver",
        "modal_solver",
    }
    if workflow_name == "spectacular" and any(
        p.name in _jpype_phases for p in workflow.phases
    ):
        try:
            from argumentation_analysis.agents.core.logic.tweety_initializer import (
                ready_initializer,
            )

            ready_initializer()
            logger.info("JPype/Tweety warmup complete before DAG execution")
        except Exception as e:
            logger.warning(f"JPype warmup failed (will retry in-phase): {e}")

    executor = WorkflowExecutor(registry)

    # Inject shield phase if shield_config present in context (#896)
    # This adds a pre-extraction "shield" phase that validates input before
    # any LLM call. The phase is optional and fails gracefully.
    if context and context.get("shield_config"):
        try:
            workflow = _inject_shield_phase(workflow)
            logger.info(
                "Shield phase injected (preset=%s)",
                context["shield_config"].get("preset"),
            )
        except Exception as e:
            logger.warning(
                "Shield phase injection failed, using original workflow: %s", e
            )

    phase_results = await executor.execute(
        workflow,
        input_data=text,
        context=context,
        state=state,
        state_writers=CAPABILITY_STATE_WRITERS if state is not None else None,
        checkpoint_callback=checkpoint_callback,
        resume_from=resume_from,
    )

    # Build summary
    completed = [
        name for name, r in phase_results.items() if r.status == PhaseStatus.COMPLETED
    ]
    failed = [
        name for name, r in phase_results.items() if r.status == PhaseStatus.FAILED
    ]
    skipped_phases = [
        name for name, r in phase_results.items() if r.status == PhaseStatus.SKIPPED
    ]

    capabilities_used = [
        r.capability
        for r in phase_results.values()
        if r.status == PhaseStatus.COMPLETED
    ]
    capabilities_missing = [
        r.capability
        for r in phase_results.values()
        if r.status in (PhaseStatus.FAILED, PhaseStatus.SKIPPED)
    ]

    # Constat n°5 (#1355): a COMPLETED phase may still be *degraded* — e.g.
    # setaf/weighted ``absent_no_translator`` (no genuine extraction on this
    # corpus, honest LLM non-determinism), or a solver ParserException caught
    # into an honest-degraded verdict. capabilities_used (built from
    # PhaseStatus.COMPLETED alone) would report these identical to a genuine
    # decision — the exact theatre #1019 forbids. Cross with the honest
    # ``structured_arg_status`` layer (already populated on the state) so a
    # degraded capability surfaces via capabilities_degraded, NOT as ``used``.
    # Mirrors the conversational_orchestrator fix (#1446). Additive key: zero
    # blast radius on consumers (all read capabilities_used via .get(..., [])).
    capabilities_degraded, capabilities_used = _collect_degraded_capabilities(
        phase_results, state, capabilities_used
    )

    analysis_outcome = _analysis_outcome(phase_results)
    if state is not None:
        workflow_result = getattr(state, "workflow_results", {}).get(workflow.name)
        if isinstance(workflow_result, dict):
            workflow_result["analysis_outcome"] = analysis_outcome
            if analysis_outcome.get("status") == "non_argumentative":
                workflow_result["document_classification"] = "non_argumentative"

    result: Dict[str, Any] = {
        "workflow_name": workflow.name,
        "phases": phase_results,
        "analysis_outcome": analysis_outcome,
        "summary": {
            "completed": len(completed),
            "failed": len(failed),
            "skipped": len(skipped_phases),
            "total": len(phase_results),
            "completed_phases": completed,
            "failed_phases": failed,
            "skipped_phases": skipped_phases,
        },
        "capabilities_used": capabilities_used,
        "capabilities_degraded": capabilities_degraded,
        "capabilities_missing": capabilities_missing,
        # #3377 — the phases this run left out of the workflow (the ablation
        # arms). Empty on a full run; the arms are told apart by it.
        "phases_left_out": list(phases_left_out),
        # #3511 (2n) — the rests-on arm this run ran (PR #3621 review,
        # point 2): False on a control run, never absent.
        "rests_on_armed": rests_on,
        # #3903 — the formal lenses' priority arm this run ran: "off" on a
        # control run, never absent.
        "formal_priority_armed": formal_priority,
        # #2095 item 5: the shield's verdict, read from the state instead of
        # being written and forgotten.
        "shield_verdict": _shield_verdict(state) if state is not None else None,
    }
    # #4066 — the occurrence arm this run ran, named only when it ran: a
    # control run's result keeps every key it had before the arm existed.
    if widenet_armed:
        result["widenet_occurrences_armed"] = widenet_armed
    # #4081 — the budgeted sites' priority arm, same rule: named only when
    # the run was set to it.
    if budget_priority != "off":
        result["budget_priority_armed"] = budget_priority
    # #4093 — likewise for the arm that cut the whole-text units.
    if unit_cut_armed:
        result["unit_cut_armed"] = unit_cut_armed
    # #2344: "auto" fell back to the standard workflow. The key is present only
    # then, and carries the cause the warning log would otherwise keep alone.
    if auto_routing_error is not None:
        result["auto_routing_error"] = auto_routing_error

    # Include state in results if available
    if state is not None:
        result["unified_state"] = state
        try:
            result["state_snapshot"] = state.get_state_snapshot(summarize=True)
        except Exception:
            result["state_snapshot"] = None

    # R6-final wiring (#1140): assemble the readable 3-act restitution report
    # from the completed state. Lazy import keeps the renderer decoupled from
    # the pipeline (file-disjoint lane). Honest on any state — missing acts are
    # named by the renderer, never fabricated (#1019/#369).
    if render_restitution and state is not None:
        try:
            from argumentation_analysis.reporting.restitution.pipeline_adapter import (
                render_spectacular_restitution,
            )

            result["restitution_report"] = render_spectacular_restitution(state)
        except Exception as exc:  # noqa: BLE001 — reporting must never fail the run
            from argumentation_analysis.reporting.restitution.reference_reading import (
                failure_cause,
            )

            logger.warning(
                "Restitution report rendering failed (fail-loud, non-fatal): %s",
                exc,
            )
            result["restitution_report"] = None
            # #4265 — the cause travels with the result, named by type (the
            # exception may quote the text it was building): a caller that was
            # asked for the report can say why there is none, where the log
            # alone used to carry it.
            result["restitution_report_cause"] = failure_cause(exc)
    # #4203 (item 329) — the card, on the pipeline route. The arm is ``on`` by
    # default: the report carries the card. A failed reading leaves the whole
    # report and names its cause. A run that renders no report reads nothing
    # here: a caller that bounds this run takes the card itself once the bound
    # no longer applies (``read_argument_map``), so the reading cannot cost a
    # finished analysis its outcome (#4257).
    if (
        state is not None
        and render_restitution
        and (map_reader is not None or argument_map == "on")
    ):
        result.update(await read_argument_map(state, map_reader))
        reading = result.get("argument_map_reading")
        if reading is not None:
            try:
                from argumentation_analysis.reporting.restitution.pipeline_adapter import (
                    render_spectacular_restitution,
                )

                result["restitution_report"] = render_spectacular_restitution(
                    state, reference_reading=reading
                )
                # #4267 question 4 — the map rewrote the report: a cause left
                # by the first rendering described a report that no longer
                # exists, and a reader would take it for this one's.
                result.pop("restitution_report_cause", None)
            except Exception as exc:  # noqa: BLE001 — keep the ordinary report
                from argumentation_analysis.reporting.restitution.reference_reading import (
                    failure_cause,
                )

                cause = failure_cause(exc)
                logger.warning(
                    "Argument map report not rendered; ordinary report retained: %s",
                    cause,
                )
                result["argument_map_status"] = "failed"
                result["argument_map_cause"] = cause

    return result
