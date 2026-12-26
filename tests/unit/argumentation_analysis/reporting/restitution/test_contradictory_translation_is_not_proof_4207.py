# -*- coding: utf-8 -*-
"""#4207 — a contradictory set of our own translated statements is not proof.

A ``propositional_analysis_results`` record with ``satisfiable: False`` (or
the legacy ``consistent: False``), or a ``fol_analysis_results`` record with
``consistent: False``, says only that OUR TRANSLATED STATEMENTS cannot all
hold together. It is not proof about the text, and no question was asked. It
leaves the evidence and is told ONCE, in the method note:

    Nos traductions en logique contiennent N jeu(x) de phrases incompatibles
    entre elles. C'est une limite de notre traduction, pas une contradiction
    établie dans le texte.

and, only when ``formula_sources`` holds an empty entry, the last sentence:

    Une partie de ces phrases a été ajoutée par notre analyse, sans passage du
    texte à l'appui.

Witnessed here on invented texts, opaque ids — no corpus token, zero LLM, zero
JVM, zero network:

* (a) a contradictory PL set earns no decisive role, no Act II finding, no
  Act III axis credit, no weak point and no cause; the axis is NOT declared
  « non évaluée »; the method note carries the sentence once;
* (b) the same for the FOL twin;
* (c) an entailment-query answer recorded on a FOL record keeps its finding;
* (d) a satisfiable-only state keeps its axis credit and shows no method-note
  sentence; the only wording change is « jeu(x) de phrases » for « inférence »;
* (e) sourceless formulas add the last sentence, fully sourced ones do not.
"""

from __future__ import annotations

import asyncio

from argumentation_analysis.core.shared_state import UnifiedAnalysisState
from argumentation_analysis.reporting.restitution.act2_narrative_plugin import (
    build_act2_evidence,
    build_act2_prompt,
)
from argumentation_analysis.reporting.restitution.act3_conclusion_plugin import (
    _AXIS_FORMAL_FOL,
    _AXIS_FORMAL_PL,
    _collect_undecided_formal_axes,
    build_act3_conclusion,
    build_act3_evidence,
    build_act3_prompt,
)
from argumentation_analysis.reporting.restitution.appendix import (
    _fol_axis_status,
    _pl_axis_status,
)
from argumentation_analysis.reporting.restitution.fr_accord import accord
from argumentation_analysis.reporting.restitution.reading_record import (
    build_reading_record,
    format_reader_bounds_passage,
)
from argumentation_analysis.reporting.restitution.specialist_roles import (
    ROLE_DECISIF,
    ROLE_NON_DISCRIMINANT,
    classify_specialist_roles,
)

_SOURCE_TEXT = "Un texte synthétique inventé pour le test, sans aucun contenu réel."

_LIMIT = (
    "C'est une limite de notre traduction, pas une contradiction établie "
    "dans le texte."
)
_SOURCELESS = (
    "Une partie de ces phrases a été ajoutée par notre analyse, sans passage "
    "du texte à l'appui."
)
_HEADING = "**Ce qui a été lu et examiné**"

_WOVEN = (
    "### Ce que le discours dit\n\n"
    "Le locuteur soutient une thèse inventée pour le test.\n\n"
    "### Ce qui tient et ce qui ne tient pas\n\n"
    "La position résiste à l'examen des axes disponibles.\n\n"
    "### Comment se faire son avis\n\n"
    "Les bornes de lecture sont portées par le passage qui suit ce récit."
)


def _note(n: int) -> str:
    """The method-note sentence the brief quotes, with ``accord`` agreement."""
    return (
        "Nos traductions en logique contiennent "
        f"{accord(n, 'jeu de phrases', 'jeux de phrases')} incompatibles "
        f"entre elles. {_LIMIT}"
    )


def _stub_llm(text: str = _WOVEN):
    async def _call(_prompt: str) -> str:
        return text

    return _call


