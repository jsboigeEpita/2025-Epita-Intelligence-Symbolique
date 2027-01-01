"""
DSL declaratif pour la composition de workflows agentiques.

Ce module fournit un WorkflowBuilder permettant de definir des workflows
par capabilities plutot que par classes concretes. Le systeme resout
automatiquement quels agents/plugins satisfont les besoins.

Usage:
    from argumentation_analysis.orchestration.workflow_dsl import WorkflowBuilder

    workflow = WorkflowBuilder("analysis") \\
        .add_phase("extract", capability="fact_extraction") \\
        .add_phase("fallacy", capability="hierarchical_fallacy_detection") \\
        .add_phase("synthesis", capability="synthesis") \\
        .build()

    result = await workflow.execute(text, registry=registry)
"""

import asyncio
import logging
import time
import uuid
from typing import (
    Callable,
    Dict,
    List,
    Any,
    Optional,
    Set,
    Tuple,
    Type,
)
from dataclasses import dataclass, field
from enum import Enum

from .state_writers import _record_phase_failed_status  # #3087: failure father
from argumentation_analysis.core.wall_clock import scaled
from argumentation_analysis.core.utils.network_utils import (  # #3435
    phase_attempt_budget,
    phase_transport_observer,
)

logger = logging.getLogger("WorkflowDSL")


class PhaseStatus(Enum):
    """Status d'execution d'une phase."""

    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    SKIPPED = "skipped"
    FAILED = "failed"


@dataclass
class LoopConfig:
    """Configuration for iterative phase execution."""

    max_iterations: int = 3
    convergence_fn: Optional[Callable[[Any, Any], bool]] = None


@dataclass
class RetryConfig:
    """Configuration for retry/backoff on transient phase failures.

    Anti-theater (#1019): retry ONLY on transient/retryable exceptions
    (configurable). All other exceptions fail immediately, never masked.

    Defaults: 3 attempts total (1 + 2 retries), exponential backoff
    starting at 0.5s, capped at 5s. These are sane defaults for LLM
    upstream calls (OpenRouter/OpenAI rate-limit, transient network).
    """

    max_attempts: int = 3
    initial_delay_seconds: float = 0.5
    backoff_factor: float = 2.0
    max_delay_seconds: float = 5.0
    # Anti-theater: by default we retry ONLY on transient exceptions. A
    # logic bug or a 4xx-style error MUST NOT be retried silently.
    retryable_exceptions: Tuple[Type[BaseException], ...] = (
        TimeoutError,
        ConnectionError,
        OSError,
        asyncio.TimeoutError,
    )


@dataclass
class WorkflowPhase:
    """Definition d'une phase dans un workflow."""

    name: str
    capability: str
    optional: bool = False
    depends_on: List[str] = field(default_factory=list)
    # #2928 — per-phase context overlay, READ by the executor: merged as a
    # copy over the shared ctx for THIS phase's provider.invoke only (see
    # _invoke_with_retry / _execute_loop). The shared ctx stays untouched, so
    # a stage selector a phase turns on (e.g. the Dung-arbitration stage's
    # ``dung_arbitration: True``) never leaks to later phases. Before #2928
    # this field was assigned and never read — the dead-channel shape #1019.
    parameters: Dict[str, Any] = field(default_factory=dict)
    timeout_seconds: Optional[float] = None
    condition: Optional[Callable[[Dict[str, Any]], bool]] = None
    loop_config: Optional[LoopConfig] = None
    input_transform: Optional[Callable[[Any, Dict[str, Any]], Any]] = None
    # NEW (DT-1 #1499): retry/backoff for transient upstream failures.
    # None disables retry (default = keep current behavior). Set to a
    # RetryConfig() to enable 3-attempt exponential backoff.
    retry_config: Optional[RetryConfig] = None


@dataclass
class PhaseResult:
    """Resultat d'execution d'une phase."""

    phase_name: str
    status: PhaseStatus
    capability: str
    component_used: Optional[str] = None
    output: Any = None
    error: Optional[str] = None
    duration_seconds: float = 0.0
    # NEW (DT-1 #1499): honest degradation flag.
    # True iff (a) the phase is `optional=True`, (b) it failed AFTER
    # retry exhausted, (c) the orchestrator decided to continue the
    # workflow with output=None. NEVER silently True on a non-optional
    # failure (that case is FAILED with degraded=False).
    # Consumers MUST surface this flag — anti-theater #1019.
    degraded: bool = False
    attempts: int = 1
    # #1913: a terminal result is a semantic stop, not an ordinary failure.
    # Descendants depending on it have no valid substrate and must not run.
    # Optional enrichment failures remain non-terminal and keep their existing
    # completed-but-degraded workflow semantics (#1597/#1608).
    terminal: bool = False
    # #3658 item 42 — the failure SENSE, TYPED, so a state record can name a
    # timeout without parsing the message text (#3087's rule). ``""`` on every
    # non-failure construction; ``"timeout"`` when the phase budget fired;
    # ``"exception"`` for any other raise of the phase body.
    error_kind: str = ""


