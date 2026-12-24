# -*- coding: utf-8 -*-
"""#3560 (item 288): the Dung verdict on the central claim reaches the act.

The panel measured a recorded formal result reaching the reader only when the
writer picks it up: on one document of the c27b draws the Dung acceptance
result was credited in 4 to 5 judge passes out of 6, and one draw out of
four dropped it — the document's verdict moved with the draw (State on
#3560, 20/12). The sentence that carries it is therefore WRITTEN BY THE
CODE, after the writer, in the plain form of #4136: the passage and what the
analysis does with it, never the label.

Born red on ``main``: no act states the verdict about the claim, and the
producer writes nothing.

Synthetic texts only: no corpus text, no source name, no model call.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any, Dict, List, Optional

from argumentation_analysis.reporting.restitution import dung_claim_verdict as dcv

#: A synthetic document. The thesis is its first sentence.
DOC = (
    "The speaker opens by stating the central thesis of the whole argument. "
    "A second sentence supports that thesis with an example. "
    "A third sentence turns the argument elsewhere. "
    "A fourth sentence closes the document with a warning."
)

THESIS = "The speaker opens by stating the central thesis of the whole argument."
SUPPORT = "A second sentence supports that thesis with an example."

#: A synthetic act: one paragraph that names the thesis' passage, so the
#: sentence has a beat to close.
ACT = (
    "### Le fil de la these\n\n"
    "Le locuteur enonce d'abord son argument central : "
    "« The speaker opens by stating the central thesis of the whole argument. »\n"
    "Le reste du developpement suit.\n"
)


def _state(
    *,
    framework: Optional[Dict[str, Any]] = None,
    claim_unit: str = "arg_1",
    claim_quote: str = THESIS,
    claim_offset: int = 0,
    include_claim: bool = True,
) -> SimpleNamespace:
    """A state with one central claim, one unit and one Dung framework."""
    arguments = {
        "arg_1": "the speaker states the central thesis",
        "arg_2": "a second unit that supports the thesis",
    }
    provenance = {
        "arg_1": {
            "offset": 0,
            "source_quote": THESIS,
            "producer": "witness",
        },
        "arg_2": {
            "offset": DOC.index(SUPPORT),
            "source_quote": SUPPORT,
            "producer": "witness",
        },
    }
    moves: List[Dict[str, Any]] = []
    if include_claim:
        moves.append(
            {
                "slot": "thesis",
                "offset": claim_offset,
                "quote": claim_quote,
                "reading": "He states it.",
            }
        )
    state = SimpleNamespace(
        raw_text=DOC,
        identified_arguments=arguments,
        argument_provenance=provenance,
        defining_moves={"status": "ok", "moves": moves},
        dung_frameworks={
            "dung_1": (
                framework
                if framework is not None
                else {
                    "name": "verification_grounded",
                    "arguments": ["arg_1", "arg_2"],
                    "attacks": [],
                    "extensions": {"all_members": ["arg_1", "arg_2"]},
                }
            )
        },
    )
    return state


def _no_attack_framework() -> Dict[str, Any]:
    return {
        "name": "verification_grounded",
        "arguments": ["arg_1", "arg_2"],
        "attacks": [],
        "extensions": {"all_members": ["arg_1", "arg_2"]},
    }


def _rejection_framework() -> Dict[str, Any]:
    """``arg_2`` attacks ``arg_1``: the graph settles against the thesis."""
    return {
        "name": "verification_grounded",
        "arguments": ["arg_1", "arg_2"],
        "attacks": [["arg_2", "arg_1"]],
        "extensions": {"all_members": ["arg_2"]},
    }


def _stand_off_framework() -> Dict[str, Any]:
    """The thesis attacks itself: the graph settles nothing."""
    return {
        "name": "verification_grounded",
        "arguments": ["arg_1", "arg_2"],
        "attacks": [["arg_1", "arg_1"]],
        "extensions": {"all_members": []},
    }


# --- the verdict the graph settles -------------------------------------------


def test_the_graph_retains_the_passage_of_the_central_claim():
    state = _state(framework=_no_attack_framework())

    verdicts = dcv.dung_claim_verdicts(state)

    assert [verdict.kind for verdict in verdicts] == ["retained"]
    assert verdicts[0].roles == ("thesis",)
    assert verdicts[0].passage == THESIS


def test_the_graph_settles_against_the_claim_and_names_the_opposing_passage():
    state = _state(framework=_rejection_framework())

    verdicts = dcv.dung_claim_verdicts(state)

    assert [verdict.kind for verdict in verdicts] == ["rejected"]
    assert verdicts[0].passage == THESIS
    assert verdicts[0].opposing_passage == SUPPORT


def test_a_stand_off_is_not_a_verdict():
    """#3153: the graph that settles nothing against a passage says so."""
    state = _state(framework=_stand_off_framework())

    assert dcv.dung_claim_verdicts(state) == []


