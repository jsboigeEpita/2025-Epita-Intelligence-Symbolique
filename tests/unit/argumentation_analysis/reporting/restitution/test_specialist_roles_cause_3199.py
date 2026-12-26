"""#3199 → #4207 — a contradictory PL/FOL translation states no cause and no
longer earns a decisive role.

#3199 (the rule this file was born for): the decisive role read the cause the
refutation stated. A refuted PL/FOL theory whose ``consistency_cause`` did not
pin the conflict inside one voice kept its decisive role but named the cause
class instead of charging the speaker's content.

#4207 replaces the premise. A PL formula set our solver cannot satisfy, or a
FOL theory our solver finds inconsistent, says only that OUR TRANSLATED
STATEMENTS cannot all hold together — it is not proof about the text, and no
question was asked. Such a record therefore earns NO ``decisif`` role at all:
no speaker-charging sentence, no cause label, whatever ``consistency_cause``
it carries (``self_contradiction`` included). The method note tells the
incompatibility once.

What stays live from #3199 is the cap-fitting of the decisive statement for
the one axis that still reaches it — the MODAL refutation: the qualifier is
the measurement, the tested content is the quotation, and a quote is never
sliced. Those witnesses now feed modal ``valid: False`` records.

Witnessed here (invented texts, opaque ids):

* a PL record our translation cannot satisfy emits no decisive role and no
  « établit que ce contenu testé ne tient pas » sentence, whatever cause it
  states;
* the same for the FOL twin;
* two such records name neither stated cause;
* the modal refutation keeps its decisive role, its qualifier and its bounded
  whole quotes.

Opaque atoms, opaque ids — no corpus token. Zero LLM, zero JVM.
"""

import re
from types import SimpleNamespace

import pytest

from argumentation_analysis.reporting.restitution.formal_derivation import (
    _readable_atom,
)
from argumentation_analysis.reporting.restitution.specialist_roles import (
    ROLE_DECISIF,
    _STATEMENT_CAP,
    classify_specialist_roles,
)

#: The sentence that charges the speaker's content — no assignment may carry
#: it for a contradictory PL/FOL translation set (#4207).
_SPEAKER_CHARGING = "établit que ce contenu testé ne tient pas"

#: The modal qualifier, still rendered for a modal refutation.
_QUALIFIER = "La mise à l'épreuve formelle établit que ce contenu testé ne tient pas."


def _state(pl_records=(), fol_records=(), modal_records=()):
    return SimpleNamespace(
        identified_arguments={"arg_1": "these A"},
        identified_fallacies={},
        argument_quality_scores={},
        counter_arguments=[],
        jtms_beliefs={},
        dung_frameworks={},
        propositional_analysis_results=list(pl_records),
        fol_analysis_results=list(fol_records),
        modal_analysis_results=list(modal_records),
        workflow_results={},
    )


def _pl_unsat(cause_kind):
    record = {
        "satisfiable": False,
        "formulas": ["p", "! p"],
        "message": "Inconsistent (UNSAT). Solver: cadical195",
    }
    if cause_kind is not None:
        record["consistency_cause"] = {"cause": cause_kind}
    return record


def _fol_unsat(cause_kind):
    record = {
        "consistent": False,
        "formulas": ["P(a)", "!P(a)"],
        "message": "incoherent",
    }
    if cause_kind is not None:
        record["consistency_cause"] = {"cause": cause_kind}
    return record


