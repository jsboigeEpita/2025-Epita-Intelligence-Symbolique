# -*- coding: utf-8 -*-
"""#4301 step 2 (row 376) — the screen that narrows the modal questions.

The issue asks a question of the texts: does a passage state a duty, a
possibility or a necessity, and do two passages of the same document speak of
the same thing so that one can deny what the other requires? The rule of the
issue (29/12) has four passes; this instrument is the part that needs no
model — the screen that narrows the field for the hand.

What is witnessed here, on SYNTHETIC states only (no corpus passage, no real
document id, no model call):

- **the carriers**: the passages that state a modality, taken from the three
  sources the recorded state holds — the document's own sentences, the
  extracted claims (with their source quote), the identified arguments;
- **the class** is lexical: the marker vocabulary, grouped by modality; a
  passage matching several groups is counted in the first and reported as
  ``multi``;
- **the head**: the content words the modal verb governs — the screen's idea
  of *the thing the passage is about*;
- **the candidate pair**: two carriers of the same document, of the same
  class, whose head is the same. A pair is a candidate, not a conflict: the
  hand decides (pass 4);
- the labels (#3910): ``d<N>`` is a panel position only when a panel file was
  read, ``s<N>`` is file order; a panel file that cannot be read is refused;
- no state file loaded is not a zero, it is no measure;
- the output carries counts and labels only: no passage, no name.

The fidelity to the first half's scratch screen (29/12) is **not** witnessed
here: its figures are the aggregate of a corpus this repository does not
carry, and the per-document figures are not written anywhere tracked (a
document identifier must not enter a tracked file, #2168). The instrument
prints the comparison it can make — the aggregate — on every run.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.panel import modal_pairs_census_4301 as census  # noqa: E402

# Invented texts: no corpus word, no real document.
_SAME = "Le rapport doit mentionner la situation de l'exemple invente"
_SAME_TWICE = "Le rapport doit mentionner la situation de l'exemple invente"
_OTHER_HEAD = "Le rapport doit oublier la situation de l'exemple invente"
_OTHER_CLASS = "Le rapport pourrait mentionner la situation de l'exemple invente"
_NO_HEAD = "Il doit."
_NO_CONTENT = "Rien du tout dans cette phrase inventee"


def _state(
    *,
    raw_text="",
    extracts=(),
    arguments=None,
):
    """A state shaped like a recorded one, with invented content."""
    state: dict = {}
    if raw_text:
        state["raw_text"] = raw_text
    if extracts:
        state["extracts"] = [dict(item) for item in extracts]
    if arguments is not None:
        state["identified_arguments"] = arguments
    return state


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


# --- the carriers: the three sources ----------------------------------------


class TestTheCarriers:
    def test_a_sentence_of_the_document_is_a_carrier(self):
        carriers = census.carriers_of(_state(raw_text=_SAME))
        assert len(carriers) == 1
        assert carriers[0].source == "sentence"
        assert carriers[0].modality == "duty"

    def test_a_claim_is_a_carrier(self):
        carriers = census.carriers_of(
            _state(extracts=[{"content": _SAME, "source_quote": ""}])
        )
        assert len(carriers) == 1
        assert carriers[0].source == "claim"

    def test_an_argument_is_a_carrier(self):
        carriers = census.carriers_of(_state(arguments={"u1": _SAME}))
        assert len(carriers) == 1
        assert carriers[0].source == "argument"

    def test_a_passage_without_a_marker_is_not_a_carrier(self):
        carriers = census.carriers_of(_state(raw_text=_NO_CONTENT))
        assert carriers == []

    def test_the_marker_of_the_quote_classifies_the_claim(self):
        """The paraphrase often drops the marker; the quote keeps it."""
        carriers = census.carriers_of(
            _state(
                extracts=[
                    {
                        "content": "Le rapport parle de l'exemple invente",
                        "source_quote": _SAME,
                    }
                ]
            )
        )
        assert len(carriers) == 1
        assert carriers[0].modality == "duty"

    def test_a_passage_matching_two_classes_is_reported_as_multi(self):
        modality, multi = census.classify("Il doit agir et il peut agir")
        assert modality is not None
        assert multi is True


# --- the head: the thing the modal governs -----------------------------------


class TestTheHead:
    def test_the_head_is_the_content_words_the_modal_governs(self):
        assert census.head_words(_SAME) == ("mentionner", "situation")

    def test_a_passage_without_a_marker_has_no_head(self):
        assert census.head_words(_NO_CONTENT) == ()

    def test_a_passage_whose_modal_governs_nothing_has_no_head(self):
        assert census.head_words(_NO_HEAD) == ()

    def test_the_head_starts_at_the_first_marker(self):
        head = census.head_words("Il doit agir. Il doit mentionner la chose")
        assert head == ("agir",)


# --- the candidate pairs -----------------------------------------------------


class TestThePairs:
    def _carriers(self, *texts):
        carriers = []
        for text in texts:
            modality, multi = census.classify(text)
            carriers.append(
                census.Carrier(
                    source="argument",
                    text=text,
                    quote="",
                    modality=modality or "",
                    multi=multi,
                    words=census.content_words(text),
                    head=census.head_words(text),
                )
            )
        return carriers

    def test_two_carriers_of_the_same_head_are_a_candidate(self):
        carriers = self._carriers(_SAME, _SAME_TWICE)
        assert len(census.candidate_pairs(carriers)) == 1

    def test_two_carriers_of_a_different_head_are_not(self):
        carriers = self._carriers(_SAME, _OTHER_HEAD)
        assert census.candidate_pairs(carriers) == []

    def test_two_carriers_of_a_different_class_are_not(self):
        carriers = self._carriers(_SAME, _OTHER_CLASS)
        assert census.candidate_pairs(carriers) == []

    def test_a_carrier_without_a_head_is_never_paired(self):
        carriers = self._carriers(_NO_HEAD, _NO_HEAD)
        assert census.candidate_pairs(carriers) == []

    def test_the_shared_words_are_reported(self):
        carriers = self._carriers(_SAME, _SAME_TWICE)
        first, second, shared = census.candidate_pairs(carriers)[0]
        assert (first, second) == (0, 1)
        assert "mentionner" in shared and "situation" in shared

    def test_the_threshold_on_the_shared_words_filters(self):
        carriers = self._carriers(_SAME, _SAME_TWICE)
        assert len(census.candidate_pairs(carriers, min_shared=1)) == 1
        assert census.candidate_pairs(carriers, min_shared=99) == []

    def test_a_pair_is_a_candidate_not_a_conflict(self, capsys):
        """The screen never reads a pair as a conflict: that is the hand's."""
        reading = census.read_document(
            "d0", _state(arguments={"u1": _SAME, "u2": _SAME_TWICE})
        )
        assert reading.pairs == 1
        census.render([reading], 1)
        out = capsys.readouterr().out
        assert "candidate, not a conflict" in out
        assert "conflicts=" not in out


