"""#4419 — le run ne s'annonce pas « completed, 6/6 » quand une phase n'a pas tourné.

La visite de la ligne 409 a annoncé « completed, 6/6 phases » pour un débat
qui n'a pas eu lieu : la phase était journalisée comme un succès. Ici, le
compte du run dit les phases qui ont TOURNÉ — une phase sautée n'est pas
faite — et c'est ce que la page annonce.
"""

from typing import Any, Dict

from api import proposal_service
from api.proposal_models import CustomWorkflowRequest, ReportPayload
from api.proposal_service import ReportRunStore, _phases_done, _run_the_workflow


class _Phase:
    """A phase result, as the executor writes it."""

    def __init__(self, status: str) -> None:
        self.status = status
        self.phase_name = "phase"
        self.capability = "capability"
        self.error_kind = ""


def test_a_skipped_phase_is_not_counted_as_done() -> None:
    results = {
        "extract": _Phase("completed"),
        "debate_rounds": _Phase("skipped"),
    }
    assert _phases_done(results) == 1


async def test_the_run_does_not_announce_every_phase_as_done(monkeypatch) -> None:
    request = CustomWorkflowRequest(text="un texte", workflow="debate_tournament")

    async def fake_dispatch(
        request: Any, checkpoint_callback: Any = None
    ) -> Dict[str, Any]:
        results = {
            "extract": _Phase("completed"),
            "debate_rounds": _Phase("skipped"),
        }
        if checkpoint_callback is not None:
            checkpoint_callback(results, {"phases_total": 2})
        return {"unified_state": None, "phases": results}

    monkeypatch.setattr(proposal_service, "dispatch_workflow", fake_dispatch)
    store = ReportRunStore()
    accepted = store.create(request)
    await _run_the_workflow(
        store,
        accepted.run_id,
        request,
        lambda result: ReportPayload(status="written", text=""),
        "report",
    )
    state = store.state(accepted.run_id)
    assert state is not None
    assert state.phases_total == 2
    assert state.phases_done == 1
