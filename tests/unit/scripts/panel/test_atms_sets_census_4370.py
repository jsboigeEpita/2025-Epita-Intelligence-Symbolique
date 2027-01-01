"""#4370 (queue row 422) — the census of the sets accepted together, replayed.

The census is the reader's one measure of the fix: it reads recorded states,
makes no model call, and prints counts only. What it must NOT do is pass an
absence off as a measurement (a directory without a state is not a panel of
zeroes), let a state's content reach the output, or re-implement the rule it
measures — it reads the rule from the checkout.

Stub seat, no key, no network, no corpus: the states are written by hand and
carry invented words only.

"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Dict, Iterable, Optional, Sequence, Tuple

import pytest

REPO_ROOT = Path(__file__).resolve().parents[4]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.panel import atms_sets_census_4370 as census_script  # noqa: E402

UNITS: Dict[str, str] = {
    "unit_a": "first invented words",
    "unit_b": "second invented words",
    "unit_c": "third invented words",
}
A_PASSAGE = "a passage nobody should read in a census"


def _context(
    hypothesis_id: str, assumptions: Sequence[str], coherent: bool
) -> Dict[str, Any]:
    """A recorded set, shaped like a recorded state's (counts and flags)."""
    return {
        "hypothesis_id": hypothesis_id,
        "label": "a label nobody should read",
        "assumptions": list(assumptions),
        "coherent": coherent,
        "derivable_beliefs": [],
        "contradicting_beliefs": [],
        "derivation_count": 0,
        "contradiction_count": 0,
    }


def _state(
    flagged: Sequence[str] = ("unit_b",),
    *,
    units: Dict[str, str] = UNITS,
    ids: Optional[Sequence[str]] = None,
    recorded_names: Optional[Sequence[str]] = None,
    whole_coherent: bool = False,
    rank_names: Optional[Sequence[str]] = None,
    target_key: str = "target_argument_id",
    unflagged_before: int = 0,
) -> Dict[str, Any]:
    """A recorded state as the census reads it.

    ``flagged``: the units the detections name. ``unflagged_before``: as many
    detections naming no selected unit, before the flagged ones in the
    writer's order and in phase order alike.
    """
    selection = list(ids if ids is not None else units)
    names = [units[one][:80] for one in selection]
    fallacies: Dict[str, Dict[str, Any]] = {}
    for rank in range(unflagged_before):
        fallacies[f"late_{rank}"] = {
            "type": "a family",
            target_key: "unit_outside",
            "phase_index": rank,
            "quote": A_PASSAGE,
        }
    for rank, target in enumerate(flagged):
        fallacies[f"flag_{rank}"] = {
            "type": "a family",
            target_key: target,
            "phase_index": unflagged_before + rank,
            "quote": A_PASSAGE,
        }
    contexts = [_context("h_full_trust", recorded_names or names, whole_coherent)]
    if len(names) >= 2:
        second = rank_names if rank_names is not None else names[:-1]
        contexts.append(_context("h_partial_accept", second, whole_coherent))
    state: Dict[str, Any] = {
        "identified_arguments": dict(units),
        "argument_provenance": {},
        "identified_fallacies": fallacies,
        "atms_contexts": contexts,
    }
    if ids is None or ids:
        state["analysis_coverage"] = {"atms": {"unit_ids": selection}}
    return state


def _write(directory: Path, name: str, payload: object) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    (directory / name).write_text(json.dumps(payload), encoding="utf-8")


def _run(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    *states: object,
    below: bool = False,
) -> Tuple[int, str]:
    for index, state in enumerate(states):
        _write(tmp_path, f"state_full_{index}.json", state)
    argv = [str(tmp_path)] + (["--below"] if below else [])
    code = census_script.main(argv)
    return code, capsys.readouterr().out


def _line(out: str, label: str) -> str:
    """The one census line of a label, with its count."""
    found = [one for one in out.splitlines() if one.startswith(label + ": ")]
    assert len(found) == 1, f"{label!r}: {len(found)} line(s), not one"
    return found[0]


