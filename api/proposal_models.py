"""Pydantic models for the citizen proposal and deliberation API."""

from datetime import datetime
from enum import Enum
from typing import Dict, List, Literal, Optional
from pydantic import BaseModel, Field, model_validator

#: #4265 (item 349) — the modes whose engine writes the readable report. The
#: request model is the contract: a mode that writes no report is refused by
#: name there, so the route never answers a report it did not write.
REPORT_MODES = ("pipeline", "conversational")

# ──── Enums ────


class ProposalStatus(str, Enum):
    PENDING = "pending"
    ANALYZING = "analyzing"
    DEBATING = "debating"
    VOTING = "voting"
    DECIDED = "decided"


class DeliberationStatus(str, Enum):
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


class ReportRunStatus(str, Enum):
    """#4319 — a report run moves through the same four states."""

    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


# ──── Request Models ────


class ProposalCreate(BaseModel):
    text: str = Field(..., min_length=10, description="The proposal text")
    author: str = Field(..., min_length=1, description="Author identifier")
    title: Optional[str] = Field(None, description="Optional proposal title")
    tags: List[str] = Field(default_factory=list, description="Topic tags")


class VoteCreate(BaseModel):
    voter_id: str = Field(..., min_length=1)
    position: Literal["pour", "contre", "abstention"]
    justification: Optional[str] = None


class DeliberationRequest(BaseModel):
    proposal_id: str = Field(..., description="ID of the proposal to deliberate on")
    workflow: str = Field(
        "democratech",
        description="Workflow to use (democratech, debate_tournament, fact_check)",
    )
    options: Dict = Field(default_factory=dict, description="Workflow-specific options")


class CustomWorkflowRequest(BaseModel):
    text: str = Field(..., description="Input text for analysis")
    workflow: str = Field(
        ..., description="Workflow name (light, standard, full, auto)"
    )
    options: Dict = Field(default_factory=dict)
    # Parametric selectors (north-star R311, #903)
    fallacy_tier: Literal["taxonomy", "hybrid", "llm", "full"] = Field(
        "llm",
        description="Fallacy detection tier: taxonomy (lexical), hybrid (neural+symbolic), "
        "llm (default, LLM-based), full (all merged)",
    )
    shield_preset: Literal["off", "basic", "advanced", "output_only", "strict"] = Field(
        "off",
        description="AI Shield preset: off (default), basic, advanced, output_only, strict",
    )
    # Parametric selectors — democratech track (north-star R311, #910)
    vote_method: Literal["copeland", "approval", "stv", "schulze", "kemeny_young"] = Field(
        "copeland",
        description="Social choice voting method for governance analysis",
    )
    consensus_threshold: float = Field(
        0.7,
        ge=0.0,
        le=1.0,
        description="Consensus threshold (0.0–1.0) for governance metrics",
    )
    # Orchestration mode selector (north-star R311, #917)
    orchestration_mode: Literal["pipeline", "conversational", "hierarchical", "sherlock_modern"] = Field(
        "pipeline",
        description="Orchestration mode: pipeline (sequential DAG, default), "
        "conversational (multi-agent dialogue), hierarchical (strategic planning), "
        "sherlock_modern (investigation multi-agent)",
    )
    # #4265 (item 349) — the readable report, asked for explicitly. Off by
    # default: the acts and the argument map cost model calls.
    render_report: bool = Field(
        False,
        description="Return the readable three-act report and the argument map it "
        "carries. Off by default (the acts and the map cost model calls). Honoured "
        "by orchestration_mode 'pipeline' and 'conversational'; refused by name on "
        "the others.",
    )
    # dung_provider deferred to #908 — needs real consumption wiring

    @model_validator(mode="after")
    def _report_asked_of_a_mode_that_writes_one(self) -> "CustomWorkflowRequest":
        """#4265 — the option is refused by name where it cannot be honoured.

        A mode whose engine writes no report would answer as if it had, and the
        caller would read a missing report as a report with nothing to say. The
        request is refused instead, naming the option and the mode — before any
        model call, and at the price of no billed unit (#2820: a request
        rejected by validation releases its unit).
        """
        if not self.render_report:
            return self
        if self.orchestration_mode not in REPORT_MODES:
            raise ValueError(
                f"render_report is not honoured by orchestration_mode="
                f"{self.orchestration_mode!r}: this mode returns its own verdict "
                f"and writes no report. Ask for orchestration_mode "
                f"{' or '.join(repr(mode) for mode in REPORT_MODES)}."
            )
        if self.workflow == "conversational" and self.orchestration_mode == "pipeline":
            # ``run_unified_analysis`` hands that workflow to the conversational
            # engine without the option: the report would be dropped unread. Under
            # ``orchestration_mode="conversational"`` the route calls that engine
            # itself and hands it the option, whatever ``workflow`` says.
            raise ValueError(
                "render_report is not honoured by workflow='conversational' under "
                "orchestration_mode='pipeline': that workflow runs the "
                "conversational engine, which is not asked for a report there. "
                "Ask for orchestration_mode='conversational'."
            )
        return self


