"""#4138 — the passages of « À lire d'abord » take the lens's seats first."""

from argumentation_analysis.core.shared_state import UnifiedAnalysisState
from argumentation_analysis.orchestration.invoke_callables import (
    _extract_arguments_for_parallel,
)
from argumentation_analysis.orchestration.selection import (
    anchored_unit_record,
    anchored_units_for_named_moves,
    merged_population_units,
    read_first_seats,
)
from scripts.panel import _common as panel

PASSAGE = "les gens de la vallée\nsont tous des voleurs qu'il faut chasser d'ici"
LONG = (
    "La séance est ouverte par un rappel des comptes de l'année. "
    + PASSAGE
    + " Puis on passe au vote sur la réfection du pont et des deux routes."
)


def _state(units: int = 40, long_unit: str = LONG) -> UnifiedAnalysisState:
    """A document of ``units`` ordinary units, then one long unit that holds the
    passage deep inside it."""
    ordinary = [
        f"Le point numéro {i} de l'ordre du jour concerne les comptes courants."
        for i in range(units)
    ]
    text = " ".join(ordinary + [long_unit])
    state = UnifiedAnalysisState(text)
    for unit in ordinary + [long_unit]:
        state.add_argument(
            unit,
            producer="llm_extract",
            source_quote=unit,
            offset=text.index(unit),
        )
    return state


def _name_the_passage(state: UnifiedAnalysisState, passage: str = PASSAGE) -> None:
    state.read_first_armed = "on"
    state.read_first = {
        "status": "ok",
        # The record keeps the quote with its spaces collapsed.
        "items": [
            {
                "quote": " ".join(passage.split()),
                "offset": state.raw_text.index(passage),
            }
        ],
    }


def _name_moves(state: UnifiedAnalysisState, count: int = 10) -> None:
    """``count`` positioned moves, one on every fourth ordinary unit: with the
    10 of the floor, the named moves fill the budget."""
    moves = []
    for i in range(count):
        quote = f"Le point numéro {4 * i} de l'ordre du jour"
        moves.append(
            {
                "kind": "claim",
                "reading": f"le point {4 * i}",
                "quote": quote,
                "offset": state.raw_text.index(quote),
            }
        )
    state.defining_moves = {"status": "ok", "moves": moves}


def _extracted(state: UnifiedAnalysisState):
    return _extract_arguments_for_parallel(state.raw_text, {"_state_object": state})


def _record(state: UnifiedAnalysisState):
    return state.analysis_coverage["fallacy_per_argument"]


class TestSeats:
    def test_a_passage_inside_a_longer_unit_is_its_own_unit(self):
        state = _state()
        _name_the_passage(state)

        ids, added = read_first_seats(state, merged_population_units(state))

        assert ids == ["warned_0"]
        assert [u.unit_id for u in added] == ["warned_0"]
        # The document's own words, line end included.
        assert added[0].text == PASSAGE
        assert added[0].offset == state.raw_text.index(PASSAGE)

    def test_a_unit_that_is_the_passage_takes_the_seat(self):
        state = _state(long_unit=PASSAGE)
        _name_the_passage(state)
        population = merged_population_units(state)
        the_unit = next(u for u in population if u.source_quote == PASSAGE)

        ids, added = read_first_seats(state, population)

        assert ids == [the_unit.unit_id]
        assert added == []

    def test_nothing_without_the_section(self):
        state = _state()

        assert read_first_seats(state, merged_population_units(state)) == ([], [])
        assert (
            anchored_units_for_named_moves(state, merged_population_units(state)) == []
        )

    def test_the_new_unit_is_resolved_like_any_anchored_one(self):
        state = _state()
        _name_the_passage(state)

        units = anchored_units_for_named_moves(state, merged_population_units(state))
        record = anchored_unit_record(state, "warned_0")

        assert [u.unit_id for u in units] == ["warned_0"]
        assert record == {
            "producer": "read_first",
            "offset": state.raw_text.index(PASSAGE),
            "source_quote": PASSAGE,
        }


class TestTheLensSelection:
    def test_the_passage_is_seated_within_the_same_budget(self):
        control = _extracted(_state())
        state = _state()
        _name_the_passage(state)

        produced = _extracted(state)

        assert ("warned_0", PASSAGE) in produced
        assert len(produced) == len(control)
        record = state.analysis_coverage["fallacy_per_argument"]
        assert "warned_0" in record["unit_ids"]
        assert record["k"] == len(control)

    def test_the_control_selection_is_unchanged(self):
        state = _state()
        state.read_first = {"status": "off", "items": []}

        assert _extracted(state) == _extracted(_state())

    def test_the_seats_take_no_named_moves_place(self):
        control = _state()
        _name_moves(control)
        _extracted(control)
        state = _state()
        _name_moves(state)
        _name_the_passage(state)

        _extracted(state)

        every_move = list(range(10))
        assert _record(control)["k"] == 10
        assert _record(control)["named_moves_examined"] == every_move
        assert "warned_0" in _record(state)["unit_ids"]
        assert _record(state)["named_moves_examined"] == every_move
        assert _record(state)["k"] == 11

    def test_a_move_the_new_unit_uncovers_gets_its_own_unit(self):
        after = "La commune devra rembourser ses dettes avant l'été."
        text = f"La séance commence. {PASSAGE} Puis. {after}"
        state = UnifiedAnalysisState(text)
        # No source quote: the unit stands for what follows it, up to the next.
        state.add_argument("Ouverture de la séance", producer="llm_extract", offset=0)
        state.defining_moves = {
            "status": "ok",
            "moves": [
                {
                    "kind": "claim",
                    "reading": "la dette",
                    "quote": after,
                    "offset": text.index(after),
                }
            ],
        }
        population = merged_population_units(state)
        assert anchored_units_for_named_moves(state, population) == []
        _name_the_passage(state)

        units = anchored_units_for_named_moves(state, population)

        assert [u.unit_id for u in units] == ["reading_0", "warned_0"]


class TestTheReplay:
    def test_a_selection_recorded_with_the_section_on_is_reproduced(self):
        state = _state()
        _name_moves(state)
        _name_the_passage(state)
        _extracted(state)

        _population, kind = panel.resolve_population(dict(vars(state)))

        assert kind == panel.POPULATION_PRODUCTION