def _leaves(value: object) -> Iterable[str]:
    if isinstance(value, dict):
        for item in value.values():
            yield from _leaves(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from _leaves(item)
    elif isinstance(value, str):
        yield value


# ---------------------------------------------------------------------------
# An absence is not a zero
# ---------------------------------------------------------------------------


def test_a_directory_without_a_state_is_not_a_zero(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """No state file: the census says so, and the exit code is not success."""
    code = census_script.main([str(tmp_path)])
    out = capsys.readouterr().out
    assert code == census_script.EXIT_NO_STATES
    assert "no state file loaded" in out
    assert "not a zero" in out


def test_a_missing_directory_is_not_a_measurement(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A path that is not there is not a panel of zeroes either."""
    code = census_script.main([str(tmp_path / "absent")])
    assert code == census_script.EXIT_NO_STATES
    assert "not a directory" in capsys.readouterr().out


def test_a_file_that_is_not_a_state_is_not_loaded(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A JSON file that holds no state is skipped, and nothing is invented."""
    _write(tmp_path, "state_full_0.json", [1, 2, 3])
    code = census_script.main([str(tmp_path)])
    out = capsys.readouterr().out
    assert code == census_script.EXIT_NO_STATES
    assert "state files loaded=0" in out


def test_an_unreadable_state_is_skipped_and_said(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A state that cannot be read is counted out loud, never as a zero."""
    (tmp_path / "state_full_0.json").write_text("{not json", encoding="utf-8")
    _write(tmp_path, "state_full_1.json", _state())
    code = census_script.main([str(tmp_path)])
    out = capsys.readouterr().out
    assert code == census_script.EXIT_OK
    assert "unreadable state state_full_0.json: JSONDecodeError" in out
    assert _line(out, "state files loaded").endswith(": 1")


# ---------------------------------------------------------------------------
# Provenance (#2353)
# ---------------------------------------------------------------------------


def test_the_output_opens_with_its_provenance(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Which code, which command, how many states: the first line."""
    _write(tmp_path, "state_full_0.json", _state())
    census_script.main([str(tmp_path)])
    first = capsys.readouterr().out.splitlines()[0]
    assert first.startswith("provenance: python scripts/panel/atms_sets_census_4370.py")
    assert str(tmp_path) in first
    assert "head=" in first
    assert "dirty=" in first
    assert "state files loaded=1" in first
    assert "model calls: 0" in first
    # A fingerprint is quoted in twelve characters, never whole.
    digest = first.split("instrument_sha256=")[1].split(" ")[0]
    assert len(digest) == 12


def test_an_absence_opens_with_its_provenance_too(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """No state loaded: the header still says which code read nothing."""
    code = census_script.main([str(tmp_path), "--below"])
    out = capsys.readouterr().out
    assert code == census_script.EXIT_NO_STATES
    assert out.splitlines()[0].startswith("provenance:")
    assert "--below" in out.splitlines()[0]
    assert "state files loaded=0" in out


# ---------------------------------------------------------------------------
# The question of #4370: recorded zero, formed by the rule of this checkout
# ---------------------------------------------------------------------------


def test_the_recording_holds_no_excluded_set_and_the_rule_forms_it(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The set the instrument never produced: zero in the recording, formed
    by the rule of this checkout on the same state; the rule before the fix,
    on the same inputs, still leaves nothing out."""
    code, out = _run(tmp_path, capsys, _state(flagged=("unit_b",)))
    assert code == census_script.EXIT_OK
    assert _line(out, "state files loaded").endswith(": 1")
    assert _line(out, "states carrying sets").endswith(": 1")
    assert _line(out, "recorded set: h_full_trust").endswith(": 1")
    assert _line(out, "recorded set: h_partial_accept").endswith(": 1")
    assert _line(out, "recorded set: h_fallacy_excluded").endswith(": 0")
    assert _line(out, "recorded set incoherent: h_full_trust").endswith(": 1")
    assert _line(out, "selection ids recorded").endswith(": 1")
    assert _line(out, "selected units: 3").endswith(": 1")
    assert _line(out, "selected units flagged by the first six detections: 1").endswith(
        ": 1"
    )
    assert _line(out, "rule of this checkout: the set is formed").endswith(": 1")
    assert _line(out, "formed: left out 1 of 3, 2 remain").endswith(": 1")
    assert _line(out, "cross: whole set recorded incoherent, set formed").endswith(
        ": 1"
    )
    assert _line(out, "names rebuilt, equal to the recorded whole set").endswith(": 1")
    assert _line(out, "rule before #4370, same inputs: nothing left out").endswith(
        ": 1"
    )
    assert _line(out, "on the names: the set is formed").endswith(": 1")
    assert _line(
        out, "formed set: leaves out exactly the flagged selected units"
    ).endswith(": 1")
    assert _line(out, "formed set: names no recorded set holds").endswith(": 1")
    assert _line(
        out, "flagged units, the rule against a direct read of the records: agree"
    ).endswith(": 1")


def test_a_target_outside_the_selection_excludes_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A target that is no assumption's id names nothing: no set (no guess)."""
    code, out = _run(tmp_path, capsys, _state(flagged=("unit_outside",)))
    assert code == census_script.EXIT_OK
    assert _line(out, "selected units flagged by the first six detections: 0").endswith(
        ": 1"
    )
    assert _line(
        out, "rule of this checkout: no flagged unit among the assumptions"
    ).endswith(": 1")
    assert _line(out, "cross: whole set recorded incoherent, set not formed").endswith(
        ": 1"
    )
    assert _line(out, "on the names: no set formed").endswith(": 1")
    assert "the set is formed" not in out.replace("no set formed", "")


def test_when_every_selected_unit_is_flagged_no_set_is_formed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Leaving out everything is not a set: the rule forms none, and the
    census says which case it is instead of folding it into the others."""
    state = _state(flagged=("unit_a", "unit_b", "unit_c"), ids=("unit_a", "unit_c"))
    code, out = _run(tmp_path, capsys, state)
    assert code == census_script.EXIT_OK
    assert _line(out, "selected units: 2").endswith(": 1")
    assert _line(out, "selected units flagged by the first six detections: 2").endswith(
        ": 1"
    )
    assert _line(
        out, "rule of this checkout: every selected unit is flagged, no set"
    ).endswith(": 1")
    assert _line(out, "cross: whole set recorded incoherent, set not formed").endswith(
        ": 1"
    )
    assert "formed: left out" not in out


def test_without_the_recorded_selection_the_rule_is_not_applied(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """No ids recorded: the census does not invent the step's assumptions."""
    state = _state(flagged=("unit_b",))
    del state["analysis_coverage"]
    code, out = _run(tmp_path, capsys, state)
    assert code == census_script.EXIT_OK
    assert _line(out, "recorded set: h_fallacy_excluded").endswith(": 0")
    assert _line(out, "no selection ids recorded: the rule is not applied").endswith(
        ": 1"
    )
    assert "rule of this checkout" not in out


def test_two_units_left_out_are_both_counted(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Two flagged units: the set holds what remains, here one of three."""
    code, out = _run(tmp_path, capsys, _state(flagged=("unit_a", "unit_c")))
    assert code == census_script.EXIT_OK
    assert _line(out, "selected units flagged by the first six detections: 2").endswith(
        ": 1"
    )
    assert _line(out, "formed: left out 2 of 3, 1 remain").endswith(": 1")


def test_the_selection_is_the_step_s_own_not_every_unit(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The population holds four units, the step assumed three: a flagged
    unit outside the selection excludes nothing."""
    units = dict(UNITS, unit_d="fourth invented words")
    state = _state(
        flagged=("unit_d", "unit_b"), units=units, ids=("unit_a", "unit_b", "unit_c")
    )
    code, out = _run(tmp_path, capsys, state)
    assert code == census_script.EXIT_OK
    assert _line(out, "selected units: 3").endswith(": 1")
    assert _line(out, "selected units flagged by the first six detections: 1").endswith(
        ": 1"
    )
    assert _line(out, "formed: left out 1 of 3, 2 remain").endswith(": 1")


def test_a_formed_set_can_be_one_a_recording_already_holds(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """On three recorded states the set held the rank set's own names: the
    census says so instead of counting every formed set as new."""
    state = _state(
        flagged=("unit_c",),
        rank_names=(UNITS["unit_a"], UNITS["unit_b"]),
    )
    code, out = _run(tmp_path, capsys, state)
    assert code == census_script.EXIT_OK
    assert _line(out, "on the names: the set is formed").endswith(": 1")
    assert _line(
        out, "formed set: leaves out exactly the flagged selected units"
    ).endswith(": 1")
    assert _line(
        out, "formed set: names an already recorded set holds (h_partial_accept)"
    ).endswith(": 1")


# ---------------------------------------------------------------------------
# How the state is read
# ---------------------------------------------------------------------------


def test_the_records_are_read_in_phase_order(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Seven detections: six naming no selected unit, then the flag. In phase
    order the selected unit is named by the seventh, beyond the six the rule
    reads — no set."""
    code, out = _run(tmp_path, capsys, _state(flagged=("unit_b",), unflagged_before=6))
    assert code == census_script.EXIT_OK
    assert _line(out, "selected units flagged by the first six detections: 0").endswith(
        ": 1"
    )
    assert _line(
        out, "rule of this checkout: no flagged unit among the assumptions"
    ).endswith(": 1")


def test_without_a_rank_on_every_record_the_writer_s_order_is_read(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A rank on some records only is no order: the census reads the records
    as the writer stored them, and does not pretend to know better. Here the
    writer stored the flag last as well, so the reading is the same."""
    state = _state(flagged=("unit_b",), unflagged_before=6)
    del state["identified_fallacies"]["late_0"]["phase_index"]
    code, out = _run(tmp_path, capsys, state)
    assert code == census_script.EXIT_OK
    assert _line(out, "selected units flagged by the first six detections: 0").endswith(
        ": 1"
    )


def test_the_writer_s_order_forms_the_set_when_the_flag_comes_first(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """No rank anywhere, the flag stored first: it is read first, and the set
    is formed — where the same records in phase order would put it seventh."""
    state = _state(flagged=("unit_b",), unflagged_before=6)
    for record in state["identified_fallacies"].values():
        del record["phase_index"]
    stored = {"flag_0": state["identified_fallacies"]["flag_0"]}
    stored.update(
        {
            key: value
            for key, value in state["identified_fallacies"].items()
            if key != "flag_0"
        }
    )
    state["identified_fallacies"] = stored
    code, out = _run(tmp_path, capsys, state)
    assert code == census_script.EXIT_OK
    assert _line(out, "selected units flagged by the first six detections: 1").endswith(
        ": 1"
    )
    assert _line(out, "rule of this checkout: the set is formed").endswith(": 1")


def test_a_name_is_whole_and_cut_at_eighty_as_the_engine_cuts_it(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The engine names an assumption by its first eighty characters, whole:
    a quote marker inside the text does not cut it."""
    units = {
        "unit_a": "w" * 100,
        "unit_b": "second invented words [quote: " + A_PASSAGE + "]",
        "unit_c": "third invented words",
    }
    state = _state(flagged=("unit_b",), units=units)
    code, out = _run(tmp_path, capsys, state)
    assert code == census_script.EXIT_OK
    assert _line(out, "names rebuilt, equal to the recorded whole set").endswith(": 1")
    assert _line(
        out, "formed set: leaves out exactly the flagged selected units"
    ).endswith(": 1")


def test_names_that_do_not_rebuild_are_counted_and_the_set_is_still_read(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The recorded whole set holds other names: the census says the names
    did not rebuild, and still reads the rule on the ids."""
    state = _state(
        flagged=("unit_b",),
        recorded_names=("other words one", "other words two", "other words three"),
    )
    code, out = _run(tmp_path, capsys, state)
    assert code == census_script.EXIT_OK
    assert _line(out, "rule of this checkout: the set is formed").endswith(": 1")
    assert _line(
        out, "names not rebuilt from the state (the set is read on ids only)"
    ).endswith(": 1")
    assert "names rebuilt" not in out.replace("names not rebuilt", "")
    assert "on the names" not in out


def test_two_units_with_the_same_words_are_a_counted_limit(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Two units whose first eighty characters are the same are one name for
    the engine — it names an assumption by its words. On the ids the rule
    leaves one out; on the names nothing changes, so no set is formed there.
    The census counts that divergence instead of reading the ids alone."""
    units = {
        "unit_a": "same invented words",
        "unit_b": "same invented words",
        "unit_c": "third",
    }
    state = _state(flagged=("unit_a",), units=units)
    code, out = _run(tmp_path, capsys, state)
    assert code == census_script.EXIT_OK
    assert _line(out, "names rebuilt, equal to the recorded whole set").endswith(": 1")
    assert _line(out, "rule of this checkout: the set is formed").endswith(": 1")
    assert _line(out, "on the names: no set formed").endswith(": 1")
    assert _line(
        out,
        "formed on the ids and not on the names (selected units sharing "
        "their first eighty characters)",
    ).endswith(": 1")
    assert "on the names: the set is formed" not in out


def test_a_state_wrapped_by_a_cycle_is_read(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A cycle wraps its state under ``state``: the census reads it."""
    _write(
        tmp_path,
        "state_full_0.json",
        {"state": _state(flagged=("unit_b",)), "cycle": "c1"},
    )
    code = census_script.main([str(tmp_path)])
    out = capsys.readouterr().out
    assert code == census_script.EXIT_OK
    assert _line(out, "rule of this checkout: the set is formed").endswith(": 1")


def test_below_reads_the_states_of_the_subdirectories(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Without ``--below`` a run's subdirectory is not read; with it, it is."""
    _write(tmp_path / "run_one", "state_full_0.json", _state(flagged=("unit_b",)))
    _write(
        tmp_path / "run_two" / "deeper",
        "state_full_0.json",
        _state(flagged=("unit_a",)),
    )
    code = census_script.main([str(tmp_path)])
    assert code == census_script.EXIT_NO_STATES
    assert "state files loaded=0" in capsys.readouterr().out
    code = census_script.main([str(tmp_path), "--below"])
    out = capsys.readouterr().out
    assert code == census_script.EXIT_OK
    assert _line(out, "state files loaded").endswith(": 2")
    assert _line(out, "rule of this checkout: the set is formed").endswith(": 2")


def test_two_directories_are_counted_together(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Several directories: one census, every state counted once."""
    _write(tmp_path / "one", "state_full_0.json", _state(flagged=("unit_b",)))
    _write(tmp_path / "two", "state_full_0.json", _state(flagged=("unit_outside",)))
    code = census_script.main([str(tmp_path / "one"), str(tmp_path / "two")])
    out = capsys.readouterr().out
    assert code == census_script.EXIT_OK
    assert "states dirs=2" in out.splitlines()[0]
    assert _line(out, "state files loaded").endswith(": 2")
    assert _line(out, "rule of this checkout: the set is formed").endswith(": 1")
    assert _line(
        out, "rule of this checkout: no flagged unit among the assumptions"
    ).endswith(": 1")


# ---------------------------------------------------------------------------
# What the state's records cannot tell — measured, not assumed
# ---------------------------------------------------------------------------


def test_the_limit_between_the_records_and_the_phase_is_measured(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The state's first four records name a selected unit while the run
    recorded its whole set as holding: the phase saw something else. That
    state is counted in its own line, never folded into the others."""
    state = _state(flagged=("unit_b",), whole_coherent=True)
    code, out = _run(tmp_path, capsys, state)
    assert code == census_script.EXIT_OK
    assert _line(
        out,
        "contradiction head (first four records): a selected unit flagged yes, "
        "whole set recorded coherent",
    ).endswith(": 1")
    assert _line(out, "cross: whole set recorded coherent, set formed").endswith(": 1")


def test_the_flag_beyond_the_contradiction_head_is_told_apart(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A unit flagged by the fifth record only: the whole set holds, and the
    set of #4370 is still formed (it reads six, the contradiction reads four)."""
    state = _state(flagged=("unit_b",), unflagged_before=4, whole_coherent=True)
    code, out = _run(tmp_path, capsys, state)
    assert code == census_script.EXIT_OK
    assert _line(out, "selected units flagged by the first six detections: 1").endswith(
        ": 1"
    )
    assert _line(out, "rule of this checkout: the set is formed").endswith(": 1")
    assert _line(
        out,
        "contradiction head (first four records): a selected unit flagged no, "
        "whole set recorded coherent",
    ).endswith(": 1")


def test_a_record_the_direct_read_cannot_see_is_counted_as_a_disagreement(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The rule reads three target keys, the direct read one: on a record that
    carries another key the two disagree, and the census says so instead of
    printing an agreement it did not measure."""
    state = _state(flagged=("unit_b",), target_key="target_argument")
    code, out = _run(tmp_path, capsys, state)
    assert code == census_script.EXIT_OK
    assert _line(out, "rule of this checkout: the set is formed").endswith(": 1")
    assert _line(
        out, "flagged units, the rule against a direct read of the records: DISAGREE"
    ).endswith(": 1")


# ---------------------------------------------------------------------------
# Nothing a state holds reaches the output
# ---------------------------------------------------------------------------


def test_the_census_prints_no_content(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Counts and the engine's own words only: no unit text, no id, no
    passage, no label, and no hypothesis id that is not the engine's."""
    state = _state(flagged=("unit_b",))
    state["identified_fallacies"]["flag_0"][
        "source_name"
    ] = "a source nobody should read"
    state["atms_contexts"].append(
        _context("hidden hypothesis", ["hidden words"], False)
    )
    state["atms_contexts"][1]["label"] = "another hidden label"
    code, out = _run(tmp_path, capsys, state)
    assert code == census_script.EXIT_OK
    engine_words = set(census_script.ENGINE_IDS) | {"h_full_trust"}
    for leaf in _leaves(state):
        if len(leaf) >= 4 and leaf not in engine_words:
            assert leaf not in out
    # An id the engine does not write is counted — as a set and where it is
    # incoherent — under a name of the census's own.
    assert _line(out, "recorded set: another id").endswith(": 1")
    assert _line(out, "recorded set incoherent: another id").endswith(": 1")


def test_the_report_groups_its_lines_in_a_reading_order(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The provenance opens; the recorded sets come before the rule's own
    counts, and the variants of one fact are read in numeric order."""
    code, out = _run(tmp_path, capsys, _state(flagged=("unit_b",)))
    assert code == census_script.EXIT_OK
    lines = out.splitlines()
    assert lines[0].startswith("provenance:")
    assert lines[1].startswith("rule before the fix read on: 6a256cfe6")
    first, second = lines[2], lines[3]
    assert first.startswith("state files loaded: ")
    assert second.startswith("states carrying sets: ")
    recorded = next(
        i for i, one in enumerate(lines) if one.startswith("recorded set: ")
    )
    formed = next(
        i for i, one in enumerate(lines) if one.startswith("rule of this checkout: ")
    )
    assert recorded < formed


def test_report_orders_the_variants_of_a_fact_numerically() -> None:
    """Left out 2 comes before left out 10: the reader takes a histogram in
    order, not as a string sort would give it."""
    text = census_script.report(
        {
            "formed: left out 10 of 8, 0 remain": 1,
            "formed: left out 2 of 8, 6 remain": 3,
            "formed: left out 1 of 4, 3 remain": 2,
        }
    )
    assert text.splitlines() == [
        "formed: left out 1 of 4, 3 remain: 2",
        "formed: left out 2 of 8, 6 remain: 3",
        "formed: left out 10 of 8, 0 remain: 1",
    ]


# ---------------------------------------------------------------------------
# The rule before the fix, as the census re-reads it
# ---------------------------------------------------------------------------


def test_the_rule_before_the_fix_is_the_base_commit_s() -> None:
    """An id never equals, starts, nor is started by a sentence: the base
    commit's rule kept every name — and does keep them on words that are not
    the target."""
    names = ["first invented words", "second invented words"]
    fallacies = [{"type_argument": "", "target_argument_id": "unit_b"}]
    assert census_script.kept_before_4370(names, fallacies) == names
    # … and only a word-for-word match, or a prefix either way, excluded one.
    assert census_script.kept_before_4370(names, [{"target_argument": "first"}]) == [
        names[1]
    ]
    assert census_script.kept_before_4370(
        names, [{"argument": "second invented words x"}]
    ) == [names[0]]
    assert census_script.BASE_BEFORE_4370 == "6a256cfe6"


def test_the_census_writes_nothing_and_reads_the_rule_from_the_checkout(
    tmp_path: Path,
) -> None:
    """Read-only: after it ran, the directory holds what it held. And the
    rule it counts is the checkout's own function, not a copy of it."""
    _write(tmp_path, "state_full_0.json", _state(flagged=("unit_b",)))
    before = sorted(one.name for one in tmp_path.iterdir())
    census_script.main([str(tmp_path)])
    assert sorted(one.name for one in tmp_path.iterdir()) == before
    assert census_script._generate_hypotheses.__module__.endswith("invoke_callables")


if __name__ == "__main__":  # pragma: no cover
    pytest.main([__file__])
