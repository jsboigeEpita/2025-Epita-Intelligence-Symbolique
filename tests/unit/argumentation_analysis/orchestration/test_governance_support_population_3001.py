"""#3001 (a′, R1079) — the GE-4 support population reaches the record and both Acts.

The R1077 census measured that the writer read ``copeland_scores``, a key
GE-4's ``vote_result`` never carries → ``scores == {}`` on every real vote,
and everything that says HOW SOLID the verdict is was dropped between
``_aggregate_governance_votes`` and the record: the per-option support across
methods (tallied from ``winners_per_method``), ``n_methods_decided`` and
``winner_basis`` (the tier that decided — condorcet → majority → plurality,
#2300). "11 methods out of 12" and "the plurality fallback tier only" are two
different verdicts that both Acts rendered with the same sentence.

Coordinator arbitration (R1079, issue comment 6079542976): the dead read
goes, the population gets wired, and the vote's QUALITATIVE robustness
band reaches the reader as appendix provenance — never a raw counter,
never a badge (#1914). The vote has left the Act II/III prompts.

Producer → state → appendix on the REAL writer (the R1078 lesson: a
hand-built record certifies a shape the producer does not emit).

Born red on ``c14c7f4ec``: main records no support population, renders a
unanimous vote and a 6/12 plurality-tier vote with the same sentence, and
the CLI prints ``Governance (method):`` with an empty body (``result`` is
never written).

Privacy: invented filler, opaque ids, no corpus sentence. No JVM, no LLM.
"""

from __future__ import annotations

import html

import pytest
from rich.console import Console

from argumentation_analysis.core.shared_state import UnifiedAnalysisState
from argumentation_analysis.orchestration.state_writers import (
    _write_governance_to_state,
)
from argumentation_analysis.reporting.restitution.appendix import render_appendix
from argumentation_analysis.reporting.restitution.cited_units import (
    qualitative_support_band,
)
from argumentation_analysis.reporting.restitution.state_adapter import (
    state_to_appendix_mapping,
)
from argumentation_analysis.reporting.restitution.act2_narrative_plugin import (
    build_act2_evidence,
    build_act2_prompt,
)
from argumentation_analysis.reporting.restitution.act3_conclusion_plugin import (
    build_act3_evidence,
    build_act3_prompt,
)

# Twelve distinct method names — the shape of a real winners_per_method
# (the aggregate consults the voting rules + social-choice functions).
_METHODS = (
    "majority",
    "plurality",
    "borda",
    "condorcet",
    "quadratic",
    "approval",
    "stv",
    "copeland",
    "kemeny_young",
    "schulze",
    "copeland_safe",
    "kemeny_young_safe",
)

_UNIT_TEXTS = {
    "arg_7": "Première position synthétique sur la clause opératoire.",
    "arg_9": "Seconde position détaillée sur le calendrier.",
    "arg_11": "Troisième position sur le périmètre exact.",
}


def _written_state(output: dict) -> UnifiedAnalysisState:
    """The REAL writer on the REAL state class — the producer boundary."""
    state = UnifiedAnalysisState(
        initial_text="filler text for the witness, no corpus content."
    )
    _write_governance_to_state(output, state, {})
    # The units the winner(s) resolve against — set after the write so the
    # writer decides the record's shape, not this fixture.
    state.identified_arguments = dict(_UNIT_TEXTS)
    return state


def _unanimous_output() -> dict:
    """A GE-4-shaped vote: every deciding method chose the same option."""
    return {
        "recommended_method": "condorcet",
        "vote_result": {
            "winner": "arg_7",
            "votes": ["arg_7"] * 12,
            "method": "formal-aggregation",
            "results": {
                "winners_per_method": {m: "arg_7" for m in _METHODS},
                "n_methods_decided": 12,
                "distinct_winners": ["arg_7"],
                "inter_method_disagreement": False,
                "condorcet_winner": "arg_7",
                "winner": "arg_7",
                "winner_basis": "condorcet",
            },
        },
    }


def _narrow_output() -> dict:
    """6/12 for the winner, the rest split — decided by the plurality tier.

    The coordinator's example: a narrow vote whose winner comes from the
    FALLBACK tier (no condorcet winner, no majority) must not read like a
    unanimous one.
    """
    wpm: dict[str, str] = {m: "arg_7" for m in _METHODS[:6]}
    wpm.update({m: "arg_9" for m in _METHODS[6:10]})
    wpm.update({m: "arg_11" for m in _METHODS[10:]})
    return {
        "recommended_method": "plurality",
        "vote_result": {
            "winner": "arg_7",
            "votes": [w for w in wpm.values()],
            "method": "formal-aggregation",
            "results": {
                "winners_per_method": wpm,
                "n_methods_decided": 12,
                "distinct_winners": ["arg_7", "arg_9", "arg_11"],
                "inter_method_disagreement": True,
                "condorcet_winner": None,
                "winner": "arg_7",
                "winner_basis": "plurality",
            },
        },
    }


