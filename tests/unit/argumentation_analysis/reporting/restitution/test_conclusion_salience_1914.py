"""#1914 (Acte III slice) — the conclusion ranks what carries the verdict.

The #1894 reader-chair verdict, conclusion side: coverage without salience —
every label enumerated at the same level, nothing saying which finding moves
the interpretation, nothing saying what the pipeline established beyond a
strong single-pass reading. This slice derives, deterministically, the
salience ranking (P1 decisif → P2 tension → P3 corroboré/unchallenged
strength) and the zero-shot surplus split (established vs procedural-only),
and wires both into the Acte III evidence bundle and conducted prompt.

What these tests pin (the contract's Act III lines):

* the schema — every ranked item carries a weight, a kind and its opaque
  anchors; ordering is by descending evidential weight;
* non-discriminating results are EXCLUDED from the ranking (ranking an
  all-verified axis anywhere would reintroduce the badge without derivation);
* strengths earn a rank only when unchallenged (strong quality, no localized
  fallacy, not Dung-rejected) — a contested strength is already a tension;
* the reader-chair acceptance criterion — when the only multi-agent matter
  is counters/labels, ``established`` is EMPTY and the rendered prompt
  carries the honest refusal (no interpretive surplus may be claimed);
* the ± pair — same corpus, differing only in what the axes settled: the
  violation prompt can found its verdict on a P1 finding, the settled one
  structurally cannot (canary discipline from #1911/#1939).

The sister file ``test_act3_salience_channel_nered_1914.py`` carries THE
self-contained né-rouge; this file imports ``conclusion_salience``
module-level and would fail wholesale on pre-fix content.
"""

from __future__ import annotations

from types import SimpleNamespace

from argumentation_analysis.reporting.restitution import conclusion_salience as cs
from argumentation_analysis.reporting.restitution import specialist_roles as sr
from argumentation_analysis.reporting.restitution.act3_conclusion_plugin import (
    StructuredArgFinding,
    build_act3_evidence,
    build_act3_prompt,
)
from argumentation_analysis.reporting.restitution.global_projection import GlobalFinding


def _base() -> dict:
    """Shared corpus shape (privacy HARD — opaque ids, no corpus tokens).

    Both states of the ± pair build on this SAME corpus: whatever differs in
    the assertions below must be attributable to the specialist signals,
    never to an argument appearing or disappearing.
    """
    return dict(
        identified_arguments={
            "arg_1": "these A",
            "arg_7": "these B",
            "arg_9": "these C",
        },
        identified_fallacies={},
        # #2975 — the fallacy pass examined the whole population: « aucun axe
        # ne la conteste » is provable for each of them. Without this record
        # a strength claim degrades to honest silence by construction.
        analysis_coverage={
            "fallacy_per_argument": {"unit_ids": ["arg_1", "arg_7", "arg_9"]}
        },
        argument_quality_scores={},
        counter_arguments=[],
        jtms_beliefs={},
        dung_frameworks={},
        propositional_analysis_results=[],
        fol_analysis_results=[],
        modal_analysis_results=[],
        workflow_results={},
    )


def _ns(d: dict) -> SimpleNamespace:
    return SimpleNamespace(**d)


def _q(overall: float, n: int = 10) -> dict:
    """Post-#1923 entry shape: ``overall`` is a SUM over n evaluated virtues
    (#1942) — readers normalize by ``len(scores)``."""
    return {"overall": overall, "scores": {f"vertu_{i}": 0.5 for i in range(n)}}


