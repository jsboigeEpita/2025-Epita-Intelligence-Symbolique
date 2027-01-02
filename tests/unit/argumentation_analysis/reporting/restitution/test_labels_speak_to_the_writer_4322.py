"""#4322 — the writers receive no word of our controls.

On the ten states of a panel cycle, the prompts of the three acts said 466 times
« non vérifié », « produit par un générateur », « savoir du modèle » or « donnée
vérifiée ». The reports repeated it: 58 to 82 sentences told the reader what our
controls had not done. A label now says how to write the thing; what the reader
has to know is said once, by code, at the head of the map.

One label keeps its words, the objection's. Without them the writers state more
objections as facts of the report: measured twice, on two other wordings.

Synthetic text only. No model call, no network, no JVM.
"""

from __future__ import annotations

import re
from types import SimpleNamespace
from typing import Any, Dict, Optional

import pytest

from argumentation_analysis.agents.core.synthesis.deep_synthesis_agent import (
    DeepSynthesisAgent,
    _six_section_naming_line,
)
from argumentation_analysis.reporting.restitution.act1_framing_plugin import (
    _META_PLACEHOLDER,
    build_act1_evidence,
    build_act1_prompt,
)
from argumentation_analysis.reporting.restitution.act2_narrative_plugin import (
    _UNSOURCED_CLAIM_TAG,
    build_act2_evidence,
    build_act2_prompt,
)
from argumentation_analysis.reporting.restitution.act3_conclusion_plugin import (
    build_act3_evidence,
    build_act3_prompt,
)
from argumentation_analysis.reporting.restitution.reference_map import fill, join

#: What the prompts said of our controls before #4322.
OUR_CONTROLS = re.compile(
    r"(?:non|jamais|pas(?: été)?|n'a) vérifi|vérifiée contre|donnée vérifiée"
    r"|générateur|agent de débat|non sourc"
    r"|(?:savoir|connaissance) du modèle|lecture de modèle"
    r"|provenance (?:étiquet|comprise)",
    re.IGNORECASE,
)

FIRST = "La digue protège le port depuis la grande crue."
SECOND = "Le conseil doit donc voter les travaux cette année."
OBJECTION = "La crue de référence date d'avant la construction du barrage."
REPLY = "The dike was already repaired, so the vote settles nothing."


def _state(metadata: Optional[Dict[str, Any]] = None, **over: Any) -> SimpleNamespace:
    fields: Dict[str, Any] = dict(
        raw_text=f"{FIRST} {SECOND}",
        source_metadata=(
            {"speaker": "Orateur_A", "era": "unknown", "discourse_type": "politique"}
            if metadata is None
            else metadata
        ),
        stakes_and_stakeholders={
            "stakes": ["la protection du port"],
            "stakeholders": [
                {"name": "Orateur_A", "role": "speaker", "stance": "pour"},
                {"name": "Conseil_B", "role": "audience", "stance": "uncommitted"},
            ],
            "rhetorical_register": "",
            "discursive_arena": "séance du conseil",
        },
        deanonymized=True,
        identified_arguments={"arg_1": FIRST, "arg_2": SECOND},
        argument_provenance={
            "arg_1": {"offset": 0, "source_quote": FIRST},
            "arg_2": {"offset": len(FIRST) + 1, "source_quote": SECOND},
        },
        identified_fallacies={},
        argument_quality_scores=None,
        propositional_analysis_results=None,
        fol_analysis_results=None,
        modal_analysis_results=None,
        counter_arguments=[
            {
                "id": "ca_1",
                "target_arg_id": "arg_1",
                "strategy": "counter-example",
                "counter_content": OBJECTION,
                "outside_fact": "la date du barrage",
                "score": 0.5,
            }
        ],
        debate_transcripts=[
            {"topic": "t", "exchanges": [{"point": SECOND, "rebuttal": REPLY}]}
        ],
        historical_context={
            "situation": "Les ports voisins ont déjà relevé leurs digues.",
            "items": [{"claim": "Une crue a précédé le débat.", "confidence": 0.8}],
            "blind_spot": "Le coût des travaux.",
        },
        strategic_read={
            "players": [
                {"name": "Conseil_B", "role": "décideur", "stance": "uncommitted"},
                {
                    "name": "Armateurs_C",
                    "role": "usagers",
                    "stance": "for",
                    "named_offset": 0,
                },
            ],
            "options": ["voter", "attendre"],
            "reading": "Le vote dépend du calendrier.",
            "blind_spot": "Les riverains.",
        },
        semantic_index_refs=[
            {
                "document_id": "doc_Z",
                "start": 10,
                "end": 90,
                "score": 0.91,
                "verified": True,
            }
        ],
    )
    fields.update(over)
    return SimpleNamespace(**fields)


