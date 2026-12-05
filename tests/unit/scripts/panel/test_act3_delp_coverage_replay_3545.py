"""#3545 (item 109) — the free replay of Acte III's DeLP coverage block.

The replay is the block's one consumer: it reads recorded states, builds the
Acte III prompt twice — with and without the coverage projector — and prints
counts and opaque labels. Two things it must not do: pass a directory that
holds no state off as a panel of zeroes (it exits 2), and print a unit's text,
a formula or a document name (the states are hand-written here, and the
statement carries counts only).

Stub seat, no key, no network, no JVM, no corpus.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Dict

REPO_ROOT = Path(__file__).resolve().parents[4]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.panel import act3_delp_coverage_replay as replay  # noqa: E402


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
    def test_one_line_stated_per_rule_and_none_before(self) -> None:
        counts = replay.measure(_state())
        assert counts["rule_lines"] == 2
        assert counts["stated_before"] == 0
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
        assert "TOTAL rule_lines=2 stated=2 stated_before=0" in out
