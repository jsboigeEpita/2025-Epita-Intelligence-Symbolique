import json
from types import SimpleNamespace

import pytest

from argumentation_analysis.agents.core.reading.first_reading import build_first_reading


@pytest.mark.asyncio
async def test_sourced_evidence_is_separate_bounded_and_checked():
    text = "The report counts twenty cases. The report also counts ten remedies."
    entries = [
        {
            "reading": "Le décompte limite la conclusion.",
            "relation": "weakens",
            "quote": "The report counts twenty cases.",
        },
        {
            "reading": "Le second décompte la soutient.",
            "relation": "supports",
            "quote": "The report also counts ten remedies.",
        },
        {
            "reading": "Absent",
            "relation": "weakens",
            "quote": "An invented passage is here.",
        },
        {
            "reading": "Over the limit",
            "relation": "supports",
            "quote": "The report counts twenty cases.",
        },
    ]

    async def answer(_prompt):
        return json.dumps({"moves": [], "thesis_evidence": entries})

    result = await build_first_reading(SimpleNamespace(raw_text=text), answer)
    record = result.to_state()
    assert result.status == "ok"
    assert result.moves == []
    assert [entry["relation"] for entry in record["thesis_evidence"]] == [
        "weakens",
        "supports",
    ]
    assert record["thesis_evidence_dropped_quotes"] == 1

    from argumentation_analysis.orchestration.state_writers import (
        _write_first_reading_to_state,
    )
    from argumentation_analysis.agents.core.reading.first_reading import (
        first_reading_note,
    )
    from argumentation_analysis.reporting.restitution.pipeline_adapter import (
        build_restitution_acts,
    )
    from argumentation_analysis.evaluation.sanitize_state import sanitize_state

    state = {"act2_narrative": "Analyse."}
    _write_first_reading_to_state(record, state, {})
    assert "thesis_evidence" not in state["defining_moves"]
    assert len(state["thesis_evidence"]["items"]) == 2
    assert "The report counts twenty cases." in first_reading_note(state)
    rendered = build_restitution_acts(state).act2_narrative
    assert "pèse contre la conclusion" in rendered
    assert "The report counts twenty cases." in rendered
    assert "The report counts twenty cases." not in json.dumps(sanitize_state(state))

    from argumentation_analysis.plugins.narrative_synthesis_plugin import (
        build_narrative,
    )

    standard_render = build_narrative(
        SimpleNamespace(thesis_evidence=state["thesis_evidence"])
    )
    assert "pèse contre la conclusion" in standard_render
    assert "The report counts twenty cases." in standard_render


@pytest.mark.asyncio
async def test_unknown_relation_and_truncated_answer_do_not_become_moves():
    text = "The report counts twenty cases."
    answer_text = (
        '{"moves": [], "thesis_evidence": ['
        '{"reading":"Detail", "relation":"invalid", '
        '"quote":"The report counts twenty cases."}, '
        '{"reading":"Cut"'
    )

    async def answer(_prompt):
        return answer_text

    result = await build_first_reading(SimpleNamespace(raw_text=text), answer)
    assert result.moves == []
    assert result.thesis_evidence == []
