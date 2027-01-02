"""Non-vacuity controls for the aggregate-only annex replay."""

from scripts.panel import measure_annex_4460 as replay


def test_vote_coverage_detects_removed_values_and_names(monkeypatch):
    vote = {
        "preferences": {"invented participant": ["invented preference"]},
        "game": {
            "options": ["invented option"],
            "status": "ok",
            "winner": "invented option",
        },
    }
    counts = replay.vote_value_coverage(vote)
    assert counts["vote_values_checked"] == 4
    assert counts["vote_player_names_checked"] == 1
    assert counts["missing_vote_values"] == 0
    assert counts["missing_vote_player_names"] == 0
    monkeypatch.setattr(replay, "strategic_vote_section", lambda _: [])
    broken = replay.vote_value_coverage(vote)
    assert broken["missing_vote_values"] == 4
    assert broken["missing_vote_player_names"] == 1
