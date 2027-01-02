"""#4236 — a unit added through the kernel functions carries a provenance.

Found while reading the conversational run of #3378 (item 328, local model):
an argument added by an agent records no provenance. ``add_identified_argument``
and ``add_identified_arguments`` called ``add_argument(description)`` with no
producer, and ``add_argument`` writes ``argument_provenance`` only when a
producer is given. That run holds 16 units and 0 provenance entries.

What the reader then gets: ``reading_record._whole_text_basis`` read "no
provenance" as "no unit beyond the opening" —

    BASE DE L'ANALYSE : l'ouverture du document — aucune unité analysée au-delà
    des lectures bornées ci-dessus

— and Act II of that run told the reader the analysis rests on the opening.
It is not what the run did: the first sweep read all 5 049 characters and 10
units were examined one by one. With no offset, no unit can be placed in the
text either, so anything that needs positions (the map of #4229) has nothing
to work on.

The repair, in three parts:

* the kernel functions carry the producer and the passage the unit was taken
  from — a unit the agent locates gets its offset, a unit it does not gets a
  NAMED absence of one (never a guessed 0);
* the basis line says the extent is unknown when units exist and none is
  located — it does not say "the opening";
* the agent is told, in the tool's own description and in the ExtractAgent's
  instructions, that the passage is what makes the unit locatable.

The witnesses go through a real ``Kernel``: the tool is called the way an
agent calls it, and the reader's line is read from the annex's ledger
(``format_reading_ledger(build_reading_record(state))``). No LLM, no network; the
document is synthetic (privacy HARD).
"""

from __future__ import annotations

import pytest
from semantic_kernel import Kernel
from semantic_kernel.functions import KernelArguments

from argumentation_analysis.core.phase_scoped_state import ExtractionPhaseState
from argumentation_analysis.core.shared_state import RhetoricalAnalysisState
from argumentation_analysis.core.state_manager_plugin import StateManagerPlugin
from argumentation_analysis.reporting.restitution.act2_narrative_plugin import (
    build_act2_evidence,
    build_act2_prompt,
)
from argumentation_analysis.reporting.restitution.reading_record import (
    build_reading_record,
    format_reading_ledger,
)

DOC = (
    "Le document commence par une phrase de cadrage qui pose le sujet. "
    "Ensuite, le Premier ministre affirme que la mesure est necessaire. "
    "Un depute lui oppose que la loi ne le permet pas. "
    "Le debat porte donc sur la necessite de la mesure."
)
QUOTE = "le Premier ministre affirme que la mesure est necessaire"
DESCRIPTION = "premisses: la mesure est necessaire conclusion: la mesure passe"

PLUGINS = {
    "StateManagerPlugin": StateManagerPlugin,
    "ExtractionPhaseState": ExtractionPhaseState,
}


def _state() -> RhetoricalAnalysisState:
    state = RhetoricalAnalysisState(initial_text=DOC)
    # One bounded read: the reader's block carries the basis line with its
    # lines (#3094), so the block must exist for the line to be read.
    state.reading_window_status = {
        "fact_extraction": {"status": "selected", "offset": 0, "window": 150},
    }
    return state


async def _add_through_the_kernel(plugin_class, **sent):
    """Call the tool the way an agent calls it: through a real Kernel."""
    state = _state()
    kernel = Kernel()
    kernel.add_plugin(plugin_class(state), plugin_name="StateManager")
    function = kernel.get_function("StateManager", "add_identified_argument")
    answer = await kernel.invoke(function, KernelArguments(**sent))
    return state, str(answer)


def _basis(state) -> str:
    """The line the reader reads, in the ledger of the folded annex. The
    writers receive nothing of it (#4322)."""
    assert "BASE DE L'ANALYSE" not in build_act2_prompt(build_act2_evidence(state))
    for line in format_reading_ledger(build_reading_record(state)):
        if "BASE DE L'ANALYSE :" in line:
            return line.strip()
    return ""


# =============================================================================
# Witness 1 — the unit the agent locates carries its provenance and its place
# =============================================================================


@pytest.mark.asyncio
@pytest.mark.parametrize("plugin_class", sorted(PLUGINS.values(), key=str))
async def test_a_unit_added_with_its_passage_carries_its_provenance(plugin_class):
    """The measured defect: the unit existed, the state knew nothing of it."""
    state, answer = await _add_through_the_kernel(
        plugin_class,
        description=DESCRIPTION,
        source_quote=QUOTE,
    )

    assert state.identified_arguments, "the tool stored nothing"
    assert len(state.argument_provenance) == len(state.identified_arguments), (
        "a unit added through the kernel function carries no provenance: the "
        "reader cannot place it, and reads the basis as the opening"
    )
    entry = next(iter(state.argument_provenance.values()))
    assert entry.get("producer"), "the provenance names no producer"
    assert entry.get("offset") == DOC.index(
        QUOTE
    ), "the passage was given and the state could not place the unit"
    assert entry.get("source_quote") == QUOTE
    assert answer.startswith("arg_")


