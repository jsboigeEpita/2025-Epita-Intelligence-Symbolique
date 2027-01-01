"""Synthetic passage-validation witnesses for the optional #3556 check."""

import asyncio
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
    payload = {
        "parties": [
            {"n": 1, "quote": "The council's meeting begins.", "words": "council"}
        ]
    }
    entries = verified_entries(document, payload, "parties", 1)
    assert entries[0]["quote"] == "The council’s\nmeeting begins"
    payload["parties"][0]["words"] = "council's"
    assert verified_entries(document, payload, "parties", 1) == []


def test_setup_arm_defaults_on_and_context_wins(monkeypatch):
    from argumentation_analysis.orchestration.unified_pipeline import (
        _resolve_speaker_party_check,
    )

    monkeypatch.delenv("ARGUMENTATION_SPEAKER_PARTY_CHECK", raising=False)
    assert _resolve_speaker_party_check(None) == "on"
    assert _resolve_speaker_party_check({"speaker_party_check": "off"}) == ""
    monkeypatch.setenv("ARGUMENTATION_SPEAKER_PARTY_CHECK", " OFF ")
    assert _resolve_speaker_party_check(None) == ""
    assert _resolve_speaker_party_check({"speaker_party_check": "on"}) == "on"
    with pytest.raises(ValueError):
        _resolve_speaker_party_check({"speaker_party_check": "invalid"})


def _armed_state(**check):
    """An invented play whose author is recorded and whose text prints a name."""
    from argumentation_analysis.core.shared_state import UnifiedAnalysisState

    state = UnifiedAnalysisState("Scene one. MORGAN: The council convenes.")
    state.source_metadata = {"speaker": "Author"}
    state.stakes_and_stakeholders = {
        "discursive_arena": "council meeting",
        "stakeholders": [{"name": "Morgan", "role": "speaker"}],
    }
    if check:
        state.speaker_party_check = {"status": "ok", **check}
    return state


def test_act1_check_distinguishes_character_and_party_position():
    from argumentation_analysis.reporting.restitution.act1_framing_plugin import (
        Act1Evidence,
        build_act1_prompt,
    )
    from argumentation_analysis.reporting.restitution.speaker_record import (
        build_speaker_record,
    )

    check = {
        "names": [{"name": "Morgan", "is": "character", "quote": "MORGAN: The"}],
        "parties": [
            {
                "name": "Council",
                "source": "players",
                "words": "council",
                "quote": "The council convenes.",
            }
        ],
    }
    state = _armed_state(**check)
    evidence = Act1Evidence(
        speaker=build_speaker_record(state),
        strategic_read={"players": [{"name": "Council"}]},
        speaker_party_check=state.speaker_party_check,
    )
    prompt = build_act1_prompt(evidence)
    line = next(
        line
        for line in prompt.splitlines()
        if "Council (" in line or "- Council —" in line
    )
    assert "le texte nomme ce joueur" in line
    assert "sans citation" not in line
    assert "DEUX NOMS" not in prompt


def test_duplicate_player_names_are_not_attributed_to_both_lines():
    from argumentation_analysis.reporting.restitution.act1_framing_plugin import (
        Act1Evidence,
        build_act1_prompt,
    )

    evidence = Act1Evidence(
        strategic_read={"players": [{"name": "Council"}, {"name": "Council"}]},
        speaker_party_check={
            "status": "ok",
            "parties": [
                {"name": "Council", "source": "players", "quote": "Council convenes."}
            ],
        },
    )
    assert "le texte nomme ce joueur" not in build_act1_prompt(evidence)


def _section_prompts(state):
    """What each section's writer reads of the speaker and the place."""
    from argumentation_analysis.agents.core.synthesis.deep_synthesis_agent import (
        DeepSynthesisAgent,
    )
    from argumentation_analysis.reporting.restitution import (
        act1_framing_plugin as act1,
        act2_narrative_plugin as act2,
        act3_conclusion_plugin as act3,
    )

    return {
        "act1": act1.build_act1_prompt(act1.build_act1_evidence(state)),
        "act2": act2.build_act2_prompt(act2.build_act2_evidence(state)),
        "act3": act3.build_act3_prompt(act3.build_act3_evidence(state)),
        "synthesis": DeepSynthesisAgent.build_artifact_briefing(
            state, deanonymized=True
        ),
    }


