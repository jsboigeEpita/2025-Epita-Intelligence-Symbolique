"""Standalone synthesis must not present generated explanations as quotations."""

from types import SimpleNamespace

from argumentation_analysis.agents.core.synthesis.deep_synthesis_agent import (
    DeepSynthesisAgent,
)
from argumentation_analysis.agents.core.synthesis.deep_synthesis_models import (
    DeepSynthesisReport,
)


def test_render_uses_only_a_verified_document_passage():
    quote = "A sufficiently long exact passage from the source"
    state = SimpleNamespace(
        raw_text=f"Before. {quote}. After.",
        identified_fallacies={
            "f": {
                "type": "example",
                "problematic_quote": quote,
                "justification": "This explanation is generated.",
            }
        },
    )
    diagnoses = DeepSynthesisAgent._build_fallacy_diagnoses(state)
    rendered = DeepSynthesisAgent.render_markdown(
        DeepSynthesisReport(fallacy_diagnoses=diagnoses)
    )
    assert f'**Textual span**: "{quote}"' in rendered
    assert '**Textual span**: "This explanation' not in rendered
    assert "This explanation is generated." in rendered

    state.identified_fallacies["f"][
        "problematic_quote"
    ] = "A fabricated passage long enough"
    diagnoses = DeepSynthesisAgent._build_fallacy_diagnoses(state)
    rendered = DeepSynthesisAgent.render_markdown(
        DeepSynthesisReport(fallacy_diagnoses=diagnoses)
    )
    assert diagnoses[0].textual_span == ""
    assert "No verified document passage" in rendered
    assert '"A fabricated passage long enough"' not in rendered

    state.raw_text = f"{quote}. {quote}."
    state.identified_fallacies["f"]["problematic_quote"] = quote
    assert DeepSynthesisAgent._build_fallacy_diagnoses(state)[0].textual_span == ""