def _state(*, pl=None, fol=None, modal=None, reading=False):
    state = UnifiedAnalysisState(_SOURCE_TEXT)
    state.add_argument("La thèse inventée tient en une phrase.")
    if pl is not None:
        state.propositional_analysis_results = list(pl)
    if fol is not None:
        state.fol_analysis_results = list(fol)
    if modal is not None:
        state.modal_analysis_results = list(modal)
    if reading:
        state.reading_window_status = {
            "fact_extraction": {"status": "selected", "offset": 0, "window": 5},
        }
    return state


def _pl_refuted(*, sources=("u_1", "u_2")):
    """A PL formula set our solver could not satisfy (invented atoms)."""
    return {
        "satisfiable": False,
        "formulas": ["alpha_atom", "! alpha_atom"],
        "message": "Inconsistent (UNSAT). Solver: cadical195",
        "query_count": 0,
        "formula_sources": [list(source) for source in sources],
    }


def _fol_refuted(*, sources=("u_1", "u_2")):
    """A FOL theory our solver found inconsistent (invented predicates)."""
    return {
        "consistent": False,
        "formulas": ["Pred(a)", "!Pred(a)"],
        "message": "incoherent",
        "query_count": 0,
        "formula_sources": [list(source) for source in sources],
    }


def _pl_consistent(n: int = 1):
    return [
        {"satisfiable": True, "formulas": ["alpha_atom", "beta_atom"]} for _ in range(n)
    ]


def _fol_consistent(n: int = 1):
    return [
        {"consistent": True, "formulas": ["Pred(a)"], "message": "ok"} for _ in range(n)
    ]


class TestModalTranslation:
    def test_contradictory_modal_is_not_evidence(self):
        state = _state(modal=[{"valid": False, "formulas": ["[]p", "![]p"]}])
        assert not classify_specialist_roles(state)
        evidence = build_act2_evidence(state)
        assert not [f for f in evidence.formal_findings if f.kind == "modal"]
        assert not [f for f in evidence.lens_coverage if f.kind == "modal"]
        act3 = build_act3_evidence(state)
        assert not act3.weak_points
        assert _note(1) in format_reader_bounds_passage(build_reading_record(state))

    def test_satisfiable_modal_render_is_unchanged(self):
        state = _state(modal=[{"valid": True, "formulas": ["[]p"]}])
        findings = [
            f for f in build_act2_evidence(state).formal_findings if f.kind == "modal"
        ]
        assert [f.verdict for f in findings] == ["1 théorie modale consistante"]
        roles = classify_specialist_roles(state)
        assert [(a.role, a.statement, a.cites) for a in roles] == [
            (
                ROLE_NON_DISCRIMINANT,
                "L'axe modal a vérifié 1 théorie, cohérente — le test ne distingue rien ici.",
                ("modal", "solveur modal"),
            )
        ]
        assert not format_reader_bounds_passage(build_reading_record(state))


