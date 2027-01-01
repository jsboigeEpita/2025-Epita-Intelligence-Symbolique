"""Standalone synthesis must not present generated explanations as quotations."""

import json
from types import SimpleNamespace

import pytest

from scripts.panel import replay_deep_synthesis_spans_4400 as replay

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


def test_multiline_source_span_stays_on_one_quoted_line():
    quote = "A sufficiently long passage\n\ncontinued on a separate paragraph"
    state = SimpleNamespace(
        raw_text=f"Before. {quote}. After.",
        identified_fallacies={
            "f": {
                "type": "example",
                "problematic_quote": quote,
                "justification": "Analysis.",
            }
        },
    )
    diagnoses = DeepSynthesisAgent._build_fallacy_diagnoses(state)
    assert diagnoses[0].textual_span == quote
    rendered = DeepSynthesisAgent.render_markdown(
        DeepSynthesisReport(fallacy_diagnoses=diagnoses)
    )
    assert (
        '> **Textual span**: "A sufficiently long passage continued on a separate paragraph"'
        in rendered.splitlines()
    )


def test_replay_counts_source_membership_and_refuses_empty_input(tmp_path, capsys):
    with pytest.raises(SystemExit):
        replay.main([str(tmp_path)])
    quote = "A sufficiently long exact passage from the source"
    state = {
        "raw_text": quote,
        "identified_fallacies": {
            "f": {"type": "example", "problematic_quote": quote},
            "g": {"type": "example", "problematic_quote": "fabricated"},
        },
    }
    (tmp_path / "state_full_one.json").write_text(json.dumps(state), encoding="utf-8")
    assert replay.main([str(tmp_path)]) == 0
    assert capsys.readouterr().out.strip() == (
        "states=1 diagnoses=2 in_document=1 withheld=1 not_in_document=0 unknown=0"
    )
