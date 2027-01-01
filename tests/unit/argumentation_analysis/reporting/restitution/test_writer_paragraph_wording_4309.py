"""#4309: rich synthetic writer inputs do not expose internal beat vocabulary."""

from types import SimpleNamespace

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
from tests.unit.argumentation_analysis.reporting.restitution.test_act1_framing_plugin import (
    _political_state,
)
from tests.unit.argumentation_analysis.reporting.restitution.test_act2_narrative_plugin import (
    _rich_state as act2_state,
)
from tests.unit.argumentation_analysis.reporting.restitution.test_act3_conclusion_plugin import (
    _rich_state as act3_state,
)


def test_rich_writer_prompts_use_paragraph_for_report_parts():
    fields = vars(_political_state()) | vars(act2_state()) | vars(act3_state())
    state = SimpleNamespace(**fields)
    prompts = (
        build_act1_prompt(build_act1_evidence(state)),
        build_act2_prompt(build_act2_evidence(state)),
        build_act3_prompt(build_act3_evidence(state)),
    )
    assert all("battement" not in prompt.lower() for prompt in prompts)
    assert "Quatre paragraphes en prose" in prompts[0]
    assert "a droit à un paragraphe" in prompts[1]
    assert "Trois paragraphes en prose" in prompts[2]
