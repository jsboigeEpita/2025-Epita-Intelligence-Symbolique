"""Source-aware script checks, with invented text only (#4368)."""

from argumentation_analysis.reporting.restitution.unrelated_script import (
    unrelated_script_sentences,
    withdraw_unrelated_script_sentences,
)


def test_flags_unrelated_script_inside_a_french_word():
    body = "Une première phrase. Une idée 稀étrange apparaît. Une fin."
    assert unrelated_script_sentences(body, "Un document écrit en français.") == [
        "Une idée 稀étrange apparaît."
    ]
    cleaned, count = withdraw_unrelated_script_sentences(body, "Un document français.")
    assert count == 1
    assert cleaned == "Une première phrase. Une fin."


def test_preserves_script_present_in_document_even_if_different_characters():
    body = "Le texte évoque 漢字 et garde son sens."
    assert unrelated_script_sentences(body, "Le document cite 稀.") == []
    assert withdraw_unrelated_script_sentences(body, "Le document cite 稀.") == (
        body,
        0,
    )


def test_no_document_does_not_assert_script_absence():
    assert unrelated_script_sentences("Un mot 稀.", "") == []
