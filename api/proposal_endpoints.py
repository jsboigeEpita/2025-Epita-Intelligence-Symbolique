"""REST endpoints for citizen proposals, voting, deliberation, and capabilities.

Routes:
    POST /api/propose           — Submit a citizen proposal
    GET  /api/proposals         — List proposals (with optional status filter)
    GET  /api/proposals/{id}    — Get proposal detail + analysis results
    POST /api/proposals/{id}/vote — Vote on a proposal
    POST /api/deliberate        — Launch a deliberation workflow
    GET  /api/deliberate/{id}/status — Check deliberation status
    GET  /api/capabilities      — List available registry capabilities
    POST /api/workflow/custom   — Run a custom workflow on text
    POST /api/report/runs      — Start a report run; answers at once with its identifier
    GET  /api/report/runs/{id} — Read the state of a report run (phases, report, or the reason)
    POST /api/debate/runs      — Start a debate run; answers at once with its identifier
    GET  /api/debate/runs/{id} — Read the state of a debate run (phases, exchanges, or the reason)
    GET  /api/spectacular/runs/{id} — Read what a report run wrote, section by section (#4347)
"""

import asyncio
import logging
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query

from .auth import require_billed_request

from .proposal_models import (
    CapabilitiesResponse,
    CapabilityInfo,
    CustomWorkflowRequest,
    DEBATE_WORKFLOW,
    DebateRunRequest,
    DebateRunState,
    DeliberationRequest,
    DeliberationStatusResponse,
    Proposal,
    ProposalCreate,
    ProposalStatus,
    ReportPayload,
    ReportRunAccepted,
    ReportRunRequest,
    ReportRunState,
    SpectacularRunState,
    VoteCreate,
    VoteResponse,
    WorkflowResult,
)
from .proposal_service import (
    ProposalStore,
    dispatch_workflow,
    get_proposal_store,
    get_report_run_store,
    report_payload,
    run_deliberation_workflow,
    run_debate_run,
    run_report_run,
    sanitize_workflow_result,
)

logger = logging.getLogger(__name__)

proposal_router = APIRouter(tags=["Proposals & Deliberation"])


# ──── Proposals ────


@proposal_router.post(
    "/propose",
    response_model=Proposal,
    status_code=201,
    openapi_extra={"x-cost-class": "local"},
)
async def submit_proposal(data: ProposalCreate):
    """Submit a new citizen proposal for analysis and deliberation."""
    store = get_proposal_store()
    proposal = store.create_proposal(data)
    return proposal


@proposal_router.get("/proposals", response_model=List[Proposal])
async def list_proposals(
    status: Optional[ProposalStatus] = Query(None, description="Filter by status"),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
):
    """List proposals, optionally filtered by status."""
    store = get_proposal_store()
    return store.list_proposals(status=status, limit=limit, offset=offset)


@proposal_router.get("/proposals/{proposal_id}", response_model=Proposal)
async def get_proposal(proposal_id: str):
    """Get a single proposal by ID, including analysis results."""
    store = get_proposal_store()
    proposal = store.get_proposal(proposal_id)
    if not proposal:
        raise HTTPException(status_code=404, detail="Proposal not found")
    return proposal


# ──── Voting ────


@proposal_router.post(
    "/proposals/{proposal_id}/vote",
    response_model=VoteResponse,
    status_code=201,
    openapi_extra={"x-cost-class": "local"},
)
async def vote_on_proposal(proposal_id: str, vote: VoteCreate):
    """Cast a vote on a proposal (one vote per voter)."""
    store = get_proposal_store()
    proposal = store.get_proposal(proposal_id)
    if not proposal:
        raise HTTPException(status_code=404, detail="Proposal not found")

    result = store.add_vote(proposal_id, vote)
    if result is None:
        raise HTTPException(
            status_code=409, detail="Voter has already voted on this proposal"
        )
    return result


# ──── Deliberation ────


@proposal_router.post(
    "/deliberate",
    response_model=DeliberationStatusResponse,
    status_code=202,
    dependencies=[Depends(require_billed_request)],
)
async def start_deliberation(
    request: DeliberationRequest, background_tasks: BackgroundTasks
):
    """Launch a deliberation workflow on a proposal (runs in background)."""
    store = get_proposal_store()
    proposal = store.get_proposal(request.proposal_id)
    if not proposal:
        raise HTTPException(status_code=404, detail="Proposal not found")

    delib = store.create_deliberation(request.proposal_id, request.workflow)

    # Run workflow asynchronously
    background_tasks.add_task(
        run_deliberation_workflow,
        store,
        delib.id,
        proposal.text,
        request.workflow,
        request.options,
    )

    return delib


