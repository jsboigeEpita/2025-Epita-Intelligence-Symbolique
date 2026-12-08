"""#3910 — « d<N> » is a panel position, and only one module may give it.

Two conventions both wrote « d<N> » on the tracker: the verdict tables number
documents by their line in ``panel_v1/panel.txt``, and the free instruments
numbered them by sorted state-file name. The two orders differ on the current
panel, so one label named two documents — a reader joining two threads joined
two different documents, and the tracker gave no way to tell.

What this file measures:

* the father (:func:`_common.doc_labels`): ``d<N>``
  only from a panel position, ``s<N>`` from file order, a document the panel
  does not list keeps the ``s<N>`` form;
* the cycle's own panel is the default when the states directory belongs to a
  cycle (``cycle.json`` records ``panel_file``), an explicit file wins, and
  the note says which order the labels follow and which panel it came from;
* every instrument of the issue prints the **panel** label on a cycle whose
  sorted order and panel order disagree — through the father, with the panel
  given and with the cycle's own;
* a panel file that cannot be read is no measure: the instrument names it,
  prints no document line and exits ``2`` — never a traceback, never file
  order under a panel that was asked for;
* the census: the modules that build a positional ``d<N>`` label of their own
  are exactly the ones the test exempts, each with its reason — a ninth
  instrument that enumerates on its own reddens;
* a planted module proves the census sees a new emitter (the control).

Everything here is synthetic: invented ids, invented text, no corpus, no
call.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

import pytest

from scripts.panel import _common
from scripts.panel import act3_delp_coverage_replay
from scripts.panel import act3_rerender_tag
from scripts.panel import act3_uncounted_findings_census
from scripts.panel import act3_uncounted_section_replay
from scripts.panel import cross_passage_candidates_3488
from scripts.panel import delp_derivation_census
from scripts.panel import delp_strict_verdicts_replay
from scripts.panel import document_statement_geometry
from scripts.panel import formal_lens_priority_replay
from scripts.panel import lens_convergence_replay
from scripts.panel import strategist_naming_replay
from tests.unit.scripts.panel.test_document_statement_geometry_3875 import (
    _STATE_IDENTITY,
)
from tests.unit.scripts.panel.test_strategist_naming_replay_3556 import (
    NAME_REWORDED,
    TEXT_REWORDED,
    TEXT_SPACED,
    _write_state,
)

#: A synthetic state with one positioned unit and its identity pair — the
#: shape the geography census counts per document. Invented text, no corpus.
STATE: Dict[str, Any] = _STATE_IDENTITY


def _cycle(
    root: Path, tag: str = "c9", docs: Tuple[str, ...] = ("doc_a", "doc_b")
) -> Path:
    """A cycle directory whose states are ``doc_b`` then ``doc_a`` by name."""
    states = root / "panel_cycles" / tag / "states"
    states.mkdir(parents=True, exist_ok=True)
    for doc in docs:
        (states / f"state_full_{doc}.json").write_text(
            json.dumps(STATE), encoding="utf-8"
        )
    return states


def _panel(states: Path, order: str = "doc_b\ndoc_a\n") -> Path:
    panel = states.parent / "panel.txt"
    panel.write_text(order, encoding="utf-8")
    return panel


def _record(states: Path, panel: Path) -> None:
    """The cycle records the panel it ran with."""
    (states.parent / "cycle.json").write_text(
        json.dumps({"panel_file": str(panel)}), encoding="utf-8"
    )


# ---------------------------------------------------------------------------
# The father
# ---------------------------------------------------------------------------


class TestOnlyTheFatherWritesAPanelLabel:
    def test_the_panel_position_is_the_label_when_a_panel_is_known(self) -> None:
        labels = _common.doc_labels(["doc_a", "doc_b"], ["doc_b", "doc_a"])

        assert labels == {"doc_b": "d0", "doc_a": "d1"}

    def test_without_a_panel_the_label_says_it_is_file_order(self) -> None:
        labels = _common.doc_labels(["doc_a", "doc_b"], None)

        assert labels == {"doc_a": "s0", "doc_b": "s1"}

    def test_a_document_the_panel_does_not_list_keeps_the_file_order_form(
        self,
    ) -> None:
        labels = _common.doc_labels(["doc_a", "doc_b", "doc_c"], ["doc_c"])

        assert labels["doc_c"] == "d0"
        assert labels["doc_a"] == "s0"
        assert labels["doc_b"] == "s1"

    def test_a_document_read_twice_cannot_hold_one_position_twice(self) -> None:
        """Two directories may hold the same document. The panel gives it one
        position; the second reading is ``s<N>`` numbered after every first
        reading — a form no reader takes for a panel position."""
        labels = _common.labelled(
            [("doc_a", 1), ("doc_a", 2), ("doc_b", 3)], ["doc_a", "doc_b"]
        )

        assert [label for label, _doc, _payload in labels] == ["d0", "s2", "d1"]

    def test_two_lines_of_one_list_never_hold_the_same_label(self) -> None:
        """The second reading of a document is numbered after every first
        reading. By its index in the sequence it would have been ``s1`` here —
        the label of ``doc_b``: one label, two documents, the very confusion
        #3910 closes, when two directories overlap in part."""
        labels = _common.labelled(
            [("doc_a", 1), ("doc_a", 2), ("doc_b", 3), ("doc_c", 4)], None
        )
        printed = [label for label, _doc, _payload in labels]

        assert printed == ["s0", "s3", "s1", "s2"]
        assert len(set(printed)) == len(printed)