@dataclass
class WorkflowDefinition:
    """Definition complete d'un workflow."""

    name: str
    phases: List[WorkflowPhase]
    metadata: Dict[str, Any] = field(default_factory=dict)

    def get_phase(self, name: str) -> Optional[WorkflowPhase]:
        """Get a phase by name."""
        for phase in self.phases:
            if phase.name == name:
                return phase
        return None

    def get_execution_order(self) -> List[List[str]]:
        """
        Compute execution order respecting dependencies.

        Returns a list of "levels" — phases at the same level can
        execute in parallel; each level depends on all previous levels.
        """
        phase_names = {p.name for p in self.phases}
        remaining = set(phase_names)
        completed: Set[str] = set()
        levels: List[List[str]] = []

        while remaining:
            # Find phases whose dependencies are all completed
            ready = []
            for phase_name in remaining:
                phase = self.get_phase(phase_name)
                if phase:
                    dependencies_ready = True
                    for dependency in phase.depends_on:
                        if "*" in dependency:
                            fragment = dependency.replace("*", "")
                            matches = {name for name in phase_names if fragment in name}
                            dependencies_ready = (
                                dependencies_ready
                                and bool(matches)
                                and matches.issubset(completed)
                            )
                        else:
                            dependencies_ready = (
                                dependencies_ready and dependency in completed
                            )
                    if dependencies_ready:
                        ready.append(phase_name)

            if not ready:
                # Circular dependency or unsatisfiable — break
                logger.error(
                    f"Cannot resolve execution order for phases: {remaining}. "
                    f"Possible circular dependency."
                )
                # Add remaining as a final level to avoid infinite loop
                levels.append(sorted(remaining))
                break

            levels.append(sorted(ready))
            completed.update(ready)
            remaining -= set(ready)

        return levels

    def get_required_capabilities(self) -> List[str]:
        """Get list of all capabilities required by this workflow."""
        return [p.capability for p in self.phases]

    def validate(self) -> List[str]:
        """
        Validate workflow definition.

        Returns list of error messages (empty if valid).
        """
        errors = []
        phase_names = {p.name for p in self.phases}

        for phase in self.phases:
            # Check dependency references exist
            for dep in phase.depends_on:
                # Support wildcard pattern (e.g., "fallacy_*")
                if "*" in dep:
                    pattern = dep.replace("*", "")
                    matching = [n for n in phase_names if pattern in n]
                    if not matching:
                        errors.append(
                            f"Phase '{phase.name}': dependency pattern '{dep}' "
                            f"matches no phases"
                        )
                elif dep not in phase_names:
                    errors.append(
                        f"Phase '{phase.name}': dependency '{dep}' "
                        f"is not a defined phase"
                    )

        # Check for duplicate phase names
        names = [p.name for p in self.phases]
        duplicates = [n for n in names if names.count(n) > 1]
        if duplicates:
            errors.append(f"Duplicate phase names: {set(duplicates)}")

        return errors


class WorkflowBuilder:
    """
    Builder fluent pour construire des WorkflowDefinition.

    Usage:
        workflow = WorkflowBuilder("my_analysis") \\
            .add_phase("extract", capability="fact_extraction") \\
            .add_phase("fallacy", capability="hierarchical_fallacy_detection") \\
            .add_phase("counter", capability="counter_argument_generation",
                       depends_on=["fallacy"]) \\
            .add_phase("synthesis", capability="synthesis") \\
            .build()
    """

    def __init__(self, name: str):
        self._name = name
        self._phases: List[WorkflowPhase] = []
        self._metadata: Dict[str, Any] = {}

    def add_phase(
        self,
        name: str,
        capability: str,
        optional: bool = False,
        depends_on: Optional[List[str]] = None,
        parameters: Optional[Dict[str, Any]] = None,
        timeout_seconds: Optional[float] = None,
        condition: Optional[Callable[[Dict[str, Any]], bool]] = None,
        loop_config: Optional[LoopConfig] = None,
        input_transform: Optional[Callable[[Any, Dict[str, Any]], Any]] = None,
    ) -> "WorkflowBuilder":
        """
        Add a phase to the workflow.

        Args:
            name: Unique name for this phase
            capability: Required capability (matched against CapabilityRegistry)
            optional: If True, phase is skipped when no provider is available
            depends_on: List of phase names that must complete before this one
            parameters: Phase-specific parameters passed to the component
            timeout_seconds: Maximum execution time for this phase
            condition: Callable (ctx) -> bool; phase skipped when False
            loop_config: LoopConfig for iterative execution
            input_transform: Callable (input, ctx) -> transformed_input

        Returns:
            self (for chaining)
        """
        phase = WorkflowPhase(
            name=name,
            capability=capability,
            optional=optional,
            depends_on=depends_on or [],
            parameters=parameters or {},
            timeout_seconds=timeout_seconds,
            condition=condition,
            loop_config=loop_config,
            input_transform=input_transform,
        )
        self._phases.append(phase)
        return self

    def add_conditional_phase(
        self,
        name: str,
        capability: str,
        condition: Callable[[Dict[str, Any]], bool],
        **kwargs: Any,
    ) -> "WorkflowBuilder":
        """Add a phase that only executes when condition(ctx) returns True."""
        return self.add_phase(name, capability, condition=condition, **kwargs)

    def add_loop(
        self,
        name: str,
        capability: str,
        max_iterations: int = 3,
        convergence_fn: Optional[Callable[[Any, Any], bool]] = None,
        **kwargs: Any,
    ) -> "WorkflowBuilder":
        """Add a phase that loops until convergence or max_iterations."""
        loop_cfg = LoopConfig(
            max_iterations=max_iterations, convergence_fn=convergence_fn
        )
        return self.add_phase(name, capability, loop_config=loop_cfg, **kwargs)

    def set_metadata(self, key: str, value: Any) -> "WorkflowBuilder":
        """Set a metadata key-value pair on the workflow."""
        self._metadata[key] = value
        return self

    def build(self) -> WorkflowDefinition:
        """
        Build and validate the workflow definition.

        Returns:
            WorkflowDefinition ready for execution.

        Raises:
            ValueError: If validation fails.
        """
        definition = WorkflowDefinition(
            name=self._name,
            phases=list(self._phases),
            metadata=dict(self._metadata),
        )

        errors = definition.validate()
        if errors:
            raise ValueError(
                f"Workflow '{self._name}' validation failed:\n"
                + "\n".join(f"  - {e}" for e in errors)
            )

        logger.info(
            f"Built workflow '{self._name}' with {len(self._phases)} phases: "
            f"{[p.name for p in self._phases]}"
        )
        return definition


