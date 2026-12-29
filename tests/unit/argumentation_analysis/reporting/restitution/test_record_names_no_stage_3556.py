"""#3556 — the arena and speaker records speak to the reader, not of our stages.

The writers copy the provenance label into the report. Seven of the ten texts of
cycle c29b told the reader that the arena was « inférée du texte par
l'extracteur d'enjeux »: a stage of the pipeline, which means nothing to them.
The register was printed under its English code in the same block.

Synthetic values only.
"""

import re
from types import SimpleNamespace

import pytest

from argumentation_analysis.agents.core.political.stakes_extractor import (
    EXTRACTION_PROMPT,
)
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


def _state(speakers=(), metadata=None, arena="", register=""):
    return SimpleNamespace(
        source_metadata=dict(metadata or {}),
        stakes_and_stakeholders={
            "stakes": [{"stake_type": "social", "description": "The shared well"}],
            "stakeholders": [
                {"name": name, "role": "speaker", "stance": "for"} for name in speakers
            ],
            "rhetorical_register": register,
            "discursive_arena": arena,
        },
        deanonymized=True,
    )


def _record_lines(state):
    prompts = (
        build_act1_prompt(build_act1_evidence(state)),
        build_act2_prompt(build_act2_evidence(state)),
        build_act3_prompt(build_act3_evidence(state)),
    )
    return [
        line
        for prompt in prompts
        for line in prompt.splitlines()
        if re.search(r"Arène discursive : |Locuteur : |LES ENJEUX — ", line)
    ]


@pytest.mark.parametrize(
    "state",
    [
        _state(speakers=["Voice_A"], arena="village meeting"),
        _state(),
        _state(speakers=["Voice_A", "Voice_B"], metadata={"speaker": "Voice_C"}),
    ],
    ids=["inferred", "absent", "two_names"],
)
def test_no_line_of_the_record_names_a_stage(state):
    lines = _record_lines(state)
    assert len(lines) >= 4, "the acts no longer print the record"
    assert [line for line in lines if "extracteur" in line] == []


def test_the_inference_is_still_said():
    """The stage goes, the reserve stays: the naming rules bind to it."""
    lines = _record_lines(_state(speakers=["Voice_A"], arena="village meeting"))
    inferred = [line for line in lines if "Voice_A" in line or "village" in line]
    assert inferred
    assert all("INFÉRÉE du texte" in line for line in inferred)


def _registers_of_the_prompt():
    asked = EXTRACTION_PROMPT.split('"rhetorical_register": ONE string from: ')[1]
    return [word.strip() for word in asked.split("\n")[0].split(",")]


@pytest.mark.parametrize("code", _registers_of_the_prompt())
def test_every_register_we_ask_for_is_printed_in_french(code):
    prompt = build_act1_prompt(build_act1_evidence(_state(register=code)))
    printed = re.search(r"Registre rhétorique : (.+)", prompt).group(1)
    assert printed.split()[0] != code


def test_a_register_outside_the_list_is_printed_as_recorded():
    prompt = build_act1_prompt(build_act1_evidence(_state(register="élégiaque")))
    assert "Registre rhétorique : élégiaque\n" in prompt
