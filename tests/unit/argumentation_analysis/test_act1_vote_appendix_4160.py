"""The experimental arm moves the recorded vote, not the players (#4160)."""

import hashlib
from types import SimpleNamespace

import pytest

from argumentation_analysis.reporting.restitution.act1_framing_plugin import (
    Act1Evidence,
    build_act1_prompt,
)
from argumentation_analysis.reporting.restitution.appendix import render_appendix
from argumentation_analysis.reporting.restitution.state_adapter import (
    state_to_appendix_mapping,
)
from argumentation_analysis.reporting.restitution.act1_vote_setting import (
    ACT1_VOTE_APPENDIX_ENV,
)
from tests.unit.argumentation_analysis.reporting.restitution.prompt_baselines import (
    restore_former_wording,
)


def _read():
    return {
        "reading": "Lecture conservée",
        "players": [{"name": "Alice"}],
        "options": ["choix A", "choix B"],
        "preferences": {"Alice": ["bulletin A", "bulletin B"]},
        "game": {
            "status": "ok",
            "winner": "choix A",
            "single_player": [
                {"player": "Alice", "reports": "pivot témoin", "winner": "choix B"}
            ],
            "coalitions": [],
            "dropped_against_interest": 3,
            "borda": {"winner": "choix A"},
        },
    }


def test_vote_arm_preserves_record_in_folded_appendix(monkeypatch):
    read = _read()
    evidence = Act1Evidence(strategic_read=read)
    monkeypatch.delenv(ACT1_VOTE_APPENDIX_ENV, raising=False)
    default = build_act1_prompt(evidence)
    monkeypatch.setenv(ACT1_VOTE_APPENDIX_ENV, "off")
    old_prompt = build_act1_prompt(evidence)
    assert "Condorcet" in old_prompt and "pivot témoin" in old_prompt
    assert "strategic_vote" not in state_to_appendix_mapping(
        SimpleNamespace(strategic_read=read)
    )
    monkeypatch.setenv(ACT1_VOTE_APPENDIX_ENV, "  ")
    assert build_act1_prompt(evidence) == default
    monkeypatch.setenv(ACT1_VOTE_APPENDIX_ENV, "on")
    prompt = build_act1_prompt(evidence)
    assert prompt == default
    for value in (
        "Condorcet",
        "Borda",
        "pivot témoin",
        "bulletin A",
        "Déplacements ÉCARTÉS",
    ):
        assert value not in prompt
    assert "Alice" in prompt and "Lecture conservée" in prompt
    mapping = state_to_appendix_mapping(SimpleNamespace(strategic_read=read))
    appendix = render_appendix(mapping)
    assert (
        appendix.index("<details>")
        < appendix.index("bulletin A")
        < appendix.index("</details>")
    )
    assert (
        "pivot témoin" in appendix
        and "déplacements écartés contraires aux intérêts" in appendix
    )
    assert "3" in appendix and "Borda" in appendix
    assert "dropped_against_interest" not in appendix
    assert read == _read()


def test_vote_annex_uses_confronted_places_and_keeps_colliding_ballots(monkeypatch):
    from argumentation_analysis.agents.core.context.arena_place import ArenaPlaceCheck
    from argumentation_analysis.agents.core.context import arena_place

    monkeypatch.setenv(ACT1_VOTE_APPENDIX_ENV, "on")
    check = ArenaPlaceCheck(
        status="contradicted", places=("Nordville",), document_place="Sudville"
    )
    monkeypatch.setattr(arena_place, "confront_state_places", lambda state: check)
    read = _read()
    read["preferences"] = {
        "Nordville": ["Nordville", "Sudville"],
        "Sudville": ["Sudville", "Nordville"],
    }
    read["game"]["players"] = ["Nordville", "Sudville"]
    read["game"]["options"] = ["Nordville", "Sudville"]
    read["game"]["winner"] = "Nordville"
    read["game"]["single_player"] = [{"player": "Sudville", "winner": "Nordville"}]
    mapping = state_to_appendix_mapping(SimpleNamespace(strategic_read=read))
    vote = mapping["strategic_vote"]
    first, second = vote["game"]["players"]
    assert first != second
    assert vote["game"]["options"] == [first, second]
    assert vote["preferences"] == {
        first: ["Sudville", "Sudville"],
        second: ["Sudville", "Sudville"],
    }
    assert [entry["matched_option"] for entry in vote["ballot_matches"][first]] == [
        first,
        second,
    ]
    assert [entry["matched_option"] for entry in vote["ballot_matches"][second]] == [
        second,
        first,
    ]
    assert vote["game"]["winner"] == first
    assert vote["game"]["single_player"] == [{"player": second, "winner": first}]
    appendix = render_appendix(mapping)
    assert "Nordville" not in appendix
    assert first in appendix and second in appendix


