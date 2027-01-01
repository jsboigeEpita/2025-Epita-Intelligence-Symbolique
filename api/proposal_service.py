"""In-memory proposal store and deliberation orchestrator.

Provides CRUD for proposals, voting, and async workflow execution.
Uses an in-memory dict (no persistence) — suitable for demo/dev.
"""

import asyncio
import dataclasses
import logging
import uuid
from datetime import date, datetime, timedelta
from enum import Enum
from typing import (
    Any,
    Awaitable,
    Callable,
    Dict,
    List,
    Literal,
    Optional,
    Tuple,
    TypeVar,
    Union,
    cast,
)

from .proposal_models import (
    CustomWorkflowRequest,
    DebatePayload,
    DebateRunState,
    DeliberationStatus,
    DeliberationStatusResponse,
    Proposal,
    ProposalCreate,
    ProposalStatus,
    ReportPayload,
    ReportRunAccepted,
    ReportRunState,
    ReportRunStatus,
    SpectacularRunState,
    VoteCreate,
    VoteResponse,
)
from .spectacular_service import spectacular_sections

logger = logging.getLogger(__name__)


# ──── JSON sanitization for API responses ────


def _jsonable(obj: Any, _depth: int = 0, _max_depth: int = 12) -> Any:
    """Best-effort conversion of an arbitrary value to JSON-safe primitives.

    Preserves the genuine analysis payload (nested dicts / lists / primitives —
    e.g. ``governance_decided_firsthand``, ``governance_verdict``,
    ``capabilities_*``, per-phase ``output``) while coercing dataclasses
    (``PhaseResult``), pydantic models, enums and datetimes. Anything else
    falls back to ``str()``. Depth-guarded so a stray cyclic object cannot
    cause runaway recursion.
    """
    if obj is None or isinstance(obj, (str, int, float, bool)):
        return obj
    if _depth >= _max_depth:
        return str(obj)
    if isinstance(obj, Enum):
        return obj.value
    if isinstance(obj, (datetime, date)):
        return obj.isoformat()
    if isinstance(obj, dict):
        return {str(k): _jsonable(v, _depth + 1) for k, v in obj.items()}
    if isinstance(obj, (list, tuple, set)):
        return [_jsonable(v, _depth + 1) for v in obj]
    if dataclasses.is_dataclass(obj) and not isinstance(obj, type):
        return {
            f.name: _jsonable(getattr(obj, f.name), _depth + 1)
            for f in dataclasses.fields(obj)
        }
    for attr in ("model_dump", "dict"):
        method = getattr(obj, attr, None)
        if callable(method):
            try:
                return _jsonable(method(), _depth + 1)
            except Exception:  # noqa: BLE001 — best-effort serialization
                pass
    return str(obj)


def sanitize_workflow_result(result: Any) -> Dict[str, Any]:
    """Coerce a pipeline/orchestrator result into a JSON-serializable dict.

    ``run_unified_analysis`` returns a dict carrying the live
    ``unified_state`` object and ``phases`` as ``PhaseResult`` dataclasses —
    neither is JSON-serializable, so returning it verbatim through a FastAPI
    ``response_model`` (``DeliberationStatusResponse.results`` /
    ``WorkflowResult.results``) raises at encode time and the client gets a
    500 with an empty body (BO-2 #1472). This drops ``unified_state``
    (redundant with the JSON-safe ``state_snapshot``) and converts everything
    else to primitives while preserving the genuine verdict markers.
    """
    if not isinstance(result, dict):
        return {"raw_result": _jsonable(result)}
    safe = {k: v for k, v in result.items() if k != "unified_state"}
    return cast(Dict[str, Any], _jsonable(safe))


def report_payload(result: Any, engine: str) -> ReportPayload:
    """#4265 — the report a run was asked for, or the named reason it is absent.

    The engines carry the report under ``restitution_report`` (an object whose
    ``markdown`` is the report) and, when the report could not be written, the
    named cause under ``restitution_report_cause``. The argument map is read
    for the report and never at its price: a failed reading leaves the report
    in place and is named under ``argument_map_cause``.

    A cause is a type and a status, never a passage: the exception that broke
    a render may quote the text it was building.

    ``engine`` names the mode whose run is being read — a run that wrote no
    report and named no cause says so, rather than the caller reading an
    empty report as a report with nothing to say.
    """
    payload = result if isinstance(result, dict) else {}
    markdown = getattr(payload.get("restitution_report"), "markdown", None)
    map_status = payload.get("argument_map_status")
    map_cause = payload.get("argument_map_cause")
    map_fields = {
        "argument_map_status": map_status if isinstance(map_status, str) else None,
        "argument_map_cause": map_cause if isinstance(map_cause, str) else None,
    }
    if isinstance(markdown, str) and markdown.strip():
        return ReportPayload(status="written", text=markdown, **map_fields)
    cause = payload.get("restitution_report_cause")
    if not isinstance(cause, str) or not cause.strip():
        cause = f"the {engine} mode wrote no report and named no cause"
    return ReportPayload(status="not_written", cause=cause, **map_fields)