@proposal_router.get(
    "/deliberate/{delib_id}/status", response_model=DeliberationStatusResponse
)
async def get_deliberation_status(delib_id: str):
    """Check the status of a running or completed deliberation."""
    store = get_proposal_store()
    delib = store.get_deliberation(delib_id)
    if not delib:
        raise HTTPException(status_code=404, detail="Deliberation not found")
    return delib


# ──── Capabilities ────


@proposal_router.get("/capabilities", response_model=CapabilitiesResponse)
async def list_capabilities():
    """List available capabilities from the registry."""
    # #2743: list the registry the served pipeline runs on. run_unified_analysis
    # builds it through unified_pipeline.setup_registry when given none; an
    # empty CapabilityRegistry() advertised nothing, and a failure to build it
    # must surface as an error, not as an empty success.
    from argumentation_analysis.core.capability_registry import ComponentType
    from argumentation_analysis.orchestration import unified_pipeline

    registry = unified_pipeline.setup_registry()

    def _listed(component_type: ComponentType) -> List[CapabilityInfo]:
        return [
            CapabilityInfo(
                name=reg.name,
                type=component_type.value,
                capabilities=list(reg.capabilities),
            )
            for reg in registry.get_all_registrations(component_type)
        ]

    workflows = [
        "light",
        "standard",
        "full",
        "auto",
        "democratech",
        "debate_tournament",
        "fact_check",
    ]

    return CapabilitiesResponse(
        agents=_listed(ComponentType.AGENT),
        plugins=_listed(ComponentType.PLUGIN),
        services=_listed(ComponentType.SERVICE),
        workflows=workflows,
    )


# ──── Custom Workflow ────


@proposal_router.post(
    "/workflow/custom",
    response_model=WorkflowResult,
    dependencies=[Depends(require_billed_request)],
)
async def run_custom_workflow(request: CustomWorkflowRequest):
    """Run a custom analysis workflow on arbitrary text.

    Dispatches to the correct orchestrator based on orchestration_mode:
    - pipeline (default): run_unified_analysis (sequential DAG)
    - conversational: run_conversational_analysis (multi-agent dialogue)
    - hierarchical: run_hierarchical_analysis (strategic planning → Lego)
    - sherlock_modern: SherlockModernOrchestrator (investigation)

    Selector context forwarding per mode (#920):
    - pipeline: all selectors consumed (fallacy_tier, shield_preset,
      vote_method, consensus_threshold)
    - hierarchical: all selectors consumed via WorkflowExecutor
    - conversational: only fallacy_tier consumed (via parent harness
      on texts >5000 chars); shield/vote/consensus forwarded but N/A
    - sherlock_modern: all selectors N/A (investigation ≠ rhetoric)

    The readable report (#4265): ``render_report`` asks for the three-act
    report, off by default because the acts and the argument map cost model
    calls. The request model refuses the option by name on the modes whose
    engine writes no report, so nothing runs on a request that cannot be
    honoured.
    """
    try:
        result = await dispatch_workflow(request)

        # Coerce to a JSON-safe dict: pipeline/orchestrator results carry the
        # live unified_state object + PhaseResult dataclasses, which break
        # FastAPI response serialization (500, empty body). The genuine
        # analysis payload survives; unified_state is dropped (BO-2 #1472).
        return WorkflowResult(
            workflow=request.workflow,
            status="completed",
            results=sanitize_workflow_result(result),
            # #4265 — the report, or the named reason it is absent. Absent
            # entirely when the request asked for none.
            report=(
                report_payload(result, request.orchestration_mode)
                if request.render_report
                else None
            ),
        )
    except Exception as e:
        logger.error(f"Custom workflow failed: {e}")
        # #4265 — a run that was asked for its report and failed says why
        # there is none, by type: the exception may quote the text.
        failed_report = (
            ReportPayload(
                status="not_written", cause=f"the run failed ({type(e).__name__})"
            )
            if request.render_report
            else None
        )
        return WorkflowResult(
            workflow=request.workflow,
            status="failed",
            error=str(e),
            report=failed_report,
        )


# ──── Report runs (#4319) ────