class TestContradictoryPlTranslation:
    """(a) a PL set our solver cannot satisfy is told once, in the method note."""

    @staticmethod
    def _state(reading=False, **kw):
        return _state(pl=[_pl_refuted(**kw)], reading=reading)

    def test_no_decisive_role(self):
        assignments = classify_specialist_roles(self._state())
        assert not [a for a in assignments if a.role == ROLE_DECISIF]
        assert not any("PL" in a.cites for a in assignments)
        assert not any(
            "réfuté" in a.statement or "refuté" in a.statement for a in assignments
        )

    def test_no_act2_finding_and_no_pl_reader_surface(self):
        evidence = build_act2_evidence(self._state())
        assert [f for f in evidence.formal_findings if f.kind == "pl"] == []
        assert [f for f in evidence.lens_coverage if f.kind == "pl"] == []
        prompt = build_act2_prompt(evidence)
        # nothing is told on this axis: no finding line, no « inférence PL »,
        # no « jeu de phrases PL » counter either
        assert "inférence PL" not in prompt
        assert "jeu de phrases PL" not in prompt
        assert "logique propositionnelle" not in prompt

    def test_no_act3_axis_credit_weak_point_or_cause(self):
        evidence = build_act3_evidence(self._state())
        assert evidence.verdict is not None
        assert _AXIS_FORMAL_PL not in evidence.verdict.nontrivial_axes
        assert evidence.weak_points == []
        prompt = build_act3_prompt(evidence)
        # no cause phrase of the #3122/#3107 readers reaches the conclusion
        assert "unités sources" not in prompt.split("DIS LA CAUSE")[0]
        assert "Cause :" not in prompt

    def test_axis_is_not_declared_not_evaluated(self):
        state = self._state()
        assert _collect_undecided_formal_axes(state) == []
        evidence = build_act3_evidence(state)
        assert not any(
            d.capability == _AXIS_FORMAL_PL for d in evidence.absent_dimensions
        )
        prompt = build_act3_prompt(evidence)
        assert "NON ÉVALUÉE (undecided)" not in prompt
        assert "logique propositionnelle : NON ÉVALUÉE" not in prompt

    def test_method_note_sentence_appears_once_in_the_act3_narrative(self):
        state = self._state(reading=True)
        result = asyncio.run(build_act3_conclusion(state, llm_callable=_stub_llm()))
        assert result.status == "woven"
        narrative = result.narrative
        assert _HEADING in narrative
        assert _note(1) in narrative
        assert "1 jeu de phrases incompatibles entre elles." in narrative
        assert narrative.count("Nos traductions en logique contiennent") == 1
        # fully sourced formula_sources: no sourceless sentence
        assert _SOURCELESS not in narrative

    def test_appendix_counts_incompatibles_and_states_no_cause(self):
        status = _pl_axis_status(self._state().propositional_analysis_results)
        assert status == {
            "verdict": "décidé",
            "satisfiables": 0,
            "incompatibles": 1,
            "verifiees": 1,
        }
        assert "insatisfiables" not in status
        assert "causes" not in status


class TestContradictoryFolTranslation:
    """(b) the FOL twin earns the same silence and the same one sentence."""

    @staticmethod
    def _state(reading=False, **kw):
        return _state(fol=[_fol_refuted(**kw)], reading=reading)

    def test_no_decisive_role(self):
        assignments = classify_specialist_roles(self._state())
        assert not [a for a in assignments if a.role == ROLE_DECISIF]
        assert not any("FOL" in a.cites for a in assignments)
        assert not any(
            "réfuté" in a.statement or "refuté" in a.statement for a in assignments
        )

    def test_no_act2_finding_and_no_fol_indisponible_branch(self):
        evidence = build_act2_evidence(self._state())
        assert [f for f in evidence.formal_findings if f.kind == "fol"] == []
        assert [f for f in evidence.lens_coverage if f.kind == "fol"] == []
        prompt = build_act2_prompt(evidence)
        # the theory WAS formalised and decided: the absent branch would lie
        assert "FOL indisponible" not in prompt
        assert "aucune théorie du premier ordre" not in prompt
        assert "logique du premier ordre" not in prompt

    def test_no_act3_axis_credit_weak_point_or_cause(self):
        evidence = build_act3_evidence(self._state())
        assert evidence.verdict is not None
        assert _AXIS_FORMAL_FOL not in evidence.verdict.nontrivial_axes
        assert evidence.weak_points == []
        prompt = build_act3_prompt(evidence)
        assert "Cause :" not in prompt

    def test_axis_is_not_declared_not_evaluated(self):
        state = self._state()
        assert _collect_undecided_formal_axes(state) == []
        evidence = build_act3_evidence(state)
        assert not any(
            d.capability == _AXIS_FORMAL_FOL for d in evidence.absent_dimensions
        )
        prompt = build_act3_prompt(evidence)
        assert "NON ÉVALUÉE (undecided)" not in prompt
        assert "logique du premier ordre : NON ÉVALUÉE" not in prompt

    def test_method_note_sentence_appears_once_in_the_act3_narrative(self):
        state = self._state(reading=True)
        result = asyncio.run(build_act3_conclusion(state, llm_callable=_stub_llm()))
        assert result.status == "woven"
        narrative = result.narrative
        assert _HEADING in narrative
        assert _note(1) in narrative
        assert narrative.count("Nos traductions en logique contiennent") == 1
        assert _SOURCELESS not in narrative

    def test_appendix_counts_incompatibles_and_states_no_cause(self):
        status = _fol_axis_status(self._state().fol_analysis_results)
        assert status == {
            "verdict": "décidé",
            "consistantes": 0,
            "incompatibles": 1,
            "verifiees": 1,
        }
        assert "inconsistantes" not in status
        assert "causes" not in status