class ProposalStore:
    """In-memory store for proposals, votes, and deliberations."""

    def __init__(self):
        self._proposals: Dict[str, Proposal] = {}
        self._votes: Dict[str, List[VoteResponse]] = {}  # proposal_id -> votes
        self._deliberations: Dict[str, DeliberationStatusResponse] = {}

    # ──── Proposals ────

    def create_proposal(self, data: ProposalCreate) -> Proposal:
        proposal_id = str(uuid.uuid4())[:8]
        proposal = Proposal(
            id=proposal_id,
            text=data.text,
            author=data.author,
            title=data.title or data.text[:60],
            tags=data.tags,
            submitted_at=datetime.utcnow(),
        )
        self._proposals[proposal_id] = proposal
        self._votes[proposal_id] = []
        logger.info(f"Created proposal {proposal_id} by {data.author}")
        return proposal

    def get_proposal(self, proposal_id: str) -> Optional[Proposal]:
        return self._proposals.get(proposal_id)

    def list_proposals(
        self,
        status: Optional[ProposalStatus] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> List[Proposal]:
        proposals = list(self._proposals.values())
        if status:
            proposals = [p for p in proposals if p.status == status]
        proposals.sort(key=lambda p: p.submitted_at, reverse=True)
        return proposals[offset : offset + limit]

    def update_status(self, proposal_id: str, status: ProposalStatus):
        if proposal_id in self._proposals:
            self._proposals[proposal_id].status = status

    def set_analysis_results(self, proposal_id: str, results: Dict):
        if proposal_id in self._proposals:
            self._proposals[proposal_id].analysis_results = results

    # ──── Votes ────

    def add_vote(self, proposal_id: str, vote: VoteCreate) -> Optional[VoteResponse]:
        if proposal_id not in self._proposals:
            return None

        # Check duplicate voter
        existing = [v for v in self._votes[proposal_id] if v.voter_id == vote.voter_id]
        if existing:
            return None  # Already voted

        response = VoteResponse(
            proposal_id=proposal_id,
            voter_id=vote.voter_id,
            position=vote.position,
            recorded_at=datetime.utcnow(),
        )
        self._votes[proposal_id].append(response)

        # Update counts
        self._proposals[proposal_id].vote_counts[vote.position] += 1
        return response

    def get_votes(self, proposal_id: str) -> List[VoteResponse]:
        return self._votes.get(proposal_id, [])

    # ──── Deliberations ────

    def create_deliberation(
        self, proposal_id: str, workflow: str
    ) -> DeliberationStatusResponse:
        delib_id = str(uuid.uuid4())[:8]
        delib = DeliberationStatusResponse(
            id=delib_id,
            proposal_id=proposal_id,
            workflow=workflow,
            status=DeliberationStatus.QUEUED,
            started_at=datetime.utcnow(),
        )
        self._deliberations[delib_id] = delib
        return delib

    def get_deliberation(self, delib_id: str) -> Optional[DeliberationStatusResponse]:
        return self._deliberations.get(delib_id)

    def update_deliberation(
        self,
        delib_id: str,
        status: DeliberationStatus,
        results: Optional[Dict] = None,
        error: Optional[str] = None,
    ):
        if delib_id in self._deliberations:
            self._deliberations[delib_id].status = status
            if results:
                self._deliberations[delib_id].results = results
            if error:
                self._deliberations[delib_id].error = error
            if status in (DeliberationStatus.COMPLETED, DeliberationStatus.FAILED):
                self._deliberations[delib_id].completed_at = datetime.utcnow()


async def run_deliberation_workflow(
    store: ProposalStore,
    delib_id: str,
    proposal_text: str,
    workflow: str,
    options: Dict,
):
    """Execute a deliberation workflow asynchronously.

    Tries to use UnifiedPipeline if available, falls back to a simple summary.

    #2902 — the terminal states are written once, AFTER the verdict is read:
    a vote phase that failed outright is the deliberation's own failure (named
    after the phase), and a run that produced no verdict completes the
    deliberation without deciding the proposal (PENDING is the store's
    existing "awaiting decision" status) — never DECIDED-then-reverted.
    """
    store.update_deliberation(delib_id, DeliberationStatus.RUNNING)
    proposal_id = store.get_deliberation(delib_id).proposal_id
    store.update_status(proposal_id, ProposalStatus.ANALYZING)

    # Stream lifecycle/verdict to any WS client subscribed to this deliberation.
    # The session_id IS the delib_id (POST /deliberate returns it before the
    # client connects to /ws/deliberation/{delib_id}). Broadcasting is best-effort:
    # _send_to_session no-ops when nobody is connected, and WS failures must never
    # break the deliberation itself (BO-2 #1472 WS last-mile — the routes + manager
    # existed but NOTHING in the execution path ever emitted, so a connected client
    # received only pongs: theatre #1019 at the WS boundary).
    await _broadcast_ws(
        delib_id, lambda m: m.broadcast_status(delib_id, "running", workflow)
    )

    try:
        # Try to run via UnifiedPipeline
        results = await _run_pipeline(proposal_text, workflow, options)
        vote_phase = _vote_phase_of(results)
        if vote_phase.get("status") == "failed" and not vote_phase.get("degraded"):
            # A degraded vote phase (optional, orchestrator continued —
            # DT-1 #1499) is the honest no-verdict shape below; a plain
            # failure is the deliberation's own failure, named after the
            # phase that caused it.
            phase_error = vote_phase.get("error") or "no error detail"
            error = f"vote phase 'democratic_vote' failed: {phase_error}"
            logger.error(f"Deliberation {delib_id} failed: {error}")
            store.update_deliberation(delib_id, DeliberationStatus.FAILED, error=error)
            store.update_status(proposal_id, ProposalStatus.PENDING)
            await _broadcast_ws(delib_id, lambda m: m.broadcast_error(delib_id, error))
            await _broadcast_ws(
                delib_id, lambda m: m.broadcast_status(delib_id, "failed")
            )
            return
        store.update_deliberation(
            delib_id, DeliberationStatus.COMPLETED, results=results
        )
        store.set_analysis_results(proposal_id, results)
        decided = bool(_verdict_of(vote_phase))
        store.update_status(
            proposal_id,
            ProposalStatus.DECIDED if decided else ProposalStatus.PENDING,
        )
        logger.info(f"Deliberation {delib_id} completed successfully")
        await _broadcast_ws_deliberation_result(delib_id, proposal_id, results)
        await _broadcast_ws(
            delib_id, lambda m: m.broadcast_status(delib_id, "completed")
        )
    except Exception as e:
        error = str(e)
        logger.error(f"Deliberation {delib_id} failed: {error}")
        store.update_deliberation(delib_id, DeliberationStatus.FAILED, error=error)
        store.update_status(proposal_id, ProposalStatus.PENDING)
        await _broadcast_ws(delib_id, lambda m: m.broadcast_error(delib_id, error))
        await _broadcast_ws(delib_id, lambda m: m.broadcast_status(delib_id, "failed"))


async def _broadcast_ws(delib_id: str, emit: Callable[[Any], Awaitable[None]]) -> None:
    """Best-effort broadcast to the WS session for ``delib_id``.

    Swallows any error: a streaming glitch must never propagate into the
    deliberation's own success/failure state. ``emit`` receives the manager.
    """
    try:
        from argumentation_analysis.services.websocket_manager import (
            get_websocket_manager,
        )

        await emit(get_websocket_manager())
    except Exception as e:  # noqa: BLE001 — streaming is best-effort
        logger.warning(f"WS broadcast failed for deliberation {delib_id}: {e}")


def _vote_phase_of(results: Dict[str, Any]) -> Dict[str, Any]:
    """The sanitized ``democratic_vote`` phase dict, ``{}`` when absent.

    #2902 — a failed phase carries ``output: None``, so every read below must
    tolerate a present-but-None value: ``.get(key, default)`` returns ``None``
    (not the default) when the key exists with a ``None`` value.
    """
    return (results.get("phases") or {}).get("democratic_vote") or {}


def _vote_degraded(vote_phase: Dict[str, Any]) -> bool:
    """True when the executor marked the vote phase degraded, at either level.

    Mirrors ``WorkflowExecutor._compute_workflow_degraded``
    (``workflow_dsl.py:1119-1127``): the phase-level ``degraded`` flag
    (DT-1 #1499 — an optional phase that failed after retries, orchestrator
    continued with ``output: None``), or a ``completed`` phase whose output
    dict self-declares ``degraded: True`` (#2971). R1094: the broadcast and
    the BO-2b proof script both read this — a one-level read inside the
    output reports ``False`` on exactly the degraded-vote shape, because
    the flag the executor sets lives BESIDE the ``None`` output.
    """
    if vote_phase.get("degraded"):
        return True
    if vote_phase.get("status") != "completed":
        return False
    output = vote_phase.get("output")
    return isinstance(output, dict) and output.get("degraded") is True


def _verdict_of(vote_phase: Dict[str, Any]) -> Dict[str, Any]:
    """The governance verdict of a vote phase, ``{}`` when it did not decide."""
    return ((vote_phase.get("output") or {}).get("governance_verdict")) or {}


async def _broadcast_ws_deliberation_result(
    delib_id: str, proposal_id: str, results: Dict[str, Any]
) -> None:
    """Extract the governance verdict from sanitized results and broadcast it.

    ``results`` is already JSON-safe (``sanitize_workflow_result``), so the
    democratic_vote phase output is a plain dict. A missing, degraded or
    failed verdict is broadcast honestly (``decided_firsthand=False``, with
    the phase's status in the summary) rather than fabricated — the failed
    shape (``output: None``) raises nowhere (#2902).
    """
    vote_phase = _vote_phase_of(results)
    gov_output = vote_phase.get("output") or {}
    verdict = _verdict_of(vote_phase)
    await _broadcast_ws(
        delib_id,
        lambda m: m.broadcast_deliberation_result(
            delib_id,
            proposal_id,
            # #2300 — the aggregate's fallback canon (condorcet → majority →
            # plurality), same as the state writer's vote_result: the raw
            # strict variant rendered "no winner" on a genuine pairwise tie.
            winner=verdict.get("winner"),
            decided_firsthand=bool(
                gov_output.get("governance_decided_firsthand", False)
            ),
            degraded=_vote_degraded(vote_phase),
            summary={
                "governance_verdict": verdict,
                "capabilities_degraded": results.get("capabilities_degraded", []),
                "democratic_vote_status": vote_phase.get("status"),
            },
        ),
    )


async def _run_pipeline(text: str, workflow: str, options: Dict) -> Dict:
    """Run the unified pipeline for analysis."""
    # #1547: an explicit ``force_stub`` option short-circuits to the offline
    # stub BEFORE importing/calling ``run_unified_analysis`` (the only LLM
    # site in this flow). The stub already existed (ImportError/Exception
    # branches below) but was only *suffered*; this makes it *demandable*
    # from a CLI flag, so a proof script can run hermetically — zero LLM
    # calls, no matter what ``load_dotenv`` re-reads from ``.env`` (the #1510
    # leak vector). Anti-pendule: route to the existing stub rather than
    # patch the LLM client globally (which would break the live API).
    if options.get("force_stub"):
        logger.info("Force-stub requested via options — skipping LLM pipeline")
        return {
            "workflow": workflow,
            "text_excerpt": text[:200],
            "note": "Pipeline skipped — force-stub requested (offline path)",
        }
    try:
        from argumentation_analysis.orchestration.unified_pipeline import (
            run_unified_analysis,
        )

        result = await run_unified_analysis(text, workflow_name=workflow)
        # Coerce to a JSON-safe dict: the raw result carries the live
        # unified_state object + PhaseResult dataclasses, which break FastAPI
        # response serialization (500 with empty body). The genuine verdict
        # markers survive; unified_state is dropped (BO-2 #1472).
        return sanitize_workflow_result(result)
    except ImportError:
        logger.warning("UnifiedPipeline not available, using stub results")
        return {
            "workflow": workflow,
            "text_excerpt": text[:200],
            "note": "Pipeline not available — stub result",
        }
    except Exception as e:
        logger.warning(f"Pipeline execution failed: {e}, using stub")
        return {
            "workflow": workflow,
            "text_excerpt": text[:200],
            "error": str(e),
            "note": "Pipeline failed — stub result",
        }


# Singleton store
_store: Optional[ProposalStore] = None


def get_proposal_store() -> ProposalStore:
    global _store
    if _store is None:
        _store = ProposalStore()
    return _store


# ──── Report runs (#4319) ────


#: #4319 — the stated time. A finished run stays readable this long after its
#: end, then is dropped. Nothing of a run ever reaches a disk.
REPORT_RUN_RETENTION_SECONDS = 3600

#: #4339 — what a run was asked for. A run is read at the address of its kind
#: alone: the report route does not answer a debate run, nor the reverse.
RunKind = Literal["report", "debate"]


@dataclasses.dataclass
class ReportRun:
    """One run — a report's (#4319) or a debate's (#4339) — as the process
    holds it, in memory and nowhere else.

    ``request`` carries the text the run was given: it is there for as long as
    the run needs it, and is released when the run ends.
    """

    run_id: str
    workflow: str
    orchestration_mode: str
    started_at: datetime
    request: Optional[CustomWorkflowRequest] = None
    status: ReportRunStatus = ReportRunStatus.QUEUED
    phases_done: int = 0
    phases_total: int = 0
    report: Optional[ReportPayload] = None
    debate: Optional[DebatePayload] = None
    error: Optional[str] = None
    completed_at: Optional[datetime] = None
    kind: RunKind = "report"
    #: #4347 — what the « Spectacular » tab draws: the state the run is
    #: building (the live object, not a copy) and the phases it went through.
    #: Both are in memory, like the run itself, and go with it.
    spectacular_state: Any = None
    spectacular_phases: List[Dict[str, Any]] = dataclasses.field(default_factory=list)


class ReportRunStore:
    """#4319 — the runs, in memory: the report runs, and the debate runs
    (#4339) — one store for both, not a second one.

    A run is opened by the request that answers its identifier at once, moved
    by the run itself, and read by the status route until the stated time
    after its end. Nothing here reaches a disk: the text a run was given lives
    in this process's memory from its request to its end and is released there;
    the result stays readable for ``retention_seconds`` after that, and is
    dropped when that time has passed — at the next read or creation, which is
    when the store looks.
    """

    def __init__(
        self,
        retention_seconds: int = REPORT_RUN_RETENTION_SECONDS,
        clock: Optional[Callable[[], datetime]] = None,
    ) -> None:
        self._retention_seconds = retention_seconds
        self._clock = clock or datetime.utcnow
        self._runs: Dict[str, ReportRun] = {}

    @property
    def retention_seconds(self) -> int:
        return self._retention_seconds

    def create(
        self, request: CustomWorkflowRequest, *, kind: RunKind = "report"
    ) -> ReportRunAccepted:
        """Open a run for ``request``: the identifier is the answer at once."""
        self._drop_expired()
        run_id = uuid.uuid4().hex
        self._runs[run_id] = ReportRun(
            run_id=run_id,
            workflow=request.workflow,
            orchestration_mode=request.orchestration_mode,
            started_at=self._clock(),
            request=request,
            kind=kind,
        )
        return ReportRunAccepted(
            run_id=run_id,
            websocket=f"/ws/analysis/{run_id}",
            retention_seconds=self._retention_seconds,
        )

    def state(self, run_id: str) -> Optional[ReportRunState]:
        """What the report's status route reads: ``None`` for any other run."""
        self._drop_expired()
        run = self._runs.get(run_id)
        if run is None or run.kind != "report":
            return None
        return ReportRunState(**self._moves(run), report=run.report)

    def debate_state(self, run_id: str) -> Optional[DebateRunState]:
        """#4339 — what the debate's status route reads: ``None`` for any other
        run, and for one whose stated time has passed."""
        self._drop_expired()
        run = self._runs.get(run_id)
        if run is None or run.kind != "debate":
            return None
        return DebateRunState(**self._moves(run), debate=run.debate)

    def spectacular_run_state(self, run_id: str) -> Optional[SpectacularRunState]:
        """#4347 — what the « Spectacular » tab reads: the sections the run
        wrote, read from the state it built.

        ``None`` for any other run — a debate is not a report, and the tab
        draws the report's run — and for one whose stated time has passed.
        """
        self._drop_expired()
        run = self._runs.get(run_id)
        if run is None or run.kind != "report":
            return None
        sections = (
            spectacular_sections(run.spectacular_state, run.spectacular_phases)
            if run.spectacular_state is not None
            else []
        )
        return SpectacularRunState(**self._moves(run), sections=sections)

    def set_spectacular_material(
        self, run_id: str, state: Any, phases: List[Dict[str, Any]]
    ) -> None:
        """#4347 — the material the tab draws: the live state of the run and
        the phases it went through.

        It is set as the run moves, so a tab opened during the run reads what
        has been written so far. A debate run keeps none of it: the tab
        draws the report's run.
        """
        run = self._runs.get(run_id)
        if run is None or run.kind != "report":
            return
        run.spectacular_state = state
        run.spectacular_phases = phases

    def _moves(self, run: ReportRun) -> Dict[str, Any]:
        """What the state of a run says in both kinds: where it stands, and
        until when it can be read."""
        return {
            "run_id": run.run_id,
            "status": run.status,
            "phases_done": run.phases_done,
            "phases_total": run.phases_total,
            "error": run.error,
            "started_at": run.started_at,
            "completed_at": run.completed_at,
            "expires_at": (
                run.completed_at + timedelta(seconds=self._retention_seconds)
                if run.completed_at is not None
                else None
            ),
            "retention_seconds": self._retention_seconds,
        }

    def start(self, run_id: str) -> None:
        run = self._runs.get(run_id)
        if run is not None:
            run.status = ReportRunStatus.RUNNING

    def set_progress(self, run_id: str, phases_done: int, phases_total: int) -> None:
        """The phases finished so far, out of the total the engine reported."""
        run = self._runs.get(run_id)
        if run is not None:
            run.phases_done = phases_done
            run.phases_total = phases_total

    def complete(
        self, run_id: str, written: Union[ReportPayload, DebatePayload]
    ) -> None:
        run = self._runs.get(run_id)
        if run is None:
            return
        if isinstance(written, DebatePayload):
            run.debate = written
        else:
            run.report = written
        run.status = ReportRunStatus.COMPLETED
        run.completed_at = self._clock()
        # The text was needed by the run, not by its reader: it leaves here.
        run.request = None

    def fail(self, run_id: str, error: str) -> None:
        """The run failed: its named reason, at the address of its result.

        The reason is a type, never a passage: the exception may quote the
        text (#4265). The result is absent, and says why, the way the
        synchronous route's does (#4265).
        """
        run = self._runs.get(run_id)
        if run is None:
            return
        run.error = error
        if run.kind == "debate":
            run.debate = DebatePayload(status="not_written", cause=error)
        else:
            run.report = ReportPayload(status="not_written", cause=error)
        run.status = ReportRunStatus.FAILED
        run.completed_at = self._clock()
        run.request = None

    def _drop_expired(self) -> None:
        """Forget the runs whose stated time has passed."""
        now = self._clock()
        lifetime = timedelta(seconds=self._retention_seconds)
        expired = [
            run_id
            for run_id, run in self._runs.items()
            if run.completed_at is not None and run.completed_at + lifetime <= now
        ]
        for run_id in expired:
            del self._runs[run_id]


async def dispatch_workflow(
    request: CustomWorkflowRequest,
    checkpoint_callback: Optional[Callable[..., Any]] = None,
) -> Dict[str, Any]:
    """Run ``request`` on the orchestration mode it names (#917, #920).

    The one dispatch of the custom-workflow routes: the synchronous route
    answers the result, and a report run (#4319) reads it in the background.

    ``checkpoint_callback`` reaches the pipeline's executor alone — it is
    called after each level of the DAG with the phases finished so far — and
    the other modes, which take none, ignore it.
    """
    # Build context from parametric selectors (#903, #910)
    context: Dict[str, Any] = {}
    context["fallacy_tier"] = request.fallacy_tier
    if request.shield_preset != "off":
        context["shield_config"] = {"preset": request.shield_preset}
    if request.vote_method != "copeland":
        context["vote_method"] = request.vote_method
    if request.consensus_threshold != 0.7:
        context["consensus_threshold"] = request.consensus_threshold

    result: Dict[str, Any]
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
            # #4319 — the progress seam: the pipeline tells, after each level
            # of its DAG, which phases are finished.
            checkpoint_callback=checkpoint_callback,
        )
    return result