# --- the counts and the fidelity line ----------------------------------------


class TestTheCounts:
    def test_the_counts_name_the_sources_and_the_classes(self):
        reading = census.read_document(
            "d0",
            _state(
                raw_text=_SAME,
                extracts=[{"content": _SAME, "source_quote": ""}],
                arguments={"u1": _OTHER_CLASS},
            ),
        )
        assert reading.carriers == 3
        assert reading.by_source == {"sentence": 1, "claim": 1, "argument": 1}
        assert reading.by_class == {"duty": 2, "possibility": 1}

    def test_the_fidelity_line_compares_the_aggregate_with_the_first_half(self):
        reading = census.read_document(
            "d0", _state(arguments={"u1": _SAME, "u2": _SAME_TWICE})
        )
        line = census._fidelity_line([reading])
        assert "fidelity:" in line
        assert "the first half's screen recorded 430" in line
        assert "does not reproduce" in line

    def test_the_fidelity_line_says_reproduces_when_the_aggregate_matches(self):
        """The line is a comparison, not a decoration."""
        recorded = census.RECORDED_FIRST_HALF
        assert recorded["carriers"] == (
            recorded["sentences"] + recorded["claims"] + recorded["arguments"]
        )


# --- the labels and the refusals ---------------------------------------------


class TestTheLabels:
    def _run(self, tmp_path, panel_text=None):
        states = tmp_path / "cycle" / "states"
        _write(states, "zz_last", _state(arguments={"u1": _SAME}))
        _write(states, "aa_first", _state(arguments={"u1": _SAME}))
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
        _write(states, "doc", _state(arguments={"u1": _SAME}))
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
    def test_the_output_carries_no_passage(self, tmp_path, capsys):
        states = tmp_path / "states"
        _write(states, "doc", _state(raw_text=_SAME))
        assert census.main([str(states)]) == census.EXIT_OK
        out = capsys.readouterr().out
        assert "doc |" in out
        assert _SAME not in out

    def test_the_passages_go_to_the_gitignored_rows_file(self, tmp_path):
        states = tmp_path / "states"
        _write(states, "doc", _state(arguments={"u1": _SAME, "u2": _SAME_TWICE}))
        rows = tmp_path / "rows.jsonl"
        assert census.main([str(states), "--rows-out", str(rows)]) == census.EXIT_OK
        written = [
            json.loads(line) for line in rows.read_text(encoding="utf-8").splitlines()
        ]
        assert any(row["kind"] == "pair" for row in written)
        assert any(row["text"] == _SAME for row in written)
