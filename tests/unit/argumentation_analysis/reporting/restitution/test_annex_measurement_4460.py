"""Non-vacuity controls for the aggregate-only annex replay."""

from scripts.panel import measure_annex_4460 as replay


def test_vote_coverage_detects_swapped_coalition_ballots(monkeypatch):
    vote = {
        "game": {
            "options": ["Alpha", "Beta"],
            "borda": {
                "coalitions": [
                    {
                        "players": ["A", "B"],
                        "ballots": [["Alpha", "Beta"], ["Beta", "Alpha"]],
                        "winner": "Beta",
                    }
                ],
            },
        }
    }
    assert replay.vote_value_coverage(vote)["missing_borda_coalitions"] == 0
    original = replay.strategic_vote_section

    def swapped(value):
        return [
            line.replace(
                "(option 1 ; option 2) ; (option 2 ; option 1)",
                "(option 2 ; option 1) ; (option 1 ; option 2)",
            )
            for line in original(value)
        ]

    monkeypatch.setattr(replay, "strategic_vote_section", swapped)
    counts = replay.vote_value_coverage(vote)
    assert counts["borda_coalitions_checked"] == 1
    assert counts["missing_borda_coalitions"] == 1
    assert counts["missing_vote_values"] == 0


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