def _violation_state() -> SimpleNamespace:
    """Same corpus, discriminating signals: the modal axis refutes a theory
    (#4207: a contradictory PL/FOL set is no longer a decisive formal
    violation), Dung excludes arg_9, a fallacy sits on arg_7 with strong
    quality (tension) and on arg_1 with weak quality (corroboration). PL
    settled all-true."""
    d = _base()
    d["raw_text"] = "these A these C"
    d["argument_provenance"] = {
        "arg_1": {"source_quote": "these A"},
        "arg_9": {"source_quote": "these C"},
    }
    d["identified_fallacies"] = {
        "f1": {"target_argument_id": "arg_7", "type": "ad_hominem"},
        "f2": {"target_argument_id": "arg_1", "type": "faux dilemme"},
    }
    d["argument_quality_scores"] = {
        "arg_7": _q(8.0),
        "arg_1": _q(3.0),
    }
    d["modal_analysis_results"] = [
        {
            "valid": False,
            "message": "invalid",
            "formulas": ["mortal(socrates)", "!mortal(socrates)"],
        },
    ]
    d["propositional_analysis_results"] = [{"satisfiable": True}]
    d["dung_frameworks"] = {
        "d1": {
            "name": "verification_grounded",
            "arguments": ["arg_1", "arg_9"],
            # #3153: the graph must agree with the extension it produced.
            # The edge used to run arg_9 → arg_1 while the accepted set held
            # arg_1 — a frame no grounded solve can produce (arg_9 is
            # unattacked, so it is IN and arg_1 would be OUT, the reverse of
            # what the extension says). The intent is unchanged: arg_9 is
            # EXCLUDED. arg_1, accepted and unattacked, now says why.
            "attacks": [["arg_1", "arg_9"]],
            "extensions": {"all_members": ["arg_1"]},
        }
    }
    return _ns(d)


def _settled_state() -> SimpleNamespace:
    """Same corpus, everything settled the other way: FOL verifies, no
    fallacies, Dung accepts everyone, one arg has neutral quality."""
    d = _base()
    d["argument_quality_scores"] = {"arg_7": _q(6.0)}
    d["fol_analysis_results"] = [{"consistent": True, "message": "ok"}]
    d["dung_frameworks"] = {
        "d1": {
            "name": "verification_grounded",
            "arguments": ["arg_1", "arg_9"],
            "attacks": [],
            "extensions": {"all_members": ["arg_1", "arg_9"]},
        }
    }
    return _ns(d)


class TestSchema:
    def test_every_ranked_item_carries_weight_kind_and_anchors(self):
        sal = cs.assess_conclusion_salience(_violation_state())
        assert sal.ranked, "fixture must produce ranked items"
        for item in sal.ranked:
            assert item.weight in (1, 2, 3)
            assert item.kind in (
                cs.KIND_VULNERABILITY,
                cs.KIND_TENSION,
                cs.KIND_STRENGTH,
                # R1080 on #1914 — the schema grew a fourth kind: the
                # deliberation preference (this fixture has no governance,
                # so none appears here; the route's own witnesses live in
                # test_deliberation_preference_route_1914.py).
                cs.KIND_PREFERENCE,
            )
            assert item.cites, f"a {item.kind} item without anchors is untraceable"
            assert item.statement
            assert len(item.statement) <= sr._STATEMENT_CAP

    def test_ranked_ordering_is_descending_evidential_weight(self):
        sal = cs.assess_conclusion_salience(_violation_state())
        weights = [item.weight for item in sal.ranked]
        assert weights == sorted(weights)

    def test_clean_state_ranks_nothing(self):
        sal = cs.assess_conclusion_salience(_ns(_base()))
        assert sal.ranked == []


class TestRanking:
    def test_sourced_dung_opposition_ranks_p1(self):
        sal = cs.assess_conclusion_salience(_violation_state())
        p1 = [i for i in sal.ranked if i.weight == 1]
        assert any(
            "arg_9" in i.cites and "these A" in i.statement and "these C" in i.statement
            for i in p1
        )

    def test_dung_exclusion_ranks_p1(self):
        sal = cs.assess_conclusion_salience(_violation_state())
        p1 = [i for i in sal.ranked if i.weight == 1]
        assert any("arg_9" in i.cites for i in p1)

    def test_unresolved_tension_ranks_p2(self):
        sal = cs.assess_conclusion_salience(_violation_state())
        p2 = [i for i in sal.ranked if i.weight == 2]
        assert len(p2) == 1
        assert "arg_7" in p2[0].cites
        assert p2[0].kind == cs.KIND_TENSION

    def test_settled_state_ranks_nothing(self):
        sal = cs.assess_conclusion_salience(_settled_state())
        assert sal.ranked == [], "an all-verified run must carry no ranked finding"

    def test_non_discriminating_result_is_excluded_from_the_ranking(self):
        sal = cs.assess_conclusion_salience(_violation_state())
        # PL settled all-true — non-discriminating; it must not appear as a
        # ranked finding (only inside the surplus's procedural half).
        for item in sal.ranked:
            assert not (
                item.weight == 3
                and "PL" in item.cites
                and "satisfiab" in item.statement
            )


