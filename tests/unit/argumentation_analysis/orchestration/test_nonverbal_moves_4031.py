from argumentation_analysis.core.shared_state import UnifiedAnalysisState
from argumentation_analysis.evaluation.sanitize_state import sanitize_state
from argumentation_analysis.orchestration.invoke_callables import (
    _extract_arguments_for_parallel,
    _normalize_items_with_quotes,
)
from argumentation_analysis.orchestration.state_writers import (
    _write_fact_extraction_to_state,
)
from argumentation_analysis.orchestration.selection import merged_population_units


def test_four_sourced_moves_reach_population_and_keep_authorship():
    quotes = [
        "[The speaker raises both hands.]",
        "[The audience applauds.]",
        "[The audience laughs.]",
        "[A voice calls out.]",
    ]
    state = UnifiedAnalysisState(" ".join(quotes))
    entries = [
        {
            "text": f"The action stages response number {i}",
            "source_quote": quote,
            "move_type": "non_verbal",
            "staged_claim": "The assembly is united",
            "move_author": "speaker" if i == 0 else "audience",
        }
        for i, quote in enumerate(quotes)
    ]
    _write_fact_extraction_to_state(
        {"arguments": _normalize_items_with_quotes(entries)}, state, {}
    )
    assert len(state.identified_arguments) == 4
    provenance = list(state.argument_provenance.values())
    assert [entry["move_author"] for entry in provenance] == [
        "speaker",
        "audience",
        "audience",
        "audience",
    ]
    assert all(
        entry["move_type"] == "non_verbal" and entry["offset"] is not None
        for entry in provenance
    )
    assert all(
        "thèse mise en scène" in text for text in state.identified_arguments.values()
    )
    assert len(merged_population_units(state)) >= 4
    fallacy_inputs = _extract_arguments_for_parallel(
        state.raw_text, {"_state_object": state}
    )
    assert any(
        "Geste non verbal (audience)" in text and "The assembly is united" in text
        for _, text in fallacy_inputs
    )
    from argumentation_analysis.reporting.restitution.act2_narrative_plugin import (
        build_act2_evidence,
        build_act2_prompt,
    )

    prompt = build_act2_prompt(build_act2_evidence(state))
    assert "Geste non verbal (audience)" in prompt
    assert "The assembly is united" in prompt
    assert "The assembly is united" not in str(
        sanitize_state(state.get_state_snapshot(summarize=False))["argument_provenance"]
    )


def test_a_gesture_without_a_claim_is_kept_for_its_function():
    quote = "[He bows.]"
    state = UnifiedAnalysisState(quote)
    move = {
        "text": "The bow closes the exchange",
        "source_quote": quote,
        "source_offset": 0,
        "move_type": "non_verbal",
        "staged_claim": "",
        "move_author": "character",
    }
    _write_fact_extraction_to_state({"arguments": [move]}, state, {})
    (text,) = state.identified_arguments.values()
    assert text.startswith("Geste non verbal (character) : The bow closes")
    assert "thèse mise en scène" not in text
    (provenance,) = state.argument_provenance.values()
    assert provenance["move_type"] == "non_verbal"
    assert "staged_claim" not in provenance


def test_rejects_unanchored_or_unattributed_and_caps_moves():
    quote = "[The speaker raises both hands.]"
    state = UnifiedAnalysisState(quote)
    valid = {
        "text": "The speaker presents the assembly as united",
        "source_quote": quote,
        "move_type": "non_verbal",
        "staged_claim": "The assembly is united",
        "move_author": "speaker",
    }
    invalid = [
        {**valid, "source_quote": "[Invented gesture.]"},
        {**valid, "move_author": ""},
    ]
    _write_fact_extraction_to_state({"arguments": invalid + [valid] * 14}, state, {})
    assert len(state.identified_arguments) == 12
    assert any(
        "non_verbal_invalid_or_over_cap=4" in value
        for value in state.analysis_tasks.values()
    )