_PROMPTS = {
    "act2": lambda st: build_act2_prompt(build_act2_evidence(st)),
    "act3": lambda st: build_act3_prompt(build_act3_evidence(st)),
}


def _deliberation(prompt: str) -> str:
    start = prompt.find("DÉLIBÉRATION COLLECTIVE")
    assert start != -1, "the prompt carries no deliberation block"
    return prompt[start:]


def _gov_line(prompt: str) -> str:
    """The GOUVERNANCE line only — lead + support band + divergence clause
    are ONE string. Negative assertions stay scoped here: the Act III
    template itself says « unanimité » elsewhere, and that is not the band
    under test."""
    text = _deliberation(prompt)
    start = text.find("GOUVERNANCE")
    assert start != -1, "the prompt carries no governance line"
    return text[start : text.find("\n", start)]


def _appendix(state: UnifiedAnalysisState) -> str:
    """The folded appendix for ``state`` through the production mapping.

    The vote section is HTML-escaped by ``render_appendix`` (``&#x27;`` for
    the apostrophe), so unescape before asserting on the French wording."""
    return html.unescape(render_appendix(state_to_appendix_mapping(state)))


def _vote_section(appendix: str) -> str:
    """The ``### Vote de la délibération`` section only — the appendix also
    carries a dimensional table, so negative assertions stay scoped here."""
    start = appendix.find("### Vote de la délibération")
    assert start != -1, "the appendix carries no vote section"
    return appendix[start:]


def _support_line(appendix: str, passage_text: str) -> str:
    """The ``Soutien de « <passage> » : <band>.`` line for one option."""
    marker = f"Soutien de « {passage_text} »"
    lines = [line for line in _vote_section(appendix).splitlines() if marker in line]
    assert len(lines) == 1, (passage_text, lines)
    return lines[0]


def _assert_vote_not_in_prompt(state: UnifiedAnalysisState, act: str) -> None:
    """The vote leaves the Acts: no governance line, no band, no winner id
    reaches either prompt — the support is appendix-only now. Scoped to the
    vote's own markers: the Act III template says « unanimité » in its own
    instructions, which is not the band."""
    prompt = _PROMPTS[act](state)
    for marker in (
        "GOUVERNANCE",
        "Vote de la délibération",
        "Soutien de «",
        "unanimité des scrutins",
        "palier de repli",
        "des 12 scrutins",
        "12 méthodes ont décidé",
        "arg_7",
        "arg_9",
        "arg_11",
    ):
        assert marker not in prompt, (act, marker)


class TestTheWriterRecordsTheSupportPopulation:
    """Producer → record: the tally, the count of deciding methods, the tier."""

    def test_a_unanimous_vote_records_support_for_the_winner(self) -> None:
        state = _written_state(_unanimous_output())
        record = state.governance_decisions[-1]
        assert record["winner"] == "arg_7"
        assert record["winner_provenance"] == "vote_aggregate"
        assert record["support_by_option"] == {"arg_7": 12}
        assert record["n_methods_decided"] == 12
        assert record["winner_basis"] == "condorcet"

    def test_a_narrow_vote_records_every_option_and_the_fallback_tier(self) -> None:
        state = _written_state(_narrow_output())
        record = state.governance_decisions[-1]
        assert record["support_by_option"] == {"arg_7": 6, "arg_9": 4, "arg_11": 2}
        assert record["n_methods_decided"] == 12
        assert record["winner_basis"] == "plurality"

    def test_the_dead_copeland_read_is_gone_no_scores_are_invented(self) -> None:
        """The honest shape: a GE-4 vote records NO option scores — the
        legacy read that never fired on a real vote is gone (R1079: measured,
        ``output["vote_result"]`` has one production writer, and it builds
        the key list at invoke_callables.py:2705 without copeland_scores)."""
        state = _written_state(_unanimous_output())
        record = state.governance_decisions[-1]
        assert record["scores"] == {}

    def test_a_vote_without_the_population_adds_no_phantom_fields(self) -> None:
        """Honest absence: a bare vote (no results verdict) stores none of
        the new fields — the population is earned, never defaulted."""
        state = _written_state(
            {"vote_result": {"winner": "arg_7", "method": "formal-aggregation"}}
        )
        record = state.governance_decisions[-1]
        assert record["winner"] == "arg_7"
        for absent in ("support_by_option", "n_methods_decided", "winner_basis"):
            assert absent not in record


