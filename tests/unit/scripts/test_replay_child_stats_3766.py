"""The replay band reads what its child processes counted (#3766).

The band's counters live in the pytest session, and band tests run the real
CLI in a child interpreter (``test_cli_registry_wiring_1471_R651.py``,
``test_channel_registration_1471_R652.py``): on the head of #3765 the band
said ``miss_replay=1`` while those children had raised more. Under the band a
child now appends each outcome it counts to its own event file, and the plugin
adds them to the session's figures.

Each end-to-end witness launches a real child through the real raw cache path,
in replay mode, with no key and no network. None is marked ``slow``: the gate
runs under ``-m "not slow and not requires_api"`` and would never run them.
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator
from unittest.mock import patch

import pytest

from scripts.cassettes import replay_stats_plugin

REPO = Path(__file__).resolve().parents[3]  # tests/unit/scripts/ -> repo root
_COUNTERS = ("hit", "miss_record", "miss_replay", "live")

# A band child: one request per step of its plan. A step names its message, so
# "known" is a request a cassette answers and any other name is a miss.
_CHILD = """
import asyncio
import json
import os
import sys

from argumentation_analysis.services import llm_cache


class _Client:
    class chat:
        class completions:
            @staticmethod
            async def create(**kwargs):
                raise AssertionError("a live call in replay mode")


async def main():
    for content in sys.argv[1].split(","):
        try:
            await llm_cache.cached_raw_chat_completion(
                _Client(),
                model="band-child",
                messages=[{"role": "user", "content": content}],
            )
        except llm_cache.LLMCacheMiss:
            pass
    if os.environ.get("CHILD_DIE"):
        os._exit(3)  # nothing runs after this: no flush, no exit handler
    # The child states what it counted, itself.
    stats = dict(llm_cache.get_cache_stats())
    stats["miss_keys"] = llm_cache.get_cache_miss_keys()
    print(json.dumps(stats))
    return 0


sys.exit(asyncio.run(main()))
"""


class _Recorder:
    """Stands in for an AsyncOpenAI client answering one canned reply."""

    class chat:
        class completions:
            @staticmethod
            async def create(**kwargs: object) -> str:
                return "cassette answer"


def _zeros() -> dict[str, int]:
    return dict.fromkeys(_COUNTERS, 0)


@contextmanager
def _counters_as_they_were() -> Iterator[None]:
    """Put the process's cache counters back on exit."""
    import argumentation_analysis.services.llm_cache as llm_cache

    counters = llm_cache._cache_stats
    before = {name: getattr(counters, name) for name in _COUNTERS}
    keys = list(counters.miss_keys)
    try:
        yield
    finally:
        for name, value in before.items():
            setattr(counters, name, value)
        counters.miss_keys[:] = keys


def _run_child(
    cache: Path, plan: str, die: bool = False
) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env.update({"LLM_CACHE_MODE": "replay", "LLM_CACHE_DIR": str(cache)})
    if die:
        env["CHILD_DIE"] = "1"
    return subprocess.run(
        [sys.executable, "-c", _CHILD, plan],
        cwd=REPO,
        env=env,
        capture_output=True,
        text=True,
        timeout=300,
    )


def _own_figures(child: subprocess.CompletedProcess) -> dict[str, Any]:
    """What the child says it counted: the last line of its output."""
    return json.loads(child.stdout.strip().splitlines()[-1])


class _Band:
    """A started band session."""

    def __init__(self, root: Path) -> None:
        self.cache = root / "cache"
        self.events = replay_stats_plugin._child_events_dir
        self.stats = root / "stats.json"

    def finish(self) -> dict[str, Any]:
        """End the session and read the figures the gate will read."""
        replay_stats_plugin.pytest_sessionfinish(None, 0)
        return json.loads(self.stats.read_text(encoding="utf-8"))


