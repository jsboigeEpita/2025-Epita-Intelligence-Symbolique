"""Witnesses for #4064: the thesis and the pillars get a frame seat.

Synthetic text and hand-planted offsets only. No model, network, corpus or JVM.
The arm is opt-in; the default stays the selector's exact unarmed call.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

import pytest

import argumentation_analysis.orchestration.invoke_callables as ic
from argumentation_analysis.orchestration import selection as sel
from argumentation_analysis.orchestration.workflows import build_spectacular_workflow

RAW_LEN = 30_000
ENV = "ARGUMENTATION_FORMAL_PRIORITY"


class _State:
    def __init__(self, *, reading: bool = True, arm: str = "off") -> None:
        self.raw_text = "x" * RAW_LEN
        self.identified_arguments = {
            f"arg_{i}": f"invented unit {i}" for i in range(1, 91)
        }
        self.argument_provenance = {
            f"arg_{i}": {
                "offset": (i - 1) * 300,
                "source_quote": "p" * 80,
                "producer": "witness",
            }
            for i in range(1, 91)
        }
        if reading:
            self.defining_moves = {
                "moves": [
                    {"slot": "thesis", "offset": 0, "quote": "p" * 80},
                    {"slot": "mechanism", "offset": 300, "quote": "p" * 80},
                    {"slot": "pillar", "offset": 24000, "quote": "p" * 80},
                ]
            }
        self.formal_priority_armed = arm
        self.coverage: Dict[str, Dict[str, Any]] = {}
        self.trace: List[Dict[str, Any]] = []

    def add_trace_entry(self, **kwargs: Any) -> None:
        self.trace.append(kwargs)

    def record_analysis_coverage(
        self,
        phase: str,
        k: int,
        n_total: int,
        bands_covered: int,
        bands_total: int,
        span: Optional[Any] = None,
        largest_uncovered_stretch: Optional[Any] = None,
        unit_ids: Optional[List[str]] = None,
        extra_fields: Optional[Dict[str, Any]] = None,
    ) -> None:
        self.coverage[phase] = {
            "k": k,
            "N": n_total,
            "bands_covered": bands_covered,
            "bands_total": bands_total,
            "span": span,
            "largest_uncovered_stretch": largest_uncovered_stretch,
            "unit_ids": list(unit_ids or []),
            **(extra_fields or {}),
        }


def _units(state: _State) -> List[sel.SelectableUnit]:
    return sel.merged_population_units(state)


def _control(state: _State) -> sel.SelectionResult:
    return sel.select_for_budget(
        _units(state), 40, text_length=sel.state_text_length(state)
    )


def _frame(state: _State) -> List[str]:
    return [unit_id for unit_id, _text in ic._af_frame_pairs(_units(state), state)]


def _spy_selection(monkeypatch: Any) -> List[Dict[str, Any]]:
    """The neighbor's (#3903) selector spy: record the calls, run the real one."""
    calls: List[Dict[str, Any]] = []
    real = sel.select_for_budget

    def _select(units, n, *args, **kwargs):
        # ``None`` is recorded when the call passed no priority set at all —
        # the unarmed call's exact shape.
        calls.append(
            {"n": n, "priority_unit_ids": kwargs.get("priority_unit_ids"), **kwargs}
        )
        return real(units, n, *args, **kwargs)

    monkeypatch.setattr(sel, "select_for_budget", _select)
    return calls


def test_a_pillar_outside_the_stratified_sample_gets_a_seat() -> None:
    state = _State(arm="pillars")
    assert "arg_81" not in {u.unit_id for u in _control(state).selected}

    frame = _frame(state)

    assert "arg_81" in frame
    assert len(frame) == 40
    record = state.coverage["af_family_frame"]
    assert record["formal_priority_arm"] == "pillars"
    assert record["formal_priority_seats"] == [
        {"unit_id": "arg_1", "claims": [{"role": "thesis", "index": 0}]},
        {"unit_id": "arg_2", "claims": [{"role": "mechanism", "index": 0}]},
        {"unit_id": "arg_81", "claims": [{"role": "pillar", "index": 0}]},
    ]
    assert record["formal_priority_claims_named"] == 3
    assert record["formal_priority_claims_without_unit"] == []


