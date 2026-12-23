"""The first act written from the document's matter (#4126)."""

from __future__ import annotations

import re

import pytest

from argumentation_analysis.core.shared_state import UnifiedAnalysisState
from argumentation_analysis.reporting.restitution import act1_framing_plugin as act1
from argumentation_analysis.reporting.restitution import first_page as fp

TEXT = "Citizens, the bridge must be built before winter. The mayor refuses it."

GAME = {
    "status": "ok",
    "winner": "build the bridge",
    "single_player": [
        {
            "player": "The mayor",
            "reports": "wait for a vote",
            "winner": "wait for a vote",
        }
    ],
    "coalitions": [],
    "dropped_against_interest": 2,
    "borda": {
        "status": "ok",
        "winner": "repair the ferry",
        "single_player": [],
        "coalitions": [],
    },
}

PLAYERS = [
    {
        "name": "The speaker",
        "role": "candidate",
        "stance": "for",
        "basis": "text",
        "quote": "the bridge must be built before winter",
    },
    {"name": "The mayor", "stance": "against", "named_offset": 50},
    {"name": "The ferry company", "stance": "against"},
    {"name": "The builders", "stance": "for", "anchor": "unanchored"},
]


def _state(arm: str = "plain") -> UnifiedAnalysisState:
    state = UnifiedAnalysisState(TEXT)
    state.source_metadata = {
        "discourse_type": "other",
        "speaker": "A candidate",
        "title": "Speech on the bridge",
        "venue": None,
        "date_or_year": "1931",
        "era": "1930-1935",
        "is_public_domain": True,
    }
    state.stakes_and_stakeholders = {
        "stakes": ["Whether the bridge is built before winter."],
        "discursive_arena": "campaign speech",
    }
    state.identified_arguments = {"arg_1": "The bridge must be built before winter."}
    state.identified_fallacies = {
        "f1": {
            "type": "Fausse alternative",
            "family": "Influence",
            "target_argument_id": "arg_1",
            "justification": "two options only",
        }
    }
    state.strategic_read = {
        "reading": "The speaker plays the town against the mayor.",
        "players": PLAYERS,
        "options": ["build the bridge", "wait for a vote", "repair the ferry"],
        "game": GAME,
    }
    state.first_page_armed = arm
    return state


def _prompt(state: UnifiedAnalysisState) -> str:
    return act1.build_act1_prompt(act1.build_act1_evidence(state))


# --- the setting -------------------------------------------------------------


def test_the_control_is_the_default_and_an_unknown_value_raises(monkeypatch):
    monkeypatch.delenv(fp.FIRST_PAGE_ENV_VAR, raising=False)
    assert fp.first_page_from_env() == "full"
    assert fp.parse_first_page_value("  ") == "full"
    with pytest.raises(ValueError, match="ARGUMENTATION_FIRST_PAGE"):
        fp.parse_first_page_value("short")


def test_the_context_wins_over_the_environment(monkeypatch):
    from argumentation_analysis.orchestration.unified_pipeline import (
        _resolve_first_page,
    )

    monkeypatch.setenv(fp.FIRST_PAGE_ENV_VAR, "plain")
    assert _resolve_first_page(None) == "plain"
    assert _resolve_first_page({"first_page": "full"}) == "full"


def test_the_state_names_the_arm_only_when_it_ran():
    state = _state("")
    assert "first_page_armed" not in state.get_state_snapshot(summarize=True)
    state.first_page_armed = "plain"
    assert state.get_state_snapshot(summarize=True)["first_page_armed"] == "plain"


# --- the document ------------------------------------------------------------


def test_a_field_without_a_value_is_not_mentioned():
    prompt = _prompt(_state())
    assert "Speech on the bridge" in prompt
    assert "renseigné" not in prompt, "an empty field is not told"
    assert "other" not in prompt, "« other » is not a kind of speech"
    assert "domaine public" not in prompt, "the corpus's own bookkeeping"


def test_a_recorded_date_replaces_the_corpus_ranges():
    fields = fp.document_fields({"date_or_year": "1931", "era": "1930-1935"})
    assert fields == {"date_or_year": "1931"}
    assert fp.document_fields({"era": "1930-1935"}) == {"era": "1930-1935"}


def test_the_recorded_genre_is_never_told_as_unknown():
    control, plain = _prompt(_state("")), _prompt(_state())
    assert "campaign speech" in plain
    assert "on ne sait pas quel" in control, "the control's failed lookup"
    assert "on ne sait pas quel" not in plain


# --- the families ------------------------------------------------------------


def test_the_families_are_the_ones_found_in_this_text():
    prompt = _prompt(_state())
    line = next(x for x in prompt.splitlines() if x.startswith("  - Influence"))
    assert "1 passage" in line and "Fausse alternative" in line
    assert "définition" in line, "the taxonomy's own line"
    assert "Sophismes d'appel aux émotions" not in prompt, "not the expected list"
    assert "sévérité" not in prompt


def test_a_text_without_a_fallacy_says_so():
    state = _state()
    state.identified_fallacies = {}
    assert "aucun sophisme" in _prompt(state)


# --- the strategic reading ---------------------------------------------------


def test_a_player_the_text_quotes_or_names_keeps_a_line_and_the_others_share_one():
    block = fp.strategic_block(_state().strategic_read)
    known, shared = block.split("Autres parties")
    assert "« the bridge must be built before winter »" in known
    assert "The mayor (against) — le texte nomme cette partie" in known
    shared = shared.splitlines()[0]
    assert "The ferry company" in shared and "The builders" in shared
    assert block.count("vérifiée") == 1, "the provenance is said once"


def test_the_result_is_told_without_the_rules_or_the_ballots():
    prompt = _prompt(_state())
    assert "L'option qui l'emporte est « build the bridge »." in prompt
    assert "une autre donne « repair the ferry »" in prompt
    assert "The mayor gagnerait à cacher sa préférence" in prompt
    for word in ("Condorcet", "Borda", "bulletin", "Pivot", "ÉCARTÉS"):
        assert word not in prompt


def test_no_winner_and_no_reading_are_both_said():
    block = fp.strategic_block({"game": {"status": "no_condorcet_winner"}})
    assert "Aucune option ne l'emporte sur toutes les autres." in block
    assert "aucune lecture stratégique" in fp.strategic_block({})


def test_the_appendix_holds_what_the_page_left_out():
    lines = "\n".join(fp.strategic_ledger(_state()))
    assert "Condorcet" in lines and "Borda" in lines and "ÉCARTÉS (2)" in lines
    assert not re.search(r"\bne (?:le|la|conclus)\b", lines), "no order to a writer"
    assert fp.strategic_ledger(_state("")) == [], "the control's act tells them"


# --- the lines the pipeline reads back ---------------------------------------


def test_the_closing_lines_keep_the_format_the_pipeline_parses():
    prompt = _prompt(_state())
    assert act1._extract_interpretive_question(prompt)
    assert len(act1._extract_announced_checks(prompt)) == 1