@pytest.fixture
def start_band(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    """Start a band session on ``tmp_path`` when called; released at teardown.

    A cassette is recorded before the session starts, never under it: the
    record path counts in the process that runs it, and that process is the
    session here.
    """
    monkeypatch.setenv("REPLAY_GATE", "1")
    monkeypatch.setenv(
        replay_stats_plugin._CHILD_EVENTS_ROOT_ENV, str(tmp_path / "events")
    )
    monkeypatch.setenv("REPLAY_STATS_OUT", str(tmp_path / "stats.json"))
    monkeypatch.setenv("LLM_CACHE_MODE", "replay")
    monkeypatch.setenv("LLM_CACHE_DIR", str(tmp_path / "cache"))

    import argumentation_analysis.services.llm_cache as llm_cache

    original_reset = llm_cache.reset_cache_stats
    with (
        _counters_as_they_were(),
        patch.object(replay_stats_plugin, "_SESSION_TOTALS", _zeros()),
        patch.object(replay_stats_plugin, "_SESSION_MISS_KEYS", []),
    ):
        try:
            yield lambda: (
                replay_stats_plugin.pytest_sessionstart(None),
                _Band(tmp_path),
            )[1]
        finally:
            replay_stats_plugin._release_band_env()
            llm_cache.reset_cache_stats = original_reset


async def _record(cache: Path, monkeypatch: pytest.MonkeyPatch, content: str) -> None:
    """Record the cassette of one request through the real record path.

    The usage ledger is not the subject here: it stays as it was.
    """
    import argumentation_analysis.services.llm_cache as llm_cache

    monkeypatch.setenv("LLM_CACHE_DIR", str(cache))
    monkeypatch.setenv("LLM_CACHE_MODE", "record")
    with patch.object(llm_cache, "_account_raw_usage"):
        await llm_cache.cached_raw_chat_completion(
            _Recorder(),
            model="band-child",
            messages=[{"role": "user", "content": content}],
        )
    llm_cache.reset_raw_cache()
    monkeypatch.setenv("LLM_CACHE_MODE", "replay")


def test_a_child_that_misses_once_raises_the_band_figure_by_one(
    start_band: Any, capsys: pytest.CaptureFixture[str]
) -> None:
    """Definition of done 1 and 3: under its own key, and by exactly one."""
    band = start_band()
    child = _run_child(band.cache, "never-recorded")
    assert child.returncode == 0, child.stderr
    own = _own_figures(child)
    # The child did miss: that is its own statement, not the session's guess.
    assert (own["miss_replay"], len(own["miss_keys"])) == (1, 1)

    stats = band.finish()
    assert stats["miss_replay"] == 1
    assert stats["miss_keys"] == own["miss_keys"]
    assert stats["children"]["reporting"] == 1
    printed = capsys.readouterr().out
    assert "live=0 hit=0 miss_record=0 miss_replay=1" in printed
    assert f"miss_replay key={own['miss_keys'][0]} (child process)" in printed


async def test_a_child_served_from_the_cache_counts_as_a_hit(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    start_band: Any,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Hits travel the same way: the band's ``hit`` is the whole session's."""
    cache = tmp_path / "cache"
    await _record(cache, monkeypatch, "known")
    band = start_band()
    child = _run_child(band.cache, "known,never-recorded,known")
    assert child.returncode == 0, child.stderr
    own = _own_figures(child)
    assert (own["hit"], own["miss_replay"]) == (2, 1)

    stats = band.finish()
    assert {name: stats[name] for name in _COUNTERS} == {
        "hit": 2,
        "miss_record": 0,
        "miss_replay": 1,
        "live": 0,
    }
    assert stats["children"]["hit"] == 2
    assert stats["miss_keys"] == own["miss_keys"]
    printed = capsys.readouterr().out
    assert "live=0 hit=2 miss_record=0 miss_replay=1" in printed
    assert (
        "of which 1 child process(es): live=0 hit=2 miss_record=0 miss_replay=1"
        in printed
    )


def test_a_child_killed_right_after_its_miss_is_still_reported(start_band: Any) -> None:
    """The event is written as it is counted, not on the child's way out."""
    band = start_band()
    child = _run_child(band.cache, "never-recorded", die=True)
    assert child.returncode == 3
    stats = band.finish()
    assert stats["miss_replay"] == 1
    assert stats["children"]["reporting"] == 1


def test_children_running_at_the_same_time_each_keep_their_own_key(
    start_band: Any,
) -> None:
    """One file per child: concurrent children cannot overwrite each other."""
    band = start_band()
    with ThreadPoolExecutor(max_workers=2) as pool:
        runs = [pool.submit(_run_child, band.cache, name) for name in ("one", "two")]
        children = [run.result() for run in runs]
    assert [child.returncode for child in children] == [0, 0]
    own_keys = [_own_figures(child)["miss_keys"] for child in children]
    assert len(set(own_keys[0] + own_keys[1])) == 2  # two different requests

    stats = band.finish()
    assert stats["miss_replay"] == 2
    assert sorted(stats["miss_keys"]) == sorted(own_keys[0] + own_keys[1])
    assert stats["children"]["reporting"] == 2


def test_without_a_child_the_figures_are_the_session_s_own(start_band: Any) -> None:
    """The session is not a child of itself: counted here, written nowhere."""
    import argumentation_analysis.services.llm_cache as llm_cache

    band = start_band()
    llm_cache._cache_stats.count("miss_replay", "0" * 16)
    stats = band.finish()
    assert (stats["miss_replay"], stats["miss_keys"]) == (1, ["0" * 16])
    assert stats["children"] == {
        "reporting": 0,
        "malformed_lines": 0,
        "miss_keys": [],
        "hit": 0,
        "miss_record": 0,
        "miss_replay": 0,
        "live": 0,
    }
    assert list(band.events.iterdir()) == []


def test_the_band_variables_leave_the_environment_with_the_session(
    start_band: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Children read them from the environment: none outlives the session."""
    monkeypatch.setenv(replay_stats_plugin._CHILD_EVENTS_DIR_ENV, "set-before")
    band = start_band()
    assert os.environ[replay_stats_plugin._CHILD_EVENTS_DIR_ENV] == str(band.events)
    assert os.environ[replay_stats_plugin._SESSION_PID_ENV] == str(os.getpid())
    band.finish()
    # A value the session found is put back; one it created is removed.
    assert os.environ[replay_stats_plugin._CHILD_EVENTS_DIR_ENV] == "set-before"
    assert replay_stats_plugin._SESSION_PID_ENV not in os.environ


def test_an_unreadable_event_line_is_counted_not_dropped(start_band: Any) -> None:
    band = start_band()
    (band.events / "424242.jsonl").write_text(
        'not an event\n["live"]\n', encoding="utf-8"
    )
    stats = band.finish()
    assert stats["children"]["malformed_lines"] == 1
    assert stats["children"]["reporting"] == 1
    assert stats["live"] == 1


def test_a_process_under_the_session_writes_what_it_counts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import argumentation_analysis.services.llm_cache as llm_cache

    monkeypatch.setenv(llm_cache.CHILD_EVENTS_DIR_ENV, str(tmp_path))
    monkeypatch.setenv(llm_cache.SESSION_PID_ENV, str(os.getpid() + 1))
    with _counters_as_they_were():
        llm_cache._cache_stats.count("hit")
        llm_cache._cache_stats.count("miss_replay", "abcdef0123456789")
        assert llm_cache.get_cache_miss_keys()[-1] == "abcdef0123456789"
    written = (tmp_path / f"{os.getpid()}.jsonl").read_text(encoding="utf-8")
    assert [json.loads(line) for line in written.splitlines()] == [
        ["hit"],
        ["miss_replay", "abcdef0123456789"],
    ]


def test_an_outcome_the_band_cannot_read_never_changes_the_caller(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    import argumentation_analysis.services.llm_cache as llm_cache

    blocker = tmp_path / "blocker"
    blocker.write_text("", encoding="utf-8")
    # Under a file: nothing can be written there.
    monkeypatch.setenv(llm_cache.CHILD_EVENTS_DIR_ENV, str(blocker / "events"))
    monkeypatch.setenv(llm_cache.SESSION_PID_ENV, "1")
    monkeypatch.setattr(llm_cache, "_event_file_unwritable", None)
    hits_before = llm_cache.get_cache_stats()["hit"]
    with _counters_as_they_were(), caplog.at_level(logging.WARNING, logger="LLMCache"):
        llm_cache._cache_stats.count("hit")
        llm_cache._cache_stats.count("hit")
        assert llm_cache.get_cache_stats()["hit"] == hits_before + 2
    said = [r for r in caplog.records if "band event not written" in r.getMessage()]
    assert len(said) == 1  # once per process, not once per outcome