class TestStrengths:
    def test_unchallenged_strong_quality_ranks_as_strength(self):
        state = _settled_state()
        state.argument_quality_scores = {"arg_7": _q(9.0)}
        sal = cs.assess_conclusion_salience(state)
        strengths = [i for i in sal.ranked if i.kind == cs.KIND_STRENGTH]
        assert len(strengths) == 1
        assert "arg_7" in strengths[0].cites
        assert strengths[0].weight == 3

    def test_contested_strong_quality_is_not_a_strength(self):
        # arg_7 carries a fallacy AND strong quality — the classifier already
        # carries it as a tension; ranking it a second time as settled ground
        # would present a contested move as a strength.
        sal = cs.assess_conclusion_salience(_violation_state())
        strengths = [i for i in sal.ranked if i.kind == cs.KIND_STRENGTH]
        assert not any("arg_7" in i.cites for i in strengths)

    def test_dung_rejected_argument_is_not_a_strength(self):
        state = _settled_state()
        state.argument_quality_scores = {
            "arg_9": _q(9.0),
            "arg_7": _q(6.0),
        }
        state.dung_frameworks = {
            "d1": {
                "name": "verification_grounded",
                "arguments": ["arg_1", "arg_9"],
                "attacks": [["arg_1", "arg_9"]],
                "extensions": {"all_members": ["arg_1"]},
            }
        }
        sal = cs.assess_conclusion_salience(state)
        strengths = [i for i in sal.ranked if i.kind == cs.KIND_STRENGTH]
        assert not any("arg_9" in i.cites for i in strengths)

    def test_neutral_quality_is_not_a_strength(self):
        sal = cs.assess_conclusion_salience(_settled_state())
        assert not [i for i in sal.ranked if i.kind == cs.KIND_STRENGTH]


class TestStrengthsCoverage2975:
    """#2975 — « aucun axe ne la conteste » is provable only for a unit the
    fallacy pass EXAMINED (coverage record #2966). For a never-examined unit
    the absence of a localized fallacy is an absence, not a signal — ranking
    it a strength would sell unexamined ground as settled."""

    @staticmethod
    def _strong_settled_state() -> SimpleNamespace:
        """arg_7 strong quality, no fallacies, Dung accepts everyone."""
        state = _settled_state()
        state.argument_quality_scores = {"arg_7": _q(9.0)}
        return state

    def test_never_examined_strong_unit_is_not_a_strength(self):
        # the pass examined arg_1 and arg_9 only: arg_7's clean record is an
        # absence, not an « unchallenged » verdict.
        state = self._strong_settled_state()
        state.analysis_coverage = {
            "fallacy_per_argument": {"unit_ids": ["arg_1", "arg_9"]}
        }
        sal = cs.assess_conclusion_salience(state)
        strengths = [i for i in sal.ranked if i.kind == cs.KIND_STRENGTH]
        assert not any("arg_7" in i.cites for i in strengths)

    def test_no_record_no_strength_claim(self):
        # no coverage record at all → honest silence: no strength claim.
        state = self._strong_settled_state()
        del state.analysis_coverage
        sal = cs.assess_conclusion_salience(state)
        strengths = [i for i in sal.ranked if i.kind == cs.KIND_STRENGTH]
        assert strengths == []