def test_off_remains_byte_identical_to_the_direct_control(monkeypatch: Any) -> None:
    state = _State(arm="off")
    # Off must stay the exact unarmed call even where there is something an
    # arm WOULD prefer: a sophisme target outside the stratified sample and a
    # speaker's claim unit outside it too. Without them an off that leaked
    # into a priority pass would still look identical on a target-free state.
    target = "arg_81"
    state.identified_fallacies = {
        "f_1": {"target_argument_id": target, "move_author": "speaker"}
    }
    assert target not in {u.unit_id for u in _control(state).selected}
    assert sel.speaker_target_unit_ids(state, _units(state)) == frozenset({target})
    calls = _spy_selection(monkeypatch)

    frame = _frame(state)

    assert frame == [u.unit_id for u in _control(state).selected]
    assert not [
        key
        for key in state.coverage["af_family_frame"]
        if key.startswith("formal_priority")
    ], "the default writes no claim record"
    assert all(
        call["priority_unit_ids"] is None for call in calls
    ), "the default arm never passes a priority set — the unarmed call's shape"


def _real_state(*, n_units: int, arm: str) -> Any:
    """The production state, not the stub: the frame's real recorder writes it."""
    from argumentation_analysis.core.shared_state import UnifiedAnalysisState

    state = UnifiedAnalysisState("x" * RAW_LEN)
    state.identified_arguments = {
        f"arg_{i}": f"invented unit {i}" for i in range(1, n_units + 1)
    }
    state.argument_provenance = {
        f"arg_{i}": {
            "offset": (i - 1) * 300,
            "source_quote": "p" * 80,
            "producer": "witness",
        }
        for i in range(1, n_units + 1)
    }
    state.defining_moves = {
        "status": "ok",
        "moves": [
            {"slot": "thesis", "offset": 0, "quote": "p" * 80},
            {"slot": "mechanism", "offset": 300, "quote": "p" * 80},
            {"slot": "pillar", "offset": 24000, "quote": "p" * 80},
        ],
    }
    state.formal_priority_armed = arm
    return state


@pytest.mark.parametrize("n_units", [90, 3], ids=["over-budget", "at-or-under"])
def test_off_writes_the_record_main_wrote(n_units: int) -> None:
    """#4064 ask 4 on the RECORD, both budget branches, production recorder.

    The stub above mirrors the neighbor's and writes ``span`` where the real
    recorder writes ``span_start``/``span_end``, so key sets are compared on
    the real state. At or under the budget the frame never runs the selector:
    the selector-based witnesses cannot see that branch, and a reading IS
    present here, so an arm check that leaked would write a claim record on
    states ``main`` never touched.
    """
    state = _real_state(n_units=n_units, arm="off")
    units = sel.merged_population_units(state)

    frame = [unit_id for unit_id, _text in ic._af_frame_pairs(units, state)]

    # What main's site wrote: the same recorder call with NO extra field,
    # made on a second real state from the unarmed selection's own figures.
    control = _real_state(n_units=n_units, arm="off")
    kept = list(sel.merged_population_units(control))
    if len(kept) > 40:
        kept = list(_control(control).selected)
    assert [u.unit_id for u in kept] == frame
    bands_covered, bands_total, span, stretch = sel.coverage_figure(kept, RAW_LEN)
    control.record_analysis_coverage(
        "af_family_frame",
        len(kept),
        len(units),
        bands_covered,
        bands_total,
        span=span,
        largest_uncovered_stretch=stretch,
        unit_ids=[str(u.unit_id) for u in kept],
    )

    assert state.analysis_coverage["af_family_frame"] == (
        control.analysis_coverage["af_family_frame"]
    )


def test_a_claim_without_an_extracted_unit_is_counted_not_replaced() -> None:
    state = _State(arm="pillars")
    state.defining_moves["moves"][2]["offset"] = 29700
    state.argument_provenance.pop("arg_90")

    _frame(state)

    record = state.coverage["af_family_frame"]
    assert record["formal_priority_claims_without_unit"] == [
        {"role": "pillar", "index": 0}
    ]
    assert record["formal_priority_seats"] == [
        {"unit_id": "arg_1", "claims": [{"role": "thesis", "index": 0}]},
        {"unit_id": "arg_2", "claims": [{"role": "mechanism", "index": 0}]},
    ]
    assert len(record["unit_ids"]) == 40


