"""#3995 — a walk that was counted and disagreed zero is a MEASURED zero.

The #3747 lever of ``scripts/panel/lever_census.py`` decided the lever was
measured by the presence of ONE key, ``author_disagreements``. The production
writes that key only when it holds something (``WalkRecord.fields()``), so a
state whose walks ran and counted their branches without one disagreement
carried the record and was read « without the record » — its zero hidden,
and a cycle of such states printed NOT MEASURABLE over a measured zero.

The witness builds its entries through the production's own writer, never by
copying a key name: what ``WalkRecord.fields()`` writes is what the
instrument must read.

The boundary it guards the other way: an entry with NEITHER key stays
without the record — a cycle recorded before the record existed must not be
turned into zeros.

Privacy: invented text, opaque ids; the output is checked to carry no text
of the state. Deterministic: no JVM, no model call, no network.
"""

import json
from pathlib import Path
from typing import Any

from argumentation_analysis.orchestration import walk_outcomes
from scripts.panel import lever_census

TITLE = "#3747 author disagreements"

#: Invented text of the synthetic state — never corpus text.
RAW = "Un texte synthetique de deux phrases. Il ne dit rien d'autre."


def _state(entry: Any) -> dict:
    """A synthetic state whose coverage entry is ``entry`` (``None``: no entry)."""
    state: dict = {
        "raw_text": RAW,
        "identified_arguments": {},
        "argument_provenance": {},
    }
    if entry is not None:
        state["analysis_coverage"] = {"fallacy_per_argument": entry}
    return state


def _entry_the_production_writes(walk_result: Any) -> dict:
    """The coverage entry ``WalkRecord.fields()`` writes for one walk."""
    record = walk_outcomes.WalkRecord()
    record.fold("u1", walk_outcomes.PASS_PER_ARGUMENT, walk_result)
    return record.fields()


#: A walk that counted one branch and answered the author it was told.
COUNTED_WALK = {"branch_outcomes": [{"action": "legitimate_in_register"}]}


def _counted_zero_entry() -> dict:
    """Walked, counted, zero disagreement — and no key says so but the record."""
    entry = _entry_the_production_writes(COUNTED_WALK)
    assert walk_outcomes.BRANCH_OUTCOMES_KEY in entry
    assert walk_outcomes.AUTHOR_DISAGREEMENTS_KEY not in entry
    return entry


def _disagreeing_entry() -> dict:
    return {
        walk_outcomes.BRANCH_OUTCOMES_KEY: {"u1": {"per_argument": {"kept": 1}}},
        walk_outcomes.AUTHOR_DISAGREEMENTS_KEY: {"u1": {"per_argument": 2}},
    }


def _cycle(tmp_path: Path, entries: list) -> Path:
    states = tmp_path / "states"
    states.mkdir()
    for rank, entry in enumerate(entries):
        (states / f"state_full_synthetic_{rank}.json").write_text(
            json.dumps(_state(entry), ensure_ascii=False), encoding="utf-8"
        )
    return states


def _read(states: Path, capsys) -> str:
    code = lever_census.main([str(states)])
    assert code == 0
    return capsys.readouterr().out


def _section(output: str) -> str:
    body = output.split(f"== {TITLE}", 1)[1]
    return body.split("==", 1)[0]


def _rows(section: str) -> dict:
    counters = {}
    for line in section.splitlines():
        parts = line.split()
        if len(parts) == 3 and parts[0] != "counter":
            try:
                counters[parts[0]] = int(parts[2])
            except ValueError:
                continue
    return counters


# --------------------------------------------------------------------------
# the defect
# --------------------------------------------------------------------------


def test_a_counted_walk_that_disagreed_zero_is_a_measured_zero():
    """The record is present, the disagreements are zero: both are read."""
    counters = lever_census.lever_author_disagreements(_state(_counted_zero_entry()))
    assert counters["states_with_the_record"] == 1
    assert counters["states_without_the_record"] == 0
    assert counters["disagreements"] == 0
    assert counters["units_with_a_disagreement"] == 0


def test_a_cycle_of_counted_zero_walks_prints_its_table(tmp_path, capsys):
    """Every walk disagreed zero: the table is printed, NOT MEASURABLE is not."""
    output = _read(_cycle(tmp_path, [_counted_zero_entry()]), capsys)
    section = _section(output)
    assert "NOT MEASURABLE" not in section
    rows = _rows(section)
    assert rows["states_with_the_record"] == 1
    assert rows["disagreements"] == 0


def test_the_zero_is_counted_once_per_state_not_hidden_in_the_absent(tmp_path, capsys):
    """Three counted-zero states and one disagreeing one: 4 with the record."""
    entries = [_counted_zero_entry() for _ in range(3)] + [_disagreeing_entry()]
    rows = _rows(_section(_read(_cycle(tmp_path, entries), capsys)))
    assert rows["states_with_the_record"] == 4
    assert rows["states_without_the_record"] == 0
    assert rows["disagreements"] == 2
    assert rows["units_with_a_disagreement"] == 1


# --------------------------------------------------------------------------
# the boundary — absence is still not a zero
# --------------------------------------------------------------------------


def test_an_entry_with_neither_key_stays_without_the_record(tmp_path, capsys):
    """A cycle recorded before the record existed: named, never zeroed."""
    output = _read(_cycle(tmp_path, [{}]), capsys)
    section = _section(output)
    assert "NOT MEASURABLE" in section
    assert "disagreements" not in _rows(section)


def test_a_state_without_a_coverage_entry_is_without_the_record():
    counters = lever_census.lever_author_disagreements(_state(None))
    assert counters["states_with_the_record"] == 0
    assert counters["states_without_the_record"] == 1


def test_a_malformed_record_is_not_a_measurement():
    """The key is there, the record is not: skipped, never repaired, never zero."""
    entry = {walk_outcomes.BRANCH_OUTCOMES_KEY: "not a mapping"}
    counters = lever_census.lever_author_disagreements(_state(entry))
    assert counters["states_with_the_record"] == 0
    assert counters["states_without_the_record"] == 1


def test_the_absent_states_are_still_counted_beside_the_measured_zeros(
    tmp_path, capsys
):
    """Measured zeros and absent states are two counters, never one."""
    entries = [_counted_zero_entry(), {}, None]
    output = _read(_cycle(tmp_path, entries), capsys)
    section = _section(output)
    rows = _rows(section)
    assert rows["states_with_the_record"] == 1
    assert rows["states_without_the_record"] == 2
    assert "ABSENT on 2 state(s)" in section


# --------------------------------------------------------------------------
# what does not move
# --------------------------------------------------------------------------


def test_the_disagreements_are_still_counted_from_the_record():
    counters = lever_census.lever_author_disagreements(_state(_disagreeing_entry()))
    assert counters["states_with_the_record"] == 1
    assert counters["disagreements"] == 2
    assert counters["units_with_a_disagreement"] == 1


def test_the_absence_rule_names_the_keys_the_record_writes():
    """The reason printed for an absent lever names the record, not one key."""
    _counter, reason = lever_census.ABSENCE_RULES[TITLE]
    assert walk_outcomes.BRANCH_OUTCOMES_KEY in reason
    assert walk_outcomes.AUTHOR_DISAGREEMENTS_KEY in reason


def test_the_output_carries_no_text_of_the_state(tmp_path, capsys):
    output = _read(_cycle(tmp_path, [_counted_zero_entry()]), capsys)
    assert RAW not in output
    assert "legitimate_in_register" not in output
