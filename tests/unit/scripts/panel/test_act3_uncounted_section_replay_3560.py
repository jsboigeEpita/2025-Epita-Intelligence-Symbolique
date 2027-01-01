"""Synthetic witnesses for the uncounted-section replay (#3560, item 103).

The replay is a measurement: it must say what it read — which act it
started from, what the section carried, what it refused — never a zero it
did not measure, and never the corpus it read. These witnesses are
synthetic: no recorded state, no corpus text, no model call.
"""

import json
import re
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict

from scripts.panel import act3_uncounted_section_replay as replay

SCRIPT = "scripts/panel/act3_uncounted_section_replay.py"

#: An invented document, one of its passages, and two claims resting on it:
#: the reader is told the passage in the document's words (#4115).
PASSAGE = "Le vieux port reste ouvert aux barques du village"
DOCUMENT = f"{PASSAGE}. La route suit le port. Le quai doit être refait."

#: What the act prints of the finding.
READ = (
    f"Le texte appuie au moins un autre argument sur le passage qui dit « {PASSAGE} »."
)

#: The counted form the writer's own sentence takes for that lens.
COUNTED = "1 constat des relations de soutien entre arguments non repris sur 1"

#: The line the contract of #3843 appends to an act that does not count it.
COUNT_LINE = (
    "(Compte du récit : 1 constat formel remis au rédacteur — "
    "les relations de soutien entre arguments : 1.)"
)

_PROSE = "Un acte de synthèse."

SECTION_HEADING = "### Ce que les cadres formels établissent"


def _state(act: str = _PROSE, supports: str = "") -> Dict[str, Any]:
    """A state with one structured finding and its recorded act.

    ``act`` is the act AS RECORDED — the caller appends the count line when
    the fixture must be one the contract already visited. ``supports`` names
    the source of a lone pair, a finding the act leaves to the annex.
    """
    if supports:
        return {
            "bipolar_results": [{"supports": [[supports, "arg_8"]]}],
            "act3_conclusion": act,
        }
    return {
        "raw_text": DOCUMENT,
        "bipolar_results": [
            {
                "supports": [["le_port", "la_route"], ["le_port", "le_quai"]],
                "argument_labels": {
                    "le_port": f"{PASSAGE}.",
                    "la_route": "La route suit le port.",
                    "le_quai": "Le quai doit être refait.",
                },
            }
        ],
        "act3_conclusion": act,
    }


def _recorded(prose: str = _PROSE) -> str:
    """An act as #3843's contract left it: the prose, then its count line."""
    return f"{prose}\n{COUNT_LINE}"


def _write_state(states_dir: Path, *states: Dict[str, Any]) -> Path:
    states_dir.mkdir(parents=True, exist_ok=True)
    for rank, state in enumerate(states):
        name = "state_full_synthetic.json" if rank == 0 else f"state_full_s{rank}.json"
        (states_dir / name).write_text(json.dumps(state), encoding="utf-8")
    return states_dir


def _replay(*args: Any) -> "subprocess.CompletedProcess[str]":
    return subprocess.run(
        [sys.executable, SCRIPT, *[str(arg) for arg in args]],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )


def test_a_missing_directory_says_so(tmp_path: Path) -> None:
    result = _replay(tmp_path / "absent")
    assert result.returncode == 2, result.stdout[-800:]
    assert "not a directory" in result.stdout
    assert "nothing was measured" in result.stdout


def test_no_argument_prints_the_usage(tmp_path: Path) -> None:
    result = _replay()
    assert result.returncode == 2
    assert result.stdout.startswith("usage: python " + SCRIPT)


def test_the_output_opens_with_its_provenance(tmp_path: Path) -> None:
    states = _write_state(tmp_path / "states", _state(act=_recorded()))
    result = _replay(states)
    assert result.returncode == 0, result.stdout[-800:]
    first = result.stdout.splitlines()[0]
    assert first.startswith("provenance: python " + SCRIPT)
    assert "head=" in first and "dirty=" in first
    assert "state files loaded=1" in first
    assert "model calls: 0" in first
    digest = re.search(r"instrument_sha256=([0-9a-f]+)", first)
    assert digest is not None and len(digest.group(1)) == 12