class TestSurplus:
    def test_decisive_findings_are_surplus(self):
        sal = cs.assess_conclusion_salience(_violation_state())
        assert sal.surplus.established, "a sourced Dung rejection is zero-shot surplus"
        assert any(
            "arg_9" in s.cites and "these A" in s.statement and "these C" in s.statement
            for s in sal.surplus.established
        )

    def test_structured_findings_are_surplus(self):
        finding = StructuredArgFinding(
            capability="bipolar_argumentation",
            label="les relations de soutien",
            statement="un cycle de soutien (autorité circulaire)",
        )
        sal = cs.assess_conclusion_salience(
            _settled_state(), structured_findings=[finding]
        )
        assert any("cycle" in s.statement for s in sal.surplus.established)

    def test_structured_finding_cites_is_a_sequence_not_a_string(self):
        """#2032: ``cites`` must be a sequence of anchor labels. A bare
        parenthesised string made ``', '.join(cites)`` iterate the label
        CHARACTER BY CHARACTER in the assembled Act III prompt (measured:
        "ancres : l, ', a, r, g, u, m, e, n, t…"). The anchor reaches the
        model whole or the entry's provenance is destroyed."""
        finding = StructuredArgFinding(
            capability="bipolar_argumentation",
            label="les relations de soutien",
            statement="un cycle de soutien (autorité circulaire)",
        )
        sal = cs.assess_conclusion_salience(
            _settled_state(), structured_findings=[finding]
        )
        structured = [s for s in sal.surplus.established if "cycle" in s.statement]
        assert structured, "the finding must be established surplus"
        cites = structured[0].cites
        assert isinstance(cites, tuple), f"cites must be a tuple, got {type(cites)}"
        assert cites == ("les relations de soutien",)
        # And the rendered anchor list is the label, once — never exploded.
        assert ", ".join(cites) == "les relations de soutien"

    def test_llm_only_convergence_is_not_surplus(self):
        # fallacy + weak quality both flag arg_1 — two LLM labelling methods
        # agreeing is convergence, not zero-shot surplus (reader-chair).
        finding = GlobalFinding(
            kind="convergence",
            statement="arg_1 : 2 méthodes indépendantes convergent",
            cites=("arg_1", "qualite faible", "sophisme"),
        )
        sal = cs.assess_conclusion_salience(_settled_state(), global_findings=[finding])
        assert sal.surplus.established == []

    def test_convergence_with_dung_signal_is_surplus(self):
        finding = GlobalFinding(
            kind="convergence",
            statement="arg_1 : 2 méthodes indépendantes convergent",
            cites=("arg_1", "qualite faible", "rejet Dung"),
        )
        sal = cs.assess_conclusion_salience(_settled_state(), global_findings=[finding])
        assert any("convergent" in s.statement for s in sal.surplus.established)

    def test_value_gates_are_not_surplus(self):
        # A gate is the pipeline grading itself — self-assessment, not
        # evidence it beat a reading (#1914 condemns it in the acts).
        finding = GlobalFinding(kind="gate", statement="VG1 : True", cites=("VG1",))
        sal = cs.assess_conclusion_salience(_settled_state(), global_findings=[finding])
        assert sal.surplus.established == []

    def test_counters_are_procedural_not_surplus(self):
        sal = cs.assess_conclusion_salience(_settled_state(), counters_total=4)
        assert sal.surplus.established == []
        assert any("contre-argument" in line for line in sal.surplus.procedural_only)
        assert any("4" in line for line in sal.surplus.procedural_only)

    def test_all_verified_axis_is_procedural(self):
        sal = cs.assess_conclusion_salience(_settled_state())
        assert any(
            "FOL" in line for line in sal.surplus.procedural_only
        ), "an all-verified FOL axis lands in the procedural half"

    def test_surplus_stays_bounded(self):
        findings = [
            cs.SurplusItem(statement=f"r{i}", cites=(f"a{i}",)) for i in range(20)
        ]
        sal = cs.assess_conclusion_salience(
            _violation_state(), structured_findings=findings
        )
        assert len(sal.surplus.established) <= cs._MAX_SURPLUS


