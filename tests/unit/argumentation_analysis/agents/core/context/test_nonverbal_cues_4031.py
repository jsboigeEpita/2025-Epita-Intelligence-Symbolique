"""Synthetic witnesses for the deterministic staged-cue selector."""

from argumentation_analysis.agents.core.context.nonverbal_cues import (
    classify_document_cues,
    cue_author,
    fit_cues_to_windows,
    interpreted_moves,
    window_prompt,
)


def test_document_classifier_excludes_links_timestamps_and_inline_asides():
    text = r"Start [00:02\] (https://example.test) words (an aside). [A hand rises.]"
    result = classify_document_cues(text)
    assert result["gesture_count"] == 1
    assert result["gestures"][0]["quote"] == "[A hand rises.]"
    assert result["audience"]["count"] == 0


def test_document_classifier_keeps_all_gestures_or_none_and_counts_reactions():
    twelve = " ".join(f"Sentence. [Action {i}]" for i in range(12))
    assert len(classify_document_cues(twelve)["gestures"]) == 12
    result = classify_document_cues(twelve + " Sentence. [Action 12]")
    assert result["gesture_count"] == 13
    assert result["gestures"] == []
    text = "Statement. [Great applause.] Words. [Laughter] Words. [Cries of support]"
    audience = classify_document_cues(text)["audience"]
    assert audience["count"] == 3
    assert audience["kinds"] == {"approval": 1, "laughter": 1, "calls": 1}
    assert all(
        text[item["offset"] : item["end"]] == item["quote"]
        for item in audience["examples"]
    )
    assert audience["author"] == "audience"


def test_audience_speech_and_editorial_notes_do_not_become_gestures():
    text = "Statement. [Cheering] Words. (A voice: No!) End. [Editor's note: omitted]"
    result = classify_document_cues(text)
    assert result["gestures"] == []
    assert result["audience"]["count"] == 2
    assert result["audience"]["kinds"]["approval"] == 1
    assert result["audience"]["kinds"]["calls"] == 1


def test_reaction_changes_other_sentence_final_cues_to_calls():
    text = "Statement. [No!] Words (aside). [Laughter]"
    result = classify_document_cues(text)
    assert result["gesture_count"] == 0
    assert result["audience"]["count"] == 2
    assert result["audience"]["kinds"]["calls"] == 1
    assert [item["quote"] for item in result["audience"]["examples"]] == [
        "[No!]",
        "[Laughter]",
    ]
    assert classify_document_cues("Statement. [No!]")["gesture_count"] == 1


def test_a_cue_that_names_its_actor_stays_a_gesture_beside_reactions():
    text = "Statement. [The speaker raises a hand.] Words. [Laughter] End. [No!]"
    result = classify_document_cues(text)
    assert [item["quote"] for item in result["gestures"]] == [
        "[The speaker raises a hand.]"
    ]
    assert result["audience"]["count"] == 2
    assert set(result["gestures"][0]) == {"offset", "end", "quote", "author"}


def test_a_note_of_several_sentences_is_not_a_gesture():
    text = "[The scene is a hall. Only this part survives.] Words. [He bows.]"
    result = classify_document_cues(text)
    assert [item["quote"] for item in result["gestures"]] == ["[He bows.]"]


def test_gestures_keep_their_exact_place():
    text = "[01:23] Start. [The speaker bows.] Words. (A hand rises) Words (aside)."
    gestures = classify_document_cues(text)["gestures"]
    assert [cue["quote"] for cue in gestures] == [
        "[The speaker bows.]",
        "(A hand rises)",
    ]
    for cue in gestures:
        assert text[cue["offset"] : cue["end"]] == cue["quote"]


def test_author_requires_the_form_to_decide():
    assert cue_author("Hamlet enters") == "character"
    assert cue_author("Hamlet raises his hand") == "character"
    assert cue_author("The crowd rises") == "audience"
    assert cue_author("Applause") == "audience"
    assert cue_author("The speaker applauds") == ""
    assert cue_author("The speaker addresses the audience") == ""


def test_no_cues_or_timestamps_only():
    empty = classify_document_cues("Plain prose. [12:34] (01:02:03.5)")
    assert empty["gestures"] == [] and empty["audience"]["count"] == 0
    assert window_prompt("the existing prompt", []) == "the existing prompt"


