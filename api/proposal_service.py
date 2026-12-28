"""In-memory proposal store and deliberation orchestrator.

Provides CRUD for proposals, voting, and async workflow execution.
Uses an in-memory dict (no persistence) — suitable for demo/dev.
"""

import asyncio
import dataclasses
import logging
import uuid
from datetime import date, datetime
from enum import Enum
from typing import Any, Awaitable, Callable, Dict, List, Optional, cast

from .proposal_models import (
    DeliberationStatus,
    DeliberationStatusResponse,
    Proposal,
    ProposalCreate,
    ProposalStatus,
    ReportPayload,
    VoteCreate,
    VoteResponse,
)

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
