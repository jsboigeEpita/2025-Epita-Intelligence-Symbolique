"""Non-vacuity controls for the aggregate-only annex replay."""

from scripts.panel import measure_annex_4460 as replay


def test_scalar_field_control_detects_changed_value(monkeypatch):
    vote = {"game": {"borda": {"ballots_examined": 7, "pairs_examined": 9}}}
    counts = replay.vote_value_coverage(vote)
    assert counts["vote_scalar_associations_checked"] == 2
    assert counts["missing_vote_scalar_associations"] == 0
    original = replay.strategic_vote_section
    monkeypatch.setattr(
        replay,
        "strategic_vote_section",
        lambda v: [
            line.replace("bulletins examinés : 7", "bulletins examinés : 9")
            for line in original(v)
        ],
    )
    assert replay.vote_value_coverage(vote)["missing_vote_scalar_associations"] == 1
    monkeypatch.setattr(
        replay,
        "strategic_vote_section",
        lambda v: [
            line.replace("bulletins examinés : 7", "bulletins examinés : 70")
            for line in original(v)
        ],
    )
    assert replay.vote_value_coverage(vote)["missing_vote_scalar_associations"] == 1


def test_list_field_control_detects_changed_order(monkeypatch):
    vote = {"game": {"players": ["Alice", "Bob"]}}
    counts = replay.vote_value_coverage(vote)
    assert counts["vote_list_associations_checked"] == 1
    assert counts["missing_vote_list_associations"] == 0
    original = replay.strategic_vote_section
    monkeypatch.setattr(
        replay,
        "strategic_vote_section",
        lambda v: [
            line.replace("participants : Alice ; Bob", "participants : Bob ; Alice")
            for line in original(v)
        ],
    )
    assert replay.vote_value_coverage(vote)["missing_vote_list_associations"] == 1


def test_option_control_detects_wrong_number(monkeypatch):
    vote = {"game": {"options": ["Alpha", "Beta"]}}
    assert replay.vote_value_coverage(vote)["vote_option_rows_checked"] == 2
    original = replay.strategic_vote_section
    monkeypatch.setattr(
        replay,
        "strategic_vote_section",
        lambda v: [
            line.replace("| option 2 | Beta |", "| option 2 | Alpha |")
            for line in original(v)
        ],
    )
    assert replay.vote_value_coverage(vote)["missing_vote_option_rows"] == 1


def test_schema_key_census_excludes_player_names_but_finds_unknown_keys():
    vote = {
        "preferences": {"invented participant": ["Alpha"]},
        "game": {"unknown_machine_field": 1},
    }
    counts = replay.vote_value_coverage(vote)
    assert counts["vote_player_names_checked"] == 1
    assert counts["unknown_vote_schema_keys"] == 1


def test_definition_associations_detects_a_missing_path_marker():
    marker_a = "ZZDEF" + "a" * 64 + "ZZ"
    marker_b = "ZZDEF" + "b" * 64 + "ZZ"
    heading = "passage invented"
    old = f"  • {heading} : {marker_a} and {marker_b}"
    new = f"  • {heading} : lectures : {marker_a}"
    before = replay.definition_associations(old, [heading])
    after = replay.definition_associations(new, [heading])
    assert len(before) == 2
    assert len(before.symmetric_difference(after)) == 1


def test_completion_control_detects_a_changed_participant(monkeypatch):
    vote = {
        "game": {
            "options": ["Alpha"],
            "completed": {"A": ["Alpha"]},
            "unmatched": {"B": ["Unknown"]},
        }
    }
    counts = replay.vote_value_coverage(vote)
    assert (
        counts["vote_completion_rows_seen"]
        == counts["vote_completion_rows_checked"]
        == 2
    )
    assert counts["missing_vote_completion_rows"] == 0
    original = replay.strategic_vote_section
    monkeypatch.setattr(
        replay,
        "strategic_vote_section",
        lambda v: [
            line.replace("A : option 1", "B : option 1") for line in original(v)
        ],
    )
    assert replay.vote_value_coverage(vote)["missing_vote_completion_rows"] == 1


