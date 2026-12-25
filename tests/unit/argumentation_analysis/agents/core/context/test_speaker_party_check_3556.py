"""Synthetic passage-validation witnesses for the optional #3556 check."""

import json
from types import SimpleNamespace

import pytest

from argumentation_analysis.agents.core.context.speaker_party_check import (
    check_document,
    verified_entries,
)


def test_check_record_is_serialized_but_removed_from_sanitized_state():
    from argumentation_analysis.core.shared_state import UnifiedAnalysisState
    from argumentation_analysis.evaluation.sanitize_state import sanitize_state

    state = UnifiedAnalysisState("A document.")
    record = {"status": "ok", "speaker": {"quote": "A document."}}
    state.speaker_party_check = record
    state.speaker_party_check_armed = "on"
    serialized = json.loads(state.to_json())
    assert serialized["speaker_party_check"] == record
    restored = UnifiedAnalysisState.from_dict(serialized)
    assert restored.speaker_party_check == record
    assert restored.speaker_party_check_armed == "on"
    assert "speaker_party_check" not in sanitize_state(state.get_state_snapshot())


def test_normalized_quote_is_reconstructed_from_document():
    document = "The council’s\nmeeting begins."
    payload = {"parties": [{"n": 1, "quote": "The council's meeting begins.", "words": "council"}]}
    entries = verified_entries(document, payload, "parties", 1)
    assert entries[0]["quote"] == "The council’s\nmeeting begins"
    payload["parties"][0]["words"] = "council's"
    assert verified_entries(document, payload, "parties", 1) == []


def test_setup_arm_defaults_off_and_context_wins(monkeypatch):
    from argumentation_analysis.orchestration.unified_pipeline import (
        _resolve_speaker_party_check,
    )

    monkeypatch.delenv("ARGUMENTATION_SPEAKER_PARTY_CHECK", raising=False)
    assert _resolve_speaker_party_check(None) == ""
    monkeypatch.setenv("ARGUMENTATION_SPEAKER_PARTY_CHECK", "on")
    assert _resolve_speaker_party_check(None) == "on"
    assert _resolve_speaker_party_check({"speaker_party_check": "off"}) == ""
    with pytest.raises(ValueError):
        _resolve_speaker_party_check({"speaker_party_check": "invalid"})


def test_act1_check_distinguishes_character_and_party_position():
    from argumentation_analysis.reporting.restitution.act1_framing_plugin import (
        Act1Evidence,
        build_act1_prompt,
    )
    from argumentation_analysis.reporting.restitution.speaker_record import (
        SpeakerRecord,
        SpeakerVoice,
    )

    evidence = Act1Evidence(
        speaker=SpeakerRecord(
            value="Author",
            provenance="metadata",
            other_voices=(SpeakerVoice("Character", "inferred", "source"),),
        ),
        strategic_read={"players": [{"name": "Council"}]},
        speaker_party_check={
            "status": "ok",
            "names": [
                {"name": "Character", "is": "character", "quote": "Character speaks."}
            ],
            "parties": [
                {
                    "name": "Council",
                    "source": "players",
                    "words": "Council",
                    "quote": "Council convenes.",
                }
            ],
        },
    )
    prompt = build_act1_prompt(evidence)
    line = next(line for line in prompt.splitlines() if "Council (" in line or "- Council —" in line)
    assert "le texte nomme ce joueur" in line
    assert "sans citation" not in line
    assert "Character speaks." not in prompt
    assert "DEUX NOMS" not in prompt
    assert len(evidence.speaker.other_voices) == 1


def test_duplicate_player_names_are_not_attributed_to_both_lines():
    from argumentation_analysis.reporting.restitution.act1_framing_plugin import (
        Act1Evidence,
        build_act1_prompt,
    )

    evidence = Act1Evidence(
        strategic_read={"players": [{"name": "Council"}, {"name": "Council"}]},
        speaker_party_check={"status": "ok", "parties": [
            {"name": "Council", "source": "players", "quote": "Council convenes."}
        ]},
    )
    assert "le texte nomme ce joueur" not in build_act1_prompt(evidence)


def test_found_speaker_changes_line_and_naming_rule():
    from argumentation_analysis.reporting.restitution.act1_framing_plugin import (
        Act1Evidence, build_act1_prompt,
    )
    from argumentation_analysis.reporting.restitution.speaker_record import SpeakerRecord

    evidence = Act1Evidence(
        speaker=SpeakerRecord(value="Morgan", provenance="inferred"),
        speaker_party_check={"status": "ok", "speaker": [
            {"name": "Morgan", "quote": "Morgan speaks to the council."}
        ]},
    )
    prompt = build_act1_prompt(evidence)
    line = next(line for line in prompt.splitlines() if "Locuteur : Morgan" in line)
    assert "nommé par le document lui-même" in line
    assert "INFÉRÉE" not in line
    assert "nomme-le comme un fait du document, sans réserve" in prompt