def _speaker_lines(prompt):
    return [line for line in prompt.splitlines() if "Locuteur : " in line]


def test_every_section_reads_the_character_the_document_prints():
    """c29b: Act I alone read the check, and the other three went on calling
    « never verified » a name the document prints."""
    asked = _section_prompts(_armed_state())
    found = _section_prompts(
        _armed_state(
            names=[{"name": "Morgan", "is": "character", "quote": "MORGAN: The"}]
        )
    )
    for section, prompt in found.items():
        (before,), (after,) = _speaker_lines(asked[section]), _speaker_lines(prompt)
        assert "DEUX NOMS" in before and "jamais une donnée vérifiée" in before
        assert "PERSONNAGE que le document fait parler : Morgan" in after, section
        assert "DEUX NOMS" not in after and "vérifiée" not in after, section
        if section != "synthesis":
            assert "les paroles\n  sont celles du personnage" in prompt, section
            assert "nomme-les TOUS" not in prompt, section


def test_every_section_reads_the_speaker_the_document_names():
    def state(**check):
        built = _armed_state(**check)
        built.source_metadata = {}
        return built

    asked = _section_prompts(state())
    found = _section_prompts(
        state(speaker=[{"name": "Morgan", "quote": "MORGAN: The council convenes."}])
    )
    for section, prompt in found.items():
        (before,), (after,) = _speaker_lines(asked[section]), _speaker_lines(prompt)
        assert "INFÉRÉE" in before
        assert "nommé par le document lui-même : « MORGAN: The" in after, section
        assert "INFÉRÉE" not in after, section
        if section != "synthesis":
            assert "un fait du document, sans réserve" in prompt, section


def test_the_place_the_document_states_is_not_called_unverified():
    quote = "The council convenes."
    found = _section_prompts(
        _armed_state(occasion=[{"name": "council meeting", "quote": quote}])
    )
    other = _section_prompts(
        _armed_state(occasion=[{"name": "another place", "quote": quote}])
    )
    for section in ("act1", "act2", "act3"):
        line = "Arène discursive : council meeting ("
        assert f"{line}dite par le document lui-même : « {quote} »)" in found[section]
        assert f"{line}provenance : INFÉRÉE du texte" in other[section]


def test_an_unknown_place_documents_nothing():
    state = _armed_state()
    state.stakes_and_stakeholders["discursive_arena"] = "unknown"
    prompt = _section_prompts(state)["act1"]
    assert "Arène discursive : (non renseignée" in prompt
    assert "Arène discursive : unknown" not in prompt


async def test_the_place_is_asked_in_the_same_call_and_located():
    state = _armed_state()
    calls = []

    async def llm(prompt):
        calls.append(prompt)
        return json.dumps(
            {
                "occasion": [{"n": 1, "quote": "The council convenes."}],
                "names": [{"n": 1, "is": "character", "quote": "MORGAN: The council"}],
            }
        )

    result = await check_document(state, llm)
    assert len(calls) == 1
    assert '"occasion": [{"n": 1, "name": "council meeting"}]' in calls[0]
    assert result["occasion"] == [
        {"name": "council meeting", "n": 1, "quote": "The council convenes."}
    ]

    async def invented(_prompt):
        return json.dumps({"occasion": [{"n": 1, "quote": "The senate convenes."}]})

    result = await check_document(state, invented)
    assert result["occasion"] == []
    assert result["unlocated"]["occasion"] == [{"name": "council meeting"}]


@pytest.mark.parametrize("status", ["in_progress", "timeout", "parse_error"])
def test_a_check_that_did_not_end_changes_no_section(status):
    state = _armed_state()
    asked = _section_prompts(state)
    state.speaker_party_check = {
        "status": status,
        "names": [{"name": "Morgan", "is": "character", "quote": "MORGAN: The"}],
    }
    assert _section_prompts(state) == asked


