"""#1914 (Acte II slice) — specialist results carry an evidential role.

The #1894 verdict: the acts expose solver badges and coverage counts without
telling the reader which result CHANGES the judgment. This slice wires the
deterministic four-role classification (decisif / corroborant /
contradictoire / non-discriminant) into the Acte II evidence bundle and
conducted prompt.

What these tests pin (the dispatch DoD):

* the schema — every assignment names one of the four roles and cites its
  opaque anchors, never a bare badge;
* the roles are DERIVED, not asked — each predicate is exercised in both
  directions (the triggering state and the near-miss state);
* the structural difference — two states sharing the SAME corpus, differing
  only in what the specialist axes settled, produce prompts whose
  AFFIRMABLE content differs (a decisive line exists vs structurally
  cannot);
* THE self-contained né-rouge — ``test_act2_evidence_carries_role_assignments``
  imports only modules that exist on main; pre-fix it reddens with
  ``AttributeError`` (missing field), never ``ImportError``.
"""

from __future__ import annotations

import re
from types import SimpleNamespace

from argumentation_analysis.reporting.restitution import specialist_roles as sr
from argumentation_analysis.reporting.restitution.act2_narrative_plugin import (
    build_act2_evidence,
    build_act2_prompt,
)


def _base() -> dict:
    """Shared corpus shape (privacy HARD — opaque ids, no corpus tokens).

    Both states of the ± pair build on this SAME corpus (canary discipline
    from #1911/#1939): whatever differs in the assertions below must be
    attributable to the specialist signals, never to an argument appearing
    or disappearing.
    """
    return dict(
        identified_arguments={
            "arg_1": "these A",
            "arg_7": "these B",
            "arg_9": "these C",
        },
        identified_fallacies={},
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
    (#1942) — the writer always stores ``scores`` alongside, and the readers
    normalize by ``len(scores)``."""
    return {"overall": overall, "scores": {f"vertu_{i}": 0.5 for i in range(n)}}


def _violation_state() -> SimpleNamespace:
    """Same corpus as _settled_state, with discriminating specialist signals:
    the modal axis refutes a theory (#4207: a contradictory PL/FOL set is no
    longer a decisive formal violation), Dung excludes arg_9, a fallacy sits
    on arg_7 whose measured quality is strong (contradiction) and on arg_1
    whose quality is weak (corroboration). PL settled all-true
    (non-discriminating)."""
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
    """Same corpus, everything settled the OTHER way: FOL verifies (nothing
    refuted), no fallacies, Dung accepts everyone. The only classifiable
    results are non-discriminating."""
    d = _base()
    d["argument_quality_scores"] = {
        "arg_7": _q(8.0),
        "arg_1": _q(6.0),
    }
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
    def test_every_assignment_names_a_role_and_cites_anchors(self):
        assignments = sr.classify_specialist_roles(_violation_state())
        assert assignments, "fixture must produce assignments"
        for a in assignments:
            assert a.role in sr.ROLE_ORDER
            assert a.cites, f"a {a.role} assignment without anchors is untraceable"
            assert a.statement
            assert len(a.statement) <= sr._STATEMENT_CAP

    def test_roles_render_in_descending_evidential_weight(self):
        assignments = sr.classify_specialist_roles(_violation_state())
        order_index = {role: i for i, role in enumerate(sr.ROLE_ORDER)}
        positions = [order_index[a.role] for a in assignments]
        assert positions == sorted(positions)


class TestDecisive:
    def test_sourced_dung_opposition_is_decisive(self):
        assignments = sr.classify_specialist_roles(_violation_state())
        decisive = [a for a in assignments if a.role == sr.ROLE_DECISIF]
        dung = [a for a in decisive if "arg_9" in a.cites]
        assert dung, "a sourced Dung rejection must be classified decisive"
        assert "« these A »" in dung[0].statement
        assert "« these C »" in dung[0].statement

    def test_dung_exclusion_is_decisive_per_argument(self):
        assignments = sr.classify_specialist_roles(_violation_state())
        dung = [
            a for a in assignments if a.role == sr.ROLE_DECISIF and "arg_9" in a.cites
        ]
        assert dung, "arg_9 excluded from the accepted extension must be decisive"
        assert "Dung" in dung[0].cites[1]

    def test_settled_true_formal_axis_is_not_decisive(self):
        assignments = sr.classify_specialist_roles(_settled_state())
        assert not [a for a in assignments if a.role == sr.ROLE_DECISIF]

    def test_absent_axis_has_no_role(self):
        # An axis that never ran has no role at all — its honest absence
        # stays in the existing channels; absence ≠ non-discriminating.
        state = _ns(_base())  # every formal list empty
        assignments = sr.classify_specialist_roles(state)
        assert assignments == []


class TestContradictory:
    def test_fallacy_with_strong_quality_is_a_contradiction(self):
        assignments = sr.classify_specialist_roles(_violation_state())
        contra = [a for a in assignments if a.role == sr.ROLE_CONTRADICTOIRE]
        assert len(contra) == 1
        assert "arg_7" in contra[0].cites
        assert {"sophisme", "qualite"} <= set(contra[0].cites)

    def test_neutral_quality_is_not_a_contradiction(self):
        # 6.0/10 sits between the weak and strong thresholds — the quality
        # axis says nothing either way, so no cross verdict exists.
        state = _violation_state()
        state.argument_quality_scores = {
            "arg_7": _q(6.0),
            "arg_1": _q(3.0),
        }
        assignments = sr.classify_specialist_roles(state)
        assert not [a for a in assignments if a.role == sr.ROLE_CONTRADICTOIRE]
        # Bilateral, as the docstring promises: arg_7's neutral quality yields
        # no cross verdict AT ALL — neither contradiction nor corroboration
        # (arg_1 at 3.0 legitimately corroborates; the assert targets arg_7).
        # The elif→else mutation (coord R883) must redden here, not pass.
        assert not [
            a
            for a in assignments
            if a.role == sr.ROLE_CORROBORANT and "arg_7" in a.cites
        ]

    def test_strong_quality_without_fallacy_is_not_a_contradiction(self):
        # One method alone is an axis result — a role needs a cross verdict.
        state = _settled_state()
        state.argument_quality_scores = {"arg_7": _q(9.0)}
        assignments = sr.classify_specialist_roles(state)
        assert not [a for a in assignments if a.role == sr.ROLE_CONTRADICTOIRE]


class TestCorroborant:
    def test_fallacy_with_weak_quality_corroborates(self):
        assignments = sr.classify_specialist_roles(_violation_state())
        corrob = [a for a in assignments if a.role == sr.ROLE_CORROBORANT]
        assert len(corrob) == 1
        assert "arg_1" in corrob[0].cites

    def test_weak_quality_without_fallacy_corroborates_nothing(self):
        state = _settled_state()
        state.argument_quality_scores = {"arg_1": _q(2.0)}
        assignments = sr.classify_specialist_roles(state)
        assert not [a for a in assignments if a.role == sr.ROLE_CORROBORANT]


class TestNonDiscriminating:
    def test_all_settled_true_axis_moves_nothing(self):
        assignments = sr.classify_specialist_roles(_violation_state())
        nd = [a for a in assignments if a.role == sr.ROLE_NON_DISCRIMINANT]
        assert any(
            "PL" in a.cites for a in nd
        ), "all-satisfiable PL is non-discriminating"

    def test_undecodable_extension_is_non_discriminating(self):
        state = _settled_state()
        state.dung_frameworks = {
            "d1": {
                "name": "verification_grounded",
                "arguments": ["arg_1"],
                "attacks": [],
                "extensions": {"weird_shape": 42},
            }
        }
        assignments = sr.classify_specialist_roles(state)
        nd = [a for a in assignments if a.role == sr.ROLE_NON_DISCRIMINANT]
        assert any("Dung grounded" in a.cites for a in nd)


class TestBudget:
    def test_each_role_is_capped(self):
        d = _base()
        args = {f"arg_{i}": "weak" for i in range(20)}
        d["identified_arguments"] = args
        d["identified_fallacies"] = {
            f"f{i}": {"target_argument_id": f"arg_{i}", "type": "ad_hominem"}
            for i in range(20)
        }
        d["argument_quality_scores"] = {
            # arg_0 at 0.6 spans the weak bar so the population is NOT
            # uniform-weak — else the #1942 non-vacuity gate would suppress
            # every corroboration and the cap would go unexercised.
            f"arg_{i}": _q(6.0 if i == 0 else 2.0)
            for i in range(20)
        }
        d["dung_frameworks"] = {
            "d1": {
                "name": "verification_grounded",
                "arguments": [f"arg_{i}" for i in range(20)],
                "attacks": [],
                "extensions": {"all_members": []},
            }
        }
        assignments = sr.classify_specialist_roles(_ns(d))
        by_role: dict = {}
        for a in assignments:
            by_role.setdefault(a.role, []).append(a)
        for role, items in by_role.items():
            assert len(items) <= sr._MAX_PER_ROLE, f"{role} exceeds the budget"


class TestActsConsumeTheHierarchy:
    def test_act2_evidence_and_prompt_carry_the_roles(self):
        evidence = build_act2_evidence(_violation_state())
        assert evidence.role_assignments, "the classifier must run on the state"
        prompt = build_act2_prompt(evidence)
        assert "RÔLES DES RÉSULTATS DE SPÉCIALISTES" in prompt
        # #2046: readable leads (label — statement), not bracket tags.
        assert "Décisif — " in prompt
        assert "Contradictoire — " in prompt
        # #3296: the role line cites its unit by the per-act letter (the
        # legend binds it); the id the classifier keyed on stays in evidence.
        assert "arg_7" in "\n".join(
            stmt for r in evidence.role_assignments for stmt in [r.statement]
        )
        assert "ancres" in prompt
        assert not re.search(r"arg_\d+", prompt)

    def test_difference_is_structural_not_decorative(self):
        """The dispatch DoD pair: same corpus ± what the axes settled.

        In the violation state the prompt carries a DÉCISIF line (a formal
        refutation exists — the narrative CAN claim a tested theory fails)
        and a CONTRADICTOIRE line. In the settled state neither line exists —
        the narrative structurally cannot claim any formal finding moves the
        judgment. The FOL axis that distinguished nothing keeps its role in the
        evidence and is not told to the writer (#4322).
        """
        violation_ev = build_act2_evidence(_violation_state())
        violation = build_act2_prompt(violation_ev)
        settled_ev = build_act2_evidence(_settled_state())
        settled = build_act2_prompt(settled_ev)
        # #2046: readable leads carry the role; the tags are gone.
        assert "Décisif — " in violation
        assert "Contradictoire — " in violation
        # The evidence keeps the identifier; its reader-facing line uses quotes.
        assert any(
            "arg_9" in r.cites and "these C" in r.statement
            for r in violation_ev.role_assignments
        )
        assert "Décisif — " not in settled
        assert "Contradictoire — " not in settled
        assert "Corroborant — " not in settled
        assert sr.ROLE_NON_DISCRIMINANT in {r.role for r in settled_ev.role_assignments}
        assert "Non discriminant — " not in settled
        # the Dung-excluded argument keeps its corpus presence in both
        # states — only the ROLE line disappears (canary discipline). #3296:
        # presence is the unit's TEXT travelling (movement + legend), the id
        # itself no longer prints.
        assert "these C" in settled

    def test_clean_state_prints_no_role_heading(self):
        """No finding, no heading: an empty section asks for a sentence about our
        instruments (#4322)."""
        prompt = build_act2_prompt(build_act2_evidence(_ns(_base())))
        assert "RÔLES DES RÉSULTATS DE SPÉCIALISTES" not in prompt
        assert "Décisif" not in prompt  # #2046: no lead without a finding

    def test_prompt_section_stays_bounded(self):
        evidence = build_act2_evidence(_violation_state())
        section = "\n".join(a.statement for a in evidence.role_assignments)
        assert len(section) <= 4 * sr._MAX_PER_ROLE * sr._STATEMENT_CAP
