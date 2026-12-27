"""#4176 — a counter-argument is our objection, not a flaw found in the document.

The grounded synthesis receives counter-arguments that the pipeline wrote against
the document. Listed among its weakest points, their content reached the reader as
the writer's finding about the text.
"""

import pytest

from argumentation_analysis.agents.core.synthesis.deep_synthesis_agent import (
    DeepSynthesisAgent,
)


@pytest.mark.parametrize("deanonymized", [True, False])
def test_the_writer_is_told_an_objection_is_ours(deanonymized):
    prompt = DeepSynthesisAgent.grounded_synthesis_prompt(deanonymized)
    assert "NOTRE objection" in prompt


@pytest.mark.parametrize("deanonymized", [True, False])
def test_no_line_calls_a_counter_argument_a_weakness(deanonymized):
    prompt = DeepSynthesisAgent.grounded_synthesis_prompt(deanonymized)
    assert "contre-arguments à fort score" not in prompt
    assert "point faible structurel" not in prompt
