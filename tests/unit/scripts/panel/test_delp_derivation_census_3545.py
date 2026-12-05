"""#3545 (item 94b) — the free replay of the DeLP derivation.

The replay is the reader's one consumer: it reads recorded states, makes no
model call, and prints counts and opaque labels. What it must NOT do is pass
an absence off as a measurement: a directory that holds no state is not a
panel of zeroes, it is no panel at all, and the exit code says so.

Stub seat, no key, no network, no corpus: the states are written by hand and
carry no document text.

"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Dict

import pytest

REPO_ROOT = Path(__file__).resolve().parents[4]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.panel import delp_derivation_census as census_script  # noqa: E402


def _state(program: str = "p(a).\np(b) <- p(a).\n") -> Dict[str, Any]:
    """A recorded state, shaped like the c23 one, with no corpus in it."""
    return {
        "identified_arguments": {"u1": "alpha beta gamma"},
        "argument_provenance": {
            "u1": {"producer": "llm_extract", "source_quote": "alpha beta"}
        },
        "formal_synthesis_reports": [
            {
                "phase_results": {
                    "extract": {
                        "arguments": [
                            {"text": "alpha beta gamma", "source_quote": "alpha beta"}
                        ]
                    },
                    "delp_reasoning": {
                        "program": program,
                        "program_sources": [["arg1"], ["arg1"]],
                        "query_results": [{"query": "p(a)", "answer": "YES"}],
                    },
                }
            }
        ],
        "fol_analysis_results": [
            {"formulas": ["p(alpha)"], "formula_sources": [["u1"]]}
        ],
    }


def _write(directory: Path, name: str, payload: object) -> None:
    (directory / name).write_text(json.dumps(payload), encoding="utf-8")


def test_a_directory_without_a_state_is_not_a_zero(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """No state file: the replay says so, and the exit code is not success."""
    code = census_script.main([str(tmp_path)])
    out = capsys.readouterr().out
    assert code == census_script.EXIT_NO_STATES
    assert "no state file loaded" in out
    assert "not a zero" in out


def test_the_cycle_tables_are_not_states(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A directory holding only the cycle's own tables is still no state."""
    _write(tmp_path, "META.json", {"cycle": "c23"})
    _write(tmp_path, "TABLE.json", {"rows": []})
    code = census_script.main([str(tmp_path)])
    assert code == census_script.EXIT_NO_STATES


def test_a_missing_directory_is_not_a_measurement(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A path that is not there is not a panel of zeroes either."""
    code = census_script.main([str(tmp_path / "absent")])
    assert code == census_script.EXIT_NO_STATES
    assert "not a directory" in capsys.readouterr().out


def test_one_state_gives_the_counts(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The replay prints the census, and the exit code says it read something."""
    _write(tmp_path, "state_full_0.json", _state())
    code = census_script.main([str(tmp_path)])
    out = capsys.readouterr().out
    assert code == census_script.EXIT_OK
    assert "state files loaded=1" in out
    assert "rules: 1" in out
    assert "pair coverage (join of record): all 1" in out


def test_the_output_opens_with_its_provenance(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Which code, which command, how many states: the first line (#2353).

    Two replays from two seats compare only through it.
    """
    _write(tmp_path, "state_full_0.json", _state())
    census_script.main([str(tmp_path)])
    lines = capsys.readouterr().out.splitlines()
    first = lines[0]
    assert first.startswith(
        "provenance: python scripts/panel/delp_derivation_census.py"
    )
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
    code = census_script.main([str(tmp_path)])
    out = capsys.readouterr().out
    assert code == census_script.EXIT_NO_STATES
    assert out.splitlines()[0].startswith("provenance:")
    assert "state files loaded=0" in out


def test_the_replay_prints_no_content(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Counts and opaque labels only: no unit text, no quote, no formula."""
    _write(tmp_path, "state_full_0.json", _state())
    census_script.main([str(tmp_path)])
    out = capsys.readouterr().out
    for secret in ("alpha", "beta", "gamma", "p(alpha)", "u1"):
        assert secret not in out


if __name__ == "__main__":  # pragma: no cover
    pytest.main([__file__])