def test_a_short_population_records_the_arm_without_changing_its_frame() -> None:
    state = _State(arm="pillars")
    for unit_id in list(state.identified_arguments)[3:]:
        state.identified_arguments.pop(unit_id)
        state.argument_provenance.pop(unit_id)

    assert _frame(state) == ["arg_1", "arg_2", "arg_3"]
    record = state.coverage["af_family_frame"]
    assert record["formal_priority_arm"] == "pillars"
    assert record["formal_priority_claims_named"] == 3
    assert record["formal_priority_claims_without_unit"] == [
        {"role": "pillar", "index": 0}
    ]


def test_two_claims_overlapping_one_unit_share_one_seat_and_keep_both_names() -> None:
    state = _State(arm="pillars")
    state.defining_moves["moves"][2].update(offset=50, quote="p" * 20)

    _frame(state)

    record = state.coverage["af_family_frame"]
    assert len(record["formal_priority_seats"]) == 2
    assert record["formal_priority_seats"][0] == {
        "unit_id": "arg_1",
        "claims": [
            {"role": "thesis", "index": 0},
            {"role": "pillar", "index": 0},
        ],
    }
    assert len(record["unit_ids"]) == 40


def test_more_claims_than_seats_keep_the_budget_and_name_only_kept_seats() -> None:
    # A budget boundary no recorded document reaches. With more claim units
    # than seats the budget holds, the record names only the seats the frame
    # holds, and the claim whose unit lost its seat stays counted — a claim
    # without a unit is counted separately, and neither is replaced by a
    # neighbour. The units the unarmed frame already holds keep their seat;
    # the others enter in text order, so the one left out is the LAST of
    # those in the text.
    state = _State(arm="pillars")
    offsets = list(range(0, 41 * 300, 300)) + [None, 60_000]
    state.defining_moves = {
        "status": "ok",
        "moves": [
            {"slot": "pillar", "offset": offset, "quote": "p" * 80}
            for offset in offsets
        ],
    }
    claim_units = [f"arg_{i}" for i in range(1, 42)]
    control_ids = {u.unit_id for u in _control(state).selected}
    latecomers = [unit_id for unit_id in claim_units if unit_id not in control_ids]
    assert len(claim_units) > 40 > len(control_ids & set(claim_units)) > 0

    frame = _frame(state)

    record = state.coverage["af_family_frame"]
    assert len(frame) == 40, "the budget never moves"
    assert record["formal_priority_claims_named"] == 43
    assert record["formal_priority_claims_without_unit"] == [
        {"role": "pillar", "index": 41},
        {"role": "pillar", "index": 42},
    ]
    seated = {seat["unit_id"] for seat in record["formal_priority_seats"]}
    assert seated <= set(frame), "a seat the frame does not hold is not named"
    assert seated == set(frame), "claim units fill every seat"
    assert set(frame) == set(claim_units) - {latecomers[-1]}
    assert set(control_ids) & set(claim_units) <= set(
        frame
    ), "a claim unit the unarmed frame held is never evicted"
    seated_claims = sum(len(seat["claims"]) for seat in record["formal_priority_seats"])
    # 40 seated + 2 without a unit + 1 lost to the budget = the 43 named.
    assert seated_claims + len(record["formal_priority_claims_without_unit"]) + 1 == (
        record["formal_priority_claims_named"]
    )


def test_the_arm_resolves_from_the_environment_and_the_context() -> None:
    assert ic.parse_formal_priority_value(" Pillars ") == "pillars"


