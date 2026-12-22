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


def test_off_remains_byte_identical_to_the_direct_control() -> None:
    state = _State(arm="off")
    assert _frame(state) == [u.unit_id for u in _control(state).selected]
    assert "formal_priority_seats" not in state.coverage["af_family_frame"]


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


@pytest.mark.parametrize("raw", ["maybe", "pillar", "true", "1"])
def test_an_unknown_setting_still_refuses(raw: str) -> None:
    with pytest.raises(ValueError, match=ENV):
        ic.parse_formal_priority_value(raw)


def test_the_panel_workflow_reads_the_first_reading_before_its_frame() -> None:
    from argumentation_analysis.orchestration.workflows import (
        declare_formal_first_reading,
    )

    workflow = declare_formal_first_reading(build_spectacular_workflow(), "pillars")
    phases = {phase.name: phase for phase in workflow.phases}
    for name in ("dung_extensions", "bipolar", "jtms"):
        assert "first_reading" in phases[name].depends_on


def test_an_unarmed_workflow_keeps_its_old_dependencies() -> None:
    from argumentation_analysis.orchestration.workflows import (
        declare_formal_first_reading,
    )

    assert declare_formal_first_reading(build_spectacular_workflow(), "off").phases == (
        build_spectacular_workflow().phases
    )