class TestEntailmentQueryAnswerKeepsItsRole:
    """(c) an entailment-query answer is not a contradictory theory: it stays."""

    @staticmethod
    def _state():
        record = _fol_refuted()
        record["inferences"] = [
            {
                "unit_ids": ["u_syn_1"],
                "premises": ["ClaimSyn(dana)"],
                "premise_texts_source": "stated",
                "minted_under": "document_text",
                "query": "PassedSyn(dana)",
                "verdict": "entailed",
                "message": "",
            }
        ]
        return _state(fol=[record])

    def test_the_entailment_answer_still_reaches_act3(self):
        evidence = build_act3_evidence(self._state())
        found = [
            f for f in evidence.structured_findings if f.capability == "fol_reasoning"
        ]
        assert found
        assert "la conclusion s'ensuit des prémisses énoncées" in found[0].statement
        prompt = build_act3_prompt(evidence)
        assert "la conclusion s'ensuit des prémisses énoncées" in prompt

    def test_the_contradictory_theory_around_it_still_earns_no_role_or_finding(self):
        state = self._state()
        assignments = classify_specialist_roles(state)
        assert not [a for a in assignments if a.role == ROLE_DECISIF]
        evidence = build_act2_evidence(state)
        assert [f for f in evidence.formal_findings if f.kind == "fol"] == []

    def test_the_method_note_still_counts_the_incompatible_set(self):
        record = build_reading_record(self._state())
        assert record.incompatible_sets == 1
        assert _note(1) in format_reader_bounds_passage(record)


class TestSatisfiableOnlyState:
    """(d) a satisfiable-only state keeps its credit and its rendering."""

    @staticmethod
    def _state():
        return _state(pl=_pl_consistent(2), fol=_fol_consistent(1), reading=True)

    def test_act2_tells_the_consistent_sets_with_the_new_word(self):
        evidence = build_act2_evidence(self._state())
        pl = [f for f in evidence.formal_findings if f.kind == "pl"]
        assert [f.verdict for f in pl] == ["2 jeux de phrases PL consistants"]
        fol = [f for f in evidence.formal_findings if f.kind == "fol"]
        assert [f.verdict for f in fol] == ["1 théorie FOL consistante"]
        prompt = build_act2_prompt(evidence)
        assert "2 jeux de phrases PL consistants" in prompt
        # the wording replaced is the only PL change: no « inférence » left
        assert "inférence PL" not in prompt and "inférences PL" not in prompt
        assert "inférence" not in pl[0].verdict

    def test_the_pl_role_is_non_discriminant_in_jeux_de_phrases(self):
        assignments = classify_specialist_roles(self._state())
        pl = [a for a in assignments if "PL" in a.cites]
        assert len(pl) == 1
        assert pl[0].role == ROLE_NON_DISCRIMINANT
        assert "2 jeux de phrases" in pl[0].statement
        assert "inférence" not in pl[0].statement
        assert "satisfaisables" in pl[0].statement
        assert not [a for a in assignments if a.role == ROLE_DECISIF]

    def test_axis_credit_kept_and_no_weak_point(self):
        evidence = build_act3_evidence(self._state())
        assert evidence.verdict is not None
        assert _AXIS_FORMAL_PL in evidence.verdict.nontrivial_axes
        assert _AXIS_FORMAL_FOL in evidence.verdict.nontrivial_axes
        assert evidence.weak_points == []
        assert _collect_undecided_formal_axes(self._state()) == []

    def test_no_method_note_sentence_and_bounds_unchanged(self):
        state = self._state()
        record = build_reading_record(state)
        assert record.incompatible_sets == 0
        assert record.incompatible_sourceless is False
        passage = format_reader_bounds_passage(record)
        assert passage.startswith(_HEADING)
        assert "Les arguments ont été cherchés dans 5 des" in passage
        assert "document, pas au-delà." in passage
        assert "Nos traductions en logique" not in passage
        assert "incompatibles" not in passage
        assert "contradiction établie" not in passage

    def test_appendix_counts_satisfiables_only(self):
        state = self._state()
        assert _pl_axis_status(state.propositional_analysis_results) == {
            "verdict": "décidé",
            "satisfiables": 2,
            "incompatibles": 0,
            "verifiees": 2,
        }
        assert _fol_axis_status(state.fol_analysis_results) == {
            "verdict": "décidé",
            "consistantes": 1,
            "incompatibles": 0,
            "verifiees": 1,
        }