def test_multi_extension_control_detects_swapped_legend():
    state = {
        "identified_arguments": {"arg_1": "First", "arg_2": "Second"},
        "dung_frameworks": {
            "f": {
                "name": "verification_preferred",
                "arguments": ["arg_1", "arg_2"],
                "attacks": [],
                "extensions": {"extensions": [["arg_1"], ["arg_2"]]},
            }
        },
    }
    text = "\n".join(replay.current._dung_machinery_section(state, include_full=False))
    counts = replay.multi_extension_coverage(state, text)
    assert (
        counts["multi_extension_frames_seen"]
        == counts["multi_extension_frames_checked"]
        == 1
    )
    assert counts["multi_extension_mismatches"] == 0
    broken = text.replace("passage 1 : « First »", "passage 1 : « Second »")
    assert (
        replay.multi_extension_coverage(state, broken)["multi_extension_mismatches"]
        == 1
    )
    broken_alternative = text.replace("  - passages 2\n", "  - passages 1\n")
    assert (
        replay.multi_extension_coverage(state, broken_alternative)[
            "multi_extension_mismatches"
        ]
        == 1
    )


def test_participant_row_control_detects_wrong_match(monkeypatch):
    vote = {
        "preferences": {"A": ["Alpha"]},
        "ballot_matches": {"A": [{"declared": "Alpha", "matched_option": "Beta"}]},
        "game": {"options": ["Alpha", "Beta"]},
    }
    counts = replay.vote_value_coverage(vote)
    assert (
        counts["vote_participant_rows_seen"]
        == counts["vote_participant_rows_checked"]
        == 1
    )
    assert counts["missing_vote_participant_rows"] == 0
    original = replay.strategic_vote_section
    monkeypatch.setattr(
        replay,
        "strategic_vote_section",
        lambda v: [
            line.replace(
                "option correspondante : option 2", "option correspondante : option 1"
            )
            for line in original(v)
        ],
    )
    assert replay.vote_value_coverage(vote)["missing_vote_participant_rows"] == 1


def test_participant_control_detects_wrong_summary_count(monkeypatch):
    vote = {
        "preferences": {"A": ["Alpha", "Beta"]},
        "ballot_matches": {
            "A": [
                {"declared": "Alpha", "matched_option": "Alpha"},
                {"declared": "Beta", "matched_option": "Beta"},
            ]
        },
        "game": {"options": ["Alpha", "Beta"]},
    }
    assert replay.vote_value_coverage(vote)["missing_vote_participant_rows"] == 0
    original = replay.strategic_vote_section
    monkeypatch.setattr(
        replay,
        "strategic_vote_section",
        lambda v: [
            line.replace("2 correspondance(s)", "1 correspondance(s)")
            for line in original(v)
        ],
    )
    assert replay.vote_value_coverage(vote)["missing_vote_participant_rows"] == 1


def test_condorcet_association_control_detects_changed_winner(monkeypatch):
    vote = {
        "game": {
            "options": ["Alpha", "Beta"],
            "single_player": [{"player": "A", "reports": "Alpha", "winner": "Beta"}],
            "coalitions": [
                {"players": ["A", "B"], "report": "Beta", "winner": "Alpha"}
            ],
        }
    }
    counts = replay.vote_value_coverage(vote)
    assert counts["condorcet_moves_seen"] == counts["condorcet_moves_checked"] == 1
    assert (
        counts["condorcet_coalitions_seen"]
        == counts["condorcet_coalitions_checked"]
        == 1
    )
    assert (
        counts["missing_condorcet_moves"] == counts["missing_condorcet_coalitions"] == 0
    )
    original = replay.strategic_vote_section
    monkeypatch.setattr(
        replay,
        "strategic_vote_section",
        lambda v: [
            line.replace("option retenue : option 2", "option retenue : option 1")
            for line in original(v)
        ],
    )
    assert replay.vote_value_coverage(vote)["missing_condorcet_moves"] == 1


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