class ReportRunRequest(CustomWorkflowRequest):
    """#4319 — the request that starts a report *run*.

    Same body as the synchronous route, with one rule: the run exists for the
    report, so the report is asked for by default here, and a request that
    turns it off is refused by name, before any work is scheduled — and, like
    the refusals of #4265, that refusal costs no billed unit (#2820).
    """

    render_report: bool = Field(
        True,
        description="The run exists for the report, so it is asked for here. "
        "False is refused by name.",
    )

    @model_validator(mode="after")
    def _the_run_is_asked_for_the_report(self) -> "ReportRunRequest":
        if not self.render_report:
            raise ValueError(
                "this route runs a report: it cannot be asked for no report. "
                "The synchronous route (/workflow/custom) answers a run that "
                "asks for none."
            )
        return self


# ──── Response Models ────


class Proposal(BaseModel):
    id: str
    text: str
    author: str
    title: Optional[str] = None
    tags: List[str] = []
    submitted_at: datetime
    status: ProposalStatus = ProposalStatus.PENDING
    vote_counts: Dict[str, int] = Field(
        default_factory=lambda: {"pour": 0, "contre": 0, "abstention": 0}
    )
    analysis_results: Optional[Dict] = None


class VoteResponse(BaseModel):
    proposal_id: str
    voter_id: str
    position: str
    recorded_at: datetime


class DeliberationStatusResponse(BaseModel):
    id: str
    proposal_id: str
    workflow: str
    status: DeliberationStatus
    started_at: datetime
    completed_at: Optional[datetime] = None
    results: Optional[Dict] = None
    error: Optional[str] = None


class CapabilityInfo(BaseModel):
    name: str
    type: str
    capabilities: List[str] = []


class CapabilitiesResponse(BaseModel):
    agents: List[CapabilityInfo]
    plugins: List[CapabilityInfo]
    services: List[CapabilityInfo]
    workflows: List[str]


class ReportPayload(BaseModel):
    """#4265 — the readable report a run was asked for, or why it is absent.

    ``text`` is the report's Markdown. ``status`` says whether it was written.
    ``cause`` names why it was not — a type and a status, never a passage. The
    argument map is read for the report and never costs it: a failed reading
    leaves the report and is named by ``argument_map_cause``.
    """

    status: Literal["written", "not_written"]
    # ``default=`` and not a positional default: mypy reads a field specifier's
    # default from the keyword alone, and a positional one leaves the field
    # looking required.
    text: Optional[str] = Field(
        default=None,
        description="The readable three-act report (Markdown), when written",
    )
    cause: Optional[str] = Field(
        default=None, description="Why the report was not written, named"
    )
    argument_map_status: Optional[str] = Field(
        default=None,
        description="The argument map the report carries: completed, degraded or "
        "failed. Absent when the engine read no map.",
    )
    argument_map_cause: Optional[str] = Field(
        default=None, description="Why the argument map was not read, named"
    )


class WorkflowResult(BaseModel):
    workflow: str
    status: str
    results: Optional[Dict] = None
    error: Optional[str] = None
    # #4265 — absent when the request asked for no report.
    report: Optional[ReportPayload] = None


class ReportRunAccepted(BaseModel):
    """#4319 — what the request answers at once: the identifier of the run.

    The run itself goes on in the background. ``websocket`` is the channel its
    progress is emitted on (``/ws/analysis/{session_id}``, the session being the
    run); ``retention_seconds`` is the stated time the result stays readable
    after the run ends.
    """

    run_id: str
    status: ReportRunStatus = ReportRunStatus.QUEUED
    websocket: str = Field(
        ..., description="The channel the run's progress is emitted on"
    )
    retention_seconds: int = Field(
        ..., description="How long the result stays readable after the run ends"
    )


class ReportRunState(BaseModel):
    """#4319 — the state of a run, as the status route reads it.

    ``phases_done`` out of ``phases_total`` while the run goes on. The total is
    0 until the engine reports it (after its first level), and stays 0 for an
    engine that reports no phase count. Then the report, or the named reason
    there is none. The text the run was given is never part of it.
    """

    run_id: str
    status: ReportRunStatus
    phases_done: int = 0
    phases_total: int = 0
    report: Optional[ReportPayload] = None
    error: Optional[str] = Field(
        default=None, description="Why the run failed, named by type"
    )
    started_at: datetime
    completed_at: Optional[datetime] = Field(
        default=None, description="When the run ended; absent while it goes on"
    )
    expires_at: Optional[datetime] = Field(
        default=None,
        description="When the result stops being readable; absent while the run "
        "goes on",
    )
    retention_seconds: int