class TestNonSpeakerCauseQualifiesTheDecisiveStatement:
    @pytest.mark.parametrize(
        "cause_kind",
        [
            None,
            "unattributed_side",  # the #3199 class
            "batch_attribution",
            "undetermined",
            "between_sources",
            "between_voices",
            "self_contradiction",
        ],
    )
    def test_no_decisive_role_and_no_speaker_charging_sentence(self, cause_kind):
        # #4207: whatever the stated cause, a contradictory PL translation set
        # earns no decisive role and charges nobody.
        assignments = classify_specialist_roles(_state([_pl_unsat(cause_kind)]))
        assert not any(
            a.role == ROLE_DECISIF for a in assignments
        ), f"cause {cause_kind} must not buy a decisive role"
        assert not any(_SPEAKER_CHARGING in a.statement for a in assignments)

    def test_the_stated_cause_is_not_named(self):
        # The #3199 cause label went with the decisive role: the statement must
        # neither name the class nor leak the raw enum token.
        assignments = classify_specialist_roles(
            _state([_pl_unsat("unattributed_side")])
        )
        assert not any(
            "un côté est sans unité source" in a.statement for a in assignments
        )
        assert not any("unattributed_side" in a.statement for a in assignments)

    def test_two_stated_causes_are_both_left_unsaid(self):
        record_a = _pl_unsat("batch_attribution")
        record_b = {
            "satisfiable": False,
            "formulas": ["q", "! q"],
            "consistency_cause": {"cause": "undetermined"},
        }
        assignments = classify_specialist_roles(_state([record_a, record_b]))
        assert not any(a.role == ROLE_DECISIF for a in assignments)
        assert not any(
            "contradiction interne à un lot de traduction" in a.statement
            for a in assignments
        )
        assert not any(
            "inconsistance sans cause établie" in a.statement for a in assignments
        )


class TestSelfContradictionKeepsTheDecisiveStatement:
    def test_self_contradiction_cause_changes_nothing(self):
        # #4207: even the one cause #3199 treated as speaker-attributable
        # (``self_contradiction``) does not turn a contradictory translation
        # set into a decisive role — the limit is ours.
        assignments = classify_specialist_roles(
            _state([_pl_unsat("self_contradiction")])
        )
        assert not any(a.role == ROLE_DECISIF for a in assignments)
        assert not any(_SPEAKER_CHARGING in a.statement for a in assignments)

    def test_absent_cause_changes_nothing(self):
        # Pre-#3122 artifact shape: nothing was stated, nothing to qualify —
        # and still no decisive role (#4207).
        assignments = classify_specialist_roles(_state([_pl_unsat(None)]))
        assert not any(a.role == ROLE_DECISIF for a in assignments)
        assert not any(_SPEAKER_CHARGING in a.statement for a in assignments)


class TestFolTwinQualifiesTheSameWay:
    @pytest.mark.parametrize(
        "cause_kind",
        [None, "batch_attribution", "self_contradiction"],
    )
    def test_a_contradictory_fol_theory_earns_no_decisive_role(self, cause_kind):
        # #4207: the FOL twin behaves like PL — an inconsistent theory our
        # translation produced is no refutation of the text.
        assignments = classify_specialist_roles(
            _state(fol_records=[_fol_unsat(cause_kind)])
        )
        assert not any(a.role == ROLE_DECISIF for a in assignments)
        assert not any(_SPEAKER_CHARGING in a.statement for a in assignments)
        assert not any(
            "contradiction interne à un lot de traduction" in a.statement
            for a in assignments
        )


def _long_atom(fill: str, width: int) -> str:
    return fill * width


class TestTheBoundedStatementKeepsTheQualifier:
    """Rework — the coordinator's real-state measurement.

    On the doc_A state the tested content is 155 characters and the cause
    qualifier 130: 285 > ``_STATEMENT_CAP`` (240). The cap cut at the last
    sentence boundary, which fell AFTER « ne tient pas » and BEFORE the
    qualifier — so the Décisif line rendered with no qualifier at all.

    #4207: the one axis that still reaches the decisive statement is the
    modal refutation, and its qualifier is the fixed sentence above. The quote
    gives way so the qualifier stays whole; these witnesses feed the modal
    axis now.
    """

    def _long_tested_record(self):
        atom = _long_atom("a", 70)
        return {"valid": False, "formulas": [atom, f"! {atom}"]}

    def test_the_qualifier_survives_the_cap(self):
        assignments = classify_specialist_roles(
            _state(modal_records=[self._long_tested_record()])
        )
        decisif = [a for a in assignments if a.role == ROLE_DECISIF]
        assert decisif
        statement = decisif[0].statement
        assert _QUALIFIER in statement
        assert len(statement) <= _STATEMENT_CAP

    def test_the_quote_is_never_sliced(self):
        assignments = classify_specialist_roles(
            _state(modal_records=[self._long_tested_record()])
        )
        statement = [a for a in assignments if a.role == ROLE_DECISIF][0].statement
        # #3199 review: the first rework sliced the rendered string, which cut
        # inside the quote and left it open. Whole quotes or nothing now.
        # A ``…`` the PRODUCER put inside a balanced quote (its own bounded
        # atom rendering) is legitimate; an elision that stands where a quote
        # should close is not — so the check is structural, not lexical.
        assert statement.count("«") == statement.count("»"), statement
        for marker in re.finditer("…", statement):
            tail = statement[marker.end() : marker.end() + 2]
            assert tail.startswith(" »"), (
                "an elision marker stands outside a closed quote — the "
                f"statement was sliced, not the atom: {statement}"
            )

    def test_control_a_short_quote_is_kept_whole(self):
        # Control: within the budget, nothing is dropped — both atoms render.
        assignments = classify_specialist_roles(
            _state(modal_records=[{"valid": False, "formulas": ["p", "! p"]}])
        )
        statement = [a for a in assignments if a.role == ROLE_DECISIF][0].statement
        assert "« p »" in statement and "« ! p »" in statement
        assert _QUALIFIER in statement


