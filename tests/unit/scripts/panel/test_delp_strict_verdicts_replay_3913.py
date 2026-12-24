"""#3913 — the free replay of Act III's DeLP verdicts and the fact census.

The instrument reads recorded states and prints counts and opaque labels. It
must (a) report the filter's whole effect — before is the same code with the
strict test neutralised — (b) refuse to certify a state whose two DeLP leaves
disagree, (c) never print an argument's text, and (d) write the reading sheet
only where git cannot track it. Exit 2 on a directory with no state, which is
no measure at all.

Stub seat, no key, no network, no JVM, no corpus: the states are written here
and their « texts » are invented.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

import pytest

REPO_ROOT = Path(__file__).resolve().parents[4]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.panel import delp_strict_verdicts_replay as replay  # noqa: E402

#: A strict fact and a defeasible rule over it.
_PROGRAM = "definitive(a).\ncharge(b) -< definitive(a)."
_QUERIES: List[Dict[str, Any]] = [
    {"query": "definitive(a)", "answer": "YES"},
    {"query": "charge(b)", "answer": "NO"},
]
_NEGATED = "la défaite n'est pas définitive"


def _state(
    *,
    program: str = _PROGRAM,
    sources: Optional[List[List[str]]] = None,
    queries: List[Dict[str, Any]] = _QUERIES,
    text: str = "alpha beta gamma",
    native: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """One recorded state, shaped like c23, with both DeLP leaves."""
    sources = sources if sources is not None else [["arg1"], ["arg1"]]
    return {
        "identified_arguments": {"u1": "alpha beta gamma"},
        "argument_provenance": {
            "u1": {"producer": "llm_extract", "source_quote": "alpha beta"}
        },
        "formal_synthesis_reports": [
            {
                "phase_results": {
                    "extract": {
                        "arguments": [{"text": text, "source_quote": "alpha beta"}]
                    },
                    "delp_reasoning": {
                        "program": program,
                        "program_sources": sources,
                        "query_results": queries,
                    },
                }
            }
        ],
        "dung_frameworks": {
            "fw1": {
                "arguments": [],
                "attacks": [],
                "extensions": {
                    "delp_query_results": queries if native is None else native
                },
            }
        },
        "fol_analysis_results": [],
    }


def _dir(tmp_path: Path, name: str, *states: Dict[str, Any]) -> Path:
    directory = tmp_path / name
    directory.mkdir()
    for index, state in enumerate(states):
        (directory / f"state_full_{index:02d}.json").write_text(
            json.dumps(state), encoding="utf-8"
        )
    return directory


class TestVerdictCounts:
    def test_the_filter_leaves_out_the_strict_decision_only(self) -> None:
        counts = replay.verdict_counts(_state())
        assert counts == {
            "decided": 2,
            "strict": 1,
            "strict_yes_no": 1,
            "named_before": 2,
            "named_after": 1,
            "finding_before": True,
            "finding_after": True,
            "vanishing": False,
        }

    def test_a_document_whose_only_decision_is_strict_vanishes(self) -> None:
        queries = [{"query": "definitive(a)", "answer": "YES"}]
        counts = replay.verdict_counts(_state(queries=queries, native=queries))
        assert counts["finding_before"] and not counts["finding_after"]
        assert counts["vanishing"] is True
        assert counts["named_before"] == 1 and counts["named_after"] == 0

    def test_without_a_program_nothing_is_strict(self) -> None:
        """The boundary: no recorded program, no test, no change."""
        counts = replay.verdict_counts(_state(program="", sources=[]))
        assert counts["strict"] == 0
        assert counts["named_before"] == counts["named_after"] == 2

    def test_the_filter_is_restored_after_a_measurement(self) -> None:
        before = replay.plugin.strict_knowledge_decides
        replay.verdict_counts(_state())
        assert replay.plugin.strict_knowledge_decides is before


class TestTheLeavesControl:
    def test_agreeing_leaves(self) -> None:
        assert replay.leaves_agree(_state())

    def test_a_missing_native_leaf_is_a_failure(self) -> None:
        state = _state(native=[])
        assert not replay.leaves_agree(state)

    def test_an_undecided_answer_counts_the_same_on_both_leaves(self) -> None:
        queries = [{"query": "charge(b)", "answer": "UNDECIDED"}]
        assert replay.leaves_agree(_state(queries=queries))


class TestFactCensus:
    def test_a_negated_source_behind_a_plain_fact_is_flagged(self) -> None:
        counts, rows = replay.fact_census(
            _state(program="definitive(a).", sources=[["arg1"]], text=_NEGATED)
        )
        assert counts == {
            "facts": 1,
            "A": 1,
            "A_broad": 0,
            "B": 0,
            "unsourced": 0,
            "agree": 0,
        }
        assert _NEGATED in rows[0]  # the sheet carries it; stdout never does

    def test_a_negated_fact_over_a_negated_source_agrees(self) -> None:
        counts, _ = replay.fact_census(
            _state(program="~definitive(a).", sources=[["arg1"]], text=_NEGATED)
        )
        assert counts["agree"] == 1 and counts["A"] == 0

    def test_a_negated_fact_over_a_plain_source_is_b(self) -> None:
        counts, _ = replay.fact_census(
            _state(program="~definitive(a).", sources=[["arg1"]])
        )
        assert counts["B"] == 1

    def test_only_pas_or_sans_is_the_broad_class(self) -> None:
        counts, _ = replay.fact_census(
            _state(
                program="definitive(a).",
                sources=[["arg1"]],
                text="rumeurs qu'il rapporte sans les vérifier",
            )
        )
        assert counts["A_broad"] == 1 and counts["A"] == 0

    def test_a_fact_with_no_source_is_counted_apart(self) -> None:
        counts, rows = replay.fact_census(
            _state(program="definitive(a).", sources=[[]], text=_NEGATED)
        )
        assert counts["unsourced"] == 1 and counts["facts"] == 1
        assert rows == []

    def test_the_boundaries_are_letters(self) -> None:
        assert replay.fact_kind(False, "un pneu neuf") == "agree"
        assert replay.fact_kind(False, "il ne vient pas") == "A"

    def test_a_rule_whose_head_takes_two_arguments_is_not_a_fact(self) -> None:
        """The census reads the line itself — an arrow makes a rule — so the
        rule is not a fact. Written while the derivation reader classed this
        rule ``other`` (#3921 repaired the reader); the census reads no
        ``kind``, so the witness holds either way."""
        counts, rows = replay.fact_census(
            _state(program="p(a, b) -< q(c).", sources=[["arg1"]], text=_NEGATED)
        )
        assert counts["facts"] == 0 and rows == []
        assert replay.fact_kind(False, _NEGATED) == "A"  # the control holds

    def test_the_elision_is_a_strict_negation(self) -> None:
        """Born red on the first form of the census: a shared end boundary
        read the letter AFTER the apostrophe and never matched ``n'`` — the
        passage fell to the broad class through « pas » alone."""
        assert replay.fact_kind(False, "la défaite n'est définitive") == "A"
        assert replay.fact_kind(False, "la défaite n’est définitive") == "A"
        assert replay.fact_kind(False, "l'on ne sait rien") == "A"

    @pytest.mark.parametrize(
        "source",
        [
            "The mayor says the bridge was not repaired.",
            "The mayor says the bridge wasn't repaired.",
            "The mayor says the bridge wasn’t repaired.",
            "The mayor says the bridge cannot be repaired.",
            "No crew repaired the bridge.",
            "The bridge was never repaired.",
            "None of the crews repaired the bridge.",
            "Neither crew repaired the bridge.",
            "Nobody repaired the bridge.",
            "Nothing was repaired.",
            "The mayors deny the repair.",
            "The mayor denies the repair.",
            "The mayor denied the repair.",
            "The mayor keeps denying the repair.",
            "The mayor issued a denial of the repair.",
            "The mayor issued two denials of the repair.",
        ],
    )
    def test_an_english_negation_or_denial_is_a_strict_negation(
        self, source: str
    ) -> None:
        """#4150 — born red on the French-only screen, which flagged none of
        the seven inversions read by hand on c28."""
        assert replay.fact_kind(False, source) == "A"
        assert replay.fact_kind(True, source) == "agree"  # a negated fact agrees

    @pytest.mark.parametrize(
        "source",
        [
            "The mayor says the bridge was repaired.",
            "Noah noticed the knotted nets north of the bridge.",
            "Denver crews repaired the bridge at noon.",
        ],
    )
    def test_a_plain_english_sentence_is_not_flagged(self, source: str) -> None:
        assert replay.fact_kind(False, source) == "agree"

    def test_the_census_flags_an_english_source(self) -> None:
        counts, _ = replay.fact_census(
            _state(
                program="definitive(a).",
                sources=[["arg1"]],
                text="The speaker says the defeat is not final.",
            )
        )
        assert counts["A"] == 1 and counts["agree"] == 0


class TestExitCodesAndTheOutput:
    def test_empty_directory_is_no_measure(self, tmp_path: Path) -> None:
        empty = tmp_path / "empty"
        empty.mkdir()
        assert replay.main([str(empty)]) == 2

    def test_a_directory_that_does_not_exist(self, tmp_path: Path) -> None:
        assert replay.main([str(tmp_path / "nowhere")]) == 2

    def test_a_hand_written_state_replays(self, tmp_path: Path, capsys: Any) -> None:
        directory = _dir(tmp_path, "cycle", _state(text=_NEGATED, native=[]))
        (directory / "state_full_01.json").write_text(
            json.dumps(_state()), encoding="utf-8"
        )
        assert replay.main([str(directory)]) == 3  # s0's leaves disagree
        out = capsys.readouterr().out
        assert "model calls: 0" in out
        assert "s0: decided=2 strict=1 strict_yes_no=1" in out
        assert "TOTAL verdicts: decided=4 strict=2 strict_yes_no=2" in out
        assert "TOTAL census: facts=2 A=1 A_broad=0 B=0 unsourced=0 agree=1" in out
        assert "CONTROL FAILED on 1 document(s)" in out

    def test_the_argument_text_never_reaches_stdout(
        self, tmp_path: Path, capsys: Any
    ) -> None:
        directory = _dir(tmp_path, "cycle", _state(text=_NEGATED))
        assert replay.main([str(directory)]) == 0
        out = capsys.readouterr().out
        assert _NEGATED not in out
        assert "definitive" not in out  # not even the opaque atom

    def test_the_sheet_is_written_outside_the_repository(
        self, tmp_path: Path, capsys: Any
    ) -> None:
        directory = _dir(tmp_path, "cycle", _state(text=_NEGATED))
        sheet = tmp_path / "out" / "sheet.txt"
        assert replay.main([str(directory), "--sheet", str(sheet)]) == 0
        assert "sheet written" in capsys.readouterr().out
        rows = sheet.read_text(encoding="utf-8").splitlines()
        assert [row.split(" ", 1)[0] for row in rows] == [
            "s0"
        ]  # the fact, not the rule
        assert _NEGATED in rows[0]

    def test_the_sheet_is_refused_where_git_would_track_it(
        self, tmp_path: Path, capsys: Any
    ) -> None:
        directory = _dir(tmp_path, "cycle", _state(text=_NEGATED))
        refused = REPO_ROOT / "docs" / "sheet_3913_must_not_exist.txt"
        assert not refused.exists()
        assert replay.main([str(directory), "--sheet", str(refused)]) == 0
        assert "sheet refused" in capsys.readouterr().out
        assert not refused.exists()


class TestTheInertControl:
    def test_the_filter_decides_nothing_without_a_program(self) -> None:
        assert replay.filter_is_inert_without_program() is True


def _document_lines(out: str) -> List[str]:
    """The labels of the per-document lines, in the order they were printed."""
    return re.findall(r"^(?:d|s)\d+: ", out, re.MULTILINE)


class TestTheLabels:
    """#3910: a ``d<N>`` is a panel position. By file order the same letter
    would name another document — the two orders differ on the panel."""

    def test_the_labels_follow_the_panel_position(
        self, tmp_path: Path, capsys: Any
    ) -> None:
        no_program = _state(program="", sources=[])  # strict=0 tells it apart
        directory = _dir(tmp_path, "cycle", _state(), no_program)
        panel = tmp_path / "panel.txt"
        panel.write_text("01\n00\n", encoding="utf-8")
        assert replay.main([str(directory), "--panel-file", str(panel)]) == 0
        out = capsys.readouterr().out
        assert "labels: d<N> = position in the panel file" in out
        assert "d0: decided=2 strict=0 " in out  # file 01, first in the panel
        assert "d1: decided=2 strict=1 " in out
        assert _document_lines(out) == ["d0: ", "d1: "]  # the panel's order

    def test_without_a_panel_the_labels_say_they_are_file_order(
        self, tmp_path: Path, capsys: Any
    ) -> None:
        no_program = _state(program="", sources=[])
        directory = _dir(tmp_path, "cycle", _state(), no_program)
        assert replay.main([str(directory)]) == 0
        out = capsys.readouterr().out
        assert (
            "labels: s<N> = state-file order — not a panel position (no panel "
            "file was read: none given, none recorded for these states, or the "
            "recorded one is absent)"
        ) in out
        assert "s0: decided=2 strict=1 " in out
        assert "s1: decided=2 strict=0 " in out
        assert _document_lines(out) == ["s0: ", "s1: "]

    def test_a_document_the_panel_does_not_list_keeps_the_file_order_label(
        self, tmp_path: Path, capsys: Any
    ) -> None:
        """An instrument never invents a position for a document."""
        directory = _dir(tmp_path, "cycle", _state(), _state())
        panel = tmp_path / "panel.txt"
        panel.write_text("01\n", encoding="utf-8")
        assert replay.main([str(directory), "--panel-file", str(panel)]) == 0
        out = capsys.readouterr().out
        assert _document_lines(out) == ["d0: ", "s0: "]
        assert "state files loaded=2" in out  # the unlisted one is still read

    def test_a_refused_panel_file_is_no_measure(
        self, tmp_path: Path, capsys: Any
    ) -> None:
        directory = _dir(tmp_path, "cycle", _state())
        assert replay.main([str(directory), "--panel-file", str(tmp_path / "no")]) == 2
        out = capsys.readouterr().out
        assert "panel file refused: " in out
        assert _document_lines(out) == []

    def test_several_directories_are_told_apart(
        self, tmp_path: Path, capsys: Any
    ) -> None:
        """Each directory is labelled on its own: the same ``s0`` names one
        state per directory, so a line names the directory the lines belong to."""
        first = _dir(tmp_path, "c1", _state())
        second = _dir(tmp_path, "c2", _state())
        assert replay.main([str(first), str(second)]) == 0
        out = capsys.readouterr().out
        assert f"== {first}" in out and f"== {second}" in out
        assert _document_lines(out) == ["s0: ", "s0: "]
        assert "state files loaded=2" in out

    def test_an_unreadable_state_is_named_and_skipped(
        self, tmp_path: Path, capsys: Any
    ) -> None:
        directory = _dir(tmp_path, "cycle", _state())
        (directory / "state_full_01.json").write_text("{", encoding="utf-8")
        assert replay.main([str(directory)]) == 0
        out = capsys.readouterr().out
        assert "unreadable state state_full_01.json: JSONDecodeError" in out
        assert _document_lines(out) == ["s0: "]
        assert "state files loaded=1" in out

    def test_the_cycle_panel_is_taken_without_the_option(
        self, tmp_path: Path, capsys: Any
    ) -> None:
        """#3910: a cycle records the panel it ran with; the instrument reads
        it, so its lines follow the order of the cycle's own verdict tables."""
        no_program = _state(program="", sources=[])
        directory = _dir(tmp_path, "cycle", _state(), no_program)
        panel = tmp_path / "panel.txt"
        panel.write_text("01\n00\n", encoding="utf-8")
        (directory.parent / "cycle.json").write_text(
            json.dumps({"panel_file": str(panel)}), encoding="utf-8"
        )
        assert replay.main([str(directory)]) == 0
        out = capsys.readouterr().out
        assert "labels: d<N> = position in the panel file" in out
        assert "panel.txt" in out.split("labels: ", 1)[1].splitlines()[0]
        assert _document_lines(out) == ["d0: ", "d1: "]

    def test_the_same_document_in_two_directories_is_d0_in_each(
        self, tmp_path: Path, capsys: Any
    ) -> None:
        """Each directory is labelled on its own: the document holds the same
        panel position in both readings, and the ``== <path>`` line says which
        reading a line belongs to."""
        first = _dir(tmp_path, "c1", _state())
        second = _dir(tmp_path, "c2", _state())
        panel = tmp_path / "panel.txt"
        panel.write_text("00\n", encoding="utf-8")
        assert replay.main([str(first), str(second), "--panel-file", str(panel)]) == 0
        out = capsys.readouterr().out
        assert f"== {first}" in out and f"== {second}" in out
        assert _document_lines(out) == ["d0: ", "d0: "]
        assert "state files loaded=2" in out