def test_the_section_is_replayed_on_the_act_the_reader_received(
    tmp_path: Path,
) -> None:
    """The recorded act ends with its count line: the replay starts there,
    and carries the statement the prose never counted."""
    states = _write_state(tmp_path / "states", _state(act=_recorded()))
    result = _replay(states)
    assert result.returncode == 0, result.stdout[-800:]
    out = result.stdout
    row = next(line for line in out.splitlines() if line.startswith("s0 |"))
    assert "fidelity ok" in row
    assert "uncounted 1" in row
    assert "carried 1 (bipolar_argumentation)" in row
    assert "refused 0 (none)" in row
    assert "statements in the act 0 -> 1" in row
    assert "pairs 0/1 -> 1/1" in row
    assert "gate PASS/0 -> PASS/0" in row
    # The act prints it shorter: the annex holds the statement whole (#4115).
    assert "annex 1 (sans surface 0)" in row
    assert "fidelity: ok 1 ; counted by the writer 0 ; FAILED 0" in out
    assert "gate verdict changed on 0 act(s) of 1" in out
    assert "sections inconsistent with their reading: 0" in out
    assert "annexes inconsistent with what the act leaves out: 0" in out


def test_an_act_the_contract_never_visited_is_said_failed(tmp_path: Path) -> None:
    """A recorded act that carries nothing of what the contract appends is
    not the act the reader received: the row names it instead of replaying
    on it silently."""
    states = _write_state(tmp_path / "states", _state(act=_PROSE))
    result = _replay(states)
    assert result.returncode == 0, result.stdout[-800:]
    row = next(line for line in result.stdout.splitlines() if line.startswith("s0 |"))
    assert "fidelity FAILED" in row
    assert "FAILED 1" in result.stdout


def test_a_statement_the_gate_refuses_is_counted_not_carried(tmp_path: Path) -> None:
    states = _write_state(
        tmp_path / "states", _state(act=_recorded(), supports="arg_7")
    )
    result = _replay(states)
    assert result.returncode == 0, result.stdout[-800:]
    out = result.stdout
    row = next(line for line in out.splitlines() if line.startswith("s0 |"))
    assert "carried 0 (none)" in row
    assert "refused 1 (relevé du cadre : 1)" in row
    assert "statements in the act 0 -> 0" in row
    assert "bipolar_argumentation 1 | 0 | 1" in out
    # The annex prints the refused one, item by item; the act loses the
    # count line it was recorded with, and says nothing of it (#4115).
    assert "annex 1 (sans surface 0)" in row
    assert "findings printed in the annex: 1 of 1 | without a surface: 0" in out
    # The id never reaches the output, not even as a refused example.
    assert "arg_7" not in out


def test_an_annex_that_drops_a_line_is_said_inconsistent(monkeypatch: Any) -> None:
    """The fold is read on its text: a finding without its line is counted."""
    monkeypatch.setattr(replay, "render_refused_annex", lambda items: "<details>\n")
    row = replay.replay_one(_state(act=_recorded(), supports="arg_7"), "d0")
    assert row.annexed == 0
    assert row.without_surface == 1
    assert row.annex_consistent is False
    assert "ANNEX INCONSISTENT" in replay.render_row(row)


def test_an_annex_that_prints_more_than_the_act_counts_is_said_inconsistent(
    monkeypatch: Any,
) -> None:
    """The fold holds exactly what the act counts — never more."""
    real = replay.render_refused_annex

    def _padded(items: Any) -> str:
        return real(items) + "\n- *(notations techniques)* — Un énoncé de plus\n"

    monkeypatch.setattr(replay, "render_refused_annex", _padded)
    row = replay.replay_one(_state(act=_recorded(), supports="arg_7"), "d0")
    assert row.annexed == 2
    assert row.annex_consistent is False