class TestTheRealShapeNeverSlicesAQuote:
    """#3199 review — the coordinator's real-state shape.

    On the doc_A record the budget left for the tested content was 32
    characters: ``tested[: budget - 1]`` cut mid-word after 27 characters and
    the sentence ended in « …. », while the second quote — the negated side of
    the conflict — vanished without a trace. The real shape is TWO atoms of
    about 52 characters. #4207 feeds it through the modal axis, the one that
    still reaches the decisive statement.
    """

    # A unit literal, not a sentence: the conflict localiser only pins a
    # verdict on a literal and its negation, which is the shape the run
    # records. These are ~52 characters each — the doc_A width.
    ATOM_A = "proposition_sans_unite_source_du_lot_de_traduction_aa"

    def _record(self):
        return {
            "valid": False,
            "formulas": [self.ATOM_A, f"! {self.ATOM_A}"],
        }

    @property
    def _atoms(self):
        # The producer's own readable rendering (it turns underscores into
        # spaces for the reader): comparing against it keeps this witness
        # from re-implementing that transform.
        return {
            _readable_atom(self.ATOM_A),
            _readable_atom(f"! {self.ATOM_A}"),
        }

    def test_the_two_quotes_are_the_real_width(self):
        # Guard on the fixture itself: a short atom would fit and prove
        # nothing about the cap.
        assert 45 <= len(self.ATOM_A) <= 56, len(self.ATOM_A)

    def _statement(self) -> str:
        assignments = classify_specialist_roles(_state(modal_records=[self._record()]))
        return [a for a in assignments if a.role == ROLE_DECISIF][0].statement

    def test_the_qualifier_is_present(self):
        statement = self._statement()
        assert _QUALIFIER in statement

    def test_the_quotes_stay_balanced(self):
        statement = self._statement()
        assert statement.count("«") == statement.count("»"), statement

    def test_no_quote_stands_open_before_the_period(self):
        # The measured defect shape: the sentence ended in « …. » — a quote
        # never closed, then the sentence's period. Nothing structural may
        # stand between an opening « and its closing » here.
        statement = self._statement()
        assert "…." not in statement, statement
        assert not re.search(r"«[^»]*\.", statement), statement

    def test_every_rendered_quote_is_a_whole_input_atom(self):
        statement = self._statement()
        rendered = re.findall(r"«\s*([^«»]*?)\s*»", statement)
        assert rendered, f"no quote reached the render: {statement}"
        for quote in rendered:
            assert quote in self._atoms, (
                "a rendered quote is not one of the tested atoms — it is a "
                f"slice of one: {quote!r} in {statement}"
            )

    def test_the_dropped_quotes_are_counted_not_silently_lost(self):
        # Honest absence: whatever does not fit is COUNTED, so a reader sees
        # that the render is partial instead of reading one quote as the whole.
        statement = self._statement()
        kept = len(re.findall(r"«", statement))
        if kept < 2:
            assert "(+" in statement, (
                "a dropped quote must be counted with the shared (+N …) "
                f"marker; reads {statement}"
            )
        assert len(statement) <= _STATEMENT_CAP
