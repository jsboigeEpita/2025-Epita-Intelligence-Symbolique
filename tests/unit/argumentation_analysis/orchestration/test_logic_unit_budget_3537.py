"""#3537 half 1 (R1224, item 21a) — the PL and FOL unit budget follows the text.

Measured on the ten recorded c22 states, before this change: both lenses
drew a flat 10 units (``select_for_budget(_pl_units, 10, ...)`` and its FOL
twin), whatever the document's length — 10 of 707 units on the longest one —
while the per-argument pass's budget grew from 10 to 45 (``per_argument_unit_budget``).

The fix gives the two lenses the same shape, under their own name:
``logic_unit_budget(L)`` = ``2 * ceil(L / WHOLE_TEXT_CALL_CAPACITY)``, floored
at 10, ceilinged at ``LOGIC_UNIT_CEILING``. It says HOW MANY units; the
stratified pick still decides WHICH, and nothing steers by the first reading
(the ``priority_spans`` half of the issue stays paused with #3511).

Witnesses (free: no key, no network, no corpus — loopback fake):

- a 60,000-character document draws ``k(L) = 20`` units, on both lenses
  (born red on ``main``: the name does not exist, and the draw is 10);
- a document at the floor draws TODAY'S ten units: same unit ids, and prompts
  that are byte-identical to the ones a flat 10 produces (the coordinator's
  witness: « at or under today's floor, the same 10 units, byte for byte »);
- the raise is nested: every unit the flat ten drew is still drawn at 20;
- the floor is where the arithmetic says: five chunks give 10, one character
  more gives 12;
- mutation: the budget pinned back to the flat 10, the witness reddens.
"""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any, Dict, List, Tuple

import pytest

import argumentation_analysis.orchestration.invoke_callables as ic
from argumentation_analysis.core.reading_window import (
    LOGIC_UNIT_CEILING,
    LOGIC_UNIT_FLOOR,
    WHOLE_TEXT_CALL_CAPACITY,
    logic_unit_budget,
)
from argumentation_analysis.core.shared_state import UnifiedAnalysisState

# ---------------------------------------------------------------------------
# Synthetic, corpus-free text and units. Each unit carries its own number,
# so a prompt says WHICH units the lens drew, not only how many.
# ---------------------------------------------------------------------------

_PAD = "Cette phrase de remplissage ne porte aucune information du temoin. "
_LONG_TEXT = (_PAD * (60_000 // len(_PAD) + 1))[:60_000]
# At the floor: four chunks give 8, so the floor of 10 rules.
_FLOOR_TEXT = (_PAD * (20_000 // len(_PAD) + 1))[:20_000]
_UNITS = 40

_PL_ATOM_PROMPT = "atomic propositions (basic facts)"
_FOL_SIG_PROMPT = "first-order logic signature"
#: The Pass-2 batch prompt, named by a line only it carries: the wide-net
#: pass opens with the same words ("Translate the EXCERPT below") and would
#: otherwise be counted as a batch.
_PL_PASS2_PROMPT = "Do NOT invent new ones."
_FOL_PASS2_PROMPT = "You are a formal logic expert. Translate the"
_FLAT_TEN = 10

_PROMPTS: List[str] = []


def _reply_for(prompt: str) -> Any:
    if _PL_ATOM_PROMPT in prompt:
        content = json.dumps({"propositions": ["atome_un", "atome_deux"]})
    elif _FOL_SIG_PROMPT in prompt:
        content = json.dumps(
            {
                "sorts": {"Chose": ["alpha", "beta"]},
                "predicates": {"PredUn": ["Chose"], "PredDeux": ["Chose"]},
                "constants": {"alpha": "premier", "beta": "second"},
            }
        )
    else:
        content = json.dumps({"formulas": []})
    return SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=content))]
    )


async def _fake_llm_call(client: Any, **kwargs: Any) -> Any:
    _PROMPTS.append(kwargs["messages"][-1]["content"])
    return _reply_for(kwargs["messages"][-1]["content"])


async def _fake_nl_translation(client: Any, **kwargs: Any) -> Any:
    """The NL-to-logic door neutralised: it calls its own completion
    function, outside the guarded funnel (the #3644 witness measured 6 live
    requests before this patch existed — hermeticity guard #3069)."""
    return _reply_for("")