@pytest.mark.parametrize("act", ["act2", "act3"])
class TestTheSupportBandReachesTheAppendix:
    """Record → appendix: a QUALITATIVE band carrying its COUNT (#1914, #3394).

    The vote has left the Act II/III prompts: each option's support is
    rendered via ``state_to_appendix_mapping`` + ``render_appendix`` only,
    and the prompt for the parametrised act must carry no trace of it."""

    def test_a_unanimous_vote_reads_as_unanimous(self, act: str) -> None:
        state = _written_state(_unanimous_output())
        line = _support_line(_appendix(state), _UNIT_TEXTS["arg_7"])
        assert "unanimité des scrutins" in line
        assert "large majorité" not in line
        assert "de justesse" not in line
        assert "palier de repli" not in line
        _assert_vote_not_in_prompt(state, act)

    def test_a_narrow_plurality_vote_reads_as_narrow(self, act: str) -> None:
        state = _written_state(_narrow_output())
        appendix = _appendix(state)
        line = _support_line(appendix, _UNIT_TEXTS["arg_7"])
        assert "de justesse" in line
        assert "palier de repli" in line
        assert "(6 des 12 scrutins" in line
        # R1080: the winner holds exactly half the methods (6/12) — a tie is
        # not a majority, and the appendix band must not say one. « majorité »
        # names the majority METHOD in the methods list, never the band.
        section = _vote_section(appendix)
        assert "unanimité" not in section
        assert "majorité étroite" not in section
        assert "large majorité" not in section
        assert "à l'unanimité" not in section
        _assert_vote_not_in_prompt(state, act)

    def test_the_band_carries_its_count_with_its_word(self, act: str) -> None:
        """#1914 → #3394: the band keeps its qualitative word AND carries the
        counted support from the record. #1914 banned a BARE counter (a number
        with no population behind it); #3394 bans the opposite defect — the
        word with no count (« une large majorité des méthodes de vote » on 4
        of 10 cycle-0 renders). The counted phrase rides the band: both sides
        of the fraction, or nothing."""
        state = _written_state(_unanimous_output())
        line = _support_line(_appendix(state), _UNIT_TEXTS["arg_7"])
        assert "unanimité des scrutins qui ont décidé (12 des 12 scrutins" in line
        state = _written_state(_narrow_output())
        line = _support_line(_appendix(state), _UNIT_TEXTS["arg_7"])
        assert "(6 des 12 scrutins" in line
        _assert_vote_not_in_prompt(state, act)

    def test_a_divergent_vote_carries_each_winners_band_next_to_its_text(
        self, act: str
    ) -> None:
        """#2989 + #3001: in a divergence, each winner's support travels
        beside its text, not behind one aggregate number."""
        state = _written_state(_narrow_output())
        appendix = _appendix(state)
        # each option's support line carries its own passage text + count
        assert "(6 des 12 scrutins" in _support_line(appendix, _UNIT_TEXTS["arg_7"])
        assert "(4 des 12 scrutins" in _support_line(appendix, _UNIT_TEXTS["arg_9"])
        assert "(2 des 12 scrutins" in _support_line(appendix, _UNIT_TEXTS["arg_11"])
        section = _vote_section(appendix)
        assert "Méthodes pour le passage en tête" in section
        assert "Autre préférence" in section
        # R1080: 6/12, 4/12 and 2/12 hold no majority — each option's band
        # is majority-free.
        assert "majorité étroite" not in section
        assert "large majorité" not in section
        _assert_vote_not_in_prompt(state, act)

    def test_a_lead_winner_below_half_reads_as_no_majority(self, act: str) -> None:
        """R1080: a condorcet-tier winner chosen by fewer than half the
        deciding methods — the tier decided, but the line must not say a
        majority of the methods did. Realistic shape: the pairwise champion
        that only 5 of 12 methods name as their winner."""
        wpm: dict[str, str] = {m: "arg_7" for m in _METHODS[:5]}
        wpm.update({m: "arg_9" for m in _METHODS[5:9]})
        wpm.update({m: "arg_11" for m in _METHODS[9:]})
        output = {
            "recommended_method": "condorcet",
            "vote_result": {
                "winner": "arg_7",
                "votes": [w for w in wpm.values()],
                "method": "formal-aggregation",
                "results": {
                    "winners_per_method": wpm,
                    "n_methods_decided": 12,
                    "distinct_winners": ["arg_7", "arg_9", "arg_11"],
                    "inter_method_disagreement": True,
                    "condorcet_winner": "arg_7",
                    "winner": "arg_7",
                    "winner_basis": "condorcet",
                },
            },
        }
        state = _written_state(output)
        appendix = _appendix(state)
        # each option's support line carries its passage text + no-majority band
        assert "partie seulement des scrutins (5 des 12 scrutins" in _support_line(
            appendix, _UNIT_TEXTS["arg_7"]
        )
        assert "partie seulement des scrutins (4 des 12 scrutins" in _support_line(
            appendix, _UNIT_TEXTS["arg_9"]
        )
        assert "partie seulement des scrutins (3 des 12 scrutins" in _support_line(
            appendix, _UNIT_TEXTS["arg_11"]
        )
        # no divergent winner holds a majority either (5/4/3) — the BANDS
        # are majority-free.
        section = _vote_section(appendix)
        assert "majorité étroite" not in section
        assert "large majorité" not in section
        assert "à l'unanimité" not in section
        _assert_vote_not_in_prompt(state, act)


