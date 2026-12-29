"""Né-rouge guard for the Q-learning retirement of #3386.

The Q-learning block of the governance ``Agent`` (``q_table``, ``epsilon``,
``alpha``, ``gamma``, ``get_state``, ``choose_action``, ``update_q``,
``update_memory``, the satisfaction history and the personality flip it fed)
had no production caller: the production phase builds ``stubborn`` electors
(``_derive_governance_profile``, ``_derive_player_profile``) and the
coalition play calls only ``negotiate`` / ``receive_argument``. A
single-document run has one episode and no stream to learn from, so the
block was retired from the trunk (#3386); the student's directory
``2.1.6_multiagent_governance_prototype/`` is untouched.

Every absence assertion below reddens if the retired block comes back
undeclared. Every presence assertion is a negative control naming what
production uses and what the retirement must leave standing.
"""

from argumentation_analysis.agents.core.governance import Agent

RETIRED_NAMES = (
    "update_q",
    "update_memory",
    "choose_action",
    "get_state",
    "q_table",
    "satisfaction_history",
    "epsilon",
    "alpha",
    "gamma",
    "memory",
)


def test_the_learning_names_are_gone_from_agent() -> None:
    for name in RETIRED_NAMES:
        assert not hasattr(Agent, name), (
            f"Agent.{name} was retired in #3386 — restoring it needs a "
            "new production caller and a measured episode stream"
        )
    agent = Agent(name="e1", personality="stubborn", preferences=["A", "B"])
    for name in RETIRED_NAMES:
        assert not hasattr(agent, name), f"instance still carries {name}"


def test_the_elector_machinery_still_decides() -> None:
    stubborn = Agent(name="e1", personality="stubborn", preferences=["B", "A"])
    assert stubborn.decide(["A", "B"]) == "B"  # type: ignore[no-untyped-call]

    flexible = Agent(name="e2", personality="flexible", preferences=["B", "A"])
    assert (
        flexible.decide(["A", "B"], {"majority_hint": "A"}) == "A"  # type: ignore[no-untyped-call]
    )

    strategic = Agent(name="e3", personality="strategic", preferences=["B", "A"])
    assert strategic.decide(["A", "B"]) == "A"  # type: ignore[no-untyped-call]


def test_the_random_personality_still_draws_among_the_options() -> None:
    agent = Agent(name="e4", personality="random", preferences=["A", "B"])
    drawn = {agent.decide(["A", "B"]) for _ in range(40)}  # type: ignore[no-untyped-call]
    assert drawn <= {"A", "B"}
    assert drawn, "the random personality returned nothing"


def test_the_negotiation_machinery_still_moves_a_flexible_ballot() -> None:
    stubborn = Agent(name="e1", personality="stubborn", preferences=["A", "B"])
    flexible = Agent(name="e2", personality="flexible", preferences=["B", "A"])
    action = stubborn.negotiate(["A", "B"])  # type: ignore[no-untyped-call]
    assert isinstance(action, tuple) and action[0] in (
        "propose",
        "accept",
        "argue",
        "form_coalition",
    )
    flexible.receive_argument(  # type: ignore[no-untyped-call]
        {"agent": "e1", "option": "A", "reason": "propose"}
    )
    assert flexible.preferences[0] == "A"


def test_a_played_coalition_is_still_recorded_on_the_elector() -> None:
    agent = Agent(name="e1", personality="stubborn", preferences=["A", "B"])
    agent.coalition = "bloc_A"
    assert agent.coalition == "bloc_A"
    assert agent.decide(["A", "B"]) == "A"  # type: ignore[no-untyped-call]