def test_party_requires_located_quote_and_designation_inside_it():
    text = "The council convenes. The citizens respond."
    payload = {
        "parties": [
            {"n": 1, "quote": "The council convenes.", "words": "council"},
            {"n": 2, "quote": "The council convenes.", "words": "citizens"},
            {"n": 3, "quote": "The senate convenes.", "words": "senate"},
        ]
    }
    assert verified_entries(text, payload, "parties", 3) == [payload["parties"][0]]


def test_ambiguous_numbers_and_invalid_name_labels_are_rejected():
    text = "A fictional character speaks."
    duplicate = {"n": 1, "quote": text, "is": "character"}
    payload = {"names": [duplicate, duplicate, {"n": 2, "quote": text, "is": "maybe"}]}
    assert verified_entries(text, payload, "names", 2) == []


async def test_one_call_checks_both_party_lists_and_refuses_unlocated():
    text = "The council convenes. The citizens respond."
    state = SimpleNamespace(
        raw_text=text,
        source_metadata={},
        stakes_and_stakeholders={
            "stakeholders": [{"name": "council", "role": "assembly"}]
        },
        strategic_read={"players": [{"name": "citizens", "role": "audience"}]},
    )
    calls = []

    async def llm(prompt):
        calls.append(prompt)
        return json.dumps(
            {
                "parties": [
                    {"n": 1, "quote": "The council convenes.", "words": "council"},
                    {"n": 2, "quote": "The citizens respond.", "words": "citizens"},
                ]
            }
        )

    result = await check_document(state, llm)
    assert len(calls) == 1 and calls[0].startswith(text)
    assert [entry["source"] for entry in result["parties"]] == [
        "stakeholders",
        "players",
    ]
    assert result["status"] == "ok"


async def test_unlocated_candidate_is_reported_without_claiming_absence():
    from argumentation_analysis.reporting.restitution.act1_framing_plugin import (
        Act1Evidence,
        build_act1_prompt,
    )

    state = SimpleNamespace(
        raw_text="The council convenes.",
        source_metadata={},
        stakes_and_stakeholders={"stakeholders": [{"name": "citizens"}]},
        strategic_read={},
    )

    async def llm(_prompt):
        return json.dumps({"parties": [{"n": 1, "quote": None, "words": None}]})

    result = await check_document(state, llm)
    assert result["unlocated"]["parties"][0]["name"] == "citizens"
    prompt = build_act1_prompt(Act1Evidence(speaker_party_check=result))
    assert prompt == build_act1_prompt(Act1Evidence())


@pytest.mark.parametrize("armed,bad_reply", [("", False), ("on", False), ("on", True)])
async def test_act1_invoker_runs_check_only_when_armed(monkeypatch, armed, bad_reply):
    from argumentation_analysis.core.shared_state import UnifiedAnalysisState
    from argumentation_analysis.orchestration import invoke_callables as invoker
    from argumentation_analysis.reporting.restitution import act1_framing_plugin as act1
    from argumentation_analysis.reporting.restitution import opening_check

    state = UnifiedAnalysisState("The council convenes.")
    state.speaker_party_check_armed = armed
    state.stakes_and_stakeholders = {"stakeholders": [{"name": "council"}]}
    calls = []
    seen = []

    async def ask(prompt):
        calls.append(prompt)
        if bad_reply:
            return "not json"
        return json.dumps(
            {
                "parties": [
                    {"n": 1, "quote": "The council convenes.", "words": "council"}
                ]
            }
        )

    async def build(_state, llm_callable=None, **kwargs):
        seen.append(kwargs.get("speaker_party_check"))
        return act1.Act1Result(narrative="", status="unavailable")

    async def unchanged(_state, _act, narrative, _asker):
        return narrative

    monkeypatch.setattr(invoker, "_build_persona_callable", lambda *a, **k: (ask, ""))
    monkeypatch.setattr(act1, "build_act1_framing", build)
    monkeypatch.setattr(opening_check, "checked_act", unchanged)
    output = await invoker._invoke_act1_framing("", {"_state_object": state})
    assert len(calls) == (1 if armed else 0)
    assert (seen[0] is not None) == bool(armed)
    if armed and bad_reply:
        assert output["speaker_party_check_status"] == "parse_error"
    elif armed:
        assert seen[0]["parties"][0]["words"] == "council"
        assert output["speaker_party_check_status"] == "ok"
    else:
        assert "speaker_party_check_status" not in output
    assert "The council convenes." not in repr(output)
    if armed:
        assert state.speaker_party_check == seen[0]
        second = await invoker._invoke_act1_framing("", {"_state_object": state})
        assert len(calls) == 1
        assert second["speaker_party_check_status"] == state.speaker_party_check["status"]
    else:
        assert state.speaker_party_check == {}


async def test_bad_reply_is_not_retried():
    state = SimpleNamespace(
        raw_text="A document.",
        source_metadata={},
        stakes_and_stakeholders={"stakeholders": [{"name": "council"}]},
        strategic_read={},
    )
    calls = []

    async def llm(prompt):
        calls.append(prompt)
        return "not json"

    assert (await check_document(state, llm))["status"] == "parse_error"
    assert len(calls) == 1
