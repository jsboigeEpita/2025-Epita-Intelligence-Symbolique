"""#3159 (R1108) — a range of units the writer states is removed from Act I.

The first render after #3175 said « de **6 à 10** unités selon les modules »
over a record at 6..15. The writer is no longer given any such figure (#4121:
they are listed in the folded appendix), so a range it states is invented.

Deterministic — no JVM, no LLM, no network.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

from argumentation_analysis.reporting.restitution.act1_framing_plugin import (
    build_act1_framing,
    restated_coverage_range_sentences,
)


def _state(**fields) -> SimpleNamespace:
    base = dict(
        source_metadata={"genre": "discours politique"},
        stakes_and_stakeholders={
            "stakes": [{"stake_type": "décision", "description": "un point"}],
            "stakeholders": [],
            "rhetorical_register": "délibératif",
            "discursive_arena": "politique",
        },
        identified_arguments={"arg_1": "thèse", "arg_2": "support"},
        analysis_coverage={"debate": {"k": 6, "N": 90}, "jtms": {"k": 15, "N": 90}},
    )
    base.update(fields)
    return SimpleNamespace(**base)


#: A woven Acte I that carries the R1108 rewrite — the writer's own range,
#: wrong by construction (6..15 in the record), and its closing question.
_WOVEN_WITH_WRONG_RANGE = (
    "### Le texte\n\n"
    "Le discours analysé est un propos politique d'un locuteur en autorité.\n\n"
    "### La couverture\n\n"
    "L'analyse a porté sur de 6 à 10 unités selon les modules.\n\n"
    "### Ce qu'il faut guetter\n\n"
    "Un auditeur averti doit guetter l'appel à l'autorité pour ce genre.\n\n"
    "QUESTION INTERPRÉTATIVE : Ce discours gagne-t-il l'adhésion par l'autorité ?"
)

#: The same act with no range restatement — the removal must leave it alone.
_WOVEN_WITHOUT_RANGE = (
    "### Le texte\n\n"
    "Le discours analysé est un propos politique d'un locuteur en autorité.\n\n"
    "### Ce qu'il faut guetter\n\n"
    "Un auditeur averti doit guetter l'appel à l'autorité pour ce genre.\n\n"
    "QUESTION INTERPRÉTATIVE : Ce discours gagne-t-il l'adhésion par l'autorité ?"
)


def _stub_llm(return_value: str):
    async def _call(_prompt: str) -> str:
        return return_value

    return _call


def _framing(state, woven: str):
    return asyncio.run(build_act1_framing(state, llm_callable=_stub_llm(woven)))


def _last_line(text: str) -> str:
    lines = [ln for ln in (text or "").splitlines() if ln.strip()]
    return lines[-1] if lines else ""


class TestAWovenRangeIsRemoved:
    def test_the_range_leaves_and_the_rest_stays(self):
        result = _framing(_state(), _WOVEN_WITH_WRONG_RANGE)

        assert result.status == "woven"
        assert "unités" not in result.narrative
        assert "Un auditeur averti doit guetter" in result.narrative
        assert result.degraded["act1_bound_restatement"]

    def test_the_closing_question_stays_last(self):
        """Act III binds its response beat to the question."""
        result = _framing(_state(), _WOVEN_WITH_WRONG_RANGE)

        assert _last_line(result.narrative).startswith("QUESTION INTERPRÉTATIVE")
        assert result.interpretive_question

    def test_prose_without_a_range_is_left_intact(self):
        result = _framing(_state(), _WOVEN_WITHOUT_RANGE)
        assert result.narrative == _WOVEN_WITHOUT_RANGE


# ============================================================================
# The restatement detector — narrow shapes only
# ============================================================================


class TestTheRangeDetector:
    def test_the_r1108_rewrite_is_caught(self):
        assert restated_coverage_range_sentences(_WOVEN_WITH_WRONG_RANGE) == [
            "L'analyse a porté sur de 6 à 10 unités selon les modules."
        ]

    def test_the_other_french_range_shapes_are_caught(self):
        for text in (
            "Les modules ont lu entre 6 et 15 unités.",
            "La couverture va de 6 à 15 unités.",
        ):
            assert restated_coverage_range_sentences(text), text

    def test_a_single_phase_figure_is_not_a_range(self):
        """Control: a per-phase count is a record figure — never removed."""
        for text in (
            "La détection de sophismes a lu 10 unités.",
            "La synthèse a porté sur 15 unités.",
            "L'ancrage localise 84 unités localisées.",
        ):
            assert restated_coverage_range_sentences(text) == [], text
