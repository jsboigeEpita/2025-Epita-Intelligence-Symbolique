"""#3989 — the arena's place, confronted with the document.

Measured on a recorded panel state: the stakes extractor read the arena as a
rally in a city the document never names (0 occurrence), the audience
stakeholder was named after that city, the strategist built a player on it
and dated the speech there, and Acts I and III stated the arena under the
#3073 line. A place the document does not contain is not stated.

The witnesses sit on the **prompts** and on the **state** — not on a private
attribute: a reverted production fails on the behaviour, never on an import.
The module's own unit tests live beside them (``test_arena_place_reader_3989``)
because a new module is red on main by its import alone, which says nothing
about the behaviour.

Everything here is synthetic: two invented place names, a document that
states its own venue, and an arena that names another one. No corpus token.

The pins (green on main, and they must stay green) are the limits the census
measured: a document that states no venue changes nothing, an arena that
names no place changes nothing, a documented arena is stated as recorded, and
a party named after the place is left alone.
"""

from types import SimpleNamespace

from argumentation_analysis.agents.core.context.strategist import (
    build_strategist_prompt,
)
from argumentation_analysis.orchestration.state_writers import (
    _write_stakes_to_state,
)
from argumentation_analysis.reporting.restitution.act1_framing_plugin import (
    build_act1_evidence,
    build_act1_prompt,
)
from argumentation_analysis.reporting.restitution.act3_conclusion_plugin import (
    build_act3_evidence,
    build_act3_prompt,
)
from argumentation_analysis.reporting.restitution.arena_record import (
    format_arena_line,
)

#: The place the document states, deictically (the historian's reader).
_VENUE = "Clairbourg"
#: The place the reading names and the document does not contain.
_ABSENT = "Montreval"

#: The document states its venue twice — once in the « this beautiful city of
#: X » form, once in the « ici, à X » form.
_DOCUMENT = (
    "Mesdames et Messieurs, j'ai débattu cette question dans cette belle "
    "ville de Clairbourg ; je l'ai débattue dans le Nord et dans le Sud, et "
    "je viens vous la dire ici à Clairbourg, car c'est ici que le peuple de "
    "Clairbourg m'a écouté."
)

#: A document that states no venue at all: the reading stands, nothing is
#: confronted (the census measured true venues the document does not repeat).
_DOCUMENT_WITHOUT_VENUE = (
    "Mesdames et Messieurs, la question est simple, et je la poserai comme "
    "je l'ai posée devant tous ceux qui m'écoutent."
)

#: The reading: a rally in a city the document never names.
_ARENA_CONTRADICTED = "campaign debate, public rally in Montreval"
#: The same reading, on a place the document holds.
_ARENA_HELD = "campaign debate, public rally in Clairbourg"
#: A reading that names no place at all.
_ARENA_WITHOUT_PLACE = "campaign debate"


def _state(
    arena=_ARENA_CONTRADICTED, document=_DOCUMENT, metadata=None, stakeholders=None
):
    state = SimpleNamespace()
    state.raw_text = document
    state.source_metadata = dict(metadata or {})
    state.stakes_and_stakeholders = {
        "stakes": [],
        "stakeholders": list(
            stakeholders
            if stakeholders is not None
            else [
                {
                    "name": "Montreval audience",
                    "role": "audience",
                    "stance": "ambivalent",
                }
            ]
        ),
        "rhetorical_register": "",
        "discursive_arena": arena,
    }
    state.strategic_read = {
        "players": [
            {
                "name": "Orateur principal",
                "role": "discours de Montreval, 1858",
                "stance": "assertive",
            },
            {
                "name": "Auditoire de Montreval",
                "role": "public électoral à convaincre",
                "stance": "ambivalent",
            },
        ],
        "reading": "L'orateur compte sur l'auditoire de Montreval.",
        "options": ["Retirer la proposition"],
        "game": {
            "status": "ok",
            "winner": "Retirer la proposition",
            "single_player": [
                {
                    "player": "Auditoire de Montreval",
                    "reports": "Retirer la proposition",
                    "winner": "Retirer la proposition",
                }
            ],
        },
    }
    state.historical_context = {}
    state.deanonymized = True
    return state


def _prompts(state):
    return (
        build_act1_prompt(build_act1_evidence(state)),
        build_act3_prompt(build_act3_evidence(state)),
    )


def _write(state):
    _write_stakes_to_state(
        {
            "stakes": [],
            "stakeholders": state.stakes_and_stakeholders["stakeholders"],
            "rhetorical_register": "",
            "discursive_arena": state.stakes_and_stakeholders["discursive_arena"],
        },
        state,
        {},
    )
    return state.stakes_and_stakeholders


