"""#4420 — la lentille sémantique nommée dans l'annexe de provenance.

La visite de la ligne 409 a vu le fournisseur refuser chaque embedding : la
phase a été journalisée comme un succès et aucune des deux pages ne l'a
dit. Ici, la lentille garde ce qu'elle a fait dans l'état (``ran``, ou
``skipped`` avec la cause), et l'annexe de provenance la nomme comme la
lentille modale est nommée quand elle n'a pas pu tourner.

La cause est dite au lecteur sans adresse de fournisseur, sans clé et sans
empreinte : c'est le message du fournisseur qui est réduit, pas inventé.
"""

from argumentation_analysis.core.shared_state import UnifiedAnalysisState
from argumentation_analysis.orchestration.state_writers import (
    _safe_cause,
    _write_semantic_index_to_state,
)
from argumentation_analysis.reporting.restitution.appendix import render_appendix
from argumentation_analysis.reporting.restitution.state_adapter import (
    state_to_appendix_mapping,
)

_REFUSAL = {
    "status": "skipped: embedding_failed",
    "reason": "RuntimeError: batch 0-18 of 18 inputs refused (longest input 362 chars)",
}


def _annex(state: UnifiedAnalysisState) -> str:
    return render_appendix(state_to_appendix_mapping(state))


def test_the_state_records_the_refusal_with_its_cause() -> None:
    state = UnifiedAnalysisState(initial_text="un texte")
    _write_semantic_index_to_state(dict(_REFUSAL), state, {})
    assert state.semantic_index_status["status"] == "skipped"
    assert "refused" in state.semantic_index_status["cause"]


def test_the_annex_names_the_lens_that_was_refused_with_its_cause() -> None:
    state = UnifiedAnalysisState(initial_text="un texte")
    _write_semantic_index_to_state(dict(_REFUSAL), state, {})
    out = _annex(state)
    assert "| axe_semantique | indisponible (" in out
    assert "embedding_failed" in out or "refused" in out


def test_a_lens_that_worked_is_not_said_to_be_missing() -> None:
    state = UnifiedAnalysisState(initial_text="un texte")
    _write_semantic_index_to_state(
        {"status": "ran", "priority_spans": [(0, 10)]}, state, {}
    )
    out = _annex(state)
    assert "| axe_semantique | disponible |" in out
    assert "axe_semantique | indisponible" not in out


def test_no_address_no_key_no_fingerprint_reaches_the_annex() -> None:
    state = UnifiedAnalysisState(initial_text="un texte")
    _write_semantic_index_to_state(
        {
            "status": "skipped: embedding_failed",
            "reason": (
                "ConnectionError: refused by http://provider.local/v1/embeddings "
                "(api_key=sk-abcdef1234567890abcdef, x1234...x5678)"
            ),
        },
        state,
        {},
    )
    out = _annex(state)
    assert "provider.local" not in out
    assert "sk-abcdef1234567890abcdef" not in out
    assert "x1234" not in out
    assert "http://" not in out
    assert "sk-abcdef1234567890abcdef" not in state.semantic_index_status["cause"]


def test_the_cause_keeps_the_words_of_the_refusal() -> None:
    """La réduction ne vide pas la cause : elle garde le type de l'échec et
    sa phrase, sans ce qu'elle porte d'adresse."""
    cause = _safe_cause(
        "RuntimeError: batch 0-18 of 18 inputs refused at http://provider.local/v1"
    )
    assert "RuntimeError" in cause
    assert "refused" in cause
    assert "provider.local" not in cause