class TestTheCyclePanelIsTheDefault:
    def test_a_states_directory_of_a_cycle_carries_its_panel(
        self, tmp_path: Path
    ) -> None:
        states = _cycle(tmp_path)
        panel = _panel(states)
        (states.parent / "cycle.json").write_text(
            json.dumps({"panel_file": str(panel)}), encoding="utf-8"
        )

        found, path = _common.resolve_panel(states, None)

        assert found == ["doc_b", "doc_a"]
        assert path == panel

    def test_a_checkout_relative_record_is_resolved_against_the_repo(
        self, tmp_path: Path
    ) -> None:
        states = _cycle(tmp_path)
        (states.parent / "cycle.json").write_text(
            json.dumps(
                {"panel_file": "argumentation_analysis/evaluation/results/p.txt"}
            ),
            encoding="utf-8",
        )

        path = _common.cycle_panel_file(states)

        assert (
            path
            == _common.REPO_ROOT / "argumentation_analysis/evaluation/results/p.txt"
        )

    def test_an_explicit_file_wins_over_the_cycle_record(self, tmp_path: Path) -> None:
        states = _cycle(tmp_path)
        explicit = tmp_path / "explicit.txt"
        explicit.write_text("doc_a\ndoc_b\n", encoding="utf-8")
        (states.parent / "panel.txt").write_text("doc_b\ndoc_a\n", encoding="utf-8")
        (states.parent / "cycle.json").write_text(
            json.dumps({"panel_file": str(states.parent / "panel.txt")}),
            encoding="utf-8",
        )

        found, path = _common.resolve_panel(states, explicit)

        assert found == ["doc_a", "doc_b"]
        assert path == explicit

    def test_a_directory_outside_a_cycle_has_no_default(self, tmp_path: Path) -> None:
        states = _cycle(tmp_path)
        assert _common.resolve_panel(states, None) == (None, None)

    def test_the_note_says_which_order_the_labels_follow(self, tmp_path: Path) -> None:
        note = _common.labels_note(tmp_path / "panel.txt")
        assert note.startswith("labels: d<N> = position in the panel file")
        assert "panel.txt" in note, "the panel the positions come from is not named"
        assert "is s<N>" in note, "the note does not say which documents are s<N>"
        note = _common.labels_note(None)
        assert note.startswith("labels: s<N> = state-file order")
        assert "not a panel position" in note

    def test_a_panel_file_inside_the_checkout_is_named_relative_to_it(
        self, tmp_path: Path
    ) -> None:
        """A report is quoted on an indexed surface: it carries no seat path."""
        inside = _common.REPO_ROOT / "argumentation_analysis" / "evaluation" / "results"

        note = _common.labels_note(inside / "panel_cycles" / "p.txt")

        assert "(argumentation_analysis/evaluation/results/panel_cycles/p.txt)" in note

    def test_a_recorded_panel_that_cannot_be_read_is_refused(
        self, tmp_path: Path
    ) -> None:
        """A cycle recorded a panel and the panel holds no id: file-order labels
        would put the lines under an order nobody asked for."""
        states = _cycle(tmp_path)
        _record(states, _panel(states, order="\n"))

        with pytest.raises(ValueError):
            _common.resolve_panel(states, None)

    def test_a_recorded_panel_the_seat_does_not_hold_is_no_panel(
        self, tmp_path: Path
    ) -> None:
        states = _cycle(tmp_path)
        (states.parent / "cycle.json").write_text(
            json.dumps({"panel_file": str(tmp_path / "elsewhere.txt")}),
            encoding="utf-8",
        )

        assert _common.resolve_panel(states, None) == (None, None)
        assert "the recorded one is absent" in _common.labels_note(None)


