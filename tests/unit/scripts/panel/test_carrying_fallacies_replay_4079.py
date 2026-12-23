"""Witnesses for the #4079 free replay and the live replay's explicit arm.

Synthetic text only; no model call, no network, no JVM.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any, Dict, List

import pytest

from scripts.panel import act_replay_live as live
from scripts.panel import carrying_fallacies_replay as replay
from scripts.panel import replay_acts as launcher


def _state() -> Dict[str, Any]:
    return {
        "raw_text": "NEVER_PRINT_THIS_SYNTHETIC_TEXT alpha beta gamma delta.",
        "identified_arguments": {
            "unit_a": "Synthetic first passage.",
            "unit_b": "Synthetic second.",
        },
        "argument_provenance": {
            "unit_a": {
                "offset": 31,
                "source_quote": "alpha beta",
                "producer": "witness",
            },
            "unit_b": {
                "offset": 42,
                "source_quote": "gamma delta",
                "producer": "witness",
            },
        },
        "identified_fallacies": {
            "f_1": {
                "target_argument_id": "unit_a",
                "family": "ad hominem",
                "type": "ad hominem circonstanciel",
                "justification": "Synthetic fault one.",
            },
            "f_2": {
                "target_argument_id": "unit_b",
                "family": "ad hominem",
                "type": "ad hominem circonstanciel",
                "justification": "Synthetic fault two.",
            },
        },
        "argument_quality_scores": {},
        "counter_arguments": [],
        "dung_frameworks": {},
        "fol_analysis_results": [],
        "propositional_analysis_results": [],
        "modal_analysis_results": [],
        "governance_decisions": [],
        "debate_transcripts": [],
        "narrative_synthesis": "",
        "defining_moves": {
            "status": "ok",
            "read_scope": {"whole_document": True, "text_length": 61},
            "moves": [
                {
                    "slot": "thesis",
                    "offset": 31,
                    "quote": "alpha beta",
                    "reading": "Une thèse synthétique du locuteur.",
                },
                {
                    "slot": "mechanism",
                    "offset": None,
                    "quote": "",
                    "reading": "Un mécanisme non localisé.",
                },
            ],
        },
    }


def _states_dir(root: Path) -> Path:
    states = root / "cycle" / "states"
    states.mkdir(parents=True)
    (states / "state_full_doc_alpha.json").write_text(
        json.dumps(_state(), ensure_ascii=False), encoding="utf-8"
    )
    return states


def test_the_replay_prints_counts_by_panel_position_and_no_document_text(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    states = _states_dir(tmp_path)
    panel = tmp_path / "panel.txt"
    panel.write_text("doc_alpha\n", encoding="utf-8")

    assert replay.main([str(states), "--panel-file", str(panel)]) == 0

    out = capsys.readouterr().out
    assert "d0 | read | 2 | 1 | 1 | 0 | 0 | 1 |" in out
    assert "TOTAL | flagged=2 | stating=1 | unlocated=1" in out
    assert "model calls: 0" in out
    assert "NEVER_PRINT_THIS_SYNTHETIC_TEXT" not in out
    assert "Une thèse synthétique" not in out
    growth = replay.document_line("d0", _state())
    assert growth["added"]["act2"] > 0
    assert growth["added"]["act3"] > 0


def test_without_a_panel_the_label_is_file_order_not_a_panel_position(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    states = _states_dir(tmp_path)

    assert replay.main([str(states)]) == 0

    out = capsys.readouterr().out
    assert "s0 | read |" in out
    assert "d0 |" not in out


def test_no_loaded_state_exits_two(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    states = tmp_path / "states"
    states.mkdir()

    assert replay.main([str(states)]) == 2

    assert "no state loaded" in capsys.readouterr().out


def test_an_unreadable_panel_exits_two(tmp_path: Path) -> None:
    states = _states_dir(tmp_path)

    assert replay.main([str(states), "--panel-file", str(tmp_path / "absent.txt")]) == 2


def test_the_live_runner_hands_the_explicit_arm_to_the_pipeline_resolver() -> None:
    seen: Dict[str, Any] = {}

    class Runtime:
        registry = None
        workflow = None

        async def runner(self, _text: str, **kwargs: Any) -> str:
            seen.update(kwargs)
            return "done"

    asyncio.run(
        live._drive(
            Runtime(),  # type: ignore[arg-type]
            object(),
            "synthetic text",
            "doc_alpha",
            "workflow",
            (),
            False,
            None,
            {"carrying_fallacies": "on"},
        )
    )

    assert seen["context"]["carrying_fallacies"] == "on"


def test_the_live_launcher_passes_the_arm_and_the_recorded_path_refuses_it(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    calls: List[Any] = []

    def fake_main(*args: Any, **kwargs: Any) -> int:
        calls.append((args, kwargs))
        return 0

    monkeypatch.setattr(live, "main", fake_main)
    assert (
        launcher.main(
            [
                "--cycle-dir",
                str(tmp_path / "cycle"),
                "--dest",
                str(tmp_path / "tag"),
                "--acts",
                "live",
                "--carrying-fallacies",
                "on",
            ]
        )
        == 0
    )
    assert calls[0][1]["arms"] == {"carrying_fallacies": "on"}

    with pytest.raises(SystemExit) as stopped:
        launcher.main(
            [
                "--cycle-dir",
                str(tmp_path / "cycle"),
                "--dest",
                str(tmp_path / "other"),
                "--carrying-fallacies",
                "on",
            ]
        )
    assert stopped.value.code == 2