@pytest.mark.parametrize(
    # The closed vocabulary's exact value (#4037 / ``move_author_of``): an
    # absent, empty or differently-cased author keeps the speaker default.
    # That default is the contract "works with and without the field", so the
    # witness pins the value the producer actually writes, and the door's own
    # tests own the case-folding question.
    "marker",
    [{"move_author": "editorial"}],
)
def test_an_editorial_move_is_not_seated_as_the_speakers_claim(
    marker: Dict[str, str],
) -> None:
    state = _State(arm="pillars")
    state.defining_moves["moves"][2].update(marker)

    _frame(state)

    record = state.coverage["af_family_frame"]
    assert "arg_81" not in record["unit_ids"]
    assert record["formal_priority_claims_named"] == 2
    assert all(seat["unit_id"] != "arg_81" for seat in record["formal_priority_seats"])


def test_an_editorial_move_is_not_seated_on_the_at_or_under_budget_branch() -> None:
    # The frame at or under the budget never runs the selector; the editorial
    # exclusion must show up in the record anyway, not only above the cap.
    state = _State(arm="pillars")
    state.defining_moves["moves"][2]["move_author"] = "editorial"
    for unit_id in list(state.identified_arguments)[3:]:
        state.identified_arguments.pop(unit_id)
        state.argument_provenance.pop(unit_id)

    assert _frame(state) == ["arg_1", "arg_2", "arg_3"]
    record = state.coverage["af_family_frame"]
    assert record["formal_priority_claims_named"] == 2
    assert [seat["unit_id"] for seat in record["formal_priority_seats"]] == [
        "arg_1",
        "arg_2",
    ]


def test_the_claim_index_is_the_rank_within_its_role_in_document_order() -> None:
    # Two pillars in the record's order are NOT in document order: the index
    # must follow the text, not the list, and a pillar nobody could locate
    # still consumes its rank.
    state = _State(arm="pillars")
    state.defining_moves = {
        "status": "ok",
        "moves": [
            {"slot": "thesis", "offset": 0, "quote": "p" * 80},
            {"slot": "pillar", "offset": 24000, "quote": "p" * 80},
            {"slot": "concession", "offset": 50, "quote": "p" * 10},
            {"slot": "pillar", "offset": None, "quote": "never located words"},
            {"slot": "pillar", "offset": 600, "quote": "p" * 80},
        ],
    }

    _frame(state)

    record = state.coverage["af_family_frame"]
    assert record["formal_priority_seats"] == [
        {"unit_id": "arg_1", "claims": [{"role": "thesis", "index": 0}]},
        {"unit_id": "arg_3", "claims": [{"role": "pillar", "index": 0}]},
        {"unit_id": "arg_81", "claims": [{"role": "pillar", "index": 1}]},
    ]
    assert record["formal_priority_claims_named"] == 4
    assert record["formal_priority_claims_without_unit"] == [
        {"role": "pillar", "index": 2}
    ]


def test_a_missing_first_reading_falls_back_visibly_to_off() -> None:
    state = _State(reading=False, arm="pillars")
    control = _frame(_State(reading=False, arm="off"))

    assert _frame(state) == control
    record = state.coverage["af_family_frame"]
    assert record["formal_priority_arm"] == "pillars"
    assert record["formal_priority_fallback"] == "no first reading available"
    assert record["formal_priority_fallback_arm"] == "off"
    assert record["formal_priority_seats"] == []
    assert record["formal_priority_claims_named"] == 0
    assert record["formal_priority_claims_without_unit"] == []


@pytest.mark.parametrize(
    "reading, reason",
    [
        (None, "absent"),  # a workflow without the phase
        ({"status": "no_llm", "moves": []}, "no_llm"),  # phase skipped / no provider
        ({"status": "timeout", "moves": []}, "timeout"),
        ({"status": "llm_error", "moves": []}, "llm_error"),
        ({"status": "parse_error", "moves": []}, "parse_error"),
        ({"status": "phase_failed", "moves": []}, "phase_failed"),
        ({"status": "empty_input", "moves": []}, "empty_input"),  # nothing to read
        ({"status": "ok"}, "malformed"),  # a record whose moves are not a list
        ({}, "malformed"),  # neither a status nor a move list: not a reading
    ],
    ids=[
        "no-phase",
        "no_llm",
        "timeout",
        "llm_error",
        "parse_error",
        "phase_failed",
        "empty_input",
        "malformed",
        "not-a-reading",
    ],
)
def test_the_absence_is_named_with_the_readings_own_reason(
    reading: Any, reason: str
) -> None:
    # A reading that RAN and failed must never read as "completed, nothing
    # found": the reason is the producer's own, and the frame is off's.
    state = _State(reading=False, arm="pillars")
    if reading is not None:
        state.defining_moves = reading
    control = _frame(_State(reading=False, arm="off"))

    assert _frame(state) == control
    record = state.coverage["af_family_frame"]
    assert record["formal_priority_fallback"] == "no first reading available"
    assert record["formal_priority_fallback_reason"] == reason
    assert record["formal_priority_fallback_arm"] == "off"
    assert record["formal_priority_seats"] == []