#: What a run writes at its end: the report (#4319) or the debate (#4339).
_Written = TypeVar("_Written", ReportPayload, DebatePayload)


async def run_report_run(
    store: ReportRunStore, run_id: str, request: CustomWorkflowRequest
) -> None:
    """#4319 — the run itself, in the background: the workflow, then the report.

    The request answered the identifier already. The state of the run is
    written as it moves — after each level of the DAG, by the pipeline's own
    checkpoint — and read at the status route; the same moves are emitted on
    the channel of the run (``/ws/analysis/{run_id}``), which the analysis
    pipeline emitted nothing on until now.

    A run that fails leaves its named reason at the same address. The reason
    is a type, never a passage: the exception may quote the text (#4265).
    """
    await _run_the_workflow(
        store,
        run_id,
        request,
        lambda result: report_payload(result, request.orchestration_mode),
        label="Report",
    )


async def run_debate_run(
    store: ReportRunStore, run_id: str, request: CustomWorkflowRequest
) -> None:
    """#4339 — the debate run: the same moves as the report run (#4319), read
    for what it was asked for.

    The exchanges of the debate are read from the state the run built, before
    that state goes: the summarised snapshot the synchronous route returns
    carries only their count (#4339). A run that fails leaves its named reason
    at the same address, as a report run does.
    """
    await _run_the_workflow(store, run_id, request, debate_payload, label="Debate")