class WorkflowExecutor:
    """
    Execute un WorkflowDefinition en resolvant les capabilities
    via un CapabilityRegistry.
    """

    def __init__(self, registry: Any):
        """
        Args:
            registry: CapabilityRegistry instance for resolving capabilities.
        """
        self._registry = registry
        self._base_logger = logging.getLogger("orchestration.workflow_executor")

    async def execute(
        self,
        workflow: WorkflowDefinition,
        input_data: Any,
        context: Optional[Dict[str, Any]] = None,
        state: Optional[Any] = None,
        state_writers: Optional[Dict[str, Any]] = None,
        checkpoint_callback: Optional[Callable[..., None]] = None,
        resume_from: Optional[Set[str]] = None,
    ) -> Dict[str, PhaseResult]:
        """Execute a workflow under a per-run LLM-call circuit breaker (#708).

        Thin wrapper around :meth:`_execute_impl` that activates a global
        per-run LLM-call budget (see ``invoke_callables.llm_budget_scope``).
        Every phase's LLM calls count against one ceiling, so a degenerate
        upstream (e.g. a large argument list feeding the uncapped counter
        sweep) cannot run away into thousands of round-trips. The budget is
        the only backstop that covers *every* phase. Re-entrant: a nested
        workflow reuses the already-active budget.
        """
        from argumentation_analysis.orchestration.invoke_callables import (
            llm_budget_scope,
        )

        with llm_budget_scope():
            return await self._execute_impl(
                workflow,
                input_data,
                context=context,
                state=state,
                state_writers=state_writers,
                checkpoint_callback=checkpoint_callback,
                resume_from=resume_from,
            )

    async def _execute_impl(
        self,
        workflow: WorkflowDefinition,
        input_data: Any,
        context: Optional[Dict[str, Any]] = None,
        state: Optional[Any] = None,
        state_writers: Optional[Dict[str, Any]] = None,
        checkpoint_callback: Optional[Callable[..., None]] = None,
        resume_from: Optional[Set[str]] = None,
    ) -> Dict[str, PhaseResult]:
        """
        Execute a workflow definition.

        Phases at the same DAG level execute concurrently via asyncio.gather().
        Phases at different levels execute sequentially (respecting depends_on).

        Args:
            workflow: The workflow to execute
            input_data: Input data (typically text to analyze)
            context: Additional context passed to each phase
            state: Optional UnifiedAnalysisState (typed as Any to avoid
                   circular import). If provided, phase results are written
                   to it via state_writers.
            state_writers: Dict mapping capability name to a callable
                ``(output, state, ctx) -> None`` that writes phase output
                to the state object.
            checkpoint_callback: Optional callable invoked after each DAG level
                with signature ``(results, ctx) -> None``.  Used for per-document
                checkpointing in long batch runs.  A level torn by an outside
                cancellation still reaches it with the phases that finished
                before the cancellation, if any.
            resume_from: Optional set of phase names to skip (already completed
                in a previous run).  Their outputs must already be present in
                *context* (keyed ``phase_{name}_output`` / ``phase_{name}_result``).

        Returns:
            Dict mapping phase name to PhaseResult.
        """
        results: Dict[str, PhaseResult] = {}
        execution_order = workflow.get_execution_order()
        ctx = dict(context or {})
        ctx["input_data"] = input_data
        skip_phases: Set[str] = resume_from or set()

        if state is not None:
            ctx["unified_state"] = state
            ctx["_state_object"] = state

        # Structured logging with correlation_id
        correlation_id = (
            ctx.get("correlation_id")
            or (getattr(state, "run_id", None) if state else None)
            or str(uuid.uuid4())
        )
        ctx["correlation_id"] = correlation_id

        # #4319 — the plan, in the context the checkpoint callback receives
        # (same rule as #4237's record). A reader of a run's progress says
        # "3 of 26 phases" from the phases finished so far, and needs the
        # total: taken from the workflow as it runs — after the switches that
        # leave phases out (#3377) or inject one (#896) — so no caller has to
        # derive it a second time.
        ctx["phases_total"] = len(workflow.phases)

        from argumentation_analysis.orchestration.structured_logging import PhaseLogger

        slog = PhaseLogger(self._base_logger, correlation_id=correlation_id)

        slog.info(
            f"Executing workflow '{workflow.name}' — "
            f"{len(workflow.phases)} phases, {len(execution_order)} levels"
            f"{f', resuming (skip {len(skip_phases)} phases)' if skip_phases else ''}",
            extra={"workflow": workflow.name, "phases_total": len(workflow.phases)},
        )

        for level_idx, level_phases in enumerate(execution_order):
            logger.debug(f"Level {level_idx}: executing phases {level_phases}")

            # Split into skipped vs to-run
            to_run = [p for p in level_phases if p not in skip_phases]
            for phase_name in level_phases:
                if phase_name in skip_phases:
                    # Reconstruct a SKIPPED result from context if available
                    existing_result = ctx.get(f"phase_{phase_name}_result")
                    if existing_result is not None:
                        # Use the output/context from checkpoint but mark as SKIPPED
                        results[phase_name] = PhaseResult(
                            phase_name=phase_name,
                            status=PhaseStatus.SKIPPED,
                            capability=existing_result.capability,
                            component_used=existing_result.component_used,
                            output=existing_result.output,
                            error="Skipped (resumed from checkpoint)",
                            duration_seconds=existing_result.duration_seconds,
                            degraded=existing_result.degraded,
                            attempts=existing_result.attempts,
                            terminal=existing_result.terminal,
                        )
                    else:
                        _skipped_phase = workflow.get_phase(phase_name)
                        results[phase_name] = PhaseResult(
                            phase_name=phase_name,
                            status=PhaseStatus.SKIPPED,
                            capability=(
                                _skipped_phase.capability
                                if _skipped_phase
                                else "unknown"
                            ),
                            error="Skipped (resumed from checkpoint)",
                        )

            phase_coros = []
            for phase_name in to_run:
                phase = workflow.get_phase(phase_name)
                if phase:
                    terminal_dependencies = [
                        name
                        for name in self._matching_dependencies(phase, results)
                        if results[name].terminal
                    ]
                    if terminal_dependencies:
                        # #1909: a terminal COMPLETED dependency (the valid
                        # non-argumentative stop) and a terminal FAILED one
                        # (#1913) produce the same skip — the reason must name
                        # which, or the two senses are indistinguishable in
                        # every log built on this line.
                        # #3814: a dependency that was itself SKIPPED is
                        # terminal too, and it is not FAILED. Partitioning on
                        # `status != FAILED` put it among the successes, so its
                        # descendants reported that phase as having "classified
                        # the document" — a failed extraction read as a
                        # non-argumentative one, two levels down. The #1909
                        # wording now belongs to a terminal COMPLETED
                        # dependency alone; everything else names the blocked
                        # chain, which is all the executor knows.
                        failed_deps = sorted(
                            name
                            for name in terminal_dependencies
                            if results[name].status == PhaseStatus.FAILED
                        )
                        skipped_deps = sorted(
                            name
                            for name in terminal_dependencies
                            if results[name].status == PhaseStatus.SKIPPED
                        )
                        completed_deps = sorted(
                            name
                            for name in terminal_dependencies
                            if results[name].status == PhaseStatus.COMPLETED
                        )
                        # #2095: a shield `blocked` verdict is a THIRD sense on
                        # this line. It is a terminal COMPLETED dependency like
                        # the #1909 stop, so without this branch it would be
                        # reported with the "non-argumentative input" wording —
                        # a log that names the wrong reason.
                        shield_blocked_deps = sorted(
                            name
                            for name in completed_deps
                            if self._terminal_verdict(results[name].output)
                        )
                        if shield_blocked_deps:
                            reason = (
                                "Blocked by shield verdict: "
                                + ", ".join(shield_blocked_deps)
                                + " refused the input (#2095); descendants must "
                                "not consume it."
                            )
                        elif completed_deps and not failed_deps and not skipped_deps:
                            reason = (
                                "Skipped: non-argumentative input — "
                                + ", ".join(completed_deps)
                                + " classified the document (#1909); no "
                                "argument-dependent analysis follows."
                            )
                        else:
                            reason = "Blocked by terminal dependency: " + ", ".join(
                                sorted(terminal_dependencies)
                            )
                        self._store_phase_result(
                            phase_name,
                            PhaseResult(
                                phase_name=phase_name,
                                status=PhaseStatus.SKIPPED,
                                capability=phase.capability,
                                error=reason,
                                terminal=True,
                            ),
                            None,
                            results,
                            ctx,
                            state,
                            state_writers,
                        )
                        continue
                    slog.info(
                        "Starting phase",
                        extra={
                            "phase_name": phase_name,
                            "capability": phase.capability,
                        },
                    )
                    phase_coros.append(
                        self._execute_phase(phase, phase_name, input_data, ctx)
                    )

            if phase_coros:
                tasks = [asyncio.ensure_future(coro) for coro in phase_coros]
                try:
                    level_results = await asyncio.gather(*tasks)
                except asyncio.CancelledError:
                    # #2346: a run cancelled from outside (a wall budget around
                    # the executor) tears this level. The phases that finished
                    # before the cancellation keep their results, in phase
                    # order, and reach the checkpoint; the torn ones are not
                    # stored.
                    finished = [
                        task.result()
                        for task in tasks
                        if task.done()
                        and not task.cancelled()
                        and task.exception() is None
                    ]
                    for phase_name, result, output in finished:
                        self._store_phase_result(
                            phase_name,
                            result,
                            output,
                            results,
                            ctx,
                            state,
                            state_writers,
                        )
                    if finished:
                        self._checkpoint(checkpoint_callback, results, ctx)
                    raise
                for phase_name, result, output in level_results:
                    self._store_phase_result(
                        phase_name, result, output, results, ctx, state, state_writers
                    )

            self._checkpoint(checkpoint_callback, results, ctx)

        # Summary
        completed = sum(
            1 for r in results.values() if r.status == PhaseStatus.COMPLETED
        )
        failed = sum(1 for r in results.values() if r.status == PhaseStatus.FAILED)
        skipped = sum(1 for r in results.values() if r.status == PhaseStatus.SKIPPED)
        # NEW (DT-1 #1499): honest degradation count = phases that
        # exhausted retry and stayed FAILED on an optional slot. The
        # consumer (CLI summary, API summary, dashboard) MUST surface
        # this — anti-theater #1019.
        degraded, degraded_phases, structured_degraded_caps = (
            self._compute_workflow_degraded(results, state)
        )
        slog.info(
            f"Workflow '{workflow.name}' finished: "
            f"{completed} completed, {failed} failed, {skipped} skipped, "
            f"{len(degraded_phases)} degraded"
            + (
                f", {len(structured_degraded_caps)} structured-arg degraded"
                if structured_degraded_caps
                else ""
            ),
            extra={
                "workflow": workflow.name,
                "phases_completed": completed,
                "phases_total": len(results),
                "phases_degraded": degraded_phases,
                "structured_arg_degraded": structured_degraded_caps,
            },
        )

        if state is not None and hasattr(state, "set_workflow_results"):
            try:
                # #1909: surface the document classification when the run
                # stopped on the valid non-argumentative terminal — the batch
                # summary counts this shape separately from failures and from
                # full-success runs.
                non_argumentative = any(
                    r.terminal
                    and r.status == PhaseStatus.COMPLETED
                    and isinstance(r.output, dict)
                    and r.output.get("extraction_status") == "non_argumentative"
                    for r in results.values()
                )
                state.set_workflow_results(
                    workflow.name,
                    {
                        "completed": completed,
                        "failed": failed,
                        "skipped": skipped,
                        "degraded": degraded,
                        "degraded_phases": degraded_phases,
                        "structured_arg_degraded": structured_degraded_caps,
                        "phases": {name: r.status.value for name, r in results.items()},
                        # #4419/#4420 — a phase that declared it did not run
                        # (SKIPPED) carries its cause here too: the run record
                        # names why, not only that it did not complete.
                        "phase_errors": {
                            name: r.error
                            for name, r in results.items()
                            if r.status in (PhaseStatus.FAILED, PhaseStatus.SKIPPED)
                            and r.error
                        },
                        "terminal_phases": [
                            name
                            for name, r in results.items()
                            if r.terminal and r.status == PhaseStatus.FAILED
                        ],
                        **(
                            {"document_classification": "non_argumentative"}
                            if non_argumentative
                            else {}
                        ),
                    },
                )
            except Exception as sw_err:
                logger.warning(f"Failed to store workflow results in state: {sw_err}")

        return results

    @staticmethod
    def _matching_dependencies(
        phase: WorkflowPhase, results: Dict[str, PhaseResult]
    ) -> List[str]:
        """Resolve declared dependencies against results, including wildcards."""
        matched: List[str] = []
        for dependency in phase.depends_on:
            if "*" in dependency:
                fragment = dependency.replace("*", "")
                matched.extend(name for name in results if fragment in name)
            elif dependency in results:
                matched.append(dependency)
        return matched

    @staticmethod
    def _foundational_failure(output: Any, capability: str) -> Optional[str]:
        """Return the explicit foundational failure reason, if any (#1913).

        The producer's machine-readable ``extraction_status`` is authoritative.
        Empty arguments are not interpreted here: ``ok`` and the explicit valid
        terminal ``non_argumentative`` remain successful outputs (#1909).
        """
        if capability != "fact_extraction" or not isinstance(output, dict):
            return None
        status = output.get("extraction_status")
        if isinstance(status, str) and status.startswith("failed:"):
            return status
        return None

    @staticmethod
    def _foundational_classification(output: Any, capability: str) -> Optional[str]:
        """Return the valid terminal non-argumentative classification, if any (#1909).

        Tri-state, never ``bool(arguments)``: an explicit producer status
        (``non_argumentative``) is honored as-is; otherwise a SUCCESSFUL
        extraction (``ok``) that found zero arguments is the classification
        the producer left implicit — factual material without argumentative
        content is a valid terminal outcome, not a model failure (#1894).
        A ``failed:`` status never reaches here (handled above as a failure).
        """
        if capability != "fact_extraction" or not isinstance(output, dict):
            return None
        status = output.get("extraction_status")
        if status == "non_argumentative":
            return "non_argumentative"
        if status == "ok":
            argument_count = output.get("argument_count")
            if argument_count is None:
                arguments = output.get("arguments")
                argument_count = len(arguments) if isinstance(arguments, list) else 0
            if argument_count == 0:
                return "non_argumentative"
        return None

    @staticmethod
    def _terminal_verdict(output: Any) -> bool:
        """True when a COMPLETED phase carries a semantic stop (#2095).

        The AI Shield's `blocked` verdict must stop its descendants: they would
        otherwise consume an input the shield refused. `optional=True` on the
        shield phase means "no provider → skip gracefully" — that path returns
        SKIPPED and never reaches here — and a fail-open layer error yields
        `blocked=False`, so a missing provider is never confused with a
        negative verdict.

        Keyed on the `blocked` key rather than on the capability name: measured
        2026-09-14, this key has exactly ONE producer FUNCTION in the tree
        (`invoke_callables._invoke_ai_shield`, 4 return sites), so a capability
        list here would be a second declaration of the same fact — and two
        declarations drift.
        """
        return isinstance(output, dict) and output.get("blocked") is True

    async def _invoke_with_retry(
        self,
        phase: WorkflowPhase,
        provider: Any,
        phase_input: Any,
        ctx: Dict[str, Any],
    ) -> Tuple[Any, int]:
        """Invoke a provider with optional timeout and retry/backoff.

        Anti-theater #1019: retry ONLY on transient/retryable exceptions
        listed in ``phase.retry_config.retryable_exceptions``. Any other
        exception (TypeError, ValueError, programming error) bubbles up
        immediately — no silent retry mask.

        Returns:
            (output, attempts_used). The number of attempts is forwarded
            to ``PhaseResult.attempts`` for honest observability.
        """
        retry_cfg = phase.retry_config
        max_attempts = retry_cfg.max_attempts if retry_cfg is not None else 1
        last_exc: Optional[BaseException] = None
        # #2928 — per-phase context overlay (WorkflowPhase.parameters): merged
        # as a COPY for this phase's invokes only. The shared ctx is never
        # mutated, so a selector one phase turns on stays scoped to it.
        invoke_ctx: Dict[str, Any] = (
            {**ctx, **phase.parameters} if phase.parameters else ctx
        )

        for attempt in range(1, max_attempts + 1):
            # #3435 — publier le budget AUTOUR de l'invocation : le transport
            # LLM (``network_utils.PhaseBudgetTransport``) borne alors chaque
            # tentative pour qu'un rejeu tienne dans le budget (mesuré :
            # 90 s/appel × rejeu ≥ 182 s > 180 s de budget — voir le bloc
            # #3435 dans network_utils). Reset dans ``finally`` : un budget
            # périmé ne doit pas borner la phase SUIVANTE.
            observer: Optional[Dict[str, Any]] = None
            budget_token = None
            observer_token = None
            try:
                if phase.timeout_seconds:
                    observer = {"attempts": 0}
                    budget_token = phase_attempt_budget.set(
                        scaled(float(phase.timeout_seconds))
                    )
                    observer_token = phase_transport_observer.set(observer)
                    output = await asyncio.wait_for(
                        provider.invoke(phase_input, invoke_ctx),
                        timeout=scaled(phase.timeout_seconds),
                    )
                else:
                    output = await provider.invoke(phase_input, invoke_ctx)
                return output, attempt
            except BaseException as exc:  # noqa: BLE001 — see below
                last_exc = exc
                # #3435 — quand c'est le BUDGET de phase qui a tiré (pas le
                # délai du client), coller sur l'exception ce que le
                # transport a observé : nombre de tentatives et délai par
                # tentative composé — le message d'échec nommera sa cause au
                # lieu d'un TimeoutError nu. L'observateur est un dict
                # partagé par référence : l'exécuteur lit SES ÉCRITURES même
                # après l'annulation (le contexte d'une tâche annulée ne se
                # propage pas, la référence objet si).
                if isinstance(exc, asyncio.TimeoutError) and observer is not None:
                    setattr(exc, "llm_attempts", int(observer.get("attempts", 0)))
                    if observer.get("attempt_deadline") is not None:
                        setattr(exc, "attempt_deadline", observer["attempt_deadline"])
                # Anti-theater: only retry transient exceptions.
                if retry_cfg is None:
                    raise
                if not isinstance(exc, retry_cfg.retryable_exceptions):
                    raise
                # Non-retryable: if this is the LAST attempt, raise.
                if attempt >= max_attempts:
                    logger.warning(
                        f"Phase '{phase.name}' exhausted {max_attempts} "
                        f"retry attempts on {type(exc).__name__}: {exc}"
                    )
                    raise
                # Otherwise sleep with exponential backoff and retry.
                delay = min(
                    retry_cfg.initial_delay_seconds
                    * (retry_cfg.backoff_factor ** (attempt - 1)),
                    retry_cfg.max_delay_seconds,
                )
                logger.info(
                    f"Phase '{phase.name}' attempt {attempt}/{max_attempts} "
                    f"failed with {type(exc).__name__} — retrying in {delay:.2f}s"
                )
                await asyncio.sleep(delay)
            finally:
                # #3435 — toujours reprendre les tokens : un budget publié
                # ne survit pas à SA tentative (le sleep de backoff entre
                # deux tentatives d'exécuteur n'est pas non plus sous budget).
                if budget_token is not None:
                    phase_attempt_budget.reset(budget_token)
                if observer_token is not None:
                    phase_transport_observer.reset(observer_token)

        # Unreachable — the loop either returns or raises on the last attempt.
        assert last_exc is not None
        raise last_exc

    async def _execute_phase(
        self,
        phase: WorkflowPhase,
        phase_name: str,
        input_data: Any,
        ctx: Dict[str, Any],
    ) -> Tuple[str, PhaseResult, Any]:
        """Execute a single workflow phase, returning (name, result, output)."""
        start = time.time()

        # Condition check
        if phase.condition is not None:
            try:
                if not phase.condition(ctx):
                    return (
                        phase_name,
                        PhaseResult(
                            phase_name=phase_name,
                            status=PhaseStatus.SKIPPED,
                            capability=phase.capability,
                            error="Condition not met",
                        ),
                        None,
                    )
            except Exception as cond_err:
                logger.warning(
                    f"Condition eval failed for '{phase_name}': "
                    f"{cond_err} — proceeding anyway"
                )

        # Resolve capability
        try:
            providers = self._registry.find_for_capability(phase.capability)
        except Exception as resolve_err:
            duration = time.time() - start
            return (
                phase_name,
                PhaseResult(
                    phase_name=phase_name,
                    status=PhaseStatus.FAILED,
                    capability=phase.capability,
                    error=f"Capability resolution error: {resolve_err}",
                    duration_seconds=duration,
                    terminal=phase.capability == "fact_extraction",
                ),
                None,
            )

        if not providers:
            if phase.optional:
                return (
                    phase_name,
                    PhaseResult(
                        phase_name=phase_name,
                        status=PhaseStatus.SKIPPED,
                        capability=phase.capability,
                        error="No provider available (optional phase)",
                    ),
                    None,
                )
            return (
                phase_name,
                PhaseResult(
                    phase_name=phase_name,
                    status=PhaseStatus.FAILED,
                    capability=phase.capability,
                    error=f"No provider for required capability '{phase.capability}'",
                    terminal=phase.capability == "fact_extraction",
                ),
                None,
            )

        # A phase runs through provider.invoke. When a capability is served
        # by both an agent-side SK plugin (no invoke) and a pipeline service,
        # the set-ordered providers list surfaces either one first — hash
        # order varies per process (measured 2026-09-18: 1 of 4 processes
        # picked the no-invoke plugin, #2296) — and the phase completed with
        # a None output. Prefer the runnable provider.
        provider = next((p for p in providers if p.invoke is not None), providers[0])
        try:
            phase_input = input_data
            if phase.input_transform is not None:
                try:
                    phase_input = phase.input_transform(input_data, ctx)
                except Exception as tf_err:
                    logger.warning(
                        f"Input transform failed for '{phase_name}': "
                        f"{tf_err} — using original input"
                    )
                    phase_input = input_data

            output = None
            attempts = 1
            if provider.invoke is not None:
                # #2849 — every LLM call the provider makes during this phase
                # is attributed to it in the per-run usage accounting (a call
                # outside any phase lands under "(unattributed)", never
                # silently dropped). A context variable, so concurrent phases
                # each carry their own name into their awaited calls.
                from argumentation_analysis.services.llm_cache import (
                    llm_usage_phase,
                )

                with llm_usage_phase(phase_name):
                    if phase.loop_config is not None:
                        output = await self._execute_loop(
                            phase,
                            provider,
                            phase_input,
                            ctx,
                            phase.loop_config,
                        )
                    else:
                        output, attempts = await self._invoke_with_retry(
                            phase, provider, phase_input, ctx
                        )
            else:
                logger.warning(
                    f"Phase '{phase_name}': component '{provider.name}' "
                    f"has no invoke callable, output will be None"
                )
                duration = time.time() - start
                # #2313: a capability whose registered providers carry no
                # invoke is a WIRING defect, not a measurement — providers
                # exist, none is runnable. Before, the phase fell through to
                # COMPLETED with a None output (the #2296 shape: 17 completed
                # / 0 degraded while belief_sets stayed 0 — every degraded==0
                # gate read a success where there was a hole). Same status
                # vocabulary as the retry-exhausted path: FAILED with the
                # degraded flag set for optional phases (loud, non-fatal),
                # unset for required ones. Distinct from SKIPPED (no provider
                # registered at all) and from COMPLETED (a real invoke ran,
                # whatever the output).
                return (
                    phase_name,
                    PhaseResult(
                        phase_name=phase_name,
                        status=PhaseStatus.FAILED,
                        capability=phase.capability,
                        component_used=provider.name,
                        error=(
                            f"No invoke-capable provider for capability "
                            f"'{phase.capability}' (component '{provider.name}' "
                            f"has no invoke callable)"
                        ),
                        duration_seconds=duration,
                        degraded=phase.optional,
                        terminal=phase.capability == "fact_extraction",
                    ),
                    None,
                )

            duration = time.time() - start
            foundational_error = self._foundational_failure(output, phase.capability)
            if foundational_error is not None:
                return (
                    phase_name,
                    PhaseResult(
                        phase_name=phase_name,
                        status=PhaseStatus.FAILED,
                        capability=phase.capability,
                        component_used=provider.name,
                        output=output,
                        error=foundational_error,
                        duration_seconds=duration,
                        attempts=attempts,
                        terminal=True,
                    ),
                    output,
                )
            # #1909: a successful extraction that classified the document as
            # non-argumentative (explicit status or the implicit zero-argument
            # shape) is a NAMED terminal success — status stays COMPLETED, the
            # classification is written into the output so every consumer
            # (_analysis_outcome, state writers, batch summaries) reads one
            # authoritative value.
            if (
                self._foundational_classification(output, phase.capability)
                == "non_argumentative"
            ):
                if isinstance(output, dict):
                    output = {**output, "extraction_status": "non_argumentative"}
                return (
                    phase_name,
                    PhaseResult(
                        phase_name=phase_name,
                        status=PhaseStatus.COMPLETED,
                        capability=phase.capability,
                        component_used=provider.name,
                        output=output,
                        duration_seconds=duration,
                        attempts=attempts,
                        terminal=True,
                    ),
                    output,
                )
            # #4419/#4420 — a callable that did not do its work says so in
            # its output (``{"status": "skipped: <cause>", "reason": ...}``,
            # the vocabulary the semantic lens, the local model and the
            # corpus reader already use). The phase takes that status: it is
            # SKIPPED, with the cause in ``error``. Before, the phase was
            # recorded COMPLETED over an output that said it had not run —
            # the visit of row 409 read « completed » on a debate that held
            # none and on a lens that refused every embedding.
            declared = self._self_declared_status(output)
            if declared is not None:
                declared_status, declared_cause = declared
                return (
                    phase_name,
                    PhaseResult(
                        phase_name=phase_name,
                        status=declared_status,
                        capability=phase.capability,
                        component_used=provider.name,
                        output=output,
                        error=declared_cause,
                        duration_seconds=duration,
                        attempts=attempts,
                    ),
                    output,
                )
            return (
                phase_name,
                PhaseResult(
                    phase_name=phase_name,
                    status=PhaseStatus.COMPLETED,
                    capability=phase.capability,
                    component_used=provider.name,
                    output=output,
                    duration_seconds=duration,
                    attempts=attempts,
                    # #2095: a shield `blocked` verdict is a semantic stop, not
                    # an ordinary success — descendants must not run.
                    terminal=self._terminal_verdict(output),
                ),
                output,
            )

        except Exception as e:
            duration = time.time() - start
            # Anti-theater #1019: a phase that exhausted retry and still
            # failed is DEGRADED only if `optional=True`. Status stays
            # FAILED so downstream consumers must surface it loudly.
            # ``attempts`` reports the count actually consumed: 1 for
            # non-retryable errors (no retry attempted), retry_cfg.max_attempts
            # for retry-exhausted transient failures.
            retry_cfg = phase.retry_config
            if retry_cfg is None or not isinstance(e, retry_cfg.retryable_exceptions):
                attempts_used = 1
            else:
                attempts_used = retry_cfg.max_attempts
            # #1608 — an error must not be empty. ``str(asyncio.TimeoutError())``
            # is ``""`` (and other bare exceptions can be too), which left the
            # error registry with ``{"message": "", "timestamp": null}`` — an
            # error that records nothing. ``_build_phase_error_message`` surfaces
            # the exception type, the phase, and (for timeouts) the budget that
            # was exceeded, so the failure is attributable rather than silent.
            error_msg = self._build_phase_error_message(
                e,
                phase_name,
                phase.timeout_seconds and scaled(phase.timeout_seconds),
            )
            return (
                phase_name,
                PhaseResult(
                    phase_name=phase_name,
                    status=PhaseStatus.FAILED,
                    capability=phase.capability,
                    component_used=provider.name,
                    error=error_msg,
                    duration_seconds=duration,
                    degraded=phase.optional,
                    attempts=attempts_used,
                    terminal=phase.capability == "fact_extraction",
                    # #3658 item 42 — the failure sense, typed: the state's
                    # first-reading record names a budget cut as such instead
                    # of keeping its ``no_llm`` default.
                    error_kind=(
                        "timeout"
                        if isinstance(e, asyncio.TimeoutError)
                        else "exception"
                    ),
                ),
                None,
            )

    def _compute_workflow_degraded(
        self,
        results: Dict[str, PhaseResult],
        state: Any,
    ) -> Tuple[bool, List[str], List[str]]:
        """Compute the workflow-level ``degraded`` flag (#1608).

        Reconciles two independent degradation sources so the flag stops being
        invariant across distinct analysis states (it stayed ``False`` on
        corpus A/B/C in the #1608 measure):

        * phase-level — optional slots that exhausted retry and stayed FAILED
          (``PhaseResult.degraded``, set in :meth:`_execute_phase`);
        * self-declared — a phase that COMPLETED but whose output dict
          carries ``degraded: True`` (#2971: ``modal_solver`` with
          ``valid=None``, ``neural_detect``…) — the old rollup counted only
          FAILED optional slots, so a run whose phases honestly reported
          their own degeneracy still rendered a healthy network at run
          level;
        * structured-arg — translators that raised mid-phase while the phase
          still COMPLETED (the handler ran on auto-shaped input), recorded in
          ``state.structured_arg_status`` with ``degraded=True``.

        Anti-pendule: ``no_genuine_relations`` is an analytical RESULT and
        carries ``degraded=False``, so a corpus genuinely lacking joint attacks
        is NOT marked degraded here — only ``translator_failed`` /
        ``translator_unconfigured`` / the legacy ``absent_no_translator`` flip
        the flag. This is an honest OR over the registries, never a composite
        that averages them.

        Returns ``(degraded, degraded_phases, structured_degraded_caps)``.
        """
        degraded_phases = sorted(
            name
            for name, r in results.items()
            if r.degraded
            or (
                r.status == PhaseStatus.COMPLETED
                and isinstance(r.output, dict)
                and r.output.get("degraded") is True
            )
        )
        degraded = len(degraded_phases) > 0
        structured_degraded_caps: List[str] = []
        if state is not None:
            sas = getattr(state, "structured_arg_status", None) or {}
            for cap, info in sas.items():
                if isinstance(info, dict) and info.get("degraded") is True:
                    structured_degraded_caps.append(cap)
            structured_degraded_caps.sort()
            if structured_degraded_caps:
                degraded = True
        return degraded, degraded_phases, structured_degraded_caps

    @staticmethod
    def _build_phase_error_message(
        exc: BaseException,
        phase_name: str,
        timeout_seconds: Optional[float],
    ) -> str:
        """Build a non-empty, descriptive phase-error message (#1608).

        ``str(asyncio.TimeoutError())`` is ``""`` (and other bare exceptions can
        be too), which left the error registry with ``{"message": "", ...}`` —
        an error that records nothing. Surface the exception type, the phase,
        and (for timeouts) the budget that was exceeded, so the failure is
        attributable rather than silent.

        #3435: when the budget fired on a phase that publishes its budget,
        ``_invoke_with_retry`` annotates the exception with what the
        transport observed — the attempt count and the composed per-attempt
        deadline — so the message names its cause (« budget exhausted after
        N attempts ») instead of a bare timeout.
        """
        msg = str(exc)
        if msg:
            return msg
        if isinstance(exc, asyncio.TimeoutError) and timeout_seconds:
            base = (
                f"{type(exc).__name__}: phase '{phase_name}' exceeded its "
                f"{timeout_seconds}s budget"
            )
            llm_attempts = getattr(exc, "llm_attempts", None)
            deadline = getattr(exc, "attempt_deadline", None)
            if isinstance(llm_attempts, int) and llm_attempts > 0:
                base += f" after {llm_attempts} transport attempt(s)"
                if isinstance(deadline, (int, float)):
                    base += (
                        f", each clamped to {deadline:g}s so a retry fits " "(#3435)"
                    )
            return base
        return type(exc).__name__ or "UnknownError"

    @staticmethod
    def _self_declared_status(output: Any) -> Optional[Tuple[PhaseStatus, str]]:
        """#4419/#4420 — the status a callable declared in its own output.

        ``{"status": "skipped: <cause>", "reason": "<sentence>"}`` is read as
        :attr:`PhaseStatus.SKIPPED` with the reason (the raw status when no
        reason is given) as the cause. Anything else — ``"ran"``, ``"degraded"``,
        no status at all — leaves the phase COMPLETED, as before: the
        degradation rollup (#2971) already reads ``degraded: True`` there.
        """
        if not isinstance(output, dict):
            return None
        raw = output.get("status")
        if not isinstance(raw, str):
            return None
        head = raw.strip().lower()
        if head == "skipped" or head.startswith("skipped:"):
            cause = output.get("reason")
            return (PhaseStatus.SKIPPED, str(cause) if cause else raw)
        return None

    @staticmethod
    def _checkpoint(
        checkpoint_callback: Optional[Callable[..., None]],
        results: Dict[str, PhaseResult],
        ctx: Dict[str, Any],
    ) -> None:
        if checkpoint_callback is not None:
            try:
                checkpoint_callback(results, ctx)
            except Exception as cb_err:
                logger.warning("Checkpoint callback failed: %s", cb_err)

    def _store_phase_result(
        self,
        phase_name: str,
        result: PhaseResult,
        output: Any,
        results: Dict[str, PhaseResult],
        ctx: Dict[str, Any],
        state: Any,
        state_writers: Optional[Dict[str, Any]],
    ) -> None:
        """Store a phase result in results dict, context, and state."""
        results[phase_name] = result

        # #4419/#4420 — a phase that declared it did not run (SKIPPED with an
        # output, the executor's reading of `_self_declared_status`) still
        # hands its output to the context and to its state writer: the
        # semantic lens that refused every embedding still carries what its
        # corpus reader found, and the phases after it still read what was
        # produced. A SKIPPED phase without output (no provider registered —
        # the executor's own skip) is unchanged: nothing to store.
        declared_skip = (
            result.status == PhaseStatus.SKIPPED and output is not None
        )
        if result.status == PhaseStatus.COMPLETED or declared_skip:
            ctx[f"phase_{phase_name}_result"] = result
            ctx[f"phase_{phase_name}_output"] = output

            if (
                state is not None
                and state_writers
                and result.capability in state_writers
            ):
                try:
                    state_writers[result.capability](output, state, ctx)
                except Exception as sw_err:
                    logger.warning(
                        f"State writer for '{result.capability}' failed: {sw_err}"
                    )
            elif (
                state is not None
                and state_writers
                and result.status == PhaseStatus.COMPLETED
            ):
                # #4237 — the phase completed and NO writer is keyed on its
                # capability: the result stays in the context and never
                # reaches the state the acts read. Measured on the bridge's
                # fallacy phase (d6 of #3378): 795 s of 2 198 s, 85 % of the
                # prompt tokens, "17 sophismes détectés" in the trace — and an
                # empty axis in the report, with no line anywhere saying why.
                # The caller asked for state writes (it passed a writer
                # table), so the drop is said here: once per phase, named,
                # and carried in the context the checkpoint callback receives.
                logger.warning(
                    f"Phase '{phase_name}' completed with no state writer for "
                    f"capability '{result.capability}': its result was NOT "
                    f"written to the state"
                )
                ctx.setdefault("phases_without_state_writer", []).append(
                    {"phase": phase_name, "capability": result.capability}
                )

            if result.status == PhaseStatus.COMPLETED:
                logger.info(
                    f"Phase '{phase_name}' completed "
                    f"using '{result.component_used}' ({result.duration_seconds:.2f}s)"
                )
            else:
                logger.info(f"Phase '{phase_name}' skipped — {result.error}")
        elif result.status == PhaseStatus.SKIPPED:
            logger.info(f"Phase '{phase_name}' skipped — {result.error}")
        elif result.status == PhaseStatus.FAILED:
            logger.error(f"Phase '{phase_name}' FAILED — " f"{result.error}")
            if state is not None and hasattr(state, "log_error"):
                try:
                    state.log_error(phase_name, str(result.error))
                except Exception:
                    pass
            # #3087 — an absence-ledger axis that died at executor level
            # (timeout, exception, unwired invoke) must reach the ledger
            # here: state writers run only on COMPLETED, so this failure
            # sink is the ONE father. Without it the axis vanishes from
            # Act III's absence list — the report said 2 lost angles when
            # 3 were, three paid passes in a row.
            if state is not None:
                _record_phase_failed_status(
                    state,
                    result.capability,
                    str(result.error or ""),
                    error_kind=result.error_kind,
                )

    async def _execute_loop(
        self,
        phase: WorkflowPhase,
        provider: Any,
        phase_input: Any,
        ctx: Dict[str, Any],
        loop_config: LoopConfig,
    ) -> Any:
        """Execute a phase iteratively until convergence or max_iterations."""
        import asyncio

        prev_output = None
        final_output = None
        # #2928 — per-phase context overlay, same rule as _invoke_with_retry:
        # the provider's invokes read the merged COPY; the iteration writes
        # below stay on the SHARED ctx (later phases read them).
        invoke_ctx: Dict[str, Any] = (
            {**ctx, **phase.parameters} if phase.parameters else ctx
        )

        for iteration in range(loop_config.max_iterations):
            # #3435 — même publication que _invoke_with_retry : le budget est
            # PAR ITÉRATION ici (chaque itération a son wait_for), donc les
            # tokens vivent et meurent avec elle.
            budget_token = None
            observer_token = None
            try:
                if phase.timeout_seconds:
                    budget_token = phase_attempt_budget.set(
                        scaled(float(phase.timeout_seconds))
                    )
                    observer_token = phase_transport_observer.set({"attempts": 0})
                    output = await asyncio.wait_for(
                        provider.invoke(phase_input, invoke_ctx),
                        timeout=scaled(phase.timeout_seconds),
                    )
                else:
                    output = await provider.invoke(phase_input, invoke_ctx)
            finally:
                if budget_token is not None:
                    phase_attempt_budget.reset(budget_token)
                if observer_token is not None:
                    phase_transport_observer.reset(observer_token)

            # Store iteration result in context
            ctx[f"phase_{phase.name}_output"] = output
            ctx[f"phase_{phase.name}_iteration"] = iteration

            # Check convergence
            if loop_config.convergence_fn and prev_output is not None:
                try:
                    if loop_config.convergence_fn(prev_output, output):
                        logger.info(
                            f"Phase '{phase.name}' converged at "
                            f"iteration {iteration}"
                        )
                        final_output = output
                        break
                except Exception as conv_err:
                    logger.warning(
                        f"Convergence check failed for '{phase.name}': "
                        f"{conv_err} — continuing"
                    )

            prev_output = output
            final_output = output

        return final_output
