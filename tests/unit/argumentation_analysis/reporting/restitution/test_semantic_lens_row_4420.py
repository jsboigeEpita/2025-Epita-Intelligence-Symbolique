"""#4420 — la lentille sémantique nommée dans l'annexe de provenance.

La visite de la ligne 409 a vu le fournisseur refuser chaque embedding : la
phase a été journalisée comme un succès et aucune des deux pages ne l'a
dit. Ici, la lentille garde ce qu'elle a fait dans l'état (``ran``, ou
``skipped`` avec sa cause) et l'annexe de provenance la nomme comme la
lentille modale est nommée quand elle n'a pas pu tourner.

La cause est un CODE de la liste fermée (``core.skip_causes``), jamais le
message du fournisseur : ni adresse, ni clé, ni empreinte n'atteint une
phrase ou une ligne de journal. La phrase dite au lecteur est en français,
une par cause.

Un état écrit avant que la lentille ne garde son outcome ne dit rien
d'elle : ce sont alors ses spans qui font preuve. Des spans, la lentille a
turné — « disponible » ; aucun, la ligne n'est pas écrite du tout.
"""

from argumentation_analysis.core.shared_state import UnifiedAnalysisState
from argumentation_analysis.orchestration.state_writers import (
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
    # #4419 — the cause is the code, not the provider's sentence.
    assert state.semantic_index_status["cause"] == "embedding_failed"


def test_the_annex_names_the_lens_that_was_refused_with_its_cause() -> None:
    state = UnifiedAnalysisState(initial_text="un texte")
    _write_semantic_index_to_state(dict(_REFUSAL), state, {})
    out = _annex(state)
    assert "| index sémantique | indisponible (" in out
    assert "le service d'embedding a refusé" in out


def test_the_annex_says_the_cause_in_french() -> None:
    """Une phrase française par cause : le rapport est en français, le
    message du fournisseur ne l'est pas."""
    state = UnifiedAnalysisState(initial_text="un texte")
    _write_semantic_index_to_state(
        {"status": "skipped: no_embedding_route", "reason": "no route"}, state, {}
    )
    out = _annex(state)
    assert "aucune route d'embedding" in out


def test_a_lens_that_worked_is_not_said_to_be_missing() -> None:
    state = UnifiedAnalysisState(initial_text="un texte")
    _write_semantic_index_to_state(
        {"status": "ran", "priority_spans": [(0, 10)]}, state, {}
    )
    out = _annex(state)
    assert "| index sémantique | disponible |" in out
    assert "index sémantique | indisponible" not in out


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


def test_a_state_written_before_the_outcome_keeps_says_the_lens_ran() -> None:
    """#4419 — les dix états du dernier cycle ont été écrits avant que la
    lentille ne garde son outcome : la ligne disait « indisponible » sur les
    dix, alors que la lentille y avait tourné. Ce sont les spans qui font
    preuve."""
    state = UnifiedAnalysisState(initial_text="un texte")
    state.record_semantic_priority_spans([(0, 20), (40, 60)])
    out = _annex(state)
    assert "| index sémantique | disponible |" in out


def test_a_state_without_any_trace_of_the_lens_has_no_row() -> None:
    """Ni outcome, ni span : la ligne n'est pas écrite — « indisponible » y
    serait faux."""
    state = UnifiedAnalysisState(initial_text="un texte")
    out = _annex(state)
    assert "index sémantique" not in out
    assert "axe_semantique" not in out