class TestSurplusProjection:
    """#2298 — the persisted projection: natures + anchors, never prose.

    A decisive statement can carry a source excerpt; the projection must not
    open a bypass around the signature scrub. And a measured-thin document
    must say so — an empty aggregate indistinguishable from an unwired
    instrument is the non-vacuity failure the DoD names.
    """

    def test_projection_carries_no_statement(self):
        sal = cs.assess_conclusion_salience(
            _violation_state(),
            structured_findings=[
                StructuredArgFinding(
                    capability="bipolar_argumentation",
                    label="les relations de soutien",
                    statement="un cycle de soutien",
                )
            ],
        )
        assert sal.surplus.established, "fixture must yield established surplus"
        proj = cs.surplus_projection(sal.surplus)
        dumped = str(proj)
        assert "statement" not in dumped, "no statement field may leak"
        assert "cycle" not in dumped, "no statement content may leak"
        for item in proj["established_items"]:
            assert item["nature"], "each item carries its nature"
            assert item["cites"], "each item carries its anchors"

    def test_projection_natures_ventilate(self):
        finding = GlobalFinding(
            kind="convergence",
            statement="arg_1 : méthodes convergent",
            cites=("arg_1", "rejet Dung"),
        )
        state = _violation_state()
        state.raw_text += " these B"
        state.argument_provenance["arg_7"] = {"source_quote": "these B"}
        state.dung_frameworks["d2"] = {
            "name": "verification_grounded",
            "arguments": ["arg_1", "arg_7"],
            "attacks": [["arg_1", "arg_7"]],
            "extensions": {"all_members": ["arg_1"]},
        }
        sal = cs.assess_conclusion_salience(state, global_findings=[finding])
        proj = cs.surplus_projection(sal.surplus)
        by = proj["established_by_nature"]
        # Two sourced Dung exclusions supply the two decisive roles.
        assert by.get(cs.NATURE_DECISIF_FORMEL) == 2
        assert by.get(cs.NATURE_CONVERGENCE_NON_LLM) == 1
        assert sum(by.values()) == len(proj["established_items"])
        assert proj["carries_non_procedural_surplus"] is True

    def test_thin_document_says_it_not_hides_it(self):
        sal = cs.assess_conclusion_salience(_settled_state(), counters_total=4)
        assert sal.surplus.established == []  # measured thin, fixture-guaranteed
        proj = cs.surplus_projection(sal.surplus)
        assert proj["established_items"] == []
        assert proj["carries_non_procedural_surplus"] is False
        assert proj["procedural_items"] >= 1
        assert (
            "unavailable_reason" not in proj
        ), "a measured-empty surplus is not an unavailable one (#1019)"

    def test_projection_from_state_is_tri_valued(self):
        none_proj = cs.projection_from_state(None)
        assert none_proj["unavailable_reason"] == "no state object (partial run)"
        assert none_proj["carries_non_procedural_surplus"] is False
        live = cs.projection_from_state(_violation_state())
        assert "unavailable_reason" not in live
        assert live["carries_non_procedural_surplus"] is True


class TestReaderChair:
    """The acceptance criterion: a report whose only multi-agent surplus is
    counters/labels must not claim a changed interpretive conclusion."""

    def _labels_and_counters_only_state(self) -> SimpleNamespace:
        # Fallacies localized, quality never ran (no cross verdict), no
        # formal result, Dung accepts everyone, counters generated. The only
        # multi-agent matter is counters + fallacy labels.
        d = _base()
        d["identified_fallacies"] = {
            "f1": {"target_argument_id": "arg_1", "type": "ad_hominem"},
        }
        d["counter_arguments"] = [
            {"target_arg_id": "arg_1", "counter_content": "contre"}
        ]
        return _ns(d)

    def test_no_surplus_established_when_only_counters_and_labels(self):
        state = self._labels_and_counters_only_state()
        sal = cs.assess_conclusion_salience(state, counters_total=1)
        assert sal.surplus.established == []
        assert sal.surplus.procedural_only

    def test_prompt_carries_the_honest_refusal(self):
        state = self._labels_and_counters_only_state()
        prompt = build_act3_prompt(build_act3_evidence(state))
        assert "SURPLUS MULTI-AGENTS" in prompt
        assert "RIEN au-delà d'une lecture attentive" in prompt
        assert "NE SONT PAS un surplus" in prompt
        # the counters line itself must land in the procedural half
        assert "PUREMENT PROCÉDURAL" in prompt