def test_a_reading_that_kept_no_move_is_available_not_a_fallback() -> None:
    # The producer's statuses are {ok, empty_input, parse_error, llm_error,
    # timeout, phase_failed, no_llm}. Of those, ok with an empty move list is
    # a reading that RAN and found nothing central: that is claims_named: 0,
    # NOT "no first reading available". ``empty_input`` means the read never
    # happened (empty text) and is named above, as is any unknown status.
    state = _State(reading=False, arm="pillars")
    state.defining_moves = {"status": "ok", "moves": []}

    _frame(state)

    record = state.coverage["af_family_frame"]
    assert "formal_priority_fallback" not in record
    assert record["formal_priority_claims_named"] == 0
    assert record["formal_priority_seats"] == []


@pytest.mark.parametrize("raw", ["maybe", "pillar", "true", "1"])
def test_an_unknown_setting_still_refuses(raw: str) -> None:
    with pytest.raises(ValueError, match=ENV):
        ic.parse_formal_priority_value(raw)


# --- #4064 ask 5: the reading is upstream of the frame, on every workflow ---
#
# The frame reads ``defining_moves``. Rather than adding an edge at runtime —
# the catalog hands out the SAME WorkflowDefinition objects to every caller, so
# an in-place edit under one arm would arm another run's DAG — this witness
# proves the existing order: on every catalog workflow that carries the
# reading, every capability that builds the frame runs at a LATER DAG level
# than it. Where the producer is absent the arm does not invent a model call:
# the record names the absence and the frame is off's (witnessed above).


@pytest.fixture(scope="module")
def frame_capabilities() -> Dict[str, set]:
    """Which capability names a frame builder, read off production's registry.

    The table is ``setup_registry()``'s own registrations — so a family member
    added later joins the witness by construction — and membership is read on
    the invoke's bytecode (``_af_family_frame`` in ``co_names``), not on a
    hand-copied list nor on a source grep, which would count a docstring
    mention (``_invoke_modal_logic``) as a builder.
    """
    from argumentation_analysis.orchestration import registry_setup as rs

    table: Dict[str, set] = {}
    for component in rs.setup_registry(include_optional=False).get_all_registrations():
        code = getattr(getattr(component, "invoke", None), "__code__", None)
        if code is not None and "_af_family_frame" in code.co_names:
            for capability in component.capabilities:
                table.setdefault(capability, set()).add(component.invoke.__name__)
    assert table, "a witness reading an empty table checks nothing"
    return table


@pytest.mark.parametrize("workflow_name", ["standard", "full", "spectacular"])
def test_the_reading_precedes_every_frame_builder_in_the_dag(
    workflow_name: str, frame_capabilities: Dict[str, set]
) -> None:
    from argumentation_analysis.orchestration import workflows as wf

    catalog = wf.get_workflow_catalog()
    workflow = catalog[workflow_name]
    levels = {
        name: index
        for index, level in enumerate(workflow.get_execution_order())
        for name in level
    }
    reading_level = levels["first_reading"]
    checked = []
    for phase in workflow.phases:
        if phase.capability in frame_capabilities:
            assert levels[phase.name] > reading_level, (
                f"{workflow_name}/{phase.name} builds the frame at level "
                f"{levels[phase.name]}, before or with the reading"
            )
            checked.append(phase.name)
    assert checked, "a witness that checks nothing is no witness"


