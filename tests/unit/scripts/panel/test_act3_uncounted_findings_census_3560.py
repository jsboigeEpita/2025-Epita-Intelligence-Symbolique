"""Synthetic witnesses for the uncounted-findings census (#3560, item 103).

The census is a measurement: it must say what it read, never a zero it did
not measure, and never the corpus it read. These witnesses are synthetic —
no recorded state, no corpus text, no model call.
"""

import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict

SCRIPT = "scripts/panel/act3_uncounted_findings_census.py"

#: The synthetic statement the bipolar projector writes for this state.
STATEMENT = "« Alpha » appuie « Beta »"

#: The counted form the writer's own sentence takes for that lens.
COUNTED = "1 constat des relations de soutien entre arguments non repris sur 1"


def _state(act: str = "Un acte de synthèse.") -> Dict[str, Any]:
    """A state with one structured finding and an act that does not count it."""
    return {
        "bipolar_results": [{"supports": [["Alpha", "Beta"]]}],
        "act3_conclusion": act,
    }


def _write_state(
    states_dir: Path, state: Dict[str, Any], name: str = "state_full_synthetic.json"
) -> Path:
    states_dir.mkdir(parents=True, exist_ok=True)
    (states_dir / name).write_text(json.dumps(state), encoding="utf-8")
    return states_dir


def _census(*args: Any) -> "subprocess.CompletedProcess[str]":
    return subprocess.run(
        [sys.executable, SCRIPT, *[str(arg) for arg in args]],
        capture_output=True,
        text=True,
        encoding="utf-8",
    )


def test_a_missing_directory_says_so(tmp_path: Path) -> None:
    result = _census(tmp_path / "absent")
    assert result.returncode == 2, result.stdout[-800:]
    assert "not a directory" in result.stdout


def test_an_empty_directory_is_not_a_zero(tmp_path: Path) -> None:
    states = tmp_path / "states"
    states.mkdir()
    result = _census(states)
    assert result.returncode == 2, result.stdout[-800:]
    assert "this is not a zero, it is no measure" in result.stdout
    # Even the absence opens with its provenance: the reader knows what ran.
    assert result.stdout.startswith("provenance: python " + SCRIPT)


def test_the_output_opens_with_its_provenance(tmp_path: Path) -> None:
    states = _write_state(tmp_path / "states", _state())
    result = _census(states)
    assert result.returncode == 0, result.stdout[-800:]
    first = result.stdout.splitlines()[0]
    assert first.startswith("provenance: python " + SCRIPT)
    assert "head=" in first and "dirty=" in first
    assert "state files loaded=1" in first
    assert "model calls: 0" in first
    digest = re.search(r"instrument_sha256=([0-9a-f]+)", first)
    assert digest is not None and len(digest.group(1)) == 12


def test_one_state_counts_the_findings_the_writer_did_not_count(tmp_path: Path) -> None:
    states = _write_state(tmp_path / "states", _state())
    result = _census(states)
    assert result.returncode == 0, result.stdout[-800:]
    out = result.stdout
    assert "findings handed over: 1" in out
    assert "findings under an uncounted frame: 1" in out
    assert "uncounted_findings=1" in out
    assert "statement_present_in_act=0" in out
    assert "bipolar_argumentation: 1" in out
    # The length the act would carry is stated, and it is the statement's.
    assert re.search(r"act chars: \d+ -> \d+ \(\+\d+%", out)


def test_a_counted_lens_is_not_an_uncounted_one(tmp_path: Path) -> None:
    states = _write_state(tmp_path / "states", _state(act=f"Un acte. {COUNTED}"))
    result = _census(states)
    assert result.returncode == 0, result.stdout[-800:]
    out = result.stdout
    assert "findings under an uncounted frame: 0" in out
    assert "uncounted_findings=0" in out
    assert "statement_chars=0" in out
    assert re.search(r"act chars: \d+ -> \d+ \(\+0%", out)


def test_the_presence_follows_the_input(tmp_path: Path) -> None:
    """Mutation control: the statement in the act is read as present."""
    states = _write_state(tmp_path / "states", _state(act=f"Un acte. {STATEMENT}"))
    result = _census(states)
    assert result.returncode == 0, result.stdout[-800:]
    assert "statement_present_in_act=1" in result.stdout


def test_a_state_without_an_act_is_a_named_absence(tmp_path: Path) -> None:
    states = _write_state(
        tmp_path / "states", {"bipolar_results": [{"supports": [["A", "B"]]}]}
    )
    result = _census(states)
    assert result.returncode == 0, result.stdout[-800:]
    assert "no Act III recorded" in result.stdout


def test_no_statement_reaches_the_output(tmp_path: Path) -> None:
    states = _write_state(tmp_path / "states", _state())
    result = _census(states)
    assert result.returncode == 0, result.stdout[-800:]
    assert "Alpha" not in result.stdout
    assert "appuie" not in result.stdout
    assert "Beta" not in result.stdout