# ---------------------------------------------------------------------------
# Every instrument prints the panel label
# ---------------------------------------------------------------------------


def _delp_coverage(states: Path, *extra: str) -> int:
    return act3_delp_coverage_replay.main([str(states), *extra])


def _delp_census(states: Path, *extra: str) -> int:
    return delp_derivation_census.main([str(states), *extra])


def _delp_strict(states: Path, *extra: str) -> int:
    return delp_strict_verdicts_replay.main([str(states), *extra])


def _cross_passage(states: Path, *extra: str) -> int:
    return cross_passage_candidates_3488.main([str(states), *extra])


def _geometry(states: Path, *extra: str) -> int:
    return document_statement_geometry.main([str(states), *extra])


def _findings(states: Path, *extra: str) -> int:
    return act3_uncounted_findings_census.main([str(states), *extra])


def _section(states: Path, *extra: str) -> int:
    return act3_uncounted_section_replay.main([str(states), *extra])


def _lenses(states: Path, *extra: str) -> int:
    return lens_convergence_replay.main([str(states), *extra])


def _naming(states: Path, *extra: str) -> int:
    return strategist_naming_replay.main([str(states), *extra])


def _as_the_census_reads_them(states: Path) -> None:
    """The cycle's states as the census writes them — nothing to add."""


def _with_a_player_to_name(states: Path) -> None:
    """The name replay prints a document only where a player gains a name:
    one player per document, unnamed in the record and named by the
    checked-out code. The sentences are its own suite's, invented."""
    _write_state(states, "doc_a", TEXT_SPACED, [{"name": "comité des usagers"}])
    _write_state(states, "doc_b", TEXT_REWORDED, [{"name": NAME_REWORDED}])


#: Each instrument's ``main`` through its command line, and how the cycle's
#: two states are written for it.
INSTRUMENTS: List[Tuple[Callable[..., int], Callable[[Path], None]]] = [
    (_delp_coverage, _as_the_census_reads_them),
    (_delp_census, _as_the_census_reads_them),
    (_delp_strict, _as_the_census_reads_them),
    (_cross_passage, _as_the_census_reads_them),
    (_geometry, _as_the_census_reads_them),
    (_findings, _as_the_census_reads_them),
    (_section, _as_the_census_reads_them),
    (_lenses, _as_the_census_reads_them),
    (_naming, _with_a_player_to_name),
]

#: The instruments that read every directory into ONE list.
MERGING: List[Callable[..., int]] = [
    _delp_coverage,
    _delp_census,
    _cross_passage,
    _findings,
]

_NAMED = "labels: d<N> = position in the panel file ("

#: A document label: opening a line (``d3: …``, ``s0=2``, ``d1 | …``), or a
#: count of the geometry census, which prints them inside a line
#: (``(only themselves: 0) d0=1, d1=1``). Both are a label, and the reader
#: must see both — a census that reads only the line openings would miss the
#: one instrument that names its documents inside a measure.
_OPENING_LABEL = re.compile(r"(?<![\w.])([ds]\d+)(?=[\s:=|,]|$)")

#: The path the labels line names, in parentheses.
_NAMED_PANEL = re.compile(r"position in the panel file \(([^)]*)\)")


def _panel_is_named(out: str) -> bool:
    """The labels line names the panel file this test wrote."""
    found = _NAMED_PANEL.search(out)
    return bool(found) and found.group(1).replace("\\", "/").endswith("/panel.txt")


def _labels_of(out: str) -> List[str]:
    """Every label printed, in reading order — at a line's opening or in one."""
    labels: List[str] = []
    for line in out.splitlines():
        labels.extend(_OPENING_LABEL.findall(line))
    return labels