def _phases_of(source: Any) -> List[Dict[str, Any]]:
    """The phases a run went through, in the shape the tab reads (#4347).

    The name, the status, the capability and the **typed** sense of a failure
    (``timeout`` or ``exception``) — never the message of the failure, which
    may quote the text the run was given.
    """
    if isinstance(source, dict):
        items = list(source.items())
    elif isinstance(source, (list, tuple)):
        items = [(getattr(phase, "phase_name", ""), phase) for phase in source]
    else:
        items = []
    phases: List[Dict[str, Any]] = []
    for name, phase in items:
        status = getattr(phase, "status", None)
        status_value = getattr(status, "value", status)
        phases.append(
            {
                "phase_name": name or getattr(phase, "phase_name", ""),
                "status": (
                    status_value if isinstance(status_value, str) else str(status_value)
                ),
                "capability": getattr(phase, "capability", "") or "",
                "error_kind": getattr(phase, "error_kind", "") or "",
            }
        )
    return phases


async def _run_the_workflow(
    store: ReportRunStore,
    run_id: str,
    request: CustomWorkflowRequest,
    read: Callable[[Any], _Written],
    label: str,
) -> None:
    """The moves of a run (#4319), shared by the report run and the debate run
    (#4339): the workflow in the background, the state written as it moves,
    the progress emitted on the run's own channel.

    ``read`` says what the run is asked for: the report of a report run, the
    debate of a debate run.
    """
    store.start(run_id)
    await _broadcast_ws(
        run_id, lambda m: m.broadcast_status(run_id, "running", request.workflow)
    )

    emissions: List[asyncio.Task[None]] = []
    announced = 0

    def checkpoint(results: Dict[str, Any], ctx: Dict[str, Any]) -> None:
        """The pipeline's own progress seam (#4319)."""
        nonlocal announced
        total = ctx.get("phases_total")
        total = total if isinstance(total, int) else 0
        store.set_progress(run_id, _phases_done(results), total)
        # #4347 — the tab reads the state the run is building: it is set as
        # the run moves, so a tab opened during the run reads what has been
        # written so far.
        state = ctx.get("unified_state") if isinstance(ctx, dict) else None
        if state is not None:
            store.set_spectacular_material(run_id, state, _phases_of(results))
        fresh = list(results.items())[announced:]
        announced = len(results)
        if fresh:
            task = _emit_phases(
                run_id, fresh, announced, total, _phases_done(results)
            )
            if task is not None:
                emissions.append(task)

    try:
        result = await dispatch_workflow(request, checkpoint_callback=checkpoint)
        # #4347 — the whole of what the run wrote, for the tab.
        if isinstance(result, dict):
            state = result.get("unified_state")
            if state is not None:
                store.set_spectacular_material(
                    run_id, state, _phases_of(result.get("phases"))
                )
        store.complete(run_id, read(result))
        await _settle(emissions)
        await _broadcast_ws(run_id, lambda m: m.broadcast_status(run_id, "completed"))
    except asyncio.CancelledError:
        store.fail(run_id, "the run was stopped before its end (CancelledError)")
        raise
    except Exception as e:
        cause = f"the run failed ({type(e).__name__})"
        logger.error(f"{label} run {run_id} failed: {type(e).__name__}")
        store.fail(run_id, cause)
        await _settle(emissions)
        await _broadcast_ws(run_id, lambda m: m.broadcast_error(run_id, cause))
        await _broadcast_ws(run_id, lambda m: m.broadcast_status(run_id, "failed"))