class TestSourcelessFormulas:
    """(e) the last sentence follows what ``formula_sources`` shows."""

    def test_a_fully_sourced_set_adds_no_last_sentence(self):
        state = _state(pl=[_pl_refuted(sources=("u_1", "u_2"))])
        record = build_reading_record(state)
        assert record.incompatible_sets == 1
        assert record.incompatible_sourceless is False
        passage = format_reader_bounds_passage(record)
        assert _note(1) in passage
        assert _SOURCELESS not in passage

    def test_an_empty_source_entry_adds_the_last_sentence(self):
        # the recorded shape of a sourceless formula: an empty list at its slot
        state = _state(pl=[_pl_refuted(sources=("u_1", []))])
        record = build_reading_record(state)
        assert record.incompatible_sets == 1
        assert record.incompatible_sourceless is True
        passage = format_reader_bounds_passage(record)
        assert passage == f"{_HEADING}\n{_note(1)} {_SOURCELESS}"

    def test_the_last_sentence_follows_the_same_one_in_the_act3_narrative(self):
        state = _state(fol=[_fol_refuted(sources=("", ""))], reading=True)
        result = asyncio.run(build_act3_conclusion(state, llm_callable=_stub_llm()))
        assert result.status == "woven"
        assert _note(1) + " " + _SOURCELESS in result.narrative
        assert result.narrative.count("Une partie de ces phrases") == 1

    def test_two_sets_use_the_plural_agreement(self):
        state = _state(pl=[_pl_refuted()], fol=[_fol_refuted()])
        record = build_reading_record(state)
        assert record.incompatible_sets == 2
        passage = format_reader_bounds_passage(record)
        assert _note(2) in passage
        assert "2 jeux de phrases incompatibles entre elles." in passage
        assert _SOURCELESS not in passage

    def test_a_record_without_formula_sources_does_not_claim_sourcelessness(self):
        record = _pl_refuted()
        del record["formula_sources"]
        state = _state(pl=[record])
        reading = build_reading_record(state)
        assert reading.incompatible_sets == 1
        assert reading.incompatible_sourceless is False
        assert _SOURCELESS not in format_reader_bounds_passage(reading)

    def test_a_guest_entry_is_not_one_of_our_translations(self):
        guest = {
            "satisfiable": False,
            "formulas": ["CL(3 conditionals): analysed"],
            "message": "guest verdict",
        }
        state = _state(pl=[guest])
        record = build_reading_record(state)
        assert record.incompatible_sets == 0
        assert format_reader_bounds_passage(record) == ""
