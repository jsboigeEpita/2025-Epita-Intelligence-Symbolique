"""#3199 → #4207 — a contradictory PL translation gives Act II no finding, no
cause and no binding clause.

#3199 rework (the rule this file was born for): Act II's binding clause
followed the STATED cause. A formal finding carried the source units of its
recorded core, and the clause said « le lot de traduction de ces unités, pas
une seule » for ``batch_attribution``, « l'autre côté du conflit ne porte
aucune unité source » for ``unattributed_side``, and nothing categorical for
any other class.

#4207 replaces the premise. A PL formula set our solver cannot satisfy says
only that OUR TRANSLATED STATEMENTS cannot all hold together — a limit of our
translation, not proof about the text. The record therefore gives Act II no
finding at all: no cause class, no core units, no binding sentence. When the
same axis also holds consistent sets, only those are told — without cause,
without units.

Witnessed here (invented texts, opaque ids):

* a contradictory PL record with any stated cause yields no PL finding, and
  neither binding sentence reaches the prompt;
* its recorded core units (``u1``) no longer reach the prompt;
* a state mixing one consistent set and one contradictory record tells only
  the consistent set, with no cause named.

Opaque atoms, opaque ids — no corpus token. Zero LLM, zero JVM.
"""

from types import SimpleNamespace

from argumentation_analysis.reporting.restitution.act2_narrative_plugin import (
    _collect_formal_findings,
    build_act2_evidence,
    build_act2_prompt,
)

_BATCH_SENTENCE = "le lot de traduction de ces unités, pas une seule"
_KNOWN_FLANK_SENTENCE = "l'autre côté du conflit ne porte aucune unité source"


def _state(pl_records=()):
    return SimpleNamespace(
        identified_arguments={"arg_1": "these A"},
        identified_fallacies={},
        argument_quality_scores={},
        counter_arguments=[],
        jtms_beliefs={},
        dung_frameworks={},
        propositional_analysis_results=list(pl_records),
        fol_analysis_results=[],
        modal_analysis_results=[],
        workflow_results={},
    )


def _pl_unsat(cause_kind, units=("u1",)):
    record = {
        "satisfiable": False,
        "formulas": ["p", "! p"],
        "message": "Inconsistent (UNSAT). Solver: cadical195",
    }
    if cause_kind is not None:
        cause = {
            "cause": cause_kind,
            # The recorded MUS core is what made the content and its units
            # readable under #3146 — #4207: none of it is told to Act II.
            "mus": True,
            "core": {"indices": [0, 1], "size": 2},
        }
        if units:
            cause["pairs"] = [{"sources": [list(units), []], "speakers": [[], []]}]
        record["consistency_cause"] = cause
    return record


class TestTheClauseFollowsTheCause:
    def test_no_pl_finding_and_no_batch_sentence_for_a_batch_attribution(self):
        findings = _collect_formal_findings(_state([_pl_unsat("batch_attribution")]))
        assert [f for f in findings if f.kind == "pl"] == []
        prompt = build_act2_prompt(
            build_act2_evidence(_state([_pl_unsat("batch_attribution")]))
        )
        assert _BATCH_SENTENCE not in prompt

    def test_an_unattributed_side_asserts_no_batch_and_no_finding(self):
        findings = _collect_formal_findings(_state([_pl_unsat("unattributed_side")]))
        assert [f for f in findings if f.kind == "pl"] == []
        prompt = build_act2_prompt(
            build_act2_evidence(_state([_pl_unsat("unattributed_side")]))
        )
        assert _KNOWN_FLANK_SENTENCE not in prompt
        assert _BATCH_SENTENCE not in prompt

    def test_a_between_voices_cause_gives_no_finding(self):
        findings = _collect_formal_findings(_state([_pl_unsat("between_voices")]))
        assert [f for f in findings if f.kind == "pl"] == []
        prompt = build_act2_prompt(
            build_act2_evidence(_state([_pl_unsat("between_voices")]))
        )
        assert _BATCH_SENTENCE not in prompt and _KNOWN_FLANK_SENTENCE not in prompt

    def test_control_the_core_units_no_longer_reach_the_prompt(self):
        # Control: the recorded core still names units in the state, and none
        # of them reaches the act — no binding clause, no finding (#4207).
        findings = _collect_formal_findings(_state([_pl_unsat("batch_attribution")]))
        assert [f for f in findings if f.kind == "pl"] == []
        prompt = build_act2_prompt(
            build_act2_evidence(_state([_pl_unsat("batch_attribution")]))
        )
        assert "rattachement" not in prompt
        assert "u1" not in prompt


class TestTheStatedCauseIsReadFromTheRecord:
    def test_a_record_that_stated_no_cause_gives_no_finding(self):
        findings = _collect_formal_findings(_state([_pl_unsat(None)]))
        assert [f for f in findings if f.kind == "pl"] == []
        prompt = build_act2_prompt(build_act2_evidence(_state([_pl_unsat(None)])))
        assert "self_contradiction" not in prompt
        assert "unattributed_side" not in prompt

    def test_a_mixed_axis_tells_only_the_consistent_set(self):
        records = [
            {
                "satisfiable": True,
                "formulas": ["p"],
                "consistency_cause": {"cause": "self_contradiction"},
            },
            _pl_unsat("unattributed_side"),
        ]
        findings = _collect_formal_findings(_state(records))
        pl = [f for f in findings if f.kind == "pl"]
        assert len(pl) == 1
        assert pl[0].verdict == "1 jeu de phrases PL consistant"
        assert pl[0].tested is not None and "p" in pl[0].tested
        prompt = build_act2_prompt(build_act2_evidence(_state(records)))
        assert _BATCH_SENTENCE not in prompt
        assert "self_contradiction" not in prompt
        assert "jeu de phrases PL consistant" in prompt
        assert "inférence PL" not in prompt