def _wire_loopback(monkeypatch: pytest.MonkeyPatch) -> None:
    import argumentation_analysis.services.nl_to_logic as nl2l

    # The NL translator checks its own route before reaching the fake door.
    # Without a key it uses its heuristic and replaces coverage with the
    # four-unit fallback, rather than exercising the pass-2 budget.
    monkeypatch.setenv("OPENAI_API_KEY", "sk-dummy-not-a-key")
    monkeypatch.setattr(ic, "_get_openai_client", lambda: (object(), "loopback-model"))
    monkeypatch.setattr(ic, "_guarded_chat_completion", _fake_llm_call)
    monkeypatch.setattr(nl2l, "cached_raw_chat_completion", _fake_nl_translation)


def _state(text: str) -> UnifiedAnalysisState:
    """``_UNITS`` units spread evenly over the text, each with its offset."""
    state = UnifiedAnalysisState("logic-unit-budget-3537 synthetic probe")
    state.raw_text = text
    step = len(text) // _UNITS
    arguments: Dict[str, str] = {}
    provenance: Dict[str, Dict[str, Any]] = {}
    for index in range(_UNITS):
        unit_id = f"arg_{index + 1}"
        offset = index * step
        arguments[unit_id] = (
            f"Unite {index + 1:02d} dit : {text[offset : offset + 110]}"
        )
        provenance[unit_id] = {"producer": "extract", "offset": offset}
    state.identified_arguments = arguments
    state.argument_provenance = provenance
    return state


# #4249: the PL lens reaches Tweety, so its items need a real JVM and skip under
# --disable-jvm-session (the #4187 marker fixture). The FOL lens answers
# without one and keeps running: measured on the honest stand-in, [pl] 5 red,
# [fol] 5 passed.
_LENSES = [
    pytest.param(
        "pl", _PL_PASS2_PROMPT, "propositional_logic", id="pl", marks=pytest.mark.jpype
    ),
    pytest.param("fol", _FOL_PASS2_PROMPT, "fol_reasoning", id="fol"),
]


async def _draw(
    lens: str, text: str, flat: bool = False, no_key: bool = False
) -> Tuple[List[str], Dict[str, Any]]:
    """Run one lens on ``text``; return its Pass-2 prompts and coverage
    record. ``flat`` pins the budget back to today's ten (main's draw).

    Each draw owns its patches and undoes them on exit: a test that compares
    a flat draw with the real one must not let the first patch leak into the
    second (measured on the first version of this witness — both draws came
    out flat, and the byte-for-byte control held on two identical runs).
    """
    _PROMPTS.clear()
    patches = pytest.MonkeyPatch()
    try:
        _wire_loopback(patches)
        if no_key:
            for key in ("OPENAI_API_KEY", "OPENROUTER_API_KEY", "ANTHROPIC_API_KEY"):
                patches.delenv(key, raising=False)
        if flat:
            patches.setattr(ic, "logic_unit_budget", lambda length: _FLAT_TEN)
        state = _state(text)
        invoke = (
            ic._invoke_propositional_logic if lens == "pl" else ic._invoke_fol_reasoning
        )
        await invoke(text, {"_state_object": state})
    finally:
        patches.undo()
    marker = _PL_PASS2_PROMPT if lens == "pl" else _FOL_PASS2_PROMPT
    record_key = "propositional_logic" if lens == "pl" else "fol_reasoning"
    return (
        [p for p in _PROMPTS if marker in p],
        dict(state.analysis_coverage.get(record_key) or {}),
    )


