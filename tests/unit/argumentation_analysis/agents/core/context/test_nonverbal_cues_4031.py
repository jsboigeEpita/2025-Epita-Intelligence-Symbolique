"""Synthetic witnesses for the deterministic staged-cue selector."""

from argumentation_analysis.agents.core.context.nonverbal_cues import (
    interpreted_moves,
    select_cues,
    window_prompt,
)


def test_exact_offsets_timestamps_and_explicit_audience():
    text = "[01:23] Start [The speaker gestures.] (Audience laughs) [Crowd applauds] (a direction)"
    cues = select_cues(text)
    assert len(cues) == 4
    assert [cue["author"] for cue in cues] == ["", "audience", "audience", ""]
    for cue in cues:
        assert text[cue["offset"] : cue["end"]] == cue["quote"]


def test_singletons_win_the_cap_and_consecutive_repeats_collapse():
    text = " ".join(["[Audience laughs] [Audience laughs]"] * 15 + ["[A hand rises]"])
    # The repeated reaction forms one contiguous run; the single gesture remains.
    cues = select_cues(text)
    assert [cue["quote"] for cue in cues] == ["[Audience laughs]", "[A hand rises]"]
    many = (
        " ".join(f"[Audience laughs {i % 2}] words" for i in range(20))
        + " [A hand rises]"
    )
    cues = select_cues(many)
    assert len(cues) == 12
    assert cues[-1]["quote"] == "[A hand rises]"
    assert [cue["offset"] for cue in cues] == sorted(cue["offset"] for cue in cues)


def test_no_cues_or_timestamps_only():
    assert select_cues("Plain prose [12:34] (01:02:03.5)") == []
    assert window_prompt("the existing prompt", []) == "the existing prompt"


def test_reading_cannot_change_source_or_fixed_audience_author():
    cues = select_cues("[Audience laughs] [A hand rises]")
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
    assert len(moves) == 1
    assert moves[0]["source_quote"] == "[Audience laughs]"
    assert moves[0]["move_author"] == "audience"
    assert "[Audience laughs]" in window_prompt("base", cues)
    payload["nonverbal_moves"].append(payload["nonverbal_moves"][0])
    assert interpreted_moves(payload, cues) == []
