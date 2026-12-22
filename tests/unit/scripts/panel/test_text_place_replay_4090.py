"""Witnesses for #4090: the live act replay carries the text-place arm.

No model call, no network, no JVM.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any, Dict, List

import pytest

from scripts.panel import act_replay_live as live
from scripts.panel import replay_acts as launcher


def _drive(**arms: Any) -> Dict[str, Any]:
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
            **arms,
        )
    )
    return seen["context"]


def test_the_arm_reaches_the_pipeline_resolver_only_when_it_is_named() -> None:
    context = _drive(text_place="on")
    assert context["text_place"] == "on"
    assert "carrying_fallacies" not in context
    assert "text_place" not in _drive()


def test_the_launcher_passes_the_arm_and_the_recorded_path_refuses_it(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    calls: List[Any] = []
    monkeypatch.setattr(live, "main", lambda *a, **k: calls.append(k) or 0)
    base = ["--cycle-dir", str(tmp_path / "cycle"), "--dest", str(tmp_path / "tag")]

    assert launcher.main([*base, "--acts", "live", "--text-place", "on"]) == 0
    assert calls[0]["text_place"] == "on"
    assert calls[0]["carrying_fallacies"] is None

    with pytest.raises(SystemExit) as stopped:
        launcher.main([*base, "--text-place", "on"])
    assert stopped.value.code == 2


def test_the_live_cli_hands_the_arm_to_main(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    calls: List[Any] = []
    monkeypatch.setattr(live, "main", lambda *a, **k: calls.append(k) or 0)

    live.cli(
        [
            "--cycle-dir",
            str(tmp_path / "cycle"),
            "--dest",
            str(tmp_path / "tag"),
            "--text-place",
            "on",
        ]
    )
    assert calls[0]["text_place"] == "on"
