"""The strategic vote keeps recorded facts without displaying implementation keys."""

from argumentation_analysis.reporting.restitution.strategic_vote_appendix import (
    strategic_vote_section,
)


def test_options_are_named_once_and_ballot_references_and_results_survive():
    vote = {
        "preferences": {"Alice": ["First option", "Second option", "unmatched entry"]},
        "ballot_matches": {
            "Alice": [
                {"declared": "First option", "matched_option": "First option"},
                {"declared": "unmatched entry", "matched_option": None},
            ]
        },
        "game": {
            "players": ["Alice"],
            "options": ["First option", "Second option"],
            "winner": "Second option",
            "dropped_against_interest": 13,
            "capped": True,
            "borda": {"ballots_examined": 37, "winner": "First option"},
        },
    }
    text = "\n".join(strategic_vote_section(vote))
    assert text.count("First option") == text.count("Second option") == 1
    assert "option 1" in text and "option 2" in text
    assert "unmatched entry" in text and "non enregistré" in text
    assert "13" in text and "37" in text and "oui" in text
    for key in (
        "ballot_matches",
        "matched_option",
        "dropped_against_interest",
        "capped",
        "ballots_examined",
    ):
        assert key not in text
    assert "| Participant |" in text


def test_identical_matches_are_summarized_and_exceptions_remain():
    vote = {
        "preferences": {"Alice": ["Alpha", "Beta", "unknown"]},
        "ballot_matches": {
            "Alice": [
                {"declared": "Alpha", "matched_option": "Alpha"},
                {"declared": "Beta", "matched_option": "Beta"},
                {"declared": "unknown", "matched_option": None},
            ]
        },
        "game": {
            "options": ["Alpha", "Beta"],
            "winner": "Alpha",
            "engine": "governance.social_choice.condorcet_winner",
            "status": "ok",
            "borda": {"winner": "Beta"},
        },
    }
    text = "\n".join(strategic_vote_section(vote))
    assert "2 correspondance(s) identique(s)" in text
    assert "entrée déclarée : unknown" in text
    assert "entrée déclarée : option 1" not in text
    assert "- option retenue : option 1" in text
    assert "- Borda — option retenue : option 2" in text
    assert text.index("- option retenue : option 1") < text.index(
        "<summary>Détails du calcul</summary>"
    )
    assert text.index("- Borda — option retenue : option 2") < text.index(
        "<summary>Détails du calcul</summary>"
    )


def test_status_words_in_recorded_preferences_are_not_reinterpreted():
    vote = {
        "preferences": {"Alice": ["ok", "capped"]},
        "game": {"status": "ok", "winner": "capped"},
    }
    text = "\n".join(strategic_vote_section(vote))
    assert "ok ; capped" in text
    assert "état : calcul effectué" in text
    assert "option retenue : capped" in text


def test_participant_names_that_match_schema_keys_are_preserved():
    vote = {
        "game": {
            "completed": {"winner": ["ok"]},
            "unmatched": {"status": ["capped"]},
            "coalitions": [{"ballots": {"winner": ["choice"]}}],
        }
    }
    text = "\n".join(strategic_vote_section(vote))
    assert "winner : ok" in text
    assert "status : capped" in text
    assert "winner : choice" in text


def test_status_is_not_confused_with_identical_option():
    text = "\n".join(
        strategic_vote_section({"game": {"options": ["ok"], "status": "ok"}})
    )
    assert "état : calcul effectué" in text


def test_moves_keep_player_ballot_and_result_associated():
    vote = {
        "game": {
            "options": ["Alice", "Beta"],
            "players": ["Alice", "Bob"],
            "single_player": [
                {"player": "Alice", "ballot": ["Beta", "Alice"], "winner": "Beta"},
                {"player": "Bob", "ballot": ["Alice", "Beta"], "winner": "Alice"},
            ],
        }
    }
    text = "\n".join(strategic_vote_section(vote))
    assert "participants : Alice ; Bob" in text
    assert (
        "(participant : Alice; bulletin : option 2 ; option 1; option retenue : option 2)"
        in text
    )
    assert (
        "(participant : Bob; bulletin : option 1 ; option 2; option retenue : option 1)"
        in text
    )


def test_coalition_ballots_remain_separate_and_in_player_order():
    vote = {
        "game": {
            "options": ["Alpha", "Beta"],
            "coalitions": [
                {
                    "players": ["Alice", "Bob"],
                    "ballots": [["Alpha", "Beta"], ["Beta", "Alpha"]],
                    "winner": "Beta",
                }
            ],
        }
    }
    text = "\n".join(strategic_vote_section(vote))
    assert (
        "participants : Alice ; Bob; bulletins : (option 1 ; option 2) ; "
        "(option 2 ; option 1); option retenue : option 2"
    ) in text


def test_unexpected_vote_shapes_remain_visible():
    vote = {
        "preferences": "not a ballot",
        "ballot_matches": 17,
        "game": {"options": "unknown options"},
    }
    text = "\n".join(strategic_vote_section(vote))
    assert "not a ballot" in text
    assert "17" in text
    assert "unknown options" in text
    empty = "\n".join(strategic_vote_section({"game": {"options": []}}))
    assert "options : aucun" in empty


def test_untrusted_markup_is_text_even_in_option_and_player():
    vote = {"preferences": {"<script>": ["<img>"]}, "game": {"options": ["<img>"]}}
    text = "\n".join(strategic_vote_section(vote))
    assert "<script>" not in text and "<img>" not in text
    assert "&lt;script&gt;" in text and "&lt;img&gt;" in text