def _phases_done(results: Any) -> int:
    """The phases that RAN (#4419).

    A phase that was skipped — the debate that found no argument upstream —
    is not done: the run's own count is what a reader of the page takes for
    the run's progress. The visit of row 409 announced « completed, 6/6 »
    for a debate that never took place.
    """
    if isinstance(results, dict):
        items = list(results.values())
    elif isinstance(results, (list, tuple)):
        items = list(results)
    else:
        items = []
    done = 0
    for phase in items:
        status = getattr(phase, "status", phase)
        value = getattr(status, "value", status)
        if str(value) == "completed":
            done += 1
    return done


def _emit_phases(
    run_id: str,
    fresh: List[Tuple[str, Any]],
    announced: int,
    total: int,
    done: int,
) -> Optional[asyncio.Task[None]]:
    """Schedule the channel's messages for the phases a level just finished.

    The checkpoint is called from the pipeline, in the loop's thread: the
    messages are scheduled there and settle before the run's last one.
    ``announced`` counts the phases the pipeline has touched (their index);
    ``done`` counts the ones that RAN (#4419).
    """
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        # No loop here: nothing is listening on a channel.
        return None
    return loop.create_task(
        _emit_phase_messages(run_id, fresh, announced, total, done)
    )


async def _emit_phase_messages(
    run_id: str,
    fresh: List[Tuple[str, Any]],
    announced: int,
    total: int,
    done: int,
) -> None:
    """Say, on the channel, which phases are finished — names and states only.

    The phase's own output is not sent: it may carry passages of the text, and
    a reader of the progress needs the names, not the document.
    """
    first = announced - len(fresh)
    for index, (name, phase) in enumerate(fresh, start=first):
        status = _phase_status(phase)

        async def emit_phase(
            m: Any, n: str = name, s: str = status, i: int = index
        ) -> None:
            await m.broadcast_phase_result(run_id, n, {"status": s}, i, total)

        await _broadcast_ws(run_id, emit_phase)
    await _broadcast_ws(
        run_id,
        lambda m: m.broadcast_status(run_id, "running", f"{done}/{total} phases"),
    )


