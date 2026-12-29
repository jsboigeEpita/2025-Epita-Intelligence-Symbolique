"""#1911 — the global synthesis's structured findings reach Acts II/III.

The projection channel: ``global_projection.project_global_findings`` derives
bounded, cited findings (the cross-axis convergences) from lower-level state; both acts carry them into their conducted prompts.

What these tests pin (#1911 DoD):

* the schema — every finding is a named kind with non-empty anchors, never a
  text blob, never a boolean;
* traceability — a convergence cites the argument AND the independent methods;
* the measurable difference — same lower-level state ± the flagged axes yields
  prompts that differ substantively (an anchored convergence line vs the honest
  absence line), not decoratively;
* the budget — the rendered section stays bounded whatever the corpus size.
"""

from __future__ import annotations

import re
from types import SimpleNamespace

import pytest

from argumentation_analysis.reporting.restitution import global_projection as gp
from argumentation_analysis.reporting.restitution.act2_narrative_plugin import (
    build_act2_evidence,
    build_act2_prompt,
)
from argumentation_analysis.reporting.restitution.act3_conclusion_plugin import (
    build_act3_evidence,
    build_act3_prompt,
)


def _flagged_state() -> SimpleNamespace:
    """Synthetic state (privacy HARD — opaque ids, no corpus tokens) where
    arg_7 is flagged by THREE independent methods (fallacy, low quality,
    counter-argument) while arg_1 is clean, and the deep synthesis left its
    value gates in the workflow bag.

    #3145 shaping: the quality entries carry per-virtue ``scores`` (#1942 —
    a bare ``overall`` has no fraction, the signal stays dead) with arg_1
    spanning the weak bar to open the non-vacuity gate, and the counter
    phase's recorded sample shows the axis discriminates (arg_1, sampled,
    got no counter) so the counter counts as independent."""
    return SimpleNamespace(
        identified_arguments={"arg_1": "these clean", "arg_7": "these weak"},
        identified_fallacies={
            "f1": {"target_argument_id": "arg_7", "type": "ad_hominem"}
        },
        argument_quality_scores={
            "arg_7": {"scores": {"clarte": 0.3, "coherence": 0.3}, "overall": 0.6},
            "arg_1": {"scores": {"clarte": 0.7, "coherence": 0.7}, "overall": 1.4},
        },
        counter_arguments=[{"target_arg_id": "arg_7", "counter_content": "c"}],
        jtms_beliefs={},
        dung_frameworks={},
        analysis_coverage={
            "counter": {
                "k": 2,
                "N": 2,
                "bands_covered": 3,
                "bands_total": 3,
                "unit_ids": ["arg_7", "arg_1"],
            }
        },
        workflow_results={"deep_synthesis_value_gates": {"VG1": True, "VG2": False}},
    )


def _clean_state() -> SimpleNamespace:
    """Same shape, no signal: no finding may emerge (honest absence).

    ``arg_7`` stays IN the corpus (with no flagging signal) so that its
    absence from the findings proves convergence-absence, not
    argument-absence — otherwise ``"arg_7" not in clean`` could pass for
    the wrong reason (R881 review finding).
    """
    return SimpleNamespace(
        identified_arguments={"arg_1": "these clean", "arg_7": "these clean"},
        identified_fallacies={},
        argument_quality_scores={},
        counter_arguments=[],
        jtms_beliefs={},
        dung_frameworks={},
        workflow_results={},
    )


class TestSchema:
    def test_every_finding_cites_its_anchors(self):
        findings = gp.project_global_findings(_flagged_state())
        assert findings, "fixture must produce findings"
        for f in findings:
            assert f.kind == "convergence"
            assert f.cites, f"a {f.kind} finding without anchors is untraceable"
            assert f.statement

    def test_not_a_boolean_not_a_blob(self):
        for f in gp.project_global_findings(_flagged_state()):
            assert isinstance(f, gp.GlobalFinding)
            assert len(f.statement) <= gp._STATEMENT_CAP


class TestTraceability:
    def test_convergence_cites_argument_and_methods(self):
        findings = gp.project_global_findings(_flagged_state())
        conv = [f for f in findings if f.kind == "convergence"]
        assert len(conv) == 1
        f = conv[0]
        assert "arg_7" in f.cites
        # three independent methods flagged the argument; the finding must name
        # at least the methods, not just the count
        methods = [c for c in f.cites if c != "arg_7"]
        assert len(methods) >= 2
        assert "arg_1" not in f.cites, "a clean argument must not be cited"

    @pytest.mark.parametrize("make_state", (_flagged_state, _clean_state))
    def test_our_own_checks_reach_no_writer(self, make_state):
        """#4322 — the deep synthesis grades its own page with four checks.
        Handed to both writers as evidence, they fed sentences about us."""
        without, with_checks = make_state(), make_state()
        without.workflow_results = {}
        with_checks.workflow_results = {
            "deep_synthesis_value_gates": {"VG1": True, "VG2": {"passed": False}}
        }
        assert gp.project_global_findings(with_checks) == gp.project_global_findings(
            without
        )
        for evidence, prompt in (
            (build_act2_evidence, build_act2_prompt),
            (build_act3_evidence, build_act3_prompt),
        ):
            assert prompt(evidence(with_checks)) == prompt(evidence(without))


