"""#4420 — l'onglet Spectacular nomme la lentille sémantique.

La visite de la ligne 409 a vu le fournisseur refuser chaque embedding : la
phase a été journalisée comme un succès et l'onglet ne disait rien de la
lentille. Ici, l'onglet la nomme — avec sa cause quand elle a été refusée —
et se tait quand elle a tourné.
"""

from api.spectacular_service import spectacular_sections
from argumentation_analysis.core.shared_state import UnifiedAnalysisState

_REFUSED_PHASE = [{"capability": "semantic_indexing", "status": "skipped"}]
_RAN_PHASE = [{"capability": "semantic_indexing", "status": "completed"}]


def _lens(state: UnifiedAnalysisState, phases):
    sections = {s.key: s for s in spectacular_sections(state, phases)}
    return sections["lentille_semantique"]


def _said(lens) -> str:
    return " ".join(str(field.value) for field in lens.fields)


def test_the_tab_names_a_lens_that_was_refused_with_its_cause() -> None:
    state = UnifiedAnalysisState(initial_text="un texte")
    state.semantic_index_status = {
        "status": "skipped",
        "cause": "batch 0-18 of 18 inputs refused",
    }
    lens = _lens(state, _REFUSED_PHASE)
    assert lens.title == "La lentille sémantique"
    assert lens.status == "phase_not_run"
    said = _said(lens)
    assert "lentille sémantique" in said.lower()
    assert "refused" in said


def test_a_lens_that_worked_is_not_said_to_be_missing() -> None:
    state = UnifiedAnalysisState(initial_text="un texte")
    state.semantic_index_status = {"status": "ran"}
    state.semantic_priority_spans = [(0, 10)]
    lens = _lens(state, _RAN_PHASE)
    said = _said(lens)
    assert "n'a pas été utilisée" not in said
    assert "appliquée" in said


def test_a_state_without_the_lens_says_nothing_of_the_kind() -> None:
    state = UnifiedAnalysisState(initial_text="un texte")
    lens = _lens(state, [])
    assert _said(lens) == ""
