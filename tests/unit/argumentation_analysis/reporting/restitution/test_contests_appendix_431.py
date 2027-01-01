"""Contests remain readable in the folded appendix, one line per pair."""

from argumentation_analysis.reporting.restitution.appendix import render_appendix
from argumentation_analysis.utils import taxonomy_loader


def test_each_contest_carries_both_meanings_and_escapes_its_passage(monkeypatch):
    meanings = {
        "one": "First meaning",
        "two": "Second meaning",
        "three": "Third meaning",
    }
    monkeypatch.setattr(
        taxonomy_loader,
        "taxonomy_definition",
        lambda name, path: meanings.get(name, ""),
    )
    state = {
        "identified_arguments": {"arg_1": {"text": "A <script> invented passage"}},
        "identified_fallacies": {},
        "dung_frameworks": {
            "f": {
                "name": "dung_arbitration",
                "attacks": [["a", "b"], ["a", "c"]],
                "extensions": {
                    "enabled": True,
                    "candidates_provenance": [
                        {"id": "a", "target_argument": "arg_1", "fallacy_type": "one"},
                        {"id": "b", "target_argument": "arg_1", "fallacy_type": "two"},
                        {
                            "id": "c",
                            "target_argument": "arg_1",
                            "fallacy_type": "three",
                        },
                    ],
                    "surviving_ids": ["a", "c"],
                    "eliminated_ids": {"b": "a"},
                },
            }
        },
    }
    rendered = render_appendix(state)
    lines = [
        line
        for line in rendered.splitlines()
        if "se contestent sur la même unité" in line
    ]
    assert len(lines) == 2
    assert "First meaning (one)" in lines[0] and "Second meaning (two)" in lines[0]
    assert "First meaning (one)" in lines[1] and "Third meaning (three)" in lines[1]
    assert "les deux lectures sont maintenues" in lines[1]
    assert "&lt;script&gt;" in rendered and "<script>" not in rendered
