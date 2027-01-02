"""#4125 - no act prompt offers « the speech holds formally » to the writer.

A consistent theory says that the few formulas translated do not contradict each
other. The record classes that result as non-discriminating (#1914); the prompts
used to supply, next to it, the sentence that turns it into a quality of the
speech. The writer copied it: 8 of 27 last acts.
"""

from types import SimpleNamespace

import pytest

from argumentation_analysis.reporting.restitution.act1_framing_plugin import (
    build_act1_evidence,
    build_act1_prompt,
)
from argumentation_analysis.reporting.restitution.act2_narrative_plugin import (
    build_act2_evidence,
    build_act2_prompt,
)
from argumentation_analysis.reporting.restitution.act3_conclusion_plugin import (
    build_act3_evidence,
    build_act3_prompt,
)

OFFERED = (
    "robustesse formelle",
    "confirme la cohérence",
    "comme PREUVE que",
    "tenue des schemes",
    # The role of the formal verdict, told even when no result decides.
    "est un APPUI",
    "Le verdict formel appuie",
)
ACTS = {
    "act1": (build_act1_evidence, build_act1_prompt),
    "act2": (build_act2_evidence, build_act2_prompt),
    "act3": (build_act3_evidence, build_act3_prompt),
}


def _state(virtuous: bool) -> SimpleNamespace:
    """Two examined units, every formal theory consistent."""
    return SimpleNamespace(
        raw_text="Le pont est ouvert. Les camions peuvent donc passer.",
        source_metadata={},
        identified_arguments={
            "arg_1": "Le pont est ouvert.",
            "arg_2": "Les camions peuvent donc passer.",
        },
        identified_fallacies=(
            {}
            if virtuous
            else {
                "f_1": {
                    "type": "Pente glissante",
                    "family": "insuffisance",
                    "target_argument_id": "arg_2",
                    "confidence": 0.8,
                    "justification": "un pas suffit à prédire la suite",
                }
            }
        ),
        analysis_coverage={"fallacy_per_argument": {"unit_ids": ["arg_1", "arg_2"]}},
        argument_quality_scores={
            "arg_1": {"overall": 7.0, "scores": {"clarte": 1.0, "pertinence": 1.0}},
            "arg_2": {"overall": 7.0, "scores": {"clarte": 1.0, "pertinence": 1.0}},
        },
        counter_arguments=[],
        dung_frameworks={},
        propositional_analysis_results=[{"satisfiable": True, "formulas": ["p"]}],
        fol_analysis_results=[{"consistent": True, "formulas": ["P(a)"]}],
        modal_analysis_results=[],
        workflow_results={},
    )


@pytest.mark.parametrize("virtuous", [True, False])
@pytest.mark.parametrize("act", sorted(ACTS))
def test_no_act_is_offered_the_claim(act: str, virtuous: bool) -> None:
    evidence_of, prompt_of = ACTS[act]
    prompt = prompt_of(evidence_of(_state(virtuous)))
    assert ("MODE VIRTUEUX" in prompt) is virtuous
    flat = " ".join(prompt.split())
    assert [w for w in OFFERED if w in flat] == []


def test_the_last_act_still_tells_a_rejected_claim() -> None:
    """The half of the rule that rests on a decisive result rides with it."""
    sentence = "isole cette revendication comme rejetée"
    state = _state(False)
    assert sentence not in build_act3_prompt(build_act3_evidence(state))
    state.argument_provenance = {
        key: {"source_quote": text} for key, text in state.identified_arguments.items()
    }
    state.dung_frameworks = {
        "fw": {
            "name": "verification_grounded",
            "arguments": ["arg_1", "arg_2"],
            "attacks": [["arg_2", "arg_1"]],
            "extensions": {"all_members": ["arg_2"]},
        }
    }
    assert sentence in build_act3_prompt(build_act3_evidence(state))


def test_the_empty_test_is_not_told_to_a_writer() -> None:
    """#4322: the line that said what the consistent sets are worth spoke of
    our instruments. It leaves with them."""
    for evidence_of, prompt_of in (ACTS["act2"], ACTS["act3"]):
        prompt = prompt_of(evidence_of(_state(True)))
        for words in ("ne distingue rien", "consistant", "Tweety"):
            assert words not in prompt.replace("(Tweety, Dung,", ""), words