def test_cue_outside_existing_windows_gets_a_located_window():
    text = "Opening. " + "x" * 400 + ". [Hand rises.]"
    cues = classify_document_cues(text)["gestures"]
    readings, spans = fit_cues_to_windows(text, [text[:20]], [(0, 20)], cues)
    assert len(readings) == len(spans) == 2
    assert readings[1] == text[spans[1][0] : spans[1][1]]
    assert spans[1][0] <= cues[0]["offset"] < cues[0]["end"] <= spans[1][1]


def test_crossing_cue_is_kept_with_distinguishing_context():
    text = "First. [A hand rises.] Other words then. [A hand rises.] after"
    cues = classify_document_cues(text)["gestures"]
    cut = cues[0]["offset"] + 4
    readings, spans = fit_cues_to_windows(
        text, [text[:cut], text[cut:]], [(0, cut), (cut, len(text))], cues
    )
    assert readings[0].endswith("[A hand rises.]")
    assert spans[0][1] == cues[0]["end"]
    prompt = window_prompt("base", cues, text)
    assert f'"offset": {cues[0]["offset"]}' in prompt
    assert f'"offset": {cues[1]["offset"]}' in prompt
    assert "First. [A hand rises.]" in prompt and "[A hand rises.] after" in prompt


async def test_real_extraction_passes_cues_only_to_their_window(monkeypatch):
    from argumentation_analysis.core.shared_state import UnifiedAnalysisState
    from argumentation_analysis.orchestration import invoke_callables as invoker

    prompts = []

    async def window(**kwargs):
        prompts.append(kwargs["system_content"])
        return {
            "arguments": [],
            "nonverbal_moves": [
                {
                    "n": 1,
                    "staged_claim": "Unity",
                    "function": "The gesture stages unity",
                    "move_author": "speaker",
                }
            ],
        }

    monkeypatch.setattr(invoker, "_get_openai_client", lambda: (object(), "test"))
    monkeypatch.setattr(
        invoker, "_fact_extraction_system_content", lambda *_: "baseline prompt"
    )
    monkeypatch.setattr(invoker, "_extraction_call_one_window", window)
    plain = "Plain text without cues."
    await invoker._invoke_fact_extraction(
        plain, {"_state_object": UnifiedAnalysisState(plain)}
    )
    assert prompts.pop() == "baseline prompt"
    text = "The scene. [Audience laughs]"
    result = await invoker._invoke_fact_extraction(
        text, {"_state_object": UnifiedAnalysisState(text)}
    )
    assert prompts.pop() == "baseline prompt"
    assert result["arguments"] == []
    assert result["scene_cues"]["audience"]["count"] == 1
    assert (
        result["scene_cues"]["audience"]["examples"][0]["quote"] == "[Audience laughs]"
    )


async def test_two_windows_preserve_distinct_equal_cues(monkeypatch):
    from argumentation_analysis.core.reading_window import (
        WindowSelection,
        STATUS_SELECTED,
    )
    from argumentation_analysis.core.shared_state import UnifiedAnalysisState
    from argumentation_analysis.orchestration import invoke_callables as invoker

    text = "a" * 24 + "." + "[Hand up.]" + "b" * 9 + "." + "[Hand up.]" + "c" * 15
    calls = []

    async def window(**kwargs):
        calls.append(kwargs)
        return {
            "arguments": [],
            "nonverbal_moves": [
                {
                    "n": 1,
                    "staged_claim": "Unity",
                    "function": "The gesture shows unity",
                    "move_author": "speaker",
                }
            ],
        }

    monkeypatch.setattr(invoker, "_get_openai_client", lambda: (object(), "test"))
    monkeypatch.setattr(
        invoker, "_fact_extraction_system_content", lambda *_: "baseline"
    )
    monkeypatch.setattr(invoker, "_extraction_call_one_window", window)
    monkeypatch.setattr(invoker, "reads_whole_text_in_one_call", lambda *_: False)
    monkeypatch.setattr(invoker, "LLM_EXTRACTION_WINDOW", 10)
    monkeypatch.setattr(invoker, "one_call_extraction_capacity", lambda *_: 30)
    monkeypatch.setattr(
        invoker, "chunked_reading_offsets", lambda *_args, **_kw: [0, 30]
    )
    monkeypatch.setattr(
        invoker,
        "selected_text_and_selection",
        lambda *_args, **_kw: (text[:10], WindowSelection(0, 10, STATUS_SELECTED)),
    )
    result = await invoker._invoke_fact_extraction(
        text, {"_state_object": UnifiedAnalysisState(text)}
    )
    assert len(calls) == 2
    assert calls[0]["reading"].endswith("[Hand up.]")
    assert [entry["source_offset"] for entry in result["arguments"]] == [25, 45]