class TestHonestAbsence:
    def test_clean_state_yields_no_findings(self):
        assert gp.project_global_findings(_clean_state()) == []

    def test_single_signal_is_not_a_global_finding(self):
        # One method flagging an argument is an axis result the acts already
        # carry through their per-axis extractors — the projection must not
        # re-badge it as global convergence.
        state = _flagged_state()
        state.argument_quality_scores = {}
        state.counter_arguments = []
        kinds = {f.kind for f in gp.project_global_findings(state)}
        assert "convergence" not in kinds


class TestBudget:
    def test_convergences_are_capped(self):
        args = {f"arg_{i}": "weak" for i in range(20)}
        state = SimpleNamespace(
            identified_arguments=args,
            identified_fallacies={
                f"f{i}": {"target_argument_id": f"arg_{i}", "type": "ad_hominem"}
                for i in range(20)
            },
            argument_quality_scores={
                # #1942: honest post-#1923 shape (``scores`` present) and a
                # population that spans the weak bar (arg_0 at 0.6) — a
                # uniform-weak population would trip the non-vacuity gate
                # and suppress the qualite convergence signal entirely.
                f"arg_{i}": {
                    "overall": 6.0 if i == 0 else 2.0,
                    "scores": {f"vertu_{j}": 0.5 for j in range(10)},
                }
                for i in range(20)
            },
            counter_arguments=[],
            jtms_beliefs={},
            dung_frameworks={},
            workflow_results={},
        )
        findings = gp.project_global_findings(state)
        conv = [f for f in findings if f.kind == "convergence"]
        assert len(conv) == gp._MAX_CONVERGENCE_FINDINGS
        # each rendered line stays one bounded line
        for f in findings:
            assert len(f.statement) <= gp._STATEMENT_CAP


class TestActsConsumeTheProjection:
    def test_act3_evidence_and_prompt_carry_the_projection(self):
        evidence = build_act3_evidence(_flagged_state())
        assert evidence.global_findings, "the collector must run on the state"
        prompt = build_act3_prompt(evidence)
        assert "CONVERGENCES GLOBALES" in prompt
        # #3296 — the machine id stays in the evidence layer (the finding's
        # statement names it); the writer's prompt names the unit by its
        # per-act letter, so the prompt assertion rides the finding's line.
        assert "arg_7" in "\n".join(f.statement for f in evidence.global_findings)
        assert "méthodes indépendantes convergent" in prompt
        assert "arg_7" not in prompt
        assert "ancres" in prompt

    def test_act2_evidence_and_prompt_carry_the_projection(self):
        evidence = build_act2_evidence(_flagged_state())
        assert evidence.global_findings
        prompt = build_act2_prompt(evidence)
        assert "CONVERGENCES GLOBALES" in prompt
        # #3296 — same split as Acte III above: the id is evidence-layer
        # vocabulary, the prompt carries the labelled line.
        assert "arg_7" in "\n".join(f.statement for f in evidence.global_findings)
        assert "méthodes indépendantes convergent" in prompt
        assert "arg_7" not in prompt

    def test_difference_is_substantive_not_decorative(self):
        """The DoD pair: same shape ± the flagged axes.

        The flagged-state prompt carries the anchored convergence line (the
        argument, named by its per-act letter, + the independent methods) and
        the honest-absence variant does not; the clean prompt instead carries
        the explicit absence line. That is a difference in what the conclusion
        can CLAIM, not a decorative « a synthesis exists » sentence.

        #3296 note: no prompt prints ``arg_N`` any more (the letter table
        relabels the writer's whole view), so the id is measured at the
        evidence layer where it lives, and the prompt halves assert the
        finding's line and the absence of a FINDING — the convergence block
        of the clean prompt carries no anchor at all.
        """
        flagged_ev = build_act3_evidence(_flagged_state())
        flagged = build_act3_prompt(flagged_ev)
        clean = build_act3_prompt(build_act3_evidence(_clean_state()))
        assert "arg_7" in "\n".join(f.statement for f in flagged_ev.global_findings)
        assert "méthodes indépendantes convergent" in flagged
        assert "méthodes indépendantes convergent" not in clean
        # the clean prompt's convergence block names no anchor
        conv_block = clean.split("CONVERGENCES GLOBALES")[1].split("[")[0]
        assert not re.search(r"arg_\d+", conv_block)
        assert "aucune convergence inter-axes" in clean

    def test_prompt_section_stays_bounded(self):
        evidence = build_act3_evidence(_flagged_state())
        section = "\n".join(f.statement for f in evidence.global_findings)
        assert len(section) <= 6 * gp._STATEMENT_CAP
