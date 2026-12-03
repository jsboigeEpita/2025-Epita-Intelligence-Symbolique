"""#3718 — the rekey script refuses what it cannot prove, and says so.

Four gaps the coordinator's review of #3715 found, of which three are guards:

- ``--scratch-dir tests/fixtures/llm_cassettes`` used to wipe the tracked set
  before the capture; a scratch dir that is inside the set, or that holds a
  ``MANIFEST.json``, is now refused before any removal;
- a capture with zero misses printed ``moved: 0`` and exited 0 — a run that
  never exercised the population read as success;
- ``_neutralise_dotenv`` swallowed every exception, so a failed ``import
  dotenv`` let the seat's ``.env`` reach the keys silently.

Witnesses never touch the tracked set: the scratch dirs are temporary copies,
and the capture step is replaced by a recorder, so a missing guard reddens
instead of running.
"""

import json
import sys

import pytest

from scripts.cassettes import rekey_capture
from scripts.cassettes import rekey_sk_completion_cap_3685 as rekey


def _capture_must_not_run(monkeypatch):
    """Replace the capture by a tripwire: the guards must refuse first."""
    seen = []

    def tripwire(scratch):
        seen.append(scratch)
        raise AssertionError("the capture ran — no guard refused the scratch dir")

    monkeypatch.setattr(rekey, "_capture", tripwire)
    return seen


def test_a_scratch_dir_inside_the_tracked_set_is_refused(monkeypatch, capsys):
    """``--scratch-dir tests/fixtures/llm_cassettes`` would ``rmtree`` the
    tracked cassettes before the capture. Refused, and the capture never runs."""
    seen = _capture_must_not_run(monkeypatch)
    inside = rekey.FIXTURES_DIR / "scratch_3718_never_created"

    rc = rekey.main(["--scratch-dir", str(inside)])

    assert rc != 0
    assert seen == []
    assert str(rekey.FIXTURES_DIR.resolve()) in capsys.readouterr().err
    assert not inside.exists()


def test_a_scratch_dir_holding_a_manifest_is_refused(tmp_path, monkeypatch, capsys):
    """A directory that carries a ``MANIFEST.json`` is a cassette set, not
    scratch. Witnessed on a temporary copy, never on the tracked set."""
    seen = _capture_must_not_run(monkeypatch)
    copy = tmp_path / "cassette_set"
    copy.mkdir()
    (copy / "MANIFEST.json").write_text("{}", encoding="utf-8")
    kept = copy / "cassette.json"
    kept.write_text("{}", encoding="utf-8")

    rc = rekey.main(["--scratch-dir", str(copy)])

    assert rc != 0
    assert seen == []
    assert kept.exists()
    assert str(copy) in capsys.readouterr().err


def test_zero_misses_is_a_refusal(tmp_path, monkeypatch, capsys):
    """A capture that moved 0 cassettes out of 0 seen proves nothing: the
    script refuses instead of printing success."""
    report = tmp_path / "capture.json"
    report.write_text(json.dumps({"misses": [], "records": []}), encoding="utf-8")
    stats = tmp_path / "replay_stats.json"
    monkeypatch.setattr(rekey, "_capture", lambda scratch: (report, stats))

    rc = rekey.main(["--scratch-dir", str(tmp_path / "scratch")])

    assert rc != 0
    assert "0 miss" in capsys.readouterr().err.lower()


def test_neutralise_dotenv_names_an_import_failure(monkeypatch):
    """A failed ``import dotenv`` must not let the seat's ``.env`` through
    silently: it raises, named."""
    monkeypatch.setitem(sys.modules, "dotenv", None)

    with pytest.raises(RuntimeError, match="dotenv"):
        rekey_capture._neutralise_dotenv()