def test_place_correction_preserves_institution_player(monkeypatch):
    from argumentation_analysis.agents.core.context.arena_place import ArenaPlaceCheck
    from argumentation_analysis.agents.core.context import arena_place

    monkeypatch.setenv(ACT1_VOTE_APPENDIX_ENV, "on")
    monkeypatch.setattr(
        arena_place,
        "confront_state_places",
        lambda state: ArenaPlaceCheck(
            status="contradicted", places=("Nordville",), document_place="Sudville"
        ),
    )
    read = _read()
    read["players"] = [
        {"name": "Nordville Tribune", "role": "institution"},
        {"name": "Nordville audience", "role": "audience"},
    ]
    read["preferences"] = {
        "Nordville Tribune": ["choix A"],
        "Nordville audience": ["choix A"],
    }
    read["game"]["players"] = ["Nordville Tribune", "Nordville audience"]
    read["game"]["single_player"] = [
        {
            "player": "Nordville Tribune",
            "winner": "choix A",
            "reports": "Nordville Tribune pivote à Nordville",
        }
    ]
    vote = state_to_appendix_mapping(SimpleNamespace(strategic_read=read))[
        "strategic_vote"
    ]
    assert vote["game"]["players"] == ["Nordville Tribune", "Sudville audience"]
    assert "Nordville Tribune" in vote["preferences"]
    assert "Sudville audience" in vote["preferences"]
    assert vote["game"]["single_player"][0]["player"] == "Nordville Tribune"
    assert vote["game"]["single_player"][0]["reports"] == (
        "Nordville Tribune pivote à Sudville"
    )


def test_normalised_ballot_entry_keeps_its_option_reference(monkeypatch):
    from argumentation_analysis.agents.core.context.arena_place import ArenaPlaceCheck
    from argumentation_analysis.agents.core.context import arena_place

    monkeypatch.setenv(ACT1_VOTE_APPENDIX_ENV, "on")
    monkeypatch.setattr(
        arena_place,
        "confront_state_places",
        lambda state: ArenaPlaceCheck(
            status="contradicted", places=("Nordville",), document_place="Sudville"
        ),
    )
    read = _read()
    read["preferences"] = {"Alice": ["Nordville.", "SUDVILLE", "unknown", "NORDVILLE"]}
    read["game"]["options"] = ["Nordville", "Sudville"]
    vote = state_to_appendix_mapping(SimpleNamespace(strategic_read=read))[
        "strategic_vote"
    ]
    first, second = vote["game"]["options"]
    entries = vote["ballot_matches"]["Alice"]
    assert entries[0]["matched_option"] == first
    assert entries[1]["matched_option"] == second
    assert entries[2]["matched_option"] is None
    assert entries[3]["matched_option"] == first
    assert entries[3]["declared"] == "Sudville"
    assert "référence" not in entries[3]["declared"]
    assert "nordville" not in render_appendix({"strategic_vote": vote}).casefold()
    assert first != second

    read["preferences"] = {"Alice": ["NORDVILLE"]}
    read["game"]["options"] = ["Nordville", "autre"]
    vote = state_to_appendix_mapping(SimpleNamespace(strategic_read=read))[
        "strategic_vote"
    ]
    assert vote["game"]["options"] == ["Sudville", "autre"]
    assert vote["ballot_matches"]["Alice"][0]["matched_option"] == "Sudville"


def test_appendix_escapes_markup_and_strips_nested_source_fields(monkeypatch):
    monkeypatch.setenv(ACT1_VOTE_APPENDIX_ENV, "on")
    read = _read()
    read["game"]["single_player"][0]["raw_text"] = "secret passage"
    read["preferences"]["Alice"][0] = "</details><script>alert(1)</script>"
    appendix = render_appendix(
        state_to_appendix_mapping(SimpleNamespace(strategic_read=read))
    )
    assert "secret passage" not in appendix
    assert "<script>" not in appendix
    assert "&lt;script&gt;" in appendix


def test_off_prompt_matches_post_4252_fingerprint(monkeypatch):
    # Updated for #4252: the old prompt deliberately lost the announced points.
    # Later changes of wording are declared in ``prompt_baselines`` and undone.
    monkeypatch.setenv(ACT1_VOTE_APPENDIX_ENV, "off")
    read = {
        "reading": "A",
        "players": [{"name": "Alice"}],
        "game": {"status": "ok", "winner": "A", "borda": {"winner": "A"}},
    }
    prompt = build_act1_prompt(Act1Evidence(strategic_read=read))
    prompt = restore_former_wording(prompt, "act1")
    assert hashlib.sha256(prompt.encode()).hexdigest() == (
        "80a7c55c71c2e1bac541573eff9312212c2743e1c12090bcbd888ca06bd5b3bf"
    )


def test_setting_rejects_misspelling(monkeypatch):
    monkeypatch.setenv(ACT1_VOTE_APPENDIX_ENV, "onn")
    with pytest.raises(ValueError):
        build_act1_prompt(Act1Evidence())
