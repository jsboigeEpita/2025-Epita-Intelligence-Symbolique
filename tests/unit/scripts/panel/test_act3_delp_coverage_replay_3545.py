"""#3545 (item 109) — the free replay of Acte III's DeLP coverage block.

It reads recorded states, builds the Acte III prompt twice — with and without
the coverage projector — and prints counts and opaque labels. Since #4322 the
coverage goes to the annex: the prompt states none of it. Two things it must not do: pass a directory that
holds no state off as a panel of zeroes (it exits 2), and print a unit's text,
a formula or a document name (the states are hand-written here, and the
statement carries counts only).

Stub seat, no key, no network, no JVM, no corpus.
"""

from __future__ import annotations

import json
import subprocess
import sys
from dataclasses import replace
from pathlib import Path
from typing import Any, Dict

REPO_ROOT = Path(__file__).resolve().parents[4]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.panel import act3_delp_coverage_replay as replay  # noqa: E402


def _git(cwd: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", "-C", str(cwd), *args],
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()


def _init_repo(root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    _git(root, "init", "-q")


def _commit_all(root: Path) -> str:
    """Commit the tree as it stands; returns the short HEAD."""
    _git(root, "add", "-A")
    _git(
        root,
        "-c",
        "user.name=witness",
        "-c",
        "user.email=witness@example.invalid",
        "commit",
        "-q",
        "-m",
        "one",
    )
    return _git(root, "rev-parse", "--short", "HEAD")


def _state() -> Dict[str, Any]:
    """One recorded state, shaped like c23, with no corpus in it."""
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
                        "program": "p(a) <- q(b).\nq(b) -< r(c).\n",
                        "program_sources": [["arg1"], ["arg1"]],
                        "query_results": [],
                    },
                }
            }
        ],
        "fol_analysis_results": [
            {"formulas": ["p(alpha)"], "formula_sources": [["u1"]]}
        ],
    }


class TestMeasure:
    def test_the_rules_are_counted_and_the_writer_is_told_none(self) -> None:
        """#4322 — the coverage of our own formulas is the annex's."""
        counts = replay.measure(_state())
        assert counts["rule_lines"] == 2
        assert counts["stated_before"] == 0
        assert counts["stated"] == 0
        assert counts["growth"] == 0

    def test_a_block_back_in_the_prompt_is_seen(self, monkeypatch: Any) -> None:
        """The control of the zeros above: the finding handed to the writer
        again, the replay counts its two rules and the growth."""
        collect = replay._ORIGINAL_COLLECTOR

        def _handed(state: Any) -> list:
            return [replace(f, reader_statement=None) for f in collect(state)]

        monkeypatch.setattr(replay, "_ORIGINAL_COLLECTOR", _handed)
        counts = replay.measure(_state())
        assert counts["stated"] == 2
        assert counts["growth"] > 0

    def test_a_program_without_rules_states_nothing(self) -> None:
        state = _state()
        state["formal_synthesis_reports"][0]["phase_results"]["delp_reasoning"][
            "program"
        ] = "p(a).\n"
        state["formal_synthesis_reports"][0]["phase_results"]["delp_reasoning"][
            "program_sources"
        ] = [[]]
        counts = replay.measure(state)
        assert counts["rule_lines"] == 0
        assert counts["stated"] == 0
        assert counts["growth"] == 0


class TestStated:
    def test_counts_the_rule_kinds_on_the_label_line(self) -> None:
        prompt = "x\n- label : ligne 1 (règle stricte) ; ligne 2 (règle défaisable)\n"
        assert replay._stated(prompt, label="label") == 2

    def test_no_label_line_states_nothing(self) -> None:
        assert replay._stated("nothing here\n") == 0


class TestExitCodes:
    def test_empty_directory_is_no_measure(self, tmp_path: Path) -> None:
        assert replay.main([str(tmp_path)]) == 2

    def test_a_hand_written_state_replays(self, tmp_path: Path, capsys: Any) -> None:
        (tmp_path / "state_full_00.json").write_text(
            json.dumps(_state()), encoding="utf-8"
        )
        assert replay.main([str(tmp_path)]) == 0
        out = capsys.readouterr().out
        assert "model calls: 0" in out
        assert "TOTAL rule_lines=2 stated=0 stated_before=0" in out


class TestTheHeaderNamesTheCodeThatRan:
    """#2353 — the header names the commit of the code that produced the render.

    ``git -C <dir> rev-parse HEAD`` CLIMBS to the enclosing repository when
    ``<dir>`` is not a worktree top-level, so an instrument extracted into a
    scratch directory under another checkout would print that checkout's HEAD
    (cross-review of #3871, measured). Unknown is honest; a stranger's HEAD is
    not.
    """

    def _instrument(self, root: Path) -> Path:
        instrument = root / "scripts" / "panel" / "x.py"
        instrument.parent.mkdir(parents=True, exist_ok=True)
        instrument.write_text("# instrument\n", encoding="utf-8")
        return instrument

    def test_an_enclosing_repo_is_not_the_instruments_head(
        self, tmp_path: Path, monkeypatch: Any
    ) -> None:
        enclosing = tmp_path / "enclosing"
        _init_repo(enclosing)
        (enclosing / "README").write_text("x\n", encoding="utf-8")
        head = _commit_all(enclosing)
        instrument = self._instrument(enclosing / "extract")
        monkeypatch.setattr(replay, "__file__", str(instrument))
        header = replay.provenance([], [tmp_path], 0)
        assert f"head={head}" not in header
        assert "head=unknown" in header
        assert "dirty=unknown" in header

    def test_a_checkout_names_its_own_head_and_state(
        self, tmp_path: Path, monkeypatch: Any
    ) -> None:
        own = tmp_path / "own"
        _init_repo(own)
        instrument = self._instrument(own)
        (own / "README").write_text("x\n", encoding="utf-8")
        head = _commit_all(own)
        monkeypatch.setattr(replay, "__file__", str(instrument))
        header = replay.provenance([], [tmp_path], 0)
        assert f"head={head}" in header
        assert "dirty=false" in header
        (own / "README").write_text("changed\n", encoding="utf-8")
        assert "dirty=true" in replay.provenance([], [tmp_path], 0)