@proposal_router.post(
    "/report/runs",
    response_model=ReportRunAccepted,
    status_code=202,
    dependencies=[Depends(require_billed_request)],
)
async def start_report_run(
    request: ReportRunRequest, background_tasks: BackgroundTasks
) -> ReportRunAccepted:
    """#4319 — ask for the readable report; the answer is the run's identifier.

    The run goes on in the background, and the request does not wait for it:
    the page holds no connection open for an hour. What the run does is read at
    ``GET /report/runs/{run_id}`` — the phases done out of the total, then the
    report or the named reason there is none — and its progress is emitted on
    the channel named in the answer (``/ws/analysis/{run_id}``).

    The result stays readable for ``retention_seconds`` after the run ends. A
    reload or a dropped connection costs the reader nothing: the identifier is
    all that is needed to find the report again.
    """
    store = get_report_run_store()
    run = store.create(request)
    background_tasks.add_task(run_report_run, store, run.run_id, request)
    return run


@proposal_router.get("/report/runs/{run_id}", response_model=ReportRunState)
async def get_report_run_state(run_id: str) -> ReportRunState:
    """#4319 — the state of a report run: its progress, then its report.

    ``404`` for a run this process never opened, and for one whose stated time
    has passed: the two are the same to the reader, and the second is said.
    """
    state = get_report_run_store().state(run_id)
    if state is None:
        raise HTTPException(
            status_code=404,
            detail=(
                "Report run not found, or no longer readable: its stated time "
                "after the end has passed"
            ),
        )
    return state


# ──── Debate runs (#4339) ────


@proposal_router.post(
    "/debate/runs",
    response_model=ReportRunAccepted,
    status_code=202,
    dependencies=[Depends(require_billed_request)],
)
async def start_debate_run(
    request: DebateRunRequest, background_tasks: BackgroundTasks
) -> ReportRunAccepted:
    """#4339 — ask for the debate; the answer is the run's identifier.

    The run is a run of the page's own workflow, on the pipeline, and asks for
    no report: the page draws the exchanges, not the three acts. Like a report
    run, it goes on in the background and the request does not wait for it;
    what it wrote is read at ``GET /debate/runs/{run_id}``, and its progress is
    emitted on the channel named in the answer. The same store holds both
    kinds, under the same rule: the text in memory only, a stated time after
    the end, then 404.
    """
    store = get_report_run_store()
    # The run's own request: the page's workflow, on the pipeline, and no
    # report (the page draws the exchanges). The model's defaults carry the
    # rest — the selectors, and the orchestration mode.
    workflow_request = CustomWorkflowRequest.model_validate(
        {"text": request.text, "workflow": DEBATE_WORKFLOW}
    )
    run = store.create(workflow_request, kind="debate")
    background_tasks.add_task(run_debate_run, store, run.run_id, workflow_request)
    return run


@proposal_router.get("/debate/runs/{run_id}", response_model=DebateRunState)
async def get_debate_run_state(run_id: str) -> DebateRunState:
    """#4339 — the state of a debate run: its progress, then its exchanges.

    ``404`` for a run this process never opened, for one whose stated time has
    passed, and for a report run: the three are the same to this route.
    """
    state = get_report_run_store().debate_state(run_id)
    if state is None:
        raise HTTPException(
            status_code=404,
            detail=(
                "Debate run not found, or no longer readable: its stated time "
                "after the end has passed"
            ),
        )
    return state


# ──── Spectacular runs (#4347) ────


@proposal_router.get("/spectacular/runs/{run_id}", response_model=SpectacularRunState)
async def get_spectacular_run_state(run_id: str) -> SpectacularRunState:
    """#4347 — what the « Spectacular » tab draws: the run the visitor asked
    for, section by section.

    The tab draws the run the analysis page already started (#4319): the same
    identifier, the same store, the same stated reading time. **No second run
    and no new paid call** — this route reads what that run wrote.

    What leaves is the **closed list** of the fields, written in the response
    model: the text the run was given does not come back, and no internal
    identifier does either. A section the run left empty says which cause
    applies — the phase did not run, it failed with its cause, or it ran and
    found nothing — never a zero in place of an absence.

    ``404`` for a run this process never opened, for one whose stated time
    has passed, and for a debate run: the three are the same to this route.
    """
    state = get_report_run_store().spectacular_run_state(run_id)
    if state is None:
        raise HTTPException(
            status_code=404,
            detail=(
                "Spectacular run not found, or no longer readable: its stated "
                "time after the end has passed"
            ),
        )
    return state
