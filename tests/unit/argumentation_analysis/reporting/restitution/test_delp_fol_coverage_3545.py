"""#3545 (item 109) — Acte III states the DeLP derivation's FOL coverage, line by line.

The defect this closes
----------------------
#3855 joined the DeLP program to the unit population and to the FOL formulas,
and measured the coverage — the census printed it. No act said it: the DeLP
verdicts say what the dialectic DECIDED, never which rule lines rest on units
the first-order translator formalised. The join existed in a report and
reached no reader.

What the witness holds
----------------------
* one statement per RULE line, in #3855's own vocabulary — ``all``, ``some``,
  ``none``, ``unjoined``, ``unsourced``, and the strict control's
  ``partial_join`` — never a seventh word, never one name read as another;
* the coverage is the LINE's: a line's premises and conclusion share one
  source list (#3845), so a per-literal split would be invented;
* counts only — line numbers, unit counts, the closed words. No unit text, no
  formula, no program text reaches the statement;
* an honest absence: no program or no rule line yields no statement at all,
  never a coverage of zero;
* the mutation control: remove the FOL formula sources and the verdict moves
  from ``all`` to ``none``;
* the annex holds the statement, and the writer's prompt does not (#4322);
* its own LENS: the coverage and the FOL entailment verdict are two
  statements under two names, never one lens carrying the first label sorted
  (the cross-review of #3871 — measured on a synthetic state carrying both:
  the verdict was counted, framed and taught to the writer as a "couverture"
  finding);
* its degraded routing, stated explicitly: the finding reads the containers
  of TWO phases (the DeLP program, the FOL formula sources) and goes when
  either is filed degraded (#2844 — an axis filed degraded is named by the
  absence channel and nowhere else).
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any, Dict, List

from argumentation_analysis.reporting.restitution.act3_conclusion_plugin import (
    _ABSENT_DIMENSION_LABELS,
    _collect_structured_arg_findings,
    _delp_fol_coverage_finding,
    build_act3_evidence,
    build_act3_prompt,
)
from argumentation_analysis.reporting.restitution.act3_render_contract import (
    _lenses,
    act3_count_clauses,
    read_act3_render_contract,
    render_act3_count_line,
    annex_findings_of,
    uncounted_section_plan,
)

_LABEL = "la couverture du premier ordre sur la dérivation défaisable"
_CAPABILITY = "delp_fol_coverage"

#: The entailment axis's label and the name the render contract derives from it
#: (the parenthetical gloss is stripped in count lines and annex frames).
_VERDICT_LABEL = "la déduction du premier ordre (ce que les prémisses forcent)"
_VERDICT_FRAME = "la déduction du premier ordre"

#: Six rule lines, one per coverage class of #3855.
_PROGRAM = "\n".join(
    [
        "p(a) <- q(b).",  # 1: all   — arg1 reaches u1, formalised
        "p(a) -< q(b).",  # 2: some  — arg1 + arg3 reach u1/u3, u3 not formalised
        "p(a) -< q(b).",  # 3: none  — arg3 reaches u3 only, not formalised
        "p(a) <- q(b).",  # 4: unjoined — arg4 reaches no unit
        "p(a) -< q(b).",  # 5: unsourced
        "p(a) -< q(b).",  # 6: partial_join under the strict control
    ]
)


def _state(
    program_sources: Any = None,
    fol_sources: Any = None,
    program: str = _PROGRAM,
) -> Dict[str, Any]:
    """A recorded state shaped like c23, with no corpus in it."""
    if program_sources is None:
        program_sources = [["arg1"], ["arg1", "arg3"], ["arg3"], ["arg4"], [], ["arg5"]]
    if fol_sources is None:
        fol_sources = [["u1"], ["u2"]]
    return {
        "identified_arguments": {
            "u1": "alpha beta gamma",
            "u2": "delta epsilon",
            "u3": "zeta eta theta",
            "u4": "shared quote one",
            "u5": "shared quote two",
        },
        "argument_provenance": {
            "u1": {"producer": "llm_extract", "source_quote": "alpha beta"},
            "u2": {"producer": "llm_extract", "source_quote": "delta epsilon"},
            "u3": {"producer": "llm_extract", "source_quote": "zeta eta"},
            "u4": {"producer": "llm_extract", "source_quote": "shared quote"},
            "u5": {"producer": "llm_extract", "source_quote": "shared quote"},
        },
        "formal_synthesis_reports": [
            {
                "phase_results": {
                    "extract": {
                        "arguments": [
                            {"text": "alpha beta gamma", "source_quote": "alpha beta"},
                            {"text": "delta epsilon", "source_quote": "delta epsilon"},
                            {"text": "zeta eta theta", "source_quote": "zeta eta"},
                            {"text": "nowhere at all", "source_quote": "nowhere"},
                            {
                                "text": "shared quote one",
                                "source_quote": "shared quote",
                            },
                        ]
                    },
                    "delp_reasoning": {
                        "program": program,
                        "program_sources": program_sources,
                        "query_results": [],
                    },
                }
            }
        ],
        "fol_analysis_results": [
            {
                "formulas": ["p(alpha)", "q(delta)"],
                "formula_sources": fol_sources,
            }
        ],
    }


def _state_with_a_verdict(verdict: str = "not_entailed") -> Dict[str, Any]:
    """The coverage state plus one DECIDED entailment record (the other axis).

    Shape from ``_fol_entailment_inferences``: one dict per marked unit, a
    tri-state verdict, the unit ids. Written so both findings exist at once —
    the case the cross-review of #3871 named as latent on the panel.
    """
    state = _state()
    state["fol_analysis_results"][0]["inferences"] = [
        {"verdict": verdict, "unit_ids": ["u1"]}
    ]
    return state


class TestTheSixNames:
    def test_every_line_states_its_coverage_in_w3855s_own_words(self) -> None:
        finding = _delp_fol_coverage_finding(_state())
        assert finding is not None
        for name in ("all", "some", "none", "unjoined", "unsourced", "partial_join"):
            assert f"« {name} »" in finding.statement, name

    def test_one_segment_per_rule_line(self) -> None:
        finding = _delp_fol_coverage_finding(_state())
        assert finding is not None
        strict = finding.statement.count("(règle stricte)")
        defeasible = finding.statement.count("(règle défaisable)")
        assert strict + defeasible == 6

    def test_a_rule_whose_head_takes_two_arguments_is_stated_3921(self) -> None:
        """The block states every rule line, a head of two arguments included.

        #3921: the reader classed such a line ``other``, and the block — which
        keeps the rule lines — stated 24 of c24's 30 (on its three concerned
        documents: 3 rule lines with 2 stated, 5 with 1, 2 with 1).
        """
        program = "p(a, b) <- q(c).\np(a) -< q(c).\n"
        finding = _delp_fol_coverage_finding(
            _state(program=program, program_sources=[["arg1"], ["arg1"]])
        )
        assert finding is not None
        assert finding.statement.count("(règle stricte)") == 1
        assert finding.statement.count("(règle défaisable)") == 1

    def test_a_fact_is_not_a_pair(self) -> None:
        """A program of facts alone carries no rule line — honest absence."""
        program = "p(a).\nq(b).\n"
        assert (
            _delp_fol_coverage_finding(
                _state(program=program, program_sources=[[], []])
            )
            is None
        )

    def test_no_program_yields_no_statement(self) -> None:
        assert (
            _delp_fol_coverage_finding(_state(program="", program_sources=[])) is None
        )

    def test_the_line_counts_its_covered_units(self) -> None:
        finding = _delp_fol_coverage_finding(_state())
        assert finding is not None
        assert "« all », toutes ses unités sont formalisées : 1/1" in finding.statement
        assert (
            "« some », certaines de ses unités sont formalisées : 1/2"
            in finding.statement
        )


class TestMutationControl:
    def test_removing_the_formula_sources_moves_all_to_none(self) -> None:
        before = _delp_fol_coverage_finding(_state())
        after = _delp_fol_coverage_finding(_state(fol_sources=[]))
        assert before is not None and after is not None
        first_before = before.statement.split(" ; ")[0]
        first_after = after.statement.split(" ; ")[0]
        assert "« all »" in first_before
        assert "« none »" in first_after
        assert first_before != first_after


class TestPrivacy:
    def test_no_unit_text_no_formula_no_program_text(self) -> None:
        finding = _delp_fol_coverage_finding(_state())
        assert finding is not None
        for content in (
            "alpha beta",
            "delta epsilon",
            "zeta eta",
            "shared quote one",
            "p(alpha)",
            "q(delta)",
            "p(a) <- q(b)",
        ):
            assert content not in finding.statement


class TestWiring:
    def test_the_collector_carries_it(self) -> None:
        findings = _collect_structured_arg_findings(_state())
        assert [f.label for f in findings] == [_LABEL]
        assert findings[0].capability == _CAPABILITY

    def test_the_annex_holds_it_and_the_writer_does_not(self) -> None:
        """A coverage line counts our own formulas: it has no sentence for a
        reader, so the finding goes to the annex alone (#4322)."""
        evidence = build_act3_evidence(SimpleNamespace(**_state()))
        (finding,) = [
            f for f in evidence.structured_findings if f.capability == _CAPABILITY
        ]
        assert (
            "« unjoined », ses sources ne rejoignent aucune unité" in finding.statement
        )
        assert finding.reader_statement == ""
        assert _LABEL not in build_act3_prompt(evidence)

    def test_the_state_object_reads_the_same_leaves(self) -> None:
        """The orchestrator hands the state object; the reader takes four leaves."""
        raw = _state()
        finding = _delp_fol_coverage_finding(SimpleNamespace(**raw))
        assert finding is not None
        assert "« partial_join »" in finding.statement

    def test_the_statement_is_deterministic(self) -> None:
        first = _delp_fol_coverage_finding(_state())
        second = _delp_fol_coverage_finding(_state())
        assert first == second


class TestItsOwnLens:
    """The coverage is not the entailment verdict (cross-review of #3871).

    On the reviewed head both findings carried ``fol_reasoning``, so the render
    contract folded them into ONE lens — label ``setdefault`` keeps the first
    finding's, and the findings are sorted by label, so the coverage's name won.
    Measured on a synthetic state carrying both: the verdict was counted,
    framed in the annex and taught to the writer as a coverage finding.
    """

    def test_a_verdict_and_a_coverage_are_two_lenses(self) -> None:
        evidence = build_act3_evidence(SimpleNamespace(**_state_with_a_verdict()))
        lenses = {lens.capability: lens for lens in _lenses(evidence)}
        assert set(lenses) == {_CAPABILITY, "fol_reasoning"}
        assert lenses[_CAPABILITY].population == 1
        assert lenses["fol_reasoning"].population == 1
        assert lenses[_CAPABILITY].label == _LABEL
        assert lenses["fol_reasoning"].label == _VERDICT_LABEL

    def test_each_statement_is_framed_under_its_own_lens(self) -> None:
        evidence = build_act3_evidence(SimpleNamespace(**_state_with_a_verdict()))
        prose = "Le récit tient en une phrase.\n"
        carried, refused = uncounted_section_plan(prose, evidence)
        by_frame: Dict[str, List[str]] = {}
        for frame, statement in carried:
            by_frame.setdefault(frame, []).append(statement)
        # #4115 — a coverage is a fact about our framework, not about the
        # document: the act leaves it out, and the annex prints it whole.
        assert set(by_frame) == {_VERDICT_FRAME}
        (verdict,) = by_frame[_VERDICT_FRAME]
        assert verdict.startswith("la déduction du premier ordre a tranché")
        (coverage,) = refused
        assert coverage.frame == _LABEL
        assert coverage.klass == "relevé du cadre"
        assert coverage.statement.startswith("chaque ligne de règle")
        assert coverage in annex_findings_of(prose, evidence)

    def test_a_count_under_the_verdicts_own_name_is_read(self) -> None:
        """The natural name of a verdict statement is its own — not the coverage's."""
        evidence = build_act3_evidence(SimpleNamespace(**_state_with_a_verdict()))
        narrative = (
            "Le récit tient en une phrase.\n"
            f"1 constat {_VERDICT_FRAME} non repris sur 1."
        )
        reading = read_act3_render_contract(narrative, evidence)
        stated = {lens.capability for lens in reading.stated_again}
        assert "fol_reasoning" not in stated
        assert _CAPABILITY in stated
        assert _LABEL in render_act3_count_line(reading)
        assert _VERDICT_FRAME not in render_act3_count_line(reading)

    def test_the_consigne_teaches_each_lens_its_own_name(self) -> None:
        evidence = build_act3_evidence(SimpleNamespace(**_state_with_a_verdict()))
        clauses = act3_count_clauses(evidence)
        assert clauses.count(f"{_LABEL} :") == 1
        assert clauses.count(f"{_VERDICT_FRAME} :") == 1
        assert clauses.count("1 constat formel") == 2


class TestTheDegradedRouting:
    """#2844 — an axis filed degraded is named by the absence channel and nowhere else.

    The coverage finding reads TWO phases' containers — the DeLP program
    (``delp_reasoning``) and the FOL formula sources (``fol_reasoning``) — and
    belongs to neither. It inherits both: a coverage computed from a dead
    translation's leftovers, or of a program a dead DeLP phase left behind,
    would state an artefact of the death.
    """

    def _filed(self, *capabilities: str) -> SimpleNamespace:
        """The production shape: an object. The ledger reader takes attributes,
        so a raw dict would read as "no ledger" and the witness would be vacuous."""
        state = _state()
        state["structured_arg_status"] = {
            capability: {
                "status": "phase_failed",
                "degraded": True,
                "reason": "phase failed at executor level",
            }
            for capability in capabilities
        }
        return SimpleNamespace(**state)

    def test_a_degraded_fol_phase_drops_it(self) -> None:
        findings = _collect_structured_arg_findings(self._filed("fol_reasoning"))
        assert [f.label for f in findings] == []

    def test_a_degraded_delp_phase_drops_it(self) -> None:
        findings = _collect_structured_arg_findings(self._filed("delp_reasoning"))
        assert [f.label for f in findings] == []

    def test_an_unrelated_degraded_phase_keeps_it(self) -> None:
        findings = _collect_structured_arg_findings(self._filed("aspic_plus_reasoning"))
        assert [f.label for f in findings] == [_LABEL]

    def test_the_absence_channel_still_names_the_axis(self) -> None:
        evidence = build_act3_evidence(self._filed("fol_reasoning"))
        assert evidence.structured_findings == []
        assert "fol_reasoning" in {
            dimension.capability for dimension in evidence.absent_dimensions
        }

    def test_the_coverage_is_not_an_absence_axis(self) -> None:
        """The label map's KEYS are the executor-failure ledger's membership
        table (#3087). ``delp_fol_coverage`` names no phase — a key for it
        would declare an axis no executor can fail."""
        assert _CAPABILITY not in _ABSENT_DIMENSION_LABELS
