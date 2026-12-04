"""#3545 — the DeLP derivation records, per program line, the units it cites.

The defect this exists for
--------------------------
Item 94 of the coordinator's State (04/12) asked, offline and free, how many
DeLP pairs join back to a unit id and how many of those units already carry
a FOL formula. Measured on the recorded cycle-22 states: the derivation
produces pairs (29 over 8 documents), but **the join is not recorded**.
``_validate_delp_program`` reads the reply's ``source`` lists to drop the
entries whose source is dangling, and then writes down none of them: the
validated program carries ``program_text``, ``queries`` and
``defeasible_count``, nothing more. A DeLP literal then appears in the state
only inside the program text, the query and the message — never next to an id
— so the count is not readable on any recorded state.

The repair
----------
The reply already carries the source ids of every entry it proposed; the
validator already checks them against the inventory. Two lines of producer
make the join exact:

* ``_validate_delp_program`` returns ``sources`` — one list of inventory ids
  per program line, in the order of the lines (the inventory is positional:
  ``arg1..argN`` over the extract phase's arguments, so the id alone locates
  the unit);
* ``_invoke_delp`` copies them onto the phase result as
  ``program_sources``, beside ``program`` and ``program_origin``.

The ids are inventory ids, not source text: nothing nominative leaves the
run (the atoms of the program are already opaque, #1702).

Witnesses
---------
``TestValidatorRecordsSources`` — the validator's own output: the sources
follow the program lines, a dropped entry leaves no source, and an id is
always an inventory id.

``TestPhaseResultCarriesTheSources`` — the wiring without a JVM (fake
handler): the sources reach the phase result, an explicit context program
carries none, and an outcome without the key adds none (the older shape
stays valid).

Born red on the parent ``6f3195399``: the validator returned no ``sources``
key and the phase result carried no ``program_sources`` — measured, **5 of
the 7 witnesses red** (the two negative ones — no context program, no
sources in the outcome — pass trivially there). Removing the producer's two
lines reddens the first four again.
"""

from __future__ import annotations

import asyncio
import re
from unittest.mock import AsyncMock, MagicMock, patch

# ---------------------------------------------------------------------------
# Planted units — invented, not corpus text. Their order IS the inventory:
# ``arg1`` is the first unit, ``arg2`` the second, and so on.
# ---------------------------------------------------------------------------

_UNITS = [
    "A lark sings at dawn whenever the sky over the ridge is clear.",
    "The sky over the ridge stays clouded through most of the winter.",
    "The lantern on the ridge was lit by the keeper before the lark sang.",
]

_PROGRAM = "sings(X) -< clear(X).\nclear(X) <- lantern_lit(X)."

_TRANSLATOR_SRC = (
    "argumentation_analysis.orchestration.structured_arg_translator"
    ".translate_to_delp_program"
)


def _run(coro):
    return asyncio.new_event_loop().run_until_complete(coro)


def _outcome(program_text: str, queries, sources=None):
    outcome = MagicMock()
    relations = {
        "program_text": program_text,
        "queries": list(queries),
        "defeasible_count": 1,
    }
    if sources is not None:
        relations["sources"] = sources
    outcome.relations = relations
    outcome.cause = "evaluated"
    outcome.error = ""
    return outcome


# ---------------------------------------------------------------------------
# The validator — the sources follow the program lines
# ---------------------------------------------------------------------------