# --- the confrontation ------------------------------------------------------


def test_the_arena_states_the_place_the_document_names():
    """The record's value is the document's place, never the reading's."""
    evidence = build_act1_evidence(_state())
    assert _VENUE in evidence.arena.value
    assert _ABSENT not in evidence.arena.value


def test_the_acts_never_state_the_contradicted_place():
    """Acts I and III quote the arena line: the place they state is the one
    the document holds."""
    p1, p3 = _prompts(_state())
    assert _ABSENT not in p1, "Acte I states a place the document does not contain"
    assert _ABSENT not in p3, "Acte III states a place the document does not contain"
    assert _VENUE in p1 and _VENUE in p3


def test_the_acts_say_the_confrontation_happened():
    """The line says the place was confronted, so the reader knows the value
    is the document's and not the reading's."""
    p1, _p3 = _prompts(_state())
    assert "CONFRONT" in p1


def test_the_strategist_is_not_handed_the_contradicted_place():
    """The reading stops before the strategist: the audience's name and the
    prose that dated the speech to the wrong address carry the document's
    place."""
    prompt = build_strategist_prompt(_state(), "excerpt")
    assert _ABSENT not in prompt
    assert _VENUE in prompt


def test_the_engine_lines_carry_the_document_s_place(monkeypatch):
    """The pivot line names the audience player: the name travels through the
    check, or the prompt states the contradicted place."""
    monkeypatch.setenv("ARGUMENTATION_ACT1_VOTE_APPENDIX", "off")
    p1, _p3 = _prompts(_state())
    assert "Pivot d'un joueur" in p1
    assert _ABSENT not in p1


def test_the_check_is_recorded_beside_the_arena():
    """The run's consumers read the outcome from the state, beside the arena."""
    stakes = _write(_state())
    record = stakes["arena_place_check"]
    assert record["status"] == "contradicted"
    assert record["places"] == [_ABSENT]
    assert record["document"]["name"] == _VENUE
    assert record["document"]["quote"]
    assert isinstance(record["document"]["offset"], int)


def test_a_confirmed_check_is_recorded():
    """The reading names a place the document holds: the check ran, and it
    says so."""
    stakes = _write(_state(arena=_ARENA_HELD))
    record = stakes["arena_place_check"]
    assert record["status"] == "confirmed"
    assert record["document"]["name"] == _VENUE


# --- the pins: the limits the census measured ------------------------------


def test_an_arena_the_document_holds_is_stated_unchanged():
    """A consistent arena changes nothing — not the line, not a word of it."""
    line = format_arena_line(build_act1_evidence(_state(arena=_ARENA_HELD)).arena)
    assert line.startswith(f"Arène discursive : {_ARENA_HELD}")
    assert "CONFRONT" not in line


def test_a_document_that_states_no_venue_contradicts_nothing():
    """The literal rule — « a place the document does not contain is not
    stated » — would withdraw true venues the document simply does not
    repeat. The document states no venue: nothing changes."""
    state = _state(document=_DOCUMENT_WITHOUT_VENUE)
    line = format_arena_line(build_act1_evidence(state).arena)
    assert _ABSENT in line
    assert "CONFRONT" not in line
    stakes = _write(state)
    assert "arena_place_check" not in stakes


def test_an_arena_naming_no_place_is_not_checked():
    """An audience named « Vast audience » names no place: the first word of a
    name is not evidence of one."""
    state = _state(
        arena=_ARENA_WITHOUT_PLACE,
        stakeholders=[
            {"name": "Vast audience", "role": "audience", "stance": "ambivalent"}
        ],
    )
    evidence = build_act1_evidence(state)
    assert [holder.name for holder in evidence.stakeholders] == ["Vast audience"]
    assert "CONFRONT" not in format_arena_line(evidence.arena)


def test_a_documented_arena_is_stated_as_recorded():
    """The corpus record is not the extractor's reading: it is stated as
    recorded, and it is not confronted."""
    state = _state(metadata={"venue": f"{_ABSENT} rally"})
    line = format_arena_line(build_act1_evidence(state).arena)
    assert line.startswith(f"Arène discursive : {_ABSENT} rally")
    assert "CONFRONT" not in line


def test_a_party_named_after_the_place_is_left_alone():
    """The rule replaces the place of the speech; it rewrites no institution.
    The audience's name carries the document's place."""
    state = _state(
        stakeholders=[
            {"name": "Montreval Tribune", "role": "institution", "stance": "neutre"},
            {"name": "Montreval audience", "role": "audience", "stance": "ambivalent"},
        ]
    )
    names = [holder.name for holder in build_act1_evidence(state).stakeholders]
    assert "Montreval Tribune" in names
    assert f"{_VENUE} audience" in names