@pytest.mark.parametrize(
    "instrument, write", INSTRUMENTS, ids=lambda item: getattr(item, "__name__", "")
)
def test_the_instrument_prints_the_panel_label(
    instrument: Callable[..., int],
    write: Callable[[Path], None],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """``doc_b`` sorts after ``doc_a`` and comes first on the panel. A label
    by file order would print ``s0`` for ``doc_a``; the panel's is ``d0``."""
    states = _cycle(tmp_path)
    write(states)
    panel = _panel(states)

    instrument(states, "--panel-file", str(panel))
    out = capsys.readouterr().out

    assert _NAMED in out and _panel_is_named(out), out
    assert "doc_a" not in out and "doc_b" not in out, "an id leaked to the print"
    labels = _labels_of(out)
    assert "d0" in labels and "d1" in labels, out
    assert not [
        label for label in labels if label.startswith("s")
    ], "a label fell back to file order although a panel was given"


@pytest.mark.parametrize(
    "instrument, write", INSTRUMENTS, ids=lambda item: getattr(item, "__name__", "")
)
def test_the_instrument_takes_the_cycle_panel_by_default(
    instrument: Callable[..., int],
    write: Callable[[Path], None],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """#3910 names it: the cycle's verdict tables are written in the order of
    the panel it ran with, so an instrument pointed at a cycle's states prints
    the same labels without ``--panel-file``."""
    states = _cycle(tmp_path)
    write(states)
    _record(states, _panel(states))

    instrument(states)
    out = capsys.readouterr().out

    assert _NAMED in out and _panel_is_named(out), out
    labels = _labels_of(out)
    assert "d0" in labels and "d1" in labels, out
    assert not [label for label in labels if label.startswith("s")], out


#: A panel file the parser refuses: one that is not there, and ones that hold
#: no id.
REFUSED: List[Optional[str]] = [None, "", "# a comment and nothing else\n"]


@pytest.mark.parametrize("content", REFUSED, ids=["missing", "empty", "comment only"])
@pytest.mark.parametrize(
    "instrument, write", INSTRUMENTS, ids=lambda item: getattr(item, "__name__", "")
)
def test_a_refused_panel_file_is_no_measure(
    instrument: Callable[..., int],
    write: Callable[[Path], None],
    content: Optional[str],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A panel was asked for and cannot be read. Printing file-order labels
    would be the very confusion #3910 closes, and a traceback is no measure
    either: the instrument names the file, prints no document line, exits 2."""
    states = _cycle(tmp_path)
    write(states)
    panel = tmp_path / "panel.txt"
    if content is not None:
        panel.write_text(content, encoding="utf-8")

    code = instrument(states, "--panel-file", str(panel))
    out = capsys.readouterr().out

    assert code == 2, out
    assert "panel file refused: " in out, out
    assert "panel.txt" in out, "the refused file is not named"
    assert _labels_of(out) == [], out


def _signatures(states: Path) -> None:
    (states.parent / "signatures").mkdir(parents=True, exist_ok=True)


#: The instruments that read every directory into ONE list.
MERGING: List[Callable[..., int]] = [
    _delp_coverage,
    _delp_census,
    _cross_passage,
    _findings,
]


@pytest.mark.parametrize("instrument", MERGING, ids=lambda fn: fn.__name__)
def test_two_overlapping_directories_read_into_one_list_name_four_documents(
    instrument: Callable[..., int],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """``c1`` holds ``doc_a`` and ``doc_b``, ``c2`` holds ``doc_b`` again and
    ``doc_c``: read into one list, ``doc_b`` is read twice. Its first reading
    holds the panel position; its second is numbered after every first
    reading — by its index in the list it would have taken the label of
    ``doc_a``, and two documents would have printed under one label."""
    first = _cycle(tmp_path, "c1")
    second = _cycle(tmp_path, "c2", docs=("doc_b", "doc_c"))
    panel = tmp_path / "panel.txt"
    panel.write_text("doc_b\ndoc_a\ndoc_c\n", encoding="utf-8")

    instrument(first, str(second), "--panel-file", str(panel))
    out = capsys.readouterr().out

    assert sorted(set(_labels_of(out))) == ["d0", "d1", "d2", "s3"], out


def test_the_name_replay_labels_each_directory_on_its_own(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """It prints each directory behind a ``== <path>`` line, so the same
    document holds its panel position in both readings — as the strict-verdicts
    replay does, unlike the four instruments that merge their list."""
    first = _cycle(tmp_path, "c1")
    second = _cycle(tmp_path, "c2")
    for states in (first, second):
        _with_a_player_to_name(states)
    panel = tmp_path / "panel.txt"
    panel.write_text("doc_b\ndoc_a\n", encoding="utf-8")

    assert (
        strategist_naming_replay.main(
            [str(first), str(second), "--panel-file", str(panel)]
        )
        == 0
    )
    out = capsys.readouterr().out

    assert f"== {first}" in out and f"== {second}" in out
    # the lines follow the state files' order; the LABELS are the panel's
    assert _labels_of(out) == ["d1", "d0", "d1", "d0"], out


def test_the_rerender_labels_its_source_by_the_panel(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The synthetic cycle holds no signature, so the re-render stops on its
    first document and names it: ``doc_a`` is first by file order and second
    on the panel — the line must say ``d1``."""
    states = _cycle(tmp_path)
    panel = _panel(states)
    _signatures(states)

    act3_rerender_tag.main(
        [str(states.parent), "--tag", "c10", "--dry-run", "--panel-file", str(panel)]
    )
    out = capsys.readouterr().out

    assert _NAMED in out and _panel_is_named(out), out
    assert _labels_of(out) == ["d1"], out


def test_the_rerender_takes_the_cycle_panel_by_default(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    states = _cycle(tmp_path)
    _record(states, _panel(states))
    _signatures(states)

    act3_rerender_tag.main([str(states.parent), "--tag", "c10", "--dry-run"])
    out = capsys.readouterr().out

    assert _NAMED in out and _panel_is_named(out), out
    assert _labels_of(out) == ["d1"], out


def test_the_rerender_refuses_a_panel_file_it_cannot_read(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    states = _cycle(tmp_path)
    _signatures(states)

    code = act3_rerender_tag.main(
        [
            str(states.parent),
            "--tag",
            "c10",
            "--dry-run",
            "--panel-file",
            str(tmp_path / "no.txt"),
        ]
    )
    out = capsys.readouterr().out

    assert code == act3_rerender_tag.EXIT_USAGE
    assert "panel file refused: " in out, out
    assert _labels_of(out) == [], out


def test_the_formal_lens_replay_refuses_a_panel_file_it_cannot_read(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """It took ``--panel-file`` before this change (#3916); a file that cannot
    be read is no measure there as on the other instruments."""
    states = _cycle(tmp_path)

    code = formal_lens_priority_replay.main(
        ["--states-dir", str(states), "--panel-file", str(tmp_path / "no.txt")]
    )
    out = capsys.readouterr().out

    assert code == formal_lens_priority_replay.EXIT_NO_STATE
    assert "panel file refused: " in out, out
    assert _labels_of(out) == [], out


# ---------------------------------------------------------------------------
# The census
# ---------------------------------------------------------------------------

#: Modules that contain a ``d<N>`` f-string and are not labelling a document
#: by its own enumeration. Each says why; a new entry is a decision, not a
#: convenience.
EXEMPT: Dict[str, str] = {
    "_common.py": "the father itself (#3910) — its d<N> IS the panel position",
    "first_reading_draws.py": "a per-draw output directory name, not a document label",
}


def test_the_census_finds_no_instrument_numbering_on_its_own() -> None:
    emitters = _common.positional_label_emitters()

    assert emitters == sorted(EXEMPT), (
        "a module writes its own d<N>: take the label from _common.doc_labels "
        f"(or exempt it with a reason) — found {emitters}"
    )


def test_an_exempt_module_other_than_the_father_does_not_use_the_father() -> None:
    """An exemption is for something that is not a document label: a module
    that labels documents must take the father, not the exemption."""
    root = Path(_common.__file__).parent
    for name in EXEMPT:
        if name == "_common.py":
            continue
        source = (root / name).read_text(encoding="utf-8")
        assert "doc_labels" not in source, f"{name} labels documents: use the father"


def test_the_census_sees_a_new_emitter(tmp_path: Path) -> None:
    """The control: the planted module is what a ninth instrument looks like."""
    (tmp_path / "planted_instrument.py").write_text(
        "def main(docs):\n    for index, _doc in enumerate(docs):\n"
        '        print(f"d{index}")\n',
        encoding="utf-8",
    )
    (tmp_path / "father_user.py").write_text(
        "from scripts.panel._common import doc_labels\n"
        "def main(docs, panel):\n    return doc_labels(docs, panel)\n",
        encoding="utf-8",
    )

    assert _common.positional_label_emitters(tmp_path) == ["planted_instrument.py"]
