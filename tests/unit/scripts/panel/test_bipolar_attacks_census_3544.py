# -*- coding: utf-8 -*-
"""#3544 — the census of the attacks that reach the bipolar solver.

The solver's answer is never kept (the issue, 29/12): the extensions
``BipolarHandler`` asks Tweety for are returned by the phase and dropped by
the writer. Two ways out were named — a question only the solver can answer,
which needs the frame to receive attacks BETWEEN the document's own
passages, or the call leaves the phase, with the count as the reason. This
instrument is the count.

What is witnessed here, on SYNTHETIC states only (no corpus passage, no real
document id, no model call):

- the JOIN is the production one: an edge whose two endpoints are nodes of
  the frame reaches the solver, and one whose endpoint names no node is
  dropped and counted. This is the positive control — without it, a census
  that always reads zero would look like a measurement;
- the phase's own attack list is built by the production producer, so a
  fallacy detection and a counter-argument each produce one edge, and each
  edge loses its SOURCE (the detection's label, the counter's text: neither
  is a passage of the frame) — that is why the count of attacks reaching
  the solver is zero on the recorded states;
- the FIDELITY control: the run recorded how many endpoints it could not
  resolve. Where the replay drops more than the run did, the document is
  flagged and its line is not read as the run's;
- the labels (#3910): ``d<N>`` is a panel position only when a panel file
  was read, ``s<N>`` is file order; a panel file that cannot be read is
  refused;
- no state file loaded is not a zero, it is no measure;
- the output carries counts and labels only: no passage, no name.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.panel import bipolar_attacks_census_3544 as census  # noqa: E402

# Invented texts: no corpus word, no real document.
_ALPHA = "Premier passage de l'exemple invente"
_BETA = "Second passage de l'exemple invente"
_COUNTER = "Un contre-argument de l'exemple invente"


def _state(
    *,
    labels=(_ALPHA, _BETA),
    fallacies=(),
    counters=(),
    dropped=0,
    recorded_dropped=True,
    dung=None,
    frame=True,
):
    """A state shaped like a recorded one, with invented content."""
    units = [f"u{index + 1}" for index in range(len(labels))]
    pairs = dict(zip(units, labels))
    state = {
        "identified_arguments": pairs,
        "identified_fallacies": {
            f"fallacy_{index + 1}": record for index, record in enumerate(fallacies)
        },
        "counter_arguments": list(counters),
    }
    if frame:
        entry = {
            "arguments": units,
            "argument_labels": pairs,
            "framework_type": "necessity",
        }
        if recorded_dropped:
            entry["dropped_unresolved"] = dropped
        state["bipolar_results"] = [entry]
    if dung is not None:
        per_frame = (dung,) if isinstance(dung, int) else tuple(dung)
        state["dung_frameworks"] = {
            f"dung_{index + 1}": {"attacks_retained": kept}
            for index, kept in enumerate(per_frame)
        }
    return state


def _fallacy(target="arg_2", **extra):
    record = {"type": "Appel a la personne", "target_argument_id": target}
    record.update(extra)
    return record


def _counter(target="u1", text=_ALPHA):
    return {
        "target_arg_id": target,
        "original_argument": text,
        "counter_content": _COUNTER,
    }


def _write(directory, doc, state):
    directory.mkdir(parents=True, exist_ok=True)
    (directory / f"state_full_{doc}.json").write_text(
        json.dumps({"state": state}), encoding="utf-8"
    )


def _labels_of(output):
    """The labels the census printed, in the order it printed them.

    Read from the LINES: the header carries a git sha, and a sha ends with
    the letters of a label often enough to be read as one.
    """
    labels = []
    for line in output.splitlines():
        head = line.split(" |")[0]
        if re.fullmatch(r"[ds]\d+", head):
            labels.append(head)
    return labels


# --- the join: the positive control of a count that reads zero ---------------


class TestTheJoin:
    def test_an_edge_between_two_nodes_of_the_frame_reaches_the_solver(self):
        reaching, dropped = census.count_reaching(
            {_ALPHA: "u1", _BETA: "u2"}, [[_ALPHA, _BETA]]
        )
        assert reaching == 1
        assert dropped == 0

    def test_an_edge_whose_source_names_no_node_is_dropped_and_counted(self):
        reaching, dropped = census.count_reaching(
            {_ALPHA: "u1", _BETA: "u2"}, [["fallacy_0_type", _BETA]]
        )
        assert reaching == 0
        assert dropped == 1

    def test_an_edge_whose_target_names_no_node_is_dropped_and_counted(self):
        reaching, dropped = census.count_reaching(
            {_ALPHA: "u1"}, [[_ALPHA, "un passage qui n'est pas du document"]]
        )
        assert reaching == 0
        assert dropped == 1

    def test_the_join_is_the_production_one(self):
        """The census must not carry a private rule for what joins a frame."""
        from argumentation_analysis.orchestration.invoke_callables import (
            _edges_labels_to_ids,
        )

        edges = [[_ALPHA, _BETA], ["fallacy_0_type", _BETA]]
        node_by_label = {_ALPHA: "u1", _BETA: "u2"}
        production = _edges_labels_to_ids(dict(node_by_label), edges)
        assert census.count_reaching(node_by_label, edges) == (
            len(production[0]),
            production[1],
        )


# --- the replay: the phase's own attack list --------------------------------


class TestTheReplay:
    def test_a_fallacy_detection_builds_one_edge(self):
        reading = census.read_document("d0", _state(fallacies=[_fallacy()], dropped=1))
        assert reading.frame == 2
        assert reading.attacks_built == 1

    def test_a_counter_argument_builds_one_edge(self):
        reading = census.read_document("d0", _state(counters=[_counter()], dropped=1))
        assert reading.attacks_built == 1

    def test_the_source_of_an_edge_is_never_a_passage_of_the_frame(self):
        """The measured reason: the attack is dropped at its source."""
        reading = census.read_document(
            "d0",
            _state(fallacies=[_fallacy()], counters=[_counter()], dropped=2),
        )
        assert reading.attacks_built == 2
        assert reading.attacks_reaching == 0
        assert reading.endpoints_dropped == 2

    def test_a_detection_without_a_target_builds_no_edge(self):
        reading = census.read_document(
            "d0", _state(fallacies=[_fallacy(target="")], dropped=0)
        )
        assert reading.attacks_built == 0
        assert reading.attacks_reaching == 0

    def test_a_state_without_a_bipolar_entry_has_no_frame(self):
        reading = census.read_document("d0", _state(frame=False))
        assert reading.frame is None
        assert reading.has_frame is False
        assert "no bipolar frame" in census.line(reading)

    def test_the_dung_column_names_what_the_sibling_family_retained(self):
        reading = census.read_document("d0", _state(dung=3))
        assert reading.dung_retained == 3

    def test_the_dung_column_sums_the_document_s_frames(self):
        """A document holds several Dung frames: the column is per document."""
        reading = census.read_document("d0", _state(dung=(3, 5, 0)))
        assert reading.dung_retained == 8

    def test_no_dung_frame_at_all_is_no_record_not_a_zero(self):
        reading = census.read_document("d0", _state())
        assert reading.dung_retained is None
        assert "dung retained=none recorded" in census.line(reading)


# --- the fidelity control ----------------------------------------------------


class TestTheFidelity:
    def test_a_replay_inside_the_record_is_ok(self):
        assert census.fidelity_of(2, 2) == census.FIDELITY_OK
        assert census.fidelity_of(1, 2) == census.FIDELITY_OK

    def test_a_replay_above_the_record_is_flagged(self):
        assert census.fidelity_of(3, 2) == census.FIDELITY_REPLAY_ABOVE_RECORD

    def test_a_state_that_recorded_no_figure_is_named(self):
        assert census.fidelity_of(3, None) == census.FIDELITY_NO_RECORD

    def test_the_flagged_document_is_not_read_as_the_run_s(self):
        reading = census.read_document("d0", _state(fallacies=[_fallacy()], dropped=0))
        assert reading.fidelity == census.FIDELITY_REPLAY_ABOVE_RECORD


# --- the labels and the refusals ---------------------------------------------


class TestTheLabels:
    def _run(self, tmp_path, panel_text=None):
        states = tmp_path / "cycle" / "states"
        _write(states, "zz_last", _state())
        _write(states, "aa_first", _state())
        argv = [str(states)]
        if panel_text is not None:
            panel = tmp_path / "panel.txt"
            panel.write_text(panel_text, encoding="utf-8")
            argv += ["--panel-file", str(panel)]
        return census.main(argv)

    def test_without_a_panel_the_labels_are_not_panel_positions(self, tmp_path, capsys):
        assert self._run(tmp_path) == census.EXIT_OK
        labels = _labels_of(capsys.readouterr().out)
        assert "s0" in labels and "s1" in labels
        assert "d0" not in labels

    def test_with_a_panel_the_label_is_the_panel_position(self, tmp_path, capsys):
        assert self._run(tmp_path, "aa_first\nzz_last\n") == census.EXIT_OK
        labels = _labels_of(capsys.readouterr().out)
        assert "d0" in labels and "d1" in labels
        assert labels.index("d0") < labels.index("d1")

    def test_a_panel_file_that_cannot_be_read_is_refused(self, tmp_path, capsys):
        states = tmp_path / "states"
        _write(states, "doc", _state())
        code = census.main([str(states), "--panel-file", str(tmp_path / "nope.txt")])
        assert code == census.EXIT_NO_STATES
        out = capsys.readouterr().out
        assert "panel file refused" in out
        assert "doc |" not in out

    def test_no_state_loaded_is_not_a_zero(self, tmp_path, capsys):
        empty = tmp_path / "empty"
        empty.mkdir()
        assert census.main([str(empty)]) == census.EXIT_NO_STATES
        assert "not a zero" in capsys.readouterr().out

    def test_a_directory_that_is_not_one_is_refused(self, tmp_path, capsys):
        assert census.main([str(tmp_path / "nope")]) == census.EXIT_NO_STATES
        assert "not a directory" in capsys.readouterr().out


# --- the output ---------------------------------------------------------------


class TestPrivacy:
    def test_the_output_carries_no_passage(self, capsys):
        reading = census.read_document(
            "d0",
            _state(fallacies=[_fallacy()], counters=[_counter()], dropped=2),
        )
        census.render([reading], threshold=3)
        out = capsys.readouterr().out
        assert "d0" in out
        assert _ALPHA not in out
        assert _BETA not in out
        assert _COUNTER not in out

    def test_the_totals_name_the_documents_on_each_side(self, capsys):
        one = census.read_document("d0", _state(fallacies=[_fallacy()], dropped=1))
        two = census.read_document("d1", _state())
        census.render([one, two], threshold=3)
        out = capsys.readouterr().out
        assert "documents=2" in out
        assert "attacks_reaching=0" in out
        assert "0 of 2" in out
        assert "the bar of 3" in out