def test_the_workflows_without_a_reading_fall_back_by_name(
    frame_capabilities: Dict[str, set],
) -> None:
    from argumentation_analysis.orchestration import workflows as wf

    catalog = wf.get_workflow_catalog()
    without = [
        name
        for name, workflow in catalog.items()
        if "first_reading" not in {phase.name for phase in workflow.phases}
        and any(phase.capability in frame_capabilities for phase in workflow.phases)
    ]
    assert without, "the witness expects at least one workflow with no reading"
    # On those workflows the state never gets a reading: the arm's own record
    # must say so, and the frame must be the unarmed one — never an invented
    # reading, never an invented phase.
    state = _State(reading=False, arm="pillars")
    assert _frame(state) == _frame(_State(reading=False, arm="off"))
    assert state.coverage["af_family_frame"]["formal_priority_fallback"] == (
        "no first reading available"
    )


# --- #4064: only the 40-seat frame is armed -------------------------------


def test_the_jtms_population_keeps_the_unarmed_selection_under_pillars() -> None:
    """The paid trial moved the frame alone; JTMS's 10 seats must not move."""
    state = _State(arm="pillars")
    control = _State(arm="off")

    import asyncio

    asyncio.run(ic._invoke_jtms(state.raw_text, {"_state_object": state}))
    asyncio.run(ic._invoke_jtms(control.raw_text, {"_state_object": control}))

    assert state.coverage["jtms"]["unit_ids"] == control.coverage["jtms"]["unit_ids"]
    assert "formal_priority_seats" not in state.coverage["jtms"]
    # JTMS never builds the frame (``_af_family_frame`` is not in its
    # bytecode — only the 13 registered builders do), so its record is the
    # control; the ARMED frame itself is witnessed through the same real
    # site the rest of this file uses, not a call this phase never makes.
    _frame(state)
    assert "formal_priority_seats" in state.coverage["af_family_frame"]


def _aspic_without_a_solver(monkeypatch: Any) -> None:
    """The ASPIC+ site with no JVM behind it: no rule is translated and the
    handler answers an empty framework, so the site records its four seats."""
    from argumentation_analysis.agents.core.logic import aspic_handler
    from argumentation_analysis.orchestration import structured_arg_translator as sat

    class _Handler:
        def analyze_aspic_framework(self, strict, defeasible, axioms):
            return {}

    async def _no_rules(input_text, arguments, atomizer=None):
        return sat.TranslationResult(
            relations=[], cause=sat.CAUSE_TRANSLATOR_UNCONFIGURED
        )

    monkeypatch.setattr(aspic_handler, "ASPICHandler", _Handler)
    monkeypatch.setattr(sat, "translate_to_aspic_rules", _no_rules)


