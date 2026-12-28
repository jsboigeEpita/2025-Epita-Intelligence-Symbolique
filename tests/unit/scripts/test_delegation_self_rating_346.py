"""#346 — the delegation arm's self-rating leaves the reader's text.

The reader's text of ``hierarchical_delegation`` ended on the strategic
conclusion, and that conclusion rates the RUN: « 2/2 objectif(s) opérationnel(s)
productif(s) », « performance globale élevée ». A reader of the analysis cannot
use a self-rating — it says nothing about the document — and one judge credited
it as if it did.

The split is made where the vocabulary lives (the strategic tier writes both
halves next to each other) and carried by the #3472 adapter:

* the run's record keeps the whole conclusion (``conclusion``,
  ``evaluation``), because a run's record of its own performance is a record;
* the reader's text carries the measured strengths/weaknesses — which
  objective failed, which succeeded — and never the self-rating.

A degraded run keeps its report: a reader must be told that the analysis
produced nothing, and that sentence rates nothing.

All texts below are synthetic. Offline: no JVM, no network, no LLM.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from scripts.compare_orchestration_modes import delegation_panel_state
from scripts.dataset.render_campaign_reading_folder import (
    hierarchical_delegation_full_text,
)

#: The self-rating the strategic tier writes — the run's own performance.
_SELF_RATING = (
    "Analyse : 2/2 objectif(s) opérationnel(s) productif(s). "
    "points forts : Repérer les procédés rhétoriques. "
    "performance globale élevée."
)

#: What the reader may read: the measured strengths/weaknesses, no rating.
_READER_CONCLUSION = "Analyse : points forts : Repérer les procédés rhétoriques."


def _orchestrator_result(**overrides):
    """A delegation run's result, in the shape the orchestrator returns."""
    result = {
        "objectives": [
            {"id": "obj_1", "description": "Repérer les procédés rhétoriques"},
            {"id": "obj_2", "description": "Vérifier la cohérence logique"},
        ],
        "tasks_created": 2,
        "operational_results": [
            {
                "task_id": "task_1",
                "objective_id": "obj_1",
                "status": "completed",
                "capability": "hierarchical_fallacy_detection",
                "outputs": {"total_fallacies": 1},
            },
            {
                "task_id": "task_2",
                "objective_id": "obj_2",
                "status": "failed",
                "reason": "no_provider_for_required_capabilities",
            },
        ],
        "evaluation": {
            "overall_success_rate": 1.0,
            "objectives_evaluation": {
                "obj_1": {"success_rate": 1.0},
                "obj_2": {"success_rate": 1.0},
            },
            "strengths": ["Repérer les procédés rhétoriques"],
            "weaknesses": [],
            "reader_conclusion": _READER_CONCLUSION,
        },
        "conclusion": _SELF_RATING,
        "degraded": False,
        "degradation_reasons": [],
    }
    result.update(overrides)
    return result


def _reader_text(result):
    return hierarchical_delegation_full_text(delegation_panel_state(result))


class TestTheSelfRatingStaysInTheRecord:
    """The run's record keeps what it measured — including its own rating."""

    def test_the_record_keeps_the_whole_conclusion(self):
        """The record is the run's account of itself; the rating is part of it."""
        state = delegation_panel_state(_orchestrator_result())
        assert state["conclusion"] == _SELF_RATING
        assert "performance globale élevée" in state["conclusion"]

    def test_the_strategic_tier_writes_both_halves(self):
        """The split is made where the vocabulary lives: the tier that writes
        the rating also writes what a reader can use, next to it."""
        from unittest.mock import MagicMock

        from argumentation_analysis.orchestration.hierarchical.strategic.manager import (
            StrategicManager,
        )
        from argumentation_analysis.orchestration.hierarchical.strategic.state import (
            StrategicState,
        )

        state = StrategicState()
        state.global_objectives = [
            {"id": "obj_1", "description": "Repérer les procédés rhétoriques"},
            {"id": "obj_2", "description": "Vérifier la cohérence logique"},
        ]
        manager = StrategicManager(strategic_state=state, middleware=MagicMock())
        results = {"obj_1": {"success_rate": 1.0}, "obj_2": {"success_rate": 1.0}}
        evaluation = manager._evaluate_results_against_objectives(results)
        conclusion = manager._formulate_conclusion(results, evaluation)

        # The record keeps the rating and the count of productive objectives.
        assert "performance globale élevée" in conclusion
        assert "objectif(s) opérationnel(s) productif(s)" in conclusion
        # What the reader may read carries neither.
        reader_conclusion = evaluation["reader_conclusion"]
        assert "performance globale" not in reader_conclusion
        assert "productif(s)" not in reader_conclusion
        assert "Repérer les procédés rhétoriques" in reader_conclusion


class TestTheReadersTextCarriesNoSelfRating:
    """What the judge and the reader see says nothing about the run's rating."""

    def test_the_readers_text_has_no_self_rating(self):
        """Born red on main: the reader's text ended on the self-rating."""
        text = _reader_text(_orchestrator_result())
        assert "performance globale" not in text
        assert "objectif(s) opérationnel(s) productif(s)" not in text

    def test_the_readers_text_keeps_what_it_can_use(self):
        """The split removes the rating, not the finding: the measured
        strengths/weaknesses stay in the reader's text."""
        text = _reader_text(_orchestrator_result())
        assert "Repérer les procédés rhétoriques" in text
        # The recorded tasks and their products are still there.
        assert "no_provider_for_required_capabilities" in text

    def test_a_degraded_run_keeps_its_report(self):
        """A degradation report rates nothing: the reader must be told that the
        analysis produced nothing, and that sentence stays."""
        degraded = _orchestrator_result(
            conclusion=(
                "Analyse dégradée : aucune des 2 tâche(s) opérationnelle(s) n'a "
                "produit de résultat exploitable. Aucune conclusion sur "
                "l'argumentation n'est émise."
            ),
            degraded=True,
            degradation_reasons=["status=unavailable"],
        )
        text = _reader_text(degraded)
        assert "signalement de dégradation" in text
        assert "Manques signalés" in text
