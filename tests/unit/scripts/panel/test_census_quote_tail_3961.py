"""#3961 — the census of the records that read the unit's own ``[quote: "…"]``
tail as a third party's words.

Stub seat, no key, no network, no JVM, no corpus: the states are written here
and their texts are invented. The instrument prints identifiers, flags and
lengths only — the witnesses check that no text ever reaches the output.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

REPO_ROOT = Path(__file__).resolve().parents[4]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.panel import census_quote_tail_3961 as census  # noqa: E402

#: An invented unit, and the writer's tail on it.
UNIT = "alpha beta gamma"
TAIL = ' [quote: "alpha beta"]'
#: An invented justification that speaks of a quotation.
QUOTES = "the unit quotes a third party, so the move is reported"
#: An invented justification that does not.
SILENT = "the unit states its own claim, so the move is the speaker's"


def _state(
    *,
    unit_text: str = UNIT + TAIL,
    stated: str = "speaker",
    answered: str = "reported",
    justification: str = QUOTES,
    with_unit: bool = True,
) -> Dict[str, Any]:
    """One recorded state, shaped like c25."""
    fallacies: Dict[str, Any] = {
        "fallacy_1": {
            "target_argument_id": "arg_1",
            "justification": justification,
            "move_author": answered,
            "family": "famille",
        }
    }
    arguments = {"arg_1": unit_text} if with_unit else {}
    provenance = {"arg_1": {"move_author": stated}} if with_unit else {}
    return {
        "identified_fallacies": fallacies,
        "identified_arguments": arguments,
        "argument_provenance": provenance,
    }


def _dir(tmp_path: Path, name: str, *states: Dict[str, Any]) -> Path:
    directory = tmp_path / name
    directory.mkdir()
    for index, state in enumerate(states):
        (directory / f"state_full_{index:02d}.json").write_text(
            json.dumps(state), encoding="utf-8"
        )
    return directory


class TestTheCounters:
    def test_a_record_on_a_tail_carrying_unit_is_counted(self) -> None:
        counters, rows = census.census(_state())
        assert counters["records"] == 1
        assert counters["records_with_unit"] == 1
        assert counters["unit_carries_tail"] == 1
        assert counters["stated_speaker"] == 1
        assert counters["answered_reported"] == 1
        assert counters["speaker_answered_reported"] == 1
        assert counters["screen_hits"] == 1
        assert counters["population_screen_hits"] == 1
        assert len(rows) == 1

    def test_the_tail_is_the_gate_the_lever_reads(self) -> None:
        """A unit without the tail is not in the population the lever moves."""
        counters, _ = census.census(_state(unit_text=UNIT))
        assert counters["unit_carries_tail"] == 0
        assert counters["speaker_answered_reported"] == 1

    def test_a_notation_in_the_middle_is_not_the_tail(self) -> None:
        counters, _ = census.census(
            _state(unit_text=f'{UNIT} [quote: "alpha beta"] delta')
        )
        assert counters["unit_carries_tail"] == 0

    def test_a_record_without_a_unit_is_counted_apart(self) -> None:
        counters, rows = census.census(_state(with_unit=False))
        assert counters["records"] == 1
        assert counters["records_with_unit"] == 0
        assert rows == []

    def test_the_screen_is_a_locator_not_the_class(self) -> None:
        """A justification that speaks of no quotation is still in the
        population; the screen says where to look, the reading decides."""
        counters, rows = census.census(_state(justification=SILENT))
        assert counters["speaker_answered_reported"] == 1
        assert counters["screen_hits"] == 0
        assert counters["population_screen_hits"] == 0
        assert len(rows) == 1  # the row is printed either way

    def test_an_extraction_that_is_wrong_leaves_the_population(self) -> None:
        counters, rows = census.census(_state(stated="third_party"))
        assert counters["stated_speaker"] == 0
        assert counters["speaker_answered_reported"] == 0
        assert counters["population_screen_hits"] == 0
        assert counters["screen_hits"] == 1  # the screen reads every record
        assert rows == []


class TestTheOutput:
    def test_an_empty_directory_is_no_measure(self, tmp_path: Path) -> None:
        empty = tmp_path / "empty"
        empty.mkdir()
        assert census.main([str(empty)]) == 2

    def test_a_directory_that_does_not_exist(self, tmp_path: Path) -> None:
        assert census.main([str(tmp_path / "nowhere")]) == 2

    def test_a_hand_written_state_is_censused(
        self, tmp_path: Path, capsys: Any
    ) -> None:
        directory = _dir(tmp_path, "cycle", _state())
        assert census.main([str(directory)]) == 0
        out = capsys.readouterr().out
        assert "state files loaded=1" in out
        assert "records=1" in out
        assert "speaker_answered_reported=1" in out
        assert "carrying_the_tail=1" in out

    def test_no_text_ever_reaches_stdout(self, tmp_path: Path, capsys: Any) -> None:
        directory = _dir(tmp_path, "cycle", _state())
        assert census.main([str(directory)]) == 0
        out = capsys.readouterr().out
        assert UNIT not in out
        assert "alpha" not in out
        assert "third party" not in out

    def test_the_labels_follow_the_panel_position(
        self, tmp_path: Path, capsys: Any
    ) -> None:
        directory = _dir(tmp_path, "cycle", _state(), _state(unit_text=UNIT))
        panel = tmp_path / "panel.txt"
        panel.write_text("01\n00\n", encoding="utf-8")
        assert census.main([str(directory), "--panel-file", str(panel)]) == 0
        out = capsys.readouterr().out
        assert "labels: d<N> = position in the panel file" in out
        assert "d0: records=1" in out  # file 01, first in the panel
        assert "d1: records=1" in out
        assert "s0:" not in out

    def test_without_a_panel_the_labels_are_file_order(
        self, tmp_path: Path, capsys: Any
    ) -> None:
        directory = _dir(tmp_path, "cycle", _state())
        assert census.main([str(directory)]) == 0
        out = capsys.readouterr().out
        assert "s0: records=1" in out
        assert "d0:" not in out

    def test_several_directories_are_told_apart(
        self, tmp_path: Path, capsys: Any
    ) -> None:
        first = _dir(tmp_path, "c1", _state())
        second = _dir(tmp_path, "c2", _state())
        assert census.main([str(first), str(second)]) == 0
        out = capsys.readouterr().out
        assert f"== {first}" in out and f"== {second}" in out
        assert "state files loaded=2" in out
        assert "TOTAL records=2" in out