def test_the_check_runs_before_every_section_that_reads_it():
    """Act I asks. A section on its level or above it would read no answer."""
    from argumentation_analysis.orchestration.workflows import (
        build_spectacular_workflow,
    )

    level = {
        phase: n
        for n, phases in enumerate(build_spectacular_workflow().get_execution_order())
        for phase in phases
    }
    for reader in ("deep_synthesis", "act2_narrative", "act3_conclusion"):
        assert level["act1_framing"] < level[reader], reader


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
        assert (
            second["speaker_party_check_status"] == state.speaker_party_check["status"]
        )
    else:
        assert state.speaker_party_check == {}


async def test_sections_that_start_together_wait_for_one_answer(monkeypatch):
    """The replay starts the synthesis beside Act I: both read the same check."""
    from argumentation_analysis.core.shared_state import UnifiedAnalysisState
    from argumentation_analysis.orchestration import invoke_callables as invoker

    state = UnifiedAnalysisState("The council convenes.")
    state.speaker_party_check_armed = "on"
    state.stakes_and_stakeholders = {"stakeholders": [{"name": "council"}]}
    calls = []
    release = asyncio.Event()

    async def ask(prompt):
        calls.append(prompt)
        await release.wait()
        return json.dumps(
            {
                "parties": [
                    {"n": 1, "quote": "The council convenes.", "words": "council"}
                ]
            }
        )

    monkeypatch.setattr(invoker, "_build_persona_callable", lambda *a, **k: (ask, ""))
    first = asyncio.create_task(invoker._speaker_party_checked(state))
    others = [
        asyncio.create_task(invoker._speaker_party_checked(state)) for _ in range(3)
    ]
    while not calls:
        await asyncio.sleep(0)
    assert state.speaker_party_check == {"status": "in_progress"}
    # The section that asked is stopped by its own limit: the answer stays.
    first.cancel()
    release.set()
    answers = await asyncio.gather(*others)
    assert len(calls) == 1
    assert all(a["status"] == "ok" for a in answers)
    assert answers[0]["parties"][0]["words"] == "council"
    assert state.speaker_party_check == answers[0]
    await asyncio.sleep(0)
    assert invoker._SPEAKER_PARTY_RUNNING == {}


@pytest.mark.parametrize(
    "section",
    [
        "_invoke_act1_framing",
        "_invoke_act2_narrative",
        "_invoke_act3_conclusion",
        "_invoke_deep_synthesis",
    ],
)
async def test_every_section_waits_for_the_check(monkeypatch, section):
    from argumentation_analysis.agents.core.synthesis.deep_synthesis_agent import (
        DeepSynthesisAgent,
    )
    from argumentation_analysis.core.shared_state import UnifiedAnalysisState
    from argumentation_analysis.orchestration import invoke_callables as invoker

    class Asked(Exception):
        """The section reached the check before it wrote anything."""

    async def stop(_state):
        raise Asked

    monkeypatch.setattr(invoker, "_speaker_party_checked", stop)
    monkeypatch.setattr(
        DeepSynthesisAgent, "count_populated_artifact_fields", lambda _state: 3
    )
    with pytest.raises(Asked):
        await getattr(invoker, section)(
            "", {"_state_object": UnifiedAnalysisState("The council convenes.")}
        )


async def test_the_unarmed_state_asks_nothing():
    from argumentation_analysis.core.shared_state import UnifiedAnalysisState
    from argumentation_analysis.orchestration import invoke_callables as invoker

    state = UnifiedAnalysisState("The council convenes.")
    assert await invoker._speaker_party_checked(state) is None
    assert state.speaker_party_check == {}


@pytest.mark.parametrize("located", [True, False])
def test_act1_is_told_the_caution_only_for_an_inferred_place(located):
    """The heading and the rule used to say « inferred » over a quoted line."""
    quote = "The council convenes."
    found = [{"name": "council meeting", "quote": quote}] if located else []
    prompt = _section_prompts(_armed_state(occasion=found))["act1"]
    caution = "une arène INFÉRÉE du texte ne s'annonce\n  jamais comme vérifiée."
    plain_heading = "[LES ENJEUX — inférés du texte (jamais « vérifiés »)]\n"
    assert (caution in prompt) is not located
    assert (plain_heading in prompt) is not located
    assert ("s'énonce comme un fait du document, sans réserve." in prompt) is located
    assert ("est un fait du document]" in prompt) is located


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
