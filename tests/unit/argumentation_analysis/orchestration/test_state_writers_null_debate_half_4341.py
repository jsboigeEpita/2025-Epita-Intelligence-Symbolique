"""#4341 — a null half of an exchange is an empty text, never the word "None".

The writer read each half with ``str(ex.get("agent_a_point", ""))``. The
default only fires when the **key is missing**: a ``null`` value makes ``.get``
return ``None``, and ``str(None)`` is the four letters ``None`` — an argument
like any other, counted by the readers and drawn as text.

These tests feed the writer the three shapes (written half, null half, missing
half) and require the null half to be stored exactly like the missing one.
"""

from __future__ import annotations

from typing import Any, Dict, List

from argumentation_analysis.orchestration.state_writers import _write_debate_to_state


class _RecordingState:
    """Minimal state double: records what the writer stores."""

    def __init__(self) -> None:
        self.debate_transcripts: List[Dict[str, Any]] = []

    def add_debate_transcript(
        self, topic: str, exchanges: List[Dict[str, Any]], winner=None
    ) -> str:
        self.debate_transcripts.append(
            {
                "id": f"debate_{len(self.debate_transcripts)}",
                "topic": topic,
                "exchanges": exchanges,
                "winner": winner,
            }
        )
        return self.debate_transcripts[-1]["id"]


def _stored(exchange: Dict[str, Any]) -> Dict[str, Any]:
    state = _RecordingState()
    output = {"llm_debate_assessment": {"key_exchanges": [dict(exchange)]}}
    _write_debate_to_state(output, state, {"input_data": "x"})
    return state.debate_transcripts[0]["exchanges"][0]


class TestANullHalfIsAnEmptyText:
    def test_a_null_rebuttal_is_not_the_word_none(self):
        stored = _stored({"agent_a_point": "a point", "agent_b_rebuttal": None})
        assert stored["rebuttal"] == ""
        assert stored["rebuttal"] != "None"

    def test_a_null_point_is_not_the_word_none(self):
        stored = _stored({"agent_a_point": None, "agent_b_rebuttal": "a reply"})
        assert stored["point"] == ""
        assert stored["point"] != "None"

    def test_a_null_half_is_stored_like_a_missing_one(self):
        null_half = _stored({"agent_a_point": "a point", "agent_b_rebuttal": None})
        missing_half = _stored({"agent_a_point": "a point"})
        assert null_half["rebuttal"] == missing_half["rebuttal"] == ""

    def test_the_written_half_is_untouched(self):
        stored = _stored({"agent_a_point": "a point", "agent_b_rebuttal": None})
        assert stored["point"] == "a point"

    def test_no_stored_half_carries_the_word_none(self):
        state = _RecordingState()
        output = {
            "llm_debate_assessment": {
                "key_exchanges": [
                    {"agent_a_point": "a point", "agent_b_rebuttal": None},
                    {"agent_a_point": None, "agent_b_rebuttal": "a reply"},
                    {"agent_a_point": "a whole point"},
                ]
            }
        }
        _write_debate_to_state(output, state, {"input_data": "x"})
        exchanges = state.debate_transcripts[0]["exchanges"]
        assert len(exchanges) == 3
        for entry in exchanges:
            assert "None" not in (entry["point"], entry["rebuttal"])
