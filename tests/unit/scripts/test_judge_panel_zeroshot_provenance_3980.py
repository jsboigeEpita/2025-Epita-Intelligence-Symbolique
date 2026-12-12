"""#3980 — a pass records its zero-shot input, and a re-verification proves it.

One witness per ask:

- the command a pass writes, parsed again, carries the directories the pass
  read — ``--zeroshot-dir`` above all: a directory it does not carry is
  resolved against a default that may move, which is how the i139 passes
  were replayed against an empty zero-shot directory;
- the META carries the SHA-256 of each document's zero-shot answer as the
  prompt carried it — the very text ``panel_texts`` reads back;
- a re-verification given a directory that does not reproduce the recorded
  fingerprint is REFUSED, and nothing is written;
- a pass recorded before the fingerprint existed is marked ``unproven`` and
  NOT refused: it carries no record to be refused on.

No network, no dataset, no key: the judge is injected, the document loader
and the route are replaced. **Zero paid call.**
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import shlex
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO_ROOT))

from scripts.dataset import judge_panel as jp  # noqa: E402
from tests.unit.scripts.test_judge_panel_3375 import (  # noqa: E402,F401
    PANEL,
    _answer,
    _argv,
    _no_named_route,
    _synthetic_documents,
    _with_panel_file,
    make_world,
)


class _Judge:
    """A judge that answers, and reads nothing."""

    def __init__(self) -> None:
        self.calls: List[str] = []

    async def __call__(self, endpoint, prompt, timeout=600):
        self.calls.append(prompt)
        return {
            "status_code": 200,
            "answer": _answer(),
            "prompt_tokens": 2000,
            "completion_tokens": 400,
            "usage": {},
        }


def _pass(world, extra=()) -> int:
    return asyncio.run(jp.run(_argv(world, extra=extra), judge_call=_Judge()))


def _meta(world) -> Dict[str, Any]:
    return json.loads((world["out"] / jp.META_FILENAME).read_text(encoding="utf-8"))


def _parse_command(command: str) -> Dict[str, str]:
    """The recorded command, parsed back the way an operator would type it.

    ``posix=False`` keeps the backslashes of a Windows path and the quotes
    around a path that carries a space.
    """
    tokens = [token.strip('"') for token in shlex.split(command, posix=False)]
    parsed: Dict[str, str] = {}
    for index, token in enumerate(tokens[:-1]):
        if token.startswith("--"):
            parsed[token] = tokens[index + 1]
    return parsed


def _reverify_argv(world, destination, zeroshot_dir: Optional[Path] = None):
    return [
        "--reverify",
        "--reverify-output",
        str(destination),
        "--panel-file",
        str(world["panel_file"]),
        "--out-dir",
        str(world["out"]),
        "--states-dir",
        str(world["states"]),
        "--signatures-dir",
        str(world["signatures"]),
        "--zeroshot-dir",
        str(zeroshot_dir if zeroshot_dir is not None else world["zeroshots"]),
    ]


def _reverify(world, destination, zeroshot_dir: Optional[Path] = None) -> int:
    # No judge: a re-verification that reached one would raise here.
    return asyncio.run(
        jp.run(_reverify_argv(world, destination, zeroshot_dir), judge_call=None)
    )


def _bytes(directory: Path) -> Dict[str, bytes]:
    return {p.name: p.read_bytes() for p in directory.iterdir() if p.is_file()}


def _another_campaign(world, tmp_path) -> Path:
    """A zero-shot directory holding ANOTHER answer for the same ids.

    The ids are the panel's, the answers differ: what the coordinator
    measured — the re-verification would check the quotes against a text the
    judge never read, and refuse nothing.
    """
    other = tmp_path / "zeroshots_other_campaign"
    other.mkdir()
    for doc in PANEL:
        record = json.loads(
            (world["zeroshots"] / f"{doc}.json").read_text(encoding="utf-8")
        )
        if doc == PANEL[0]:
            record["answer"] = str(record.get("answer") or "") + (
                " Reponse d'une autre campagne."
            )
        (other / f"{doc}.json").write_text(
            json.dumps(record, ensure_ascii=False), encoding="utf-8"
        )
    return other


class TestTheRecordedCommandCarriesWhatThePassRead:
    def test_the_command_parsed_again_carries_the_three_directories(self, tmp_path):
        world = _with_panel_file(make_world(tmp_path))
        assert _pass(world) == 0
        parsed = _parse_command(_meta(world)["command"])
        assert parsed.get("--zeroshot-dir") == str(world["zeroshots"])
        assert parsed.get("--states-dir") == str(world["states"])
        assert parsed.get("--signatures-dir") == str(world["signatures"])


class TestThePassRecordsItsZeroShotInput:
    def test_the_meta_fingerprints_the_text_the_reverification_reads(self, tmp_path):
        world = _with_panel_file(make_world(tmp_path))
        assert _pass(world) == 0
        meta = _meta(world)
        texts = jp.panel_texts(
            PANEL, world["states"], world["signatures"], world["zeroshots"]
        )
        expected = {
            doc: hashlib.sha256(texts[doc][1].encode("utf-8")).hexdigest()
            for doc in PANEL
        }
        assert meta["zeroshot_input"]["fingerprint"] == expected
        assert meta["zeroshot_input"]["dir"] == str(world["zeroshots"])


class TestTheZeroShotTextIsProven:
    def test_a_directory_that_does_not_reproduce_the_fingerprint_is_refused(
        self, tmp_path
    ):
        world = _with_panel_file(make_world(tmp_path))
        assert _pass(world) == 0
        other = _another_campaign(world, tmp_path)
        destination = tmp_path / "verified"
        before = _bytes(world["out"])
        with pytest.raises(SystemExit) as refused:
            _reverify(world, destination, other)
        assert str(world["out"]) in str(refused.value)
        assert PANEL[0] in str(refused.value)
        assert not destination.exists()
        assert _bytes(world["out"]) == before

    def test_a_pass_with_the_fingerprint_is_proven(self, tmp_path):
        world = _with_panel_file(make_world(tmp_path))
        assert _pass(world) == 0
        destination = tmp_path / "verified"
        assert _reverify(world, destination) == 0
        written = json.loads(
            (destination / jp.META_FILENAME).read_text(encoding="utf-8")
        )
        assert written["reverification_input"]["zeroshot_text_source"] == {
            doc: "proven" for doc in PANEL
        }
        assert "prouvés par empreinte" in (destination / "TABLE.md").read_text(
            encoding="utf-8"
        )

    def test_a_pass_recorded_before_the_fingerprint_is_unproven_not_refused(
        self, tmp_path
    ):
        world = _with_panel_file(make_world(tmp_path))
        assert _pass(world) == 0
        # A pass from before #3980: it recorded no zero-shot fingerprint.
        meta_path = world["out"] / jp.META_FILENAME
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        del meta["zeroshot_input"]
        meta_path.write_text(
            json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8"
        )
        destination = tmp_path / "verified"
        assert _reverify(world, destination) == 0
        written = json.loads(
            (destination / jp.META_FILENAME).read_text(encoding="utf-8")
        )
        assert written["reverification_input"]["zeroshot_text_source"] == {
            doc: "unproven" for doc in PANEL
        }
        assert "non prouvés" in (destination / "TABLE.md").read_text(encoding="utf-8")