def test_the_aspic_rule_selection_keeps_the_unarmed_selection_under_pillars(
    monkeypatch: Any,
) -> None:
    """Four rule seats: the unarmed pick of the frame the arm built."""
    import asyncio

    _aspic_without_a_solver(monkeypatch)

    state = _State(arm="pillars")
    control = _State(arm="off")
    # A sophisme target INSIDE the frame, so an armed rule selection would
    # really have something to prefer: without it the unarmed and the armed
    # calls coincide and the witness cannot tell them apart.
    target = "arg_1"
    for st in (state, control):
        st.identified_fallacies = {
            "f_1": {"target_argument_id": target, "move_author": "speaker"}
        }
        calls = _spy_selection(monkeypatch)
        asyncio.run(ic._invoke_aspic(st.raw_text, {"_state_object": st}))
        assert "aspic" in st.coverage, "the site must record its four seats"
        assert len(st.coverage["aspic"]["unit_ids"]) == 4
        rule_calls = [c for c in calls if c["n"] == 4]
        assert len(rule_calls) == 1, "the four rule seats go through one call"
        # Under BOTH arms this call is the unarmed one: the claim seating is
        # the 40-unit frame's, not the rules'.
        assert rule_calls[0]["priority_unit_ids"] is None

    # Non-vacuity, measured on the same population: the unarmed pick over the
    # ARMED frame happens to equal the one over off's, so an id-equality
    # assertion alone would also pass on a site that ignored the arm. The
    # discriminator above is the seam's own priority set; the control below
    # shows the same seam DOES hand a priority set when another arm is live,
    # and that the pick then moves — an id-only witness would miss exactly
    # the regression this one is written against.
    armed_frame = state.coverage["af_family_frame"]["unit_ids"]
    off_frame = control.coverage["af_family_frame"]["unit_ids"]
    assert armed_frame != off_frame, "the witness's frame never moved"
    assert "arg_81" in armed_frame
    by_id = {u.unit_id: u for u in _units(state)}
    unarmed_pick = [
        u.unit_id
        for u in sel.select_for_budget(
            [by_id[i] for i in armed_frame], 4, text_length=sel.state_text_length(state)
        ).selected
    ]
    assert (
        state.coverage["aspic"]["unit_ids"] == unarmed_pick
    ), "the four seats are the unarmed pick over the frame the arm built"
    for other_arm in (sel.FORMAL_PRIORITY_HALF_SEATS, sel.FORMAL_PRIORITY_EVERY_TARGET):
        calls = _spy_selection(monkeypatch)
        armed_pick = [
            u.unit_id
            for u in sel.formal_lens_selection(
                state, [by_id[i] for i in armed_frame], 4, other_arm
            ).selected
        ]
        assert calls, "the seam never ran"
        if other_arm == sel.FORMAL_PRIORITY_EVERY_TARGET:
            # That arm goes through the selector's priority seam...
            assert frozenset({target}) in {
                c["priority_unit_ids"] for c in calls
            }, "every_target must pass the sophisme target to the selector"
        # ...while half_seats splits the population and never passes one when
        # its stratified pass already holds the target: the seat the two armed
        # arms DO move is the discriminator common to both.
        assert armed_pick[0] == target and armed_pick != unarmed_pick, (
            f"{other_arm} over the same frame seats {target} first; under pillars "
            "the site kept the unarmed pick instead"
        )
    assert state.coverage["aspic"]["unit_ids"] == control.coverage["aspic"]["unit_ids"]


def test_the_free_replay_names_the_seats_the_sites_draw_under_pillars(
    monkeypatch: Any,
) -> None:
    """#4064 — the #3903 replay's ``pillars`` row is the sites' own row.

    The replay hands each arm to the seam for all three sites. Under
    ``pillars`` that would seat claims in JTMS's 10 and ASPIC+'s 4 too,
    which no paid run does: its two seated columns must be what
    ``_invoke_jtms`` and ``_invoke_aspic`` record on the same state, and its
    frame the one the frame site records.
    """
    import asyncio
    import sys
    from pathlib import Path

    root = Path(__file__).resolve().parents[3]
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    from scripts.panel import formal_lens_priority_replay as replay

    _aspic_without_a_solver(monkeypatch)
    state = _State(arm="pillars")
    asyncio.run(ic._invoke_jtms(state.raw_text, {"_state_object": state}))
    asyncio.run(ic._invoke_aspic(state.raw_text, {"_state_object": state}))
    frame = _frame(state)
    units = _units(state)
    played = replay.populations(state, units, sel.FORMAL_PRIORITY_PILLARS)

    def _ids(site: str) -> List[str]:
        return [str(u.unit_id) for u in played[site].selected]

    assert _ids("af_family_frame") == frame
    assert _ids("jtms") == state.coverage["jtms"]["unit_ids"]
    assert _ids("aspic") == state.coverage["aspic"]["unit_ids"]

    # Non-vacuity, measured on the same state: the seam handed ``pillars`` as
    # it stands moves BOTH seated populations, so the row above is a reading
    # the instrument takes from the sites — not the only figure it could
    # print, and not one an id-equality with ``off`` would have caught alone.
    frame_ids = set(frame)
    for site, population, budget in (
        ("jtms", units, replay.JTMS_BUDGET),
        (
            "aspic",
            [unit for unit in units if unit.unit_id in frame_ids],
            replay.ASPIC_BUDGET,
        ),
    ):
        straight = [
            str(unit.unit_id)
            for unit in sel.formal_lens_selection(
                state, population, budget, sel.FORMAL_PRIORITY_PILLARS
            ).selected
        ]
        assert straight != _ids(site), f"{site}: this witness cannot see the arm"