def _batches(units: int, batch_size: int = 3) -> int:
    return -(-units // batch_size)


class TestTheBudgetSaysHowMany:
    def test_the_floor_is_todays_flat_ten(self) -> None:
        assert LOGIC_UNIT_FLOOR == _FLAT_TEN
        assert logic_unit_budget(320) == _FLAT_TEN

    def test_five_chunks_give_ten_and_one_character_more_gives_twelve(
        self,
    ) -> None:
        five = 5 * WHOLE_TEXT_CALL_CAPACITY
        assert logic_unit_budget(five - 1) == _FLAT_TEN
        assert logic_unit_budget(five) == _FLAT_TEN
        assert logic_unit_budget(five + 1) == 12

    def test_two_units_per_chunk_on_the_witness_text(self) -> None:
        expected = 2 * -(-len(_LONG_TEXT) // WHOLE_TEXT_CALL_CAPACITY)
        assert logic_unit_budget(len(_LONG_TEXT)) == expected == 20

    def test_the_ceiling_is_declared_and_never_exceeded(self) -> None:
        assert LOGIC_UNIT_CEILING == 45
        assert logic_unit_budget(10_000_000) == LOGIC_UNIT_CEILING


class TestTheFallbackIsRecorded:
    @pytest.mark.parametrize(("lens", "_marker", "_key"), _LENSES)
    async def test_no_route_names_the_heuristic_and_its_four_units(
        self, lens: str, _marker: str, _key: str
    ) -> None:
        _, record = await _draw(lens, _LONG_TEXT, no_key=True)

        assert record["k"] == 4
        assert record["N"] == _UNITS
        assert record["fallback_nl_method"] == "heuristic"


class TestALongDocumentDrawsKL:
    @pytest.mark.parametrize(("lens", "_marker", "_key"), _LENSES)
    async def test_the_lens_formalises_more_than_ten_units(
        self,
        lens: str,
        _marker: str,
        _key: str,
    ) -> None:
        prompts, record = await _draw(lens, _LONG_TEXT)

        expected = logic_unit_budget(len(_LONG_TEXT))
        assert record.get("k") == expected, (
            f"{lens} drew {record.get('k')!r} units of {record.get('N')!r} on a "
            f"{len(_LONG_TEXT)}-character document — the budget is still a flat "
            f"ten (#3537 half 1)"
        )
        assert len(record.get("unit_ids") or []) == expected
        # Pass 2 batches the draw three units at a time: the calls follow it.
        assert len(prompts) == _batches(expected)

    @pytest.mark.parametrize(("lens", "_marker", "_key"), _LENSES)
    async def test_the_raise_adds_units_and_never_drops_one(
        self,
        lens: str,
        _marker: str,
        _key: str,
    ) -> None:
        _flat_prompts, flat = await _draw(lens, _LONG_TEXT, flat=True)
        _raised_prompts, raised = await _draw(lens, _LONG_TEXT)

        assert flat.get("k") == _FLAT_TEN
        assert set(flat.get("unit_ids") or []) < set(
            raised.get("unit_ids") or []
        ), "a budget raise must add units and never withdraw one (#3523)"
        assert raised.get("N") == flat.get("N") == _UNITS


class TestADocumentAtTheFloorDrawsTodaysTen:
    @pytest.mark.parametrize(("lens", "_marker", "_key"), _LENSES)
    async def test_same_units_and_byte_identical_prompts_as_a_flat_ten(
        self,
        lens: str,
        _marker: str,
        _key: str,
    ) -> None:
        flat_prompts, flat = await _draw(lens, _FLOOR_TEXT, flat=True)
        real_prompts, real = await _draw(lens, _FLOOR_TEXT)

        assert logic_unit_budget(len(_FLOOR_TEXT)) == _FLAT_TEN
        assert real.get("k") == _FLAT_TEN
        assert real.get("unit_ids") == flat.get(
            "unit_ids"
        ), f"{lens}: a document at the floor no longer draws today's ten units"
        assert len(flat_prompts) == _batches(_FLAT_TEN)
        assert real_prompts == flat_prompts, (
            f"{lens}: the prompts moved on a document at the floor — the control "
            f"is byte for byte, not « about the same »"
        )


class TestMutationControl:
    @pytest.mark.parametrize(("lens", "_marker", "_key"), _LENSES)
    async def test_the_flat_ten_restored_goes_red(
        self,
        lens: str,
        _marker: str,
        _key: str,
    ) -> None:
        """Mutation: the budget pinned back to the flat 10 — the long-document
        witness's own assertion fails, so it depends on the fix."""
        prompts, record = await _draw(lens, _LONG_TEXT, flat=True)

        assert record.get("k") == _FLAT_TEN
        assert len(prompts) == _batches(_FLAT_TEN)
        assert record.get("k") != logic_unit_budget(len(_LONG_TEXT))
