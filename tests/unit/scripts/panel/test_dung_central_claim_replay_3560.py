"""#3560 (item 288) — the free replay that counts the Dung verdict on the
central claim and whether the recorded acts say it.

Synthetic states only; no corpus text, no model call, no network, no JVM.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict

import pytest

from scripts.panel import _common as c
from scripts.panel import dung_central_claim_replay as replay

REPO_ROOT = Path(replay.REPO_ROOT)


def _state() -> Dict[str, Any]:
    """A state whose central claim the graph retains, and whose acts say
    nothing of it."""
    thesis = "Synthetic first passage."
    support = "Synthetic second passage."
    document = f"{thesis} {support} Synthetic third passage."
    return {
        "raw_text": document,
        "identified_arguments": {
            "arg_1": "Synthetic first argument.",
            "arg_2": "Synthetic second argument.",
        },
        "argument_provenance": {
            "arg_1": {
                "offset": 0,
                "source_quote": thesis,
                "producer": "witness",
            },
            "arg_2": {
                "offset": len(thesis) + 1,
                "source_quote": support,
                "producer": "witness",
            },
        },
        "defining_moves": {
            "status": "ok",
            "read_scope": {"whole_document": True, "text_length": len(document)},
            "moves": [
                {
                    "slot": "thesis",
                    "offset": 0,
                    "quote": thesis,
                    "reading": "Une thesee synthetique du locuteur.",
                }
            ],
        },
        "dung_frameworks": {
            "dung_1": {
                "name": "verification_grounded",
                "arguments": ["arg_1", "arg_2"],
                "attacks": [],
                "extensions": {"all_members": ["arg_1", "arg_2"]},
            }
        },
        "act2_narrative": "Le locuteur enonce son argument central.",
        "act3_conclusion": "Le locuteur ne dit rien du formalisme.",
    }


def _attacked_state() -> Dict[str, Any]:
    """The same state, with an attack ON the thesis."""
    state = _state()
    state["dung_frameworks"]["dung_1"]["attacks"] = [["arg_2", "arg_1"]]
    state["dung_frameworks"]["dung_1"]["extensions"] = {"all_members": ["arg_2"]}
    return state


def _states_dir(root: Path) -> Path:
    states = root / "cycle" / "states"
    states.mkdir(parents=True)
    (states / "state_full_doc_alpha.json").write_text(
        json.dumps(_state(), ensure_ascii=False), encoding="utf-8"
    )
    return states


def _attacked_states_dir(root: Path) -> Path:
    states = root / "cycle" / "states"
    states.mkdir(parents=True)
    (states / "state_full_doc_alpha.json").write_text(
        json.dumps(_attacked_state(), ensure_ascii=False), encoding="utf-8"
    )
    return states


def test_the_replay_counts_the_verdict_and_the_acts_that_say_it(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    states = _states_dir(tmp_path)

    assert replay.main([str(states)]) == 0

    out = capsys.readouterr().out
    report = json.loads(out)
    cycle = report["cycles"][0]
    assert cycle["documents"] == 1
    assert cycle["central_claim_settled"] == 1
    assert cycle["central_claim_retained"] == 1
    assert cycle["central_claim_rejected"] == 0
    # The recorded act says nothing of the verdict: the gap the item names.
    assert cycle["act2_says_6"] == 0
    assert cycle["act3_says_6"] == 0
    # The pass writes it.
    assert cycle["written_after_replay"] == 1


def test_the_report_names_no_document_and_no_passage(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    states = _states_dir(tmp_path)

    assert replay.main([str(states)]) == 0

    out = capsys.readouterr().out
    assert "Synthetic first passage" not in out
    assert "Une thesee synthetique" not in out
    assert "state_full_doc_alpha" not in out
    assert "doc_alpha" not in out
    # The opaque label is the document's, and it is not a panel position.
    assert '"doc": "s0"' in out


def test_without_a_panel_the_label_is_file_order_not_a_panel_position(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    states = _states_dir(tmp_path)

    assert replay.main([str(states)]) == 0

    out = capsys.readouterr().out
    assert '"doc": "s0"' in out
    assert '"doc": "d0"' not in out
    assert "not a panel position" in out


def test_the_report_opens_with_its_provenance(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    states = _states_dir(tmp_path)

    assert replay.main([str(states)]) == 0

    provenance = json.loads(capsys.readouterr().out)["provenance"]
    assert provenance["model_calls"] == 0
    assert provenance["instrument_sha256"]
    assert provenance["head"]
    assert provenance["python"]


def test_an_output_path_git_would_track_is_refused(tmp_path: Path) -> None:
    states = _states_dir(tmp_path)
    # A path inside the repository that git would track: the refusal is the
    # privacy rule 3, and a path outside the repository is accepted (git
    # cannot track it).
    tracked = REPO_ROOT / "docs" / "guides" / "dung_claim_288_report.json"

    with pytest.raises(c.OutputRefused) as refused:
        replay.main([str(states), "--out", str(tracked)])

    assert "not gitignored" in str(refused.value)
    assert not tracked.exists()


def test_a_directory_that_is_not_one_exits_one(tmp_path: Path) -> None:
    assert replay.main([str(tmp_path / "absent")]) == 1


def test_the_count_names_the_attacks_the_graph_holds_on_the_claim(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A node nobody attacks is always retained: the column that says so is
    the one whose absence let 21 of 21 look like a finding."""
    states = _states_dir(tmp_path)

    assert replay.main([str(states)]) == 0

    cycle = json.loads(capsys.readouterr().out)["cycles"][0]
    assert cycle["central_claim_settled"] == 1
    assert cycle["central_claim_with_attack"] == 0
    assert cycle["graph_without_attack"] == 1
    assert cycle["rows"][0]["attacks_on_claim"] == 0
    assert cycle["rows"][0]["graph_attacks"] == 0


def test_an_attack_on_the_claim_is_counted(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    states = _attacked_states_dir(tmp_path)

    assert replay.main([str(states)]) == 0

    cycle = json.loads(capsys.readouterr().out)["cycles"][0]
    assert cycle["central_claim_settled"] == 1
    assert cycle["central_claim_with_attack"] == 1
    assert cycle["graph_without_attack"] == 0
    assert cycle["rows"][0]["attacks_on_claim"] >= 1
    assert cycle["rows"][0]["graph_attacks"] >= 1
