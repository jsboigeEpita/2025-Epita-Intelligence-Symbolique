"""#3572 item 2e — a stance, an aim or an equality the writer states must be
carried by a field the act shows.

Two classes were measured on the kept panel rows (counts and labels only):

* the Act I stance gloss, kept twice — c14 doc_B (5 of 6) and c20 doc_C
  (6 of 6, central). On the c20 row the state carries a free-text
  ``interests`` on all 7 players (a strategist gloss, not a verified field)
  and the Act I prompt renders none of it: the writer enlarged a bare
  ``for`` into a thesis about what the document says the party wants;
* the c12 tie, written by the writer while the numbers it had were not equal.

No consigne bound either class: ``_FAIL_LOUD_INSTRUCTION`` bars invented
metadata, :data:`speaker_record.SPEAKER_NAMING_RULE` binds the speaker,
:data:`reading_record.READING_BASIS_RULE` binds the bounds. The bar is one
constant carried by the three act consignes — the gesture #3082 and #3237
already made for the speaker and the cause rule.

Born red on ``main``: the constant does not exist there and no act prompt
carries the bar (3 failed + 1 error, measured with the final bytes in a
throwaway worktree at ``origin/main``). Green here.

State-independent and synthetic: the three prompts are built from their
empty evidence dataclasses — no stored state, no corpus text, no model call,
no network. The bar rides on the consigne, not on any recorded value, so
this witness needs none.
"""

import pytest

#: The first line of the bar. Asserted as a literal so the RED state on
#: ``main`` comes from the prompt's content, not from an import error.
BAR_HEAD = "UNE STANCE, UN BUT OU UNE ÉGALITÉ"

#: The two measured classes, each named in the bar.
BAR_CLASSES = ("stance", "égalité")


def _prompts():
    """The three act prompts, built from EMPTY evidence — the bar is a
    consigne, so an empty state is the honest fixture."""
    from argumentation_analysis.reporting.restitution.act1_framing_plugin import (
        Act1Evidence,
        build_act1_prompt,
    )
    from argumentation_analysis.reporting.restitution.act2_narrative_plugin import (
        Act2Evidence,
        build_act2_prompt,
    )
    from argumentation_analysis.reporting.restitution.act3_conclusion_plugin import (
        Act3Evidence,
        build_act3_prompt,
    )

    return {
        "act1": build_act1_prompt(Act1Evidence()),
        "act2": build_act2_prompt(Act2Evidence()),
        "act3": build_act3_prompt(Act3Evidence()),
    }


class TestEveryActCarriesTheBar:
    """Born red on ``main``: no act prompt carries the bar."""

    @pytest.mark.parametrize("act", ["act1", "act2", "act3"])
    def test_the_act_consigne_carries_the_bar(self, act):
        prompt = _prompts()[act]
        assert BAR_HEAD in prompt, (
            f"{act}'s consigne does not bind a stance or an equality to a field: "
            "the writer is free to enlarge a label into a thesis and to call "
            "unequal numbers a tie"
        )

    @pytest.mark.parametrize("act", ["act1", "act2", "act3"])
    def test_the_bar_rides_once_and_both_classes_are_named(self, act):
        prompt = _prompts()[act]
        assert prompt.count(BAR_HEAD) == 1, "the bar is duplicated in this act"
        for word in BAR_CLASSES:
            assert word in prompt, f"the bar never names its class: {word}"


class TestTheBarHasOneHome:
    """One constant, three consumers — the #3082/#3237 gesture.

    Born red on ``main`` as an import error: the module does not exist there.
    """

    def test_one_constant_serves_the_three_acts(self):
        from argumentation_analysis.reporting.restitution import (
            act1_framing_plugin,
            act2_narrative_plugin,
            act3_conclusion_plugin,
            writer_claim_contract,
        )

        rule = writer_claim_contract.WRITER_CLAIM_RULE
        assert act1_framing_plugin.WRITER_CLAIM_RULE is rule
        assert act2_narrative_plugin.WRITER_CLAIM_RULE is rule
        assert act3_conclusion_plugin.WRITER_CLAIM_RULE is rule

    def test_the_bar_ends_a_line_so_it_cannot_glue_to_the_next_rule(self):
        from argumentation_analysis.reporting.restitution.writer_claim_contract import (
            WRITER_CLAIM_RULE,
        )

        assert WRITER_CLAIM_RULE.endswith("\n"), (
            "a consigne concatenated without its own newline would run into the "
            "next rule of the same list"
        )


class TestTheBarDoesNotReplaceWhatWasAlreadyBound:
    """Regression guard: the three acts keep the speaker and reading-basis
    rules they already carried, and the bar is appended after them."""

    @pytest.mark.parametrize("act", ["act1", "act2", "act3"])
    def test_the_existing_rules_survive_and_precede_the_bar(self, act):
        from argumentation_analysis.reporting.restitution.reading_record import (
            READING_BASIS_RULE,
        )
        from argumentation_analysis.reporting.restitution.speaker_record import (
            SPEAKER_NAMING_RULE,
        )

        prompt = _prompts()[act]
        assert SPEAKER_NAMING_RULE in prompt
        if act != "act1":  # Act I carries the speaker rule, not the bounds rule
            assert READING_BASIS_RULE in prompt
            assert prompt.index(READING_BASIS_RULE) < prompt.index(BAR_HEAD)
        assert prompt.index(SPEAKER_NAMING_RULE) < prompt.index(BAR_HEAD)