def _phase_status(phase: Any) -> str:
    """The state of a phase, by name: ``completed``, ``failed``, ``skipped``."""
    status = getattr(phase, "status", phase)
    return str(getattr(status, "value", status))


async def _settle(emissions: List[asyncio.Task[None]]) -> None:
    """The channel's messages of a run leave before the run's last one."""
    if emissions:
        await asyncio.gather(*emissions, return_exceptions=True)


# ──── Debate runs (#4339) ────

#: The capability whose phase writes the exchanges of a debate.
DEBATE_CAPABILITY = "adversarial_debate"


def debate_payload(result: Any) -> DebatePayload:
    """#4339 — what a debate run wrote, read from the state it built.

    The exchanges of a debate live in the live state the pipeline built
    (``unified_state.debate_transcripts``); the snapshot the synchronous route
    returns keeps only their count. They are read here, from the state.

    The transcript's ``topic`` is never carried: it is the first hundred
    characters of the text the run was given, and the state of a run never
    holds that text. What the run records nowhere — a speaker, a score per
    argument — is told absent, never filled.

    A debate that was not written is named: by the state of its phase when the
    phase did not complete, by what it left when it did.
    """
    payload = result if isinstance(result, dict) else {}
    transcripts = getattr(payload.get("unified_state"), "debate_transcripts", None)
    if not isinstance(transcripts, list):
        transcripts = []
    last = transcripts[-1] if transcripts and isinstance(transcripts[-1], dict) else {}
    raw_exchanges = last.get("exchanges")
    exchanges = [
        {str(key): value for key, value in exchange.items()}
        for exchange in (raw_exchanges if isinstance(raw_exchanges, list) else [])
        if isinstance(exchange, dict)
    ]
    winner = last.get("winner")
    quality, quality_source = _debate_quality(payload)
    told: Dict[str, Any] = {
        "transcripts": len(transcripts),
        "winner": winner if isinstance(winner, str) and winner.strip() else None,
        "quality": quality,
        "quality_source": quality_source,
    }
    if not exchanges:
        return DebatePayload(
            status="not_written", cause=_debate_absence(payload), **told
        )
    return DebatePayload(status="written", exchanges=exchanges, **told)


