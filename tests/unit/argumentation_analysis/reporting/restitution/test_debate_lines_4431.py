"""#4431 — Acts II and III receive each exchange with the passage it is about."""

from types import SimpleNamespace

import pytest

from argumentation_analysis.reporting.restitution.act2_narrative_plugin import (
    build_act2_evidence,
    build_act2_prompt,
)
from argumentation_analysis.reporting.restitution.act3_conclusion_plugin import (
    _DEBATE_PROVENANCE_TAG,
    build_act3_evidence,
    build_act3_prompt,
)
from argumentation_analysis.reporting.restitution.debate_lines import (
    DebateExchange,
    collect_debate,
    debate_line,
)
from scripts.panel.credit_items import lenses_named

PASSAGE = "Le port ferme chaque hiver, donc la ville vit de ses réserves."
EXCHANGE = {
    "argument_id": "arg_1",
    "point": "La fermeture du port explique les réserves.",
    "rebuttal": "Le passage ne dit rien des autres routes.",
}


def _state(exchanges, **over):
    return SimpleNamespace(
        identified_arguments={
            "arg_1": f'La ville dépend de son port. [quote: "{PASSAGE}"]',
            "arg_2": "La taxe a baissé deux fois.",
        },
        debate_transcripts=[{"id": "debate_1", "exchanges": exchanges}],
        **over,
    )


def test_the_exchange_arrives_with_the_passage_it_is_about():
    (exchange,) = collect_debate(_state([EXCHANGE]), 4)
    assert exchange.passage == PASSAGE
    assert exchange.point == EXCHANGE["point"]
    assert exchange.rebuttal == EXCHANGE["rebuttal"]


def test_an_argument_that_quotes_nothing_is_told_as_we_state_it():
    (exchange,) = collect_debate(_state([dict(EXCHANGE, argument_id="arg_2")]), 4)
    assert exchange.passage == "La taxe a baissé deux fois."


@pytest.mark.parametrize("unit_id", [None, "", "arg_99"])
def test_an_exchange_on_no_known_argument_names_no_passage(unit_id):
    (exchange,) = collect_debate(_state([dict(EXCHANGE, argument_id=unit_id)]), 4)
    assert exchange.passage == ""
    assert "sur le passage" not in debate_line(1, exchange)


def test_a_position_the_speaker_reports_is_said_so():
    state = _state(
        [EXCHANGE], argument_provenance={"arg_1": {"move_author": "reported"}}
    )
    (exchange,) = collect_debate(state, 4)
    assert f"« {PASSAGE} » (position rapportée)" in debate_line(1, exchange)


def test_an_empty_exchange_is_left_out_and_the_limit_holds():
    empty = {"point": "", "rebuttal": None, "argument_id": "arg_1"}
    assert collect_debate(_state([empty]), 4) == []
    assert len(collect_debate(_state([empty] + [EXCHANGE] * 5), 4)) == 4


def test_the_credit_ledger_knows_the_words_the_act_is_asked_for():
    """The tag tells the writer how to attribute an exchange; the ledger that
    follows the judge's credits must name the debate by those words."""
    asked = _DEBATE_PROVENANCE_TAG.split("« ")[1].split("…")[0]
    assert asked.startswith("dans le débat")
    assert lenses_named(asked) == ["debate"]
    assert lenses_named("il entre dans le débat public") == []


def test_what_the_debate_did_not_write_has_no_label():
    line = debate_line(2, DebateExchange(point="Une thèse", rebuttal="Une objection"))
    assert line == (
        "  - DÉBAT (échange 2) : défense « Une thèse » / objection « Une objection »."
    )


@pytest.mark.parametrize(
    "build, render",
    [
        (build_act2_evidence, build_act2_prompt),
        (build_act3_evidence, build_act3_prompt),
    ],
)
def test_both_acts_are_handed_the_whole_exchange(build, render):
    prompt = render(build(_state([EXCHANGE])))
    line = next(ln for ln in prompt.splitlines() if "DÉBAT (échange 1)" in ln)
    for said in (PASSAGE, *(v for k, v in EXCHANGE.items() if k != "argument_id")):
        assert f"« {said} »" in line
    assert "arg_1" not in line


FIRST, ANSWER = "Le moulin tourne depuis hier.", "Il tourne à vide, ma fille."
PLAY = f"MEUNIER.\n\n{FIRST}\n\nTANTE ROSE.\n\n{ANSWER}\n\n" * 2


@pytest.mark.parametrize(
    "said, mention",
    [
        (FIRST, "(dit par Meunier)"),
        (
            f"{FIRST}\n\nTANTE ROSE.\n\n{ANSWER}",
            "(échange entre Meunier et Tante Rose)",
        ),
    ],
)
@pytest.mark.parametrize(
    "build, render",
    [
        (build_act2_evidence, build_act2_prompt),
        (build_act3_evidence, build_act3_prompt),
    ],
)
def test_the_debated_passage_of_a_play_says_who_speaks(build, render, said, mention):
    """#4435 — one voice or several, the line names them once."""
    state = _state(
        [EXCHANGE],
        raw_text=PLAY,
        argument_provenance={"arg_1": {"offset": PLAY.index(said)}},
    )
    state.identified_arguments = {"arg_1": said}
    prompt = render(build(state))
    line = next(ln for ln in prompt.splitlines() if "DÉBAT (échange 1)" in ln)
    assert f"« {' '.join(said.split())} » {mention} : défense" in line
