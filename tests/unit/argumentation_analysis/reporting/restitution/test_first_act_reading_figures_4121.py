"""#4121 — the first act closes on the document, the reading figures on the appendix.

Every report's first page used to end on « Couverture : de 6 à 40 unités selon
les modules … le registre en nomme 8 enjeux » : words the reader is never given,
and figures the writer was also handed, and sometimes printed a second time. The
figures are provenance: they are listed, step by step, in the folded appendix.

Deterministic — no JVM, no LLM, no network.
"""

from __future__ import annotations

import asyncio
import re
from types import SimpleNamespace

from argumentation_analysis.reporting.restitution.act1_framing_plugin import (
    build_act1_evidence,
    build_act1_framing,
    build_act1_prompt,
    strip_coverage_passage,
)
from argumentation_analysis.reporting.restitution.pipeline_adapter import (
    build_restitution_acts,
    render_spectacular_restitution,
)
from argumentation_analysis.reporting.restitution.reading_record import (
    format_coverage_ledger,
)

_QUESTION = "QUESTION INTERPRÉTATIVE : Ce propos gagne-t-il l'adhésion par l'autorité ?"
_PROSE = (
    "### Le texte\n\n"
    "Le propos vient d'un locuteur en autorité devant une assemblée.\n\n"
    "### Les enjeux\n\n"
    "Ce qui se joue est l'adhésion d'une audience hésitante."
)
_WOVEN = f"{_PROSE}\n\n{_QUESTION}"
_ACT2 = "### Un mouvement\n\nLe locuteur disqualifie l'adversaire."
_ACT3 = "### La réponse\n\nLe propos s'appuie sur l'autorité."


def _coverage() -> dict:
    return {
        "anchor_census": {"k": 88, "N": 90},
        "quality": {"k": 8, "N": 90, "span_start": 0.0, "span_end": 0.05},
        "counter": {"k": 10, "N": 90},
        "atms": {"k": 8, "N": 90},
        "stakes": {"k": 30, "N": 90},
        "governance_vote": {"k": 3, "N": 12},
        "synthesis_args": {"k": 15, "N": 90},
    }


def _state(**fields) -> SimpleNamespace:
    base = dict(
        act1_framing=_WOVEN,
        act2_narrative=_ACT2,
        act3_conclusion=_ACT3,
        source_metadata={"genre": "discours politique"},
        stakes_and_stakeholders={
            "stakes": [
                {"stake_type": "décision", "description": f"point {i}"}
                for i in range(6)
            ],
            "stakeholders": [],
        },
        identified_arguments={"arg_a": "thèse", "arg_b": "support"},
        identified_fallacies={},
        argument_provenance={
            "arg_a": {"producer": "llm_extract"},
            "arg_b": {"producer": "kb_heuristic"},
        },
        analysis_coverage=_coverage(),
    )
    base.update(fields)
    return SimpleNamespace(**base)


def _framing(state, woven: str):
    async def _call(_prompt: str) -> str:
        return woven

    return asyncio.run(build_act1_framing(state, llm_callable=_call))


class TestTheActCarriesNone:
    def test_the_written_act_is_the_writers_prose(self):
        assert _framing(_state(), _WOVEN).narrative == _WOVEN

    def test_the_writer_is_given_no_figure_of_the_reading(self):
        """The bare count of arguments leaves too: once alone on its line, it
        was repeated in 3 redrawn acts of 18 (« les cinq arguments extraits »)."""
        prompt = build_act1_prompt(build_act1_evidence(_state()))
        assert "/90" not in prompt
        for word in ("unités", "modules", "tiers du texte", "arguments extraits"):
            assert word not in prompt, word


class TestARecordedActRendersWithoutIt:
    def test_the_section_leaves_and_the_question_stays_last(self):
        """The three shapes recorded acts carry it in."""
        for heading in (
            "**Couverture de l'analyse (chiffres du pipeline)**\nCouverture : de 6 à "
            "15 unités selon les modules.",
            "### Couverture de l’analyse\nCouverture : 5 unités dans chaque module.",
            "Couverture de l'analyse (traduction (FOL) : 8/90 unités) : de 6 à 15.",
        ):
            recorded = f"{_PROSE}\n\n{heading}\n\n{_QUESTION}"
            assert strip_coverage_passage(recorded) == _WOVEN, heading

    def test_a_sentence_about_coverage_is_not_the_section(self):
        prose = "Couverture de l'analyse et portée du propos se rejoignent ici."
        assert strip_coverage_passage(prose) == prose

    def test_the_assembly_strips_the_three_acts(self):
        passage = "\n\n**Couverture de l'analyse**\nde 6 à 15 unités."
        acts = build_restitution_acts(
            _state(
                act1_framing=_PROSE + passage,
                act2_narrative=_ACT2 + passage,
                act3_conclusion=_ACT3 + passage,
            )
        )
        assert acts.act1_framing == _PROSE
        assert acts.act2_narrative == _ACT2
        assert acts.act3_conclusion == _ACT3

    def test_an_act_without_it_is_byte_equal(self):
        acts = build_restitution_acts(_state())
        assert acts.act1_framing == _WOVEN
        assert acts.act2_narrative == _ACT2


class TestTheAppendixCarriesTheFigures:
    def test_every_step_is_listed_under_its_reader_label(self):
        steps, located, stakes = format_coverage_ledger(_state())
        assert steps.startswith("Unités examinées à chaque étape : ")
        assert "évaluation de la qualité 8 sur 90 (0.00–0.05 du texte)" in steps
        assert "contre-argumentation 10 sur 90" in steps
        assert "maintenance des hypothèses (ATMS) 8 sur 90" in steps
        assert "vote sur les arguments 3 sur 12" in steps
        # A state key is the program's word, in the appendix as in the acts.
        assert not re.search(r"[a-z]_[a-z]", steps)
        assert located == "Unités situées dans le texte : 88 sur 90"
        # 30 units read for the stakes, 6 stakes recorded: two figures, each
        # with its own noun (#3159: a report once said « trente enjeux »).
        assert "extraction des enjeux 30 sur 90" in steps
        assert stakes == "Enjeux enregistrés : 6"

    def test_only_what_was_recorded_is_listed(self):
        assert format_coverage_ledger(_state(analysis_coverage={})) == [
            "Enjeux enregistrés : 6"
        ]
        assert format_coverage_ledger(SimpleNamespace()) == []

    def test_the_report_prints_the_figures_of_the_finished_run(self):
        """#3200: Act I runs before several steps have recorded their count."""
        state = _state(analysis_coverage={"quality": {"k": 8, "N": 90}})
        state.act1_framing = _framing(state, _WOVEN).narrative
        state.analysis_coverage["synthesis_args"] = {"k": 15, "N": 90}

        report = render_spectacular_restitution(state).markdown
        before, _, appendix = report.partition("<details>")

        assert "synthèse — arguments 15 sur 90" in appendix
        assert "sur 90" not in before
