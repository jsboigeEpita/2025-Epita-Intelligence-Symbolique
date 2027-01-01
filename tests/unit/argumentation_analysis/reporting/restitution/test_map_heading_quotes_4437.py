"""Movement headings must quote only uniquely verified document text."""

from argumentation_analysis.reporting.restitution.reference_map import (
    group_entry,
    join,
    render_map,
    verified_heading,
)


def test_verification_preserves_punctuation_and_normalizes_whitespace():
    assert (
        verified_heading("alpha\n beta, gamma", "alpha beta, gamma", 8)
        == "alpha beta, gamma"
    )
    assert verified_heading("alpha beta. gamma", "alpha beta, gamma", 8) == ""
    assert verified_heading("alpha beta alpha beta", "alpha beta", 8) == ""
    assert verified_heading("alpha alpha alpha", "alpha alpha", 8) == ""
    assert verified_heading("alpha beta", "", 8) == ""


def test_located_heading_uses_document_punctuation_and_checks_alignment():
    document = "alpha beta. gamma delta epsilon"
    assert (
        verified_heading(document, "alpha beta, gamma delta", 8, 0)
        == "alpha beta. gamma delta"
    )
    assert verified_heading(document, "alpha beta, gamma delta", 8, 6) == ""
    assert verified_heading(document, "alpha beta, gamma delta", 8, None) == ""
    assert verified_heading(document, "alpha beta, gamma delta", 8, True) == ""


def test_parent_position_does_not_certify_an_unrelated_submovement():
    document = "parent words here. child words begin here."
    assert verified_heading(document, "child words begin, here", 8, 0) == ""
    start = document.index("child")
    assert (
        verified_heading(document, "child words begin, here", 8, start)
        == "child words begin here."
    )


def test_join_checks_ordinary_and_grouped_headings():
    state = {"raw_text": "alpha beta, gamma delta epsilon zeta eta theta iota"}
    reading = {
        "mouvements": [
            {
                "debut": "alpha beta, gamma delta epsilon zeta eta theta",
                "role": "recit",
                "start": 0,
            },
            {
                "debut": "alpha beta. gamma delta epsilon zeta eta theta",
                "role": "recit",
                "start": None,
            },
        ]
    }
    movements, _, _, outcomes = join(state, reading)
    text = render_map(reading, movements, set(), outcomes)
    assert "« alpha beta, gamma delta epsilon zeta eta theta […] »" in text
    assert "**2.**" in text
    assert "alpha beta. gamma" not in text
    grouped = "\n".join(group_entry(movements, 0, 1))
    assert "**1 à 2.**" in grouped
    assert "«" not in grouped


def test_grouped_headings_require_both_verified_snippets():
    movements = [
        {"role": "recit", "_group_heading_quote": "alpha beta"},
        {"role": "recit", "_group_heading_quote": "gamma delta"},
    ]
    assert "« alpha beta […] » … « gamma delta […] »" in group_entry(movements, 0, 1)[0]