def test_a_claim_the_graph_does_not_decide_carries_nothing():
    """An honest absence is not a verdict: the passage is not a node."""
    framework = _no_attack_framework()
    framework["arguments"] = ["arg_2"]
    framework["extensions"] = {"all_members": ["arg_2"]}
    state = _state(framework=framework)

    assert dcv.dung_claim_verdicts(state) == []


def test_a_state_without_a_dung_framework_carries_nothing():
    state = _state()
    state.dung_frameworks = {}

    assert dcv.dung_claim_verdicts(state) == []


def test_a_passage_the_document_does_not_carry_carries_nothing():
    state = _state()
    state.argument_provenance["arg_1"][
        "source_quote"
    ] = "a passage the document does not carry"

    assert dcv.dung_claim_verdicts(state) == []


# --- the sentence the code writes --------------------------------------------


def test_the_sentence_names_the_passage_and_never_the_label():
    state = _state(framework=_no_attack_framework())

    verdict = dcv.dung_claim_verdicts(state)[0]
    sentence = dcv.render_dung_claim_sentence(verdict)

    assert THESIS.rstrip(".") in sentence
    assert "arg_1" not in sentence
    assert "grounded" not in sentence
    assert "extension accept" not in sentence


def test_the_opposition_names_the_two_passages():
    state = _state(framework=_rejection_framework())

    verdict = dcv.dung_claim_verdicts(state)[0]
    sentence = dcv.render_dung_claim_sentence(verdict)

    assert THESIS.rstrip(".") in sentence
    assert SUPPORT.rstrip(".") in sentence


def test_the_act_receives_the_sentence_and_keeps_its_prose():
    state = _state(framework=_no_attack_framework())

    narrative, motif = dcv.apply_dung_claim_sentences(ACT, state)

    assert THESIS.rstrip(".") in narrative
    assert "Le reste du developpement suit." in narrative
    assert "1 ecrit" in motif or "1 écrit" in motif


def test_the_sentence_is_written_once():
    state = _state(framework=_no_attack_framework())

    once, _ = dcv.apply_dung_claim_sentences(ACT, state)
    twice, motif = dcv.apply_dung_claim_sentences(once, state)

    assert twice == once
    assert "deja presente" in motif or "déjà présente" in motif


def test_without_the_pass_the_act_says_nothing_of_the_verdict():
    """The mutation control: the act on its own carries no verdict."""
    state = _state(framework=_no_attack_framework())

    assert "L'analyse retient" not in ACT
    assert dcv.dung_claim_verdicts(state)


def test_a_state_without_a_verdict_leaves_the_act_untouched():
    state = _state(framework=_stand_off_framework())

    narrative, motif = dcv.apply_dung_claim_sentences(ACT, state)

    assert narrative == ACT
    assert motif == ""


def test_the_act_must_read_as_it_did_without_the_sentence():
    """The reading guards decide: a sentence they refuse is not written."""
    state = _state(framework=_no_attack_framework())
    noisy = ACT + ("arg_1\n" * 3)

    narrative, motif = dcv.apply_dung_claim_sentences(noisy, state)

    if narrative != noisy:
        assert "L'analyse retient" in narrative
    else:
        assert "refus" in motif
