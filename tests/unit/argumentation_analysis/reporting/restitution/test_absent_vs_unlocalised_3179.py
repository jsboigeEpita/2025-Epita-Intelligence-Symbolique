"""#3179/#4207 — contradictory modal sets no longer reach Act II anchors."""

from __future__ import annotations

from types import SimpleNamespace

from argumentation_analysis.reporting.restitution.act2_narrative_plugin import (
    build_act2_evidence,
    build_act2_prompt,
)
from argumentation_analysis.reporting.restitution.act_reader_contract_check import (
    check_act_reader_contract,
)

from .test_act_reader_contract_check_1914 import _GOOD_ACT3, _body

_COMPOUND = [
    "forall x (humain(x) -> mortel(x))",
    "humain(socrate) & sage(socrate)",
    "mortel(socrate) -> !immortel(socrate)",
    "forall x (sage(x) -> respecte(x, socrate))",
    "respecte(platon, socrate) | !respecte(platon, socrate)",
    "exists y (disciple(y, socrate) & jeune(y))",
    "disciple(platon, socrate) -> jeune(platon)",
    "!jeune(platon) -> !disciple(platon, socrate)",
    "forall x (jeune(x) -> !sage(x))",
    "sage(platon) | !sage(platon)",
    "mortel(platon) & humain(platon)",
    "humain(platon) -> existe_esprit(platon)",
    "!(existe_esprit(platon) & mortel(platon))",
    "existe_esprit(platon) -> !mortel(platon)",
    "forall x (mortel(x) -> fini(x))",
    "fini(platon) | infini(platon)",
    "!(fini(platon) & infini(platon))",
    "infini(platon) -> !fini(platon)",
]

assert len(_COMPOUND) == 18


def _state(modal_records):
    return SimpleNamespace(
        identified_arguments={"arg_1": "these A"},
        identified_fallacies={},
        argument_quality_scores={},
        counter_arguments=[],
        jtms_beliefs={},
        dung_frameworks={},
        propositional_analysis_results=[],
        fol_analysis_results=[],
        modal_analysis_results=modal_records,
        workflow_results={},
    )


class TestContradictoryTranslation:
    """Neither real compound formulas nor placeholders become an act finding."""

    def test_compound_conflict_has_no_anchor_and_is_counted_once(self):
        from argumentation_analysis.reporting.restitution.reading_record import (
            build_reading_record,
            format_reader_bounds_passage,
        )

        # #4301 — a modal base holds a modal operator: the contradiction is
        # then read in the modal register.
        state = _state(
            [{"valid": False, "formulas": ["<>[](p => q)", *list(_COMPOUND)]}]
        )
        evidence = build_act2_evidence(state)
        assert not [f for f in evidence.formal_findings if f.kind == "modal"]
        assert "  - logique modale :" not in build_act2_prompt(evidence)
        bounds = format_reader_bounds_passage(build_reading_record(state))
        assert bounds.count("Nos traductions en logique contiennent") == 1
        assert "C'est une limite de notre traduction" in bounds

    def test_placeholder_conflict_has_no_anchor_or_fabricated_content(self):
        state = _state(
            [
                {
                    "valid": False,
                    # #4301 — a modal base holds a modal operator; the
                    # placeholder keeps its « CL( » shape.
                    "formulas": ["CL(0 conditionals): [] no clause recorded"],
                }
            ]
        )
        evidence = build_act2_evidence(state)
        assert not [f for f in evidence.formal_findings if f.kind == "modal"]
        assert "  - logique modale :" not in build_act2_prompt(evidence)


class TestReaderContract:
    """#3189 rework (R1109): the reader-side criterion 2 exempts the #3179
    anchor's own wording, exactly like « non disponible » before it — a
    sentence restating « conflit non localisé » without a change-verb is the
    honest absence the anchor teaches, not a badge."""

    # Mirrors what a writer following the anchor's teaching produces: a formal
    # citation, a named tested content, the #3179 absence wording — and NO
    # change-verb (the verdict rightly does not localise on any inference).
    _NOT_LOCALISED = (
        "## Acte II — Récit dialectique\n\n"
        "Le solveur Tweety a éprouvé les formules de l'axe FOL, mais le "
        "conflit est non localisé : aucune paire de formules ne porte la "
        "contradiction.\n"
    )

    def test_the_anchor_wording_without_a_change_verb_is_compliant(self):
        findings = check_act_reader_contract(_body(self._NOT_LOCALISED, _GOOD_ACT3))
        assert not [f for f in findings if f.criterion == 2], findings

    def test_the_same_citation_without_the_absence_wording_is_flagged(self):
        act2 = (
            "## Acte II — Récit dialectique\n\n"
            "Le solveur Tweety a éprouvé les formules de l'axe FOL pour ce "
            "mouvement.\n"
        )
        findings = check_act_reader_contract(_body(act2, _GOOD_ACT3))
        c2 = [f for f in findings if f.criterion == 2]
        assert c2, "the same citation without an absence is still a badge"
        assert c2[0].kind == "formal_citation_without_change", findings