# =============================================================================
# Witness 2 — a unit without its passage carries a NAMED absence
# =============================================================================


@pytest.mark.asyncio
@pytest.mark.parametrize("plugin_class", sorted(PLUGINS.values(), key=str))
async def test_a_unit_without_its_passage_carries_a_named_absence(plugin_class):
    """An agent that does not give the passage must not cost the unit its
    provenance: the absence is named, never a guessed position (#1019)."""
    state, _answer = await _add_through_the_kernel(
        plugin_class,
        description=DESCRIPTION,
    )

    entry = next(iter(state.argument_provenance.values()))
    assert entry.get("producer"), "the provenance names no producer"
    assert (
        entry.get("offset") is None
    ), "a summary is not a position: the offset must stay absent, not 0"
    assert entry.get("offset_basis"), "the absence of an offset is not named"


# =============================================================================
# Witness 2 bis — the mass tool carries the producer too
# =============================================================================


@pytest.mark.asyncio
@pytest.mark.parametrize("plugin_class", sorted(PLUGINS.values(), key=str))
async def test_the_mass_tool_carries_the_producer(plugin_class):
    """The mass form cannot carry the passages (one parameter, #3744): its
    units still carry their producer, with the absence named."""
    state = _state()
    kernel = Kernel()
    kernel.add_plugin(plugin_class(state), plugin_name="StateManager")
    function = kernel.get_function("StateManager", "add_identified_arguments")
    # The name the tool's own schema advertises — not a hand-kept one.
    parameter = function.parameters[0].name
    assert (
        len(function.parameters) == 1
    ), "the mass tool takes one parameter, the passages cannot join it"

    await kernel.invoke(function, KernelArguments(**{parameter: [DESCRIPTION]}))

    assert (
        len(state.argument_provenance) == 1
    ), "the units of the mass tool carry no provenance"
    entry = next(iter(state.argument_provenance.values()))
    assert entry.get("producer")
    assert entry.get("offset") is None
    assert entry.get("offset_basis")


# =============================================================================
# Witness 3 — the basis line stops saying "the opening"
# =============================================================================


@pytest.mark.asyncio
async def test_the_basis_line_does_not_claim_the_opening_for_a_placed_unit():
    """DoD 3, read where the reader finds it."""
    state, _answer = await _add_through_the_kernel(
        StateManagerPlugin,
        description=DESCRIPTION,
        source_quote=QUOTE,
    )

    basis = _basis(state)
    assert "BASE DE L'ANALYSE" in basis, "the basis line is not said at all"
    assert "l'ouverture du document" not in basis, (
        "the unit was placed in the text and the basis still claims the " "opening"
    )


@pytest.mark.asyncio
async def test_the_basis_line_says_the_extent_is_unknown_for_an_unplaced_unit():
    """DoD 2 — units exist and none is located: the extent is unknown, and
    the line says so instead of naming the opening."""
    state, _answer = await _add_through_the_kernel(
        StateManagerPlugin,
        description=DESCRIPTION,
    )

    basis = _basis(state)
    assert "BASE DE L'ANALYSE" in basis
    assert "l'ouverture du document" not in basis, (
        "units exist and none is located: the basis does not know the extent "
        "and must not claim the opening"
    )
    assert (
        "étendue" in basis and "non dite" in basis
    ), "the unknown extent must be said as unknown"


def test_units_without_any_provenance_do_not_claim_the_opening_either():
    """The reader's own guard — a unit added outside the kernel functions
    (no producer at all) leaves the extent unknown too."""
    state = _state()
    state.add_argument(DESCRIPTION)

    basis = _basis(state)
    assert "BASE DE L'ANALYSE" in basis
    assert (
        "l'ouverture du document" not in basis
    ), "a unit exists and is not located: the basis does not know the extent"


# =============================================================================
# Control — the bound stays sayable when it is true
# =============================================================================


def test_a_run_without_units_still_names_the_opening():
    """#3094's control: with no unit at all, the opening IS the basis."""
    state = _state()

    basis = _basis(state)
    assert "l'ouverture du document" in basis, (
        "a run whose only material is the head must say so: the bound stays "
        "sayable when it is true"
    )
