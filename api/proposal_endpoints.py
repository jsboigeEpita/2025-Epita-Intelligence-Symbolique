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
    DeliberationRequest,
    DeliberationStatusResponse,
    Proposal,
    ProposalCreate,
    ProposalStatus,
    ReportPayload,
    VoteCreate,
    VoteResponse,
    WorkflowResult,
)
from .proposal_service import (
    ProposalStore,
    get_proposal_store,
    report_payload,
    run_deliberation_workflow,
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
        # Build context from parametric selectors (#903, #910)
        context: Dict[str, Any] = {}
        context["fallacy_tier"] = request.fallacy_tier
        if request.shield_preset != "off":
            context["shield_config"] = {"preset": request.shield_preset}
        if request.vote_method != "copeland":
            context["vote_method"] = request.vote_method
        if request.consensus_threshold != 0.7:
            context["consensus_threshold"] = request.consensus_threshold

        # Dispatch by orchestration mode (#917), forward context to all (#920)
        if request.orchestration_mode == "conversational":
            from argumentation_analysis.orchestration.conversational_orchestrator import (
                run_conversational_analysis,
            )

            result = await run_conversational_analysis(
                text=request.text,
                selector_context=context or None,
                # #4265 — the report is asked for; the engine renders it.
                render_restitution=request.render_report,
            )
        elif request.orchestration_mode == "hierarchical":
            from argumentation_analysis.orchestration.hierarchical.orchestrator import (
                run_hierarchical_analysis,
            )

            # hierarchical accepts **kwargs → merged into context at orchestrator.py:144
            result = await run_hierarchical_analysis(
                text=request.text,
                **(context or {}),
            )
        elif request.orchestration_mode == "sherlock_modern":
            from argumentation_analysis.orchestration.sherlock_modern_orchestrator import (
                SherlockModernOrchestrator,
            )

            orchestrator = SherlockModernOrchestrator()
            # sherlock accepts context= for completeness, but selector keys
            # (fallacy_tier, shield_preset, vote_method, consensus_threshold)
            # are N/A in investigation mode — they control rhetorical analysis,
            # not criminal investigation.
            inv_result = await orchestrator.investigate(
                request.text,
                context=context or None,
            )
            result = {
                "trace": inv_result.trace,
                "solution": inv_result.solution,
                "agents_used": inv_result.agents_used,
                "hypotheses": inv_result.hypotheses,
            }
        else:
            # Default: pipeline (sequential DAG)
            from argumentation_analysis.orchestration.unified_pipeline import (
                run_unified_analysis,
            )

            result = await run_unified_analysis(
                request.text,
                workflow_name=request.workflow,
                context=context or None,
                # #4265 — the report is asked for; the pipeline renders it and
                # reads the argument map it carries.
                render_restitution=request.render_report,
            )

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