def test_selected_occurrence_survives_the_state_writer():
    from argumentation_analysis.core.shared_state import UnifiedAnalysisState
    from argumentation_analysis.orchestration.state_writers import (
        _write_fact_extraction_to_state,
    )

    text = "[A hand rises.] Words. [A hand rises.]"
    cues = classify_document_cues(text)["gestures"]
    payload = {
        "nonverbal_moves": [
            {
                "n": 2,
                "staged_claim": "Unity",
                "function": "The gesture shows unity",
                "move_author": "speaker",
            }
        ]
    }
    moves = interpreted_moves(payload, cues)
    state = UnifiedAnalysisState(text)
    _write_fact_extraction_to_state({"arguments": moves}, state, {})
    provenance = next(iter(state.argument_provenance.values()))
    assert provenance["offset"] == text.rfind("[A hand rises.]")
    assert provenance["offset_basis"] == "producer-recorded"

    from argumentation_analysis.evaluation.sanitize_state import sanitize_state

    clean = repr(sanitize_state(state.get_state_snapshot(summarize=False)))
    assert "[A hand rises.]" not in clean
    assert "The gesture shows unity" not in clean
    assert "Unity" not in clean


def test_reading_cannot_change_source_or_fixed_audience_author():
    text = "Words. [The crowd rises.] Words. [A hand rises.]"
    cues = classify_document_cues(text)["gestures"]
    payload = {
        "nonverbal_moves": [
            {
                "n": 1,
                "staged_claim": "Agreement",
                "function": "Crowd signals agreement",
                "move_author": "speaker",
                "quote": "invented",
            },
            {
                "n": 2,
                "staged_claim": "none",
                "function": "approval",
                "move_author": "speaker",
            },
        ]
    }
    moves = interpreted_moves(payload, cues)
    assert moves[0]["source_quote"] == "[The crowd rises.]"
    assert moves[0]["move_author"] == "audience"
    # A gesture that states nothing is kept for what it does.
    assert (moves[1]["text"], moves[1]["staged_claim"]) == ("approval", "")
    payload["nonverbal_moves"][1]["function"] = "none"
    assert len(interpreted_moves(payload, cues)) == 1
    assert "[The crowd rises.]" in window_prompt("base", cues)
    payload["nonverbal_moves"].append(payload["nonverbal_moves"][0])
    assert interpreted_moves(payload, cues) == []


def test_scene_fact_roundtrip_and_private_export():
    from argumentation_analysis.core.shared_state import UnifiedAnalysisState
    from argumentation_analysis.evaluation.sanitize_state import sanitize_state
    from argumentation_analysis.orchestration.state_writers import (
        _write_fact_extraction_to_state,
    )

    text = "Statement. [Laughter]"
    fact = classify_document_cues(text)
    scene_cues = {"gesture_count": fact["gesture_count"], "audience": fact["audience"]}
    state = UnifiedAnalysisState(text)
    _write_fact_extraction_to_state({"scene_cues": scene_cues}, state, {})
    snapshot = state.get_state_snapshot(summarize=False)
    restored = UnifiedAnalysisState.from_dict(snapshot)
    assert restored.scene_cues == scene_cues
    assert restored.scene_cues["audience"]["examples"][0]["quote"] == "[Laughter]"
    assert "[Laughter]" not in repr(sanitize_state(snapshot))


def test_audience_fact_reaches_act1_as_one_neutral_line():
    from argumentation_analysis.core.shared_state import UnifiedAnalysisState
    from argumentation_analysis.reporting.restitution.act1_framing_plugin import (
        build_act1_evidence,
        build_act1_prompt,
    )

    text = "Statement. [Laughter]"
    state = UnifiedAnalysisState(text)
    empty_prompt = build_act1_prompt(build_act1_evidence(state))
    state.scene_cues = classify_document_cues(text)
    prompt = build_act1_prompt(build_act1_evidence(state))
    assert "Réactions du public indiquées dans le texte" not in empty_prompt
    assert prompt.count("Réactions du public indiquées dans le texte : 1 (rires)") == 1
    assert "pas preuve d'unanimité" in prompt
    assert "[Laughter]" not in prompt