class TestBudget:
    def test_ranking_is_capped(self):
        d = _base()
        args = {f"arg_{i}": "weak" for i in range(20)}
        d["identified_arguments"] = args
        d["identified_fallacies"] = {
            f"f{i}": {"target_argument_id": f"arg_{i}", "type": "ad_hominem"}
            for i in range(20)
        }
        # arg_0 at 0.6 spans the weak bar — else the #1942 non-vacuity gate
        # suppresses every corroboration and the cap goes unexercised.
        d["argument_quality_scores"] = {
            f"arg_{i}": _q(6.0 if i == 0 else 2.0) for i in range(20)
        }
        sal = cs.assess_conclusion_salience(_ns(d))
        assert len(sal.ranked) <= cs._MAX_RANKED


class TestActsConsumeTheSalience:
    def test_act3_evidence_and_prompt_carry_the_salience(self):
        """#1914 criterion 5 — the section assertions are anchored on data lines.

        ``HIÉRARCHIE DU VERDICT`` and ``SURPLUS MULTI-AGENTS`` also live in the
        consigne, and ``ÉTABLI`` is a substring of an unrelated data header
        (``…ÉTABLISSENT``): all three were measured green with the matching data
        block deleted (2026-09-29, ``main``). The anchors below are emitted by
        the blocks themselves.
        """
        evidence = build_act3_evidence(_violation_state())
        assert evidence.salience is not None
        assert evidence.salience.ranked
        prompt = build_act3_prompt(evidence)
        assert "- P1 [" in prompt
        assert "[tension]" in prompt
        assert "ÉTABLI (ce qu'une lecture simple ne peut pas produire)" in prompt
        assert "PUREMENT PROCÉDURAL (contexte, jamais un surplus)" in prompt
        assert "ancres" in prompt

    def test_four_orders_directive_is_rendered(self):
        prompt = build_act3_prompt(build_act3_evidence(_ns(_base())))
        assert "QUATRE ORDRES DE JUGEMENT" in prompt
        assert "VÉRITÉ FACTUELLE" in prompt
        assert "ACCEPTABILITÉ ARGUMENTATIVE" in prompt
        assert "EFFICACITÉ RHÉTORIQUE" in prompt
        assert "PRÉFÉRENCE DE SOLVEUR" in prompt

    def test_difference_is_structural_not_decorative(self):
        """The ± pair: same corpus, only what the axes settled differs.

        The violation prompt can FOUND its verdict on a P1 finding and
        claims established surplus; the settled prompt structurally cannot —
        no P1 line, and the surplus block carries the honest refusal.
        """
        violation = build_act3_prompt(build_act3_evidence(_violation_state()))
        settled = build_act3_prompt(build_act3_evidence(_settled_state()))
        # the rendered DATA line (a ranked finding), not the consigne text
        # which legitimately mentions "les P1 d'abord".
        assert "- P1 [" in violation
        assert "RIEN au-delà d'une lecture attentive" not in violation
        assert "- P1 [" not in settled
        assert "RIEN au-delà d'une lecture attentive" in settled
        # the Dung-excluded argument keeps its corpus presence in both
        # states — the claim excerpt renders in Acte III, only the ranked
        # line disappears (canary discipline; act3 surfaces the claim TEXT,
        # not the arg id, so the canary is the claim itself).
        assert "these C" in settled
        assert "these C" in violation
