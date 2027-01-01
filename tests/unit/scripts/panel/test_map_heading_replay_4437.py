"""The replay checks emitted headings, not the producer's annotations."""

from scripts.panel import map_heading_replay_4437 as replay


def test_screen_finds_false_and_true_quotes_independently(monkeypatch):
    monkeypatch.setattr(
        replay,
        "render_card",
        lambda *_: "**1. « alpha beta […] »**\n**2. « gamma, delta […] »**\n",
    )
    state = {
        "raw_text": "alpha\n beta gamma. delta",
        "argument_map_reading": {"mouvements": []},
    }
    assert replay.screen(state) == {
        "states": 1,
        "rendered": 1,
        "said": 2,
        "true": 1,
        "false": 1,
    }
    assert replay.screen({}) == {"states": 1, "missing_reading": 1}
    assert replay.screen({"argument_map_reading": {"mouvements": []}}) == {
        "states": 1,
        "missing_document": 1,
    }