def test_a_finding_printed_with_another_wording_has_no_surface(
    monkeypatch: Any,
) -> None:
    """Same count of lines, same count of frames: the count control holds,
    and only the reading of the line says the statement is not the finding's."""
    real = replay.render_refused_annex
    altered = lambda items: real(items).replace("appuie", "soutient")  # noqa: E731
    monkeypatch.setattr(replay, "render_refused_annex", altered)
    row = replay.replay_one(_state(act=_recorded(), supports="arg_7"), "d0")
    assert row.annexed == 1 and row.annex_consistent is True
    assert row.without_surface == 1


def test_a_finding_printed_under_another_frame_has_no_surface(
    monkeypatch: Any,
) -> None:
    """The line is exact, the title is not the finding's frame."""
    real = replay.render_refused_annex
    retitled = lambda items: real(items).replace(
        "#### ", "#### Autre cadre — "
    )  # noqa: E731
    monkeypatch.setattr(replay, "render_refused_annex", retitled)
    row = replay.replay_one(_state(act=_recorded(), supports="arg_7"), "d0")
    assert row.annexed == 1 and row.annex_consistent is True
    assert row.without_surface == 1


def test_an_act_whose_findings_all_leave_shrinks_and_says_so() -> None:
    """The count line leaves with the replay: the growth is signed."""
    row = replay.replay_one(_state(act=_recorded(), supports="arg_7"), "d0")
    assert row.fidelity == replay.FIDELITY_OK
    assert (row.chars_before, row.chars_after) == (len(_recorded()), len(_PROSE))
    assert f" -> {len(_PROSE)} (-" in replay.render_row(row)


def test_a_lens_the_writer_counted_carries_nothing(tmp_path: Path) -> None:
    states = _write_state(tmp_path / "states", _state(act=f"{_PROSE} {COUNTED}"))
    result = _replay(states)
    assert result.returncode == 0, result.stdout[-800:]
    out = result.stdout
    row = next(line for line in out.splitlines() if line.startswith("s0 |"))
    assert "fidelity counted by the writer" in row
    assert "uncounted 0" in row
    assert "carried 0 (none)" in row
    assert "statements in the act 0 -> 0" in row


def test_the_presence_before_is_read_not_assumed(tmp_path: Path) -> None:
    """Mutation control: a statement the recorded prose quotes verbatim is
    read as present BEFORE the section — the replay measures it."""
    states = _write_state(
        tmp_path / "states", _state(act=_recorded(f"{_PROSE} {READ}"))
    )
    result = _replay(states)
    assert result.returncode == 0, result.stdout[-800:]
    row = next(line for line in result.stdout.splitlines() if line.startswith("s0 |"))
    assert "statements in the act 1 -> 1" in row
    assert "pairs 1/1 -> 1/1" in row


def test_a_cycle_without_an_act_is_not_a_measure(tmp_path: Path) -> None:
    states = _write_state(
        tmp_path / "states", {"bipolar_results": [{"supports": [["A", "B"]]}]}
    )
    result = _replay(states)
    assert result.returncode == 2, result.stdout[-800:]
    row = next(line for line in result.stdout.splitlines() if line.startswith("s0 |"))
    assert "fidelity no act" in row
    assert "no act was loaded: this is not a measure" in result.stdout


def test_the_witness_sentence_is_the_one_the_act_prints() -> None:
    """Control: « no statement reaches the output » reads the real wording."""
    evidence = replay.build_act3_evidence(SimpleNamespace(**_state()))
    after, _motif = replay.apply_act3_render_contract(_recorded(), evidence)
    assert READ in after


def test_no_statement_reaches_the_output(tmp_path: Path) -> None:
    states = _write_state(tmp_path / "states", _state(act=_recorded()))
    result = _replay(states)
    assert result.returncode == 0, result.stdout[-800:]
    assert READ not in result.stdout
    assert PASSAGE not in result.stdout
    assert "s'appuient" not in result.stdout
    # The section's own heading is a code constant, not a statement.
    assert SECTION_HEADING not in result.stdout
    # The annex's title never reaches the output either.
    assert "constats formels hors de l'acte III" not in result.stdout
