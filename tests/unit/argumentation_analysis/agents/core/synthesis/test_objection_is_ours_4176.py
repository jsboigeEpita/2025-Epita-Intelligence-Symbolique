"""#4176 — a counter-argument is our objection, not a flaw found in the document.

The grounded synthesis receives counter-arguments that the pipeline wrote against
the document. Listed among its weakest points, their content reached the reader as
the writer's finding about the text.
"""

from types import SimpleNamespace

import pytest

from argumentation_analysis.agents.core.synthesis.deep_synthesis_agent import (
    DeepSynthesisAgent,
)


def _counter_lines(counters, **kwargs) -> list:
    briefing = DeepSynthesisAgent.build_artifact_briefing(
        SimpleNamespace(counter_arguments=counters), **kwargs
    )
    return [
        line
        for line in briefing.splitlines()
        if line.startswith("[artifact:counter_arguments.")
    ]


def test_every_counter_line_opens_as_ours():
    counters = [
        {"id": "ca_1", "score": 0.5, "counter_content": "invented filler one"},
        {"id": "ca_2", "score": 0.4, "counter_content": "invented filler two"},
    ]

    lines = _counter_lines(counters)

    assert len(lines) == 2
    assert all("] NOTRE OBJECTION score=" in line for line in lines)


def test_the_opening_takes_nothing_from_the_records_room():
    """The record is cut where it was cut without the opening."""
    content = "word " * 40
    counters = [{"id": "ca_1", "score": 0.5, "counter_content": content}]
    old_line = " ".join(f"score=0.5 target=unresolved — {content}".split())

    line = _counter_lines(counters, max_chars_per_item=len(old_line))[0]

    assert line == f"[artifact:counter_arguments.ca_1] NOTRE OBJECTION {old_line}"


@pytest.mark.parametrize("deanonymized", [True, False])
def test_no_prompt_line_calls_a_counter_argument_a_weakness(deanonymized):
    prompt = DeepSynthesisAgent.grounded_synthesis_prompt(deanonymized)
    assert "contre-arguments à fort score" not in prompt
    assert "point faible structurel" not in prompt