def _debate_absence(payload: Dict[str, Any]) -> str:
    """Why there is no exchange to read, by the state of the debate's phase."""
    phases = payload.get("phases")
    statuses = (
        [
            _phase_status(phase)
            for phase in phases.values()
            if getattr(phase, "capability", None) == DEBATE_CAPABILITY
        ]
        if isinstance(phases, dict)
        else []
    )
    if not statuses:
        return "the run held no debate phase"
    not_done = [status for status in statuses if status != "completed"]
    if not_done:
        return f"the debate phase did not complete ({not_done[-1]})"
    return "the debate phase completed but wrote no exchange"


def _debate_quality(payload: Dict[str, Any]) -> Tuple[Optional[float], Optional[str]]:
    """The quality of the debate and where it comes from, as the last debate
    phase that stated both wrote them (GE-5 #1467: a quality that was not
    measured is ``None``, never 0)."""
    phases = payload.get("phases")
    quality: Optional[float] = None
    source: Optional[str] = None
    if isinstance(phases, dict):
        for phase in phases.values():
            if getattr(phase, "capability", None) != DEBATE_CAPABILITY:
                continue
            output = getattr(phase, "output", None)
            if not isinstance(output, dict) or "debate_quality_source" not in output:
                continue
            value = output.get("debate_quality")
            quality = (
                float(value)
                if isinstance(value, (int, float)) and not isinstance(value, bool)
                else None
            )
            source = str(output["debate_quality_source"])
    return quality, source


# Singleton store
_report_run_store: Optional[ReportRunStore] = None


def get_report_run_store() -> ReportRunStore:
    global _report_run_store
    if _report_run_store is None:
        _report_run_store = ReportRunStore()
    return _report_run_store
