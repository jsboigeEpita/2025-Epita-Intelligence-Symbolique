"""Synthetic witnesses for the contribution reach census (#3549)."""

import json
import subprocess
import sys
from pathlib import Path


def test_synthetic_cycle_counts_filled_named_and_channels(tmp_path):
    states = tmp_path / "states"
    states.mkdir()
    (tmp_path / "cycle.json").write_text(
        json.dumps({"head": "synthetic"}), encoding="utf-8"
    )
    for i, state in enumerate(
        [
            {
                "jtms_retraction_chain": [{"reason": "synthetic"}],
                "jtms_counterfactual_withdrawals": [
                    {
                        "text": "premise synthétique",
                        "falls": [{"text": "conséquence synthétique"}],
                    }
                ],
                "act3_conclusion": "Une rétractation est constatée.",
            },
            {},
        ]
    ):
        (states / f"state_full_{i}.json").write_text(
            json.dumps(state), encoding="utf-8"
        )
    result = subprocess.run(
        [sys.executable, "scripts/audit/reach_census.py", "--cycle-dir", str(tmp_path)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    rows = result.stdout.splitlines()
    jtms = next(row for row in rows if row.startswith("| 1.4.1-JTMS |"))
    mobile = next(row for row in rows if row.startswith("| 3.1.5_Interface_Mobile |"))
    assert "1 of 2" in jtms
    assert jtms.count("1 of 2") >= 2
    assert "1 of 2 (JTMS counterfactual only)" in jtms
    assert "n/a (channel)" in mobile
    assert "0 of 2" in result.stdout
    assert "state_full_" not in result.stdout
    assert str(tmp_path) not in result.stdout
    assert r"\|" in jtms  # regex alternatives do not create table columns

    first = states / "state_full_0.json"
    original = json.loads(first.read_text(encoding="utf-8"))
    del original["act3_conclusion"]
    first.write_text(json.dumps(original), encoding="utf-8")
    without_sentence = subprocess.run(
        [sys.executable, "scripts/audit/reach_census.py", "--cycle-dir", str(tmp_path)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    row = next(
        line
        for line in without_sentence.stdout.splitlines()
        if line.startswith("| 1.4.1-JTMS |")
    )
    assert "| 1 of 2 | 1 of 2 (JTMS counterfactual only) | 0 of 2 |" in row

    # The projected counterfactual is itself a JTMS field, even without a
    # separate retraction chain or stored belief.
    del original["jtms_retraction_chain"]
    first.write_text(json.dumps(original), encoding="utf-8")
    only_counterfactual = subprocess.run(
        [sys.executable, "scripts/audit/reach_census.py", "--cycle-dir", str(tmp_path)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    row = next(
        line
        for line in only_counterfactual.stdout.splitlines()
        if line.startswith("| 1.4.1-JTMS |")
    )
    assert "| 1 of 2 | 1 of 2 (JTMS counterfactual only) | 0 of 2 |" in row

    first.write_text(
        json.dumps({"jtms_retraction_chain": [{"reason": "synthetic"}]}),
        encoding="utf-8",
    )
    changed = subprocess.run(
        [sys.executable, "scripts/audit/reach_census.py", "--cycle-dir", str(tmp_path)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    changed_jtms = next(
        row for row in changed.stdout.splitlines() if row.startswith("| 1.4.1-JTMS |")
    )
    assert "0 of 2 (JTMS counterfactual only)" in changed_jtms
    assert "| 0 of 2 |" in changed_jtms
    assert "| 1 of 2 |" in changed_jtms


def _census(cycle_dir):
    return subprocess.run(
        [
            sys.executable,
            "scripts/audit/reach_census.py",
            "--cycle-dir",
            str(cycle_dir),
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
    )


def _unreadable_cycle(tmp_path, state_texts, cycle_text='{"head": "synthetic"}'):
    states = tmp_path / "states"
    states.mkdir()
    (tmp_path / "cycle.json").write_text(cycle_text, encoding="utf-8")
    for i, text in enumerate(state_texts):
        (states / f"state_full_{i}.json").write_text(text, encoding="utf-8")


def test_an_unreadable_input_stops_the_census_and_names_it_by_rank(tmp_path):
    """A census that skipped an unreadable state would print N-1 of N and read
    as a result; one that printed the file's name would put a document
    identifier on a GitHub-indexed surface. It must stop before any table,
    exit 2, and name the input by its rank only."""
    cases = []
    for i, (state_texts, cycle_text) in enumerate(
        [
            (["{}", "{not json"], '{"head": "synthetic"}'),
            (["[1, 2]"], '{"head": "synthetic"}'),
            (["{}"], "{not json"),
        ]
    ):
        cycle_dir = tmp_path / f"case_{i}"
        cycle_dir.mkdir()
        _unreadable_cycle(cycle_dir, state_texts, cycle_text)
        cases.append(_census(cycle_dir))
    broken_state, not_an_object, broken_cycle = cases
    assert broken_state.returncode == 2, broken_state.stderr[-800:]
    assert broken_state.stdout == ""  # no partial table
    assert "state file #1" in broken_state.stderr
    assert "Traceback" not in broken_state.stderr

    assert not_an_object.returncode == 2, not_an_object.stderr[-800:]
    assert not_an_object.stdout == ""
    assert "state file #0" in not_an_object.stderr
    assert "Traceback" not in not_an_object.stderr

    assert broken_cycle.returncode == 2, broken_cycle.stderr[-800:]
    assert broken_cycle.stdout == ""
    assert "cycle file" in broken_cycle.stderr
    assert "Traceback" not in broken_cycle.stderr

    for result in cases:
        # The rank is the only identifier: no file name, no path.
        assert "state_full_" not in result.stderr
        assert str(tmp_path) not in result.stderr
        assert "cycle.json" not in result.stderr