class TestTheBandMatchesTheDefinition:
    """R1080: the band's words are checked against the DEFINITION on the full
    grid — n 1..12 × s 1..n × basis — not against the function's own
    thresholds.

    A majority means strictly more than half: the word "majorité" appears
    iff 2s > n (a tie, 2s == n, is not one); unanimity iff s == n; "large"
    iff 3s >= 2n. On the pre-rework head ``3ae69904b`` this reddens on 144
    cells: 108 that affirmatively claim « une majorité étroite » with
    2s <= n (36 per non-plurality basis — the coordinator's count,
    reproduced on this seat), plus the 36 plurality cells whose « aucune
    majorité claire » carries the word into a support that holds none."""

    def test_every_cell_of_the_grid_matches_the_definition(self) -> None:
        for n in range(1, 13):
            for s in range(1, n + 1):
                for basis in (None, "condorcet", "majority", "plurality"):
                    band = qualitative_support_band(s, n, basis)
                    assert band is not None, (s, n, basis)
                    if s == n:
                        assert "unanimité" in band, (s, n, basis, band)
                        continue
                    assert ("majorit" in band) == (2 * s > n), (s, n, basis, band)
                    assert ("large" in band) == (3 * s >= 2 * n), (
                        s,
                        n,
                        basis,
                        band,
                    )


@pytest.mark.parametrize("act", ["act2", "act3"])
class TestTheBandIsAVoteOnlyClause:
    """The robustness clause grafts onto the ``kind`` framing of #3000 — it
    must NOT fire for the fallback origins, whose winner is not a unit."""

    def test_an_llm_resolution_gets_no_support_band(self, act: str) -> None:
        output = {
            "llm_governance_assessment": {
                "recommended_method": "copeland",
                "recommended_resolution": "compromise",
                "stakeholder_analysis": [
                    {"agent": "elector_a", "position": "x", "influence": 0.5}
                ],
            }
        }
        state = _written_state(output)
        text = _deliberation(_PROMPTS[act](state))
        assert "unanimité des méthodes" not in text
        assert "Le soutien de ce verdict" not in text


class TestTheCliPrintsWhatTheRecordCarries:
    """The dead ``result`` read (never written) is repaired: the CLI line
    prints the winner and its origin, not an empty body."""

    def test_the_governance_line_names_the_winner_and_its_origin(self) -> None:
        from argumentation_analysis.cli.output_formatter import _render_debate

        console = Console(record=True, width=100)
        _render_debate(
            console,
            {
                "debate_transcripts": [],
                "governance_decisions": [
                    {
                        "id": "gov_1",
                        "method": "copeland",
                        "winner": "arg_7",
                        "winner_provenance": "vote_aggregate",
                    }
                ],
            },
        )
        rendered = console.export_text()
        assert "Governance (copeland)" in rendered
        assert "arg_7" in rendered
        # #3238 — re-pinned from "vote social-choice": the origin label
        # now speaks the reader's French.
        assert "vote de la délibération" in rendered
        # the dead body is gone: no trailing empty colon line
        assert "Governance (copeland): \n" not in rendered

    def test_an_unrecorded_origin_is_said_not_guessed(self) -> None:
        from argumentation_analysis.cli.output_formatter import _render_debate

        console = Console(record=True, width=100)
        _render_debate(
            console,
            {
                "debate_transcripts": [],
                "governance_decisions": [
                    {"id": "gov_1", "method": "borda", "winner": "arg_9"}
                ],
            },
        )
        rendered = console.export_text()
        assert "arg_9" in rendered
        assert "origine non enregistrée" in rendered