def _prompts(state: SimpleNamespace) -> Dict[str, str]:
    return {
        "act1": build_act1_prompt(build_act1_evidence(state)),
        "act2": build_act2_prompt(build_act2_evidence(state)),
        "act3": build_act3_prompt(build_act3_evidence(state)),
    }


@pytest.mark.parametrize("act", ["act1", "act2", "act3"])
@pytest.mark.parametrize("speaker", ["recorded", "inferred", "none"])
def test_no_prompt_names_a_control_of_ours(act, speaker):
    state = {
        "recorded": _state(),
        "inferred": _state(metadata={"speaker": "unknown"}),
        "none": _state(metadata={}, stakes_and_stakeholders={}),
    }[speaker]
    lines = _prompts(state)[act].splitlines()
    # The objection's line and the rule that explains its label: kept on purpose.
    kept = [line for line in lines if _UNSOURCED_CLAIM_TAG in line]
    assert len(kept) == (2 if act == "act2" else 0)
    rest = "\n".join(line for line in lines if line not in kept)
    assert [m.group(0) for m in OUR_CONTROLS.finditer(rest)] == []


def test_the_state_reaches_every_channel_a_label_was_attached_to():
    """Non-vacuity of the test above: each record is in its prompt."""
    prompts = _prompts(_state())
    assert "Armateurs_C" in prompts["act1"]
    assert "Une crue a précédé le débat." in prompts["act1"]
    assert "doc_Z" in prompts["act1"]
    assert OBJECTION in prompts["act2"]
    assert REPLY in prompts["act3"]
    assert "Le coût des travaux." in prompts["act3"]


def test_the_label_still_tells_what_kind_of_thing_it_is():
    """The words of our controls left; the difference they carried did not."""
    prompts = _prompts(_state())
    act1, act2, act3 = prompts["act1"], prompts["act2"], prompts["act3"]
    assert "position connue par ailleurs, sans citation du texte" in act1
    assert "connue par ailleurs : ce n'est JAMAIS le contenu du texte" in act1
    line = next(ln for ln in act2.splitlines() if OBJECTION in ln)
    assert "objection" in line.replace(OBJECTION, "")
    assert "s'appuie sur un fait que le texte ne donne pas" in act2
    line = next(ln for ln in act3.splitlines() if REPLY in ln)
    assert "réplique du débat, à discuter" in line
    assert "jamais un contenu du texte" in act3


def test_an_inferred_name_is_told_from_a_recorded_one():
    def line(state):
        prompt = _prompts(state)["act1"]
        return next(ln for ln in prompt.splitlines() if "Locuteur : " in ln)

    assert "INFÉRÉE" not in line(_state())
    assert "INFÉRÉE du texte" in line(_state(metadata={"speaker": "unknown"}))


def test_an_empty_field_is_not_handed_over():
    """Two first paragraphs in three told the reader which field is empty."""
    for act in ("act1", "act3"):
        prompt = _prompts(_state())[act]
        assert "politique" in prompt
        assert _META_PLACEHOLDER not in prompt, act


def test_the_synthesis_is_not_asked_to_say_where_the_name_comes_from():
    for text in (
        DeepSynthesisAgent._SPEAKER_LINE_TAIL,
        DeepSynthesisAgent._RULE5_SPEAKER_LINE,
        _six_section_naming_line(True),
    ):
        assert "provenance" not in text
        assert "infer" in text.lower() or "inféré" in text.lower()


def test_the_map_says_it_once_to_the_reader():
    state = {
        "raw_text": f"{FIRST} {SECOND}",
        "identified_arguments": {"arg_1": FIRST, "arg_2": SECOND},
        "argument_provenance": _state().argument_provenance,
        "counter_arguments": _state().counter_arguments,
    }
    reading = {
        "mouvements": [
            {"start": 0, "debut": FIRST, "role": "these_centrale"},
            {"start": len(FIRST) + 1, "debut": SECOND, "role": "pilier"},
        ]
    }
    movements, _, _, unplaced = join(state, reading)
    text, _, _ = fill(reading, movements, unplaced, 10000)
    assert OBJECTION in text
    assert text.count("Les objections sont celles de l'analyse, pas des faits") == 1
    assert text.count("Aucune source n'a été consultée") == 1