class TestValidatorRecordsSources:
    """``_validate_delp_program`` returns, beside the program, the inventory
    ids each line was derived from."""

    def _validate(self, data):
        from argumentation_analysis.orchestration.structured_arg_translator import (
            _build_inventory,
            _validate_delp_program,
        )

        arg_by_id, _ = _build_inventory(_UNITS)
        return _validate_delp_program(data, arg_by_id)

    def _well_formed_reply(self):
        return {
            "facts": [
                {
                    "predicate": "lantern_lit",
                    "args": ["keeper"],
                    "source": ["arg3"],
                    "rationale": "stated",
                }
            ],
            "strict_rules": [
                {
                    "head": "clear(X)",
                    "body": ["lantern_lit(X)"],
                    "source": ["arg3"],
                    "rationale": "the lantern was lit",
                }
            ],
            "defeasible_rules": [
                {
                    "head": "sings(X)",
                    "body": ["clear(X)"],
                    "source": ["arg1", "arg2"],
                    "rationale": "usually",
                }
            ],
            "queries": ["sings(lark)"],
        }

    def test_sources_follow_the_program_lines(self):
        program = self._validate(self._well_formed_reply())
        lines = program["program_text"].splitlines()
        assert program["sources"] == [["arg3"], ["arg3"], ["arg1", "arg2"]], (
            "one list of inventory ids per program line, in the order of the "
            f"lines; got {program.get('sources')!r} for {len(lines)} line(s)"
        )
        assert len(program["sources"]) == len(lines), (
            "the sources must cover every line of the program, one list per "
            f"line: {len(program['sources'])} source list(s) for {len(lines)} "
            "line(s)"
        )

    def test_a_dropped_entry_leaves_no_source(self):
        data = self._well_formed_reply()
        # a dangling source id: the entry is dropped, and it must not leave a
        # source list behind (a line without a source would misalign the join)
        data["facts"].append(
            {
                "predicate": "p",
                "args": ["a"],
                "source": ["arg99"],
                "rationale": "not in the inventory",
            }
        )
        program = self._validate(data)
        assert program["sources"] == [["arg3"], ["arg3"], ["arg1", "arg2"]], (
            "a dropped entry must leave no source list; got "
            f"{program.get('sources')!r}"
        )

    def test_every_source_is_an_inventory_id(self):
        program = self._validate(self._well_formed_reply())
        for sources in program["sources"]:
            for source in sources:
                assert re.fullmatch(r"arg[0-9]+", source), (
                    f"a source must be an inventory id, got {source!r} — "
                    "no source text may ride the join"
                )

    def test_an_empty_reply_yields_no_source(self):
        program = self._validate(
            {"facts": [], "strict_rules": [], "defeasible_rules": []}
        )
        assert program.get("program_text") == "", (
            f"an empty reply yields no program, got {program!r}"
        )
        assert program.get("sources") == [], (
            "an empty reply yields no source at all — a source without a line "
            f"would misalign the join; got {program.get('sources')!r}"
        )


# ---------------------------------------------------------------------------
# The wiring — the sources reach the phase result
# ---------------------------------------------------------------------------


class TestPhaseResultCarriesTheSources:
    """Without a JVM (fake handler): the translated program's sources ride
    the phase result, beside ``program`` and ``program_origin``."""

    def _invoke(self, program_text, sources, context=None):
        from argumentation_analysis.orchestration.invoke_callables import _invoke_delp

        class _FakeHandler:
            def __init__(self, initializer):
                pass

            def analyze_delp(self, program, queries, criterion):
                return {"query_results": [], "program": program}

        with patch(
            _TRANSLATOR_SRC,
            new=AsyncMock(
                return_value=_outcome(program_text, ["sings(lark)"], sources)
            ),
        ), patch(
            "argumentation_analysis.agents.core.logic.delp_handler.DeLPHandler",
            _FakeHandler,
        ), patch(
            "argumentation_analysis.agents.core.logic.tweety_initializer"
            ".ready_initializer",
            return_value=object(),
        ):
            return _run(
                _invoke_delp(
                    "planted text",
                    context if context is not None else {"arguments": list(_UNITS)},
                )
            )

    def test_the_translated_sources_reach_the_phase_result(self):
        result = self._invoke(_PROGRAM, [["arg1"], ["arg3"]])
        assert result.get("program_origin") == "translator"
        assert result.get("program_sources") == [["arg1"], ["arg3"]], (
            "the phase result must carry the sources of the translated "
            f"program; got {result.get('program_sources')!r}"
        )

    def test_an_explicit_context_program_carries_no_sources(self):
        """A program supplied in the context was not derived here: there is
        no derivation to attribute a source to."""
        result = self._invoke(_PROGRAM, None, context={"program": _PROGRAM})
        assert "program_sources" not in result, (
            "a context program carries no sources; got "
            f"{result.get('program_sources')!r}"
        )

    def test_an_outcome_without_sources_adds_no_key(self):
        """The older outcome shape (no ``sources`` key) stays valid: the key
        is added only when the derivation recorded one."""
        result = self._invoke(_PROGRAM, None)
        assert result.get("program_origin") == "translator"
        assert "program_sources" not in result, (
            "an outcome without sources must not produce an empty key; got "
            f"{result.get('program_sources')!r}"
        )
