"""Witness for #3737 — the ``__pycache__`` call of the cleaner reaches a directory's contents.

The defect: ``main()`` hands ``remove_files_from_git_tracking`` the pattern
``*/__pycache__``. Since #3735 git reads the pattern itself, and a pathspec has to
match a whole path: ``*/__pycache__`` names a directory one level down, never a
file *inside* one, at any depth. The call reaches no tracked file.

How it came to be dead is #3737's account (a shell expansion masked it before
#3735); what this file measures is the reach git itself reads.

What it costs: a tracked file under a ``__pycache__`` directory that is not a
``.pyc`` (a ``README.txt``, a ``.pyo``) is reached by no call of the cleaner.

The repair, measured here against a **temporary repository** (the script is copied
into it at its real relative path and run as a subprocess): the call carries the
glob pathspec ``:(glob)**/__pycache__/**``, which reaches the contents of a
``__pycache__`` directory at any depth, the root's included, and nothing outside
one.

Every witness asserts a positive observation: the temporary repository holds the
files the call must untrack, so a run that reached nothing fails.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.unit.scripts.test_cleanup_roots_3726 import _git
from tests.unit.scripts.test_cleanup_untracking_3735 import (
    _lines,
    _repository,
    _run,
    _tracked,
)

#: the repository's own rules (its ``.gitignore``)
RULES = "__pycache__/\n*.py[cod]\n"
#: the repair's pattern, and the one it replaces
GLOB_PATTERN = ":(glob)**/__pycache__/**"
DEAD_PATTERN = "*/__pycache__"
#: tracked, under a ``__pycache__`` directory at depth, and not a ``.pyc``: the
#: file no call reached before the repair
CACHED_README = "deep/pkg/__pycache__/README.txt"
#: tracked, under a ``__pycache__`` directory one level down
CACHED_OPTIMISED = "top/__pycache__/notes.pyo"
#: tracked, under a ``__pycache__`` directory at the root
CACHED_ROOT = "__pycache__/root.txt"
INSIDE = (CACHED_README, CACHED_OPTIMISED, CACHED_ROOT)
#: tracked, under a directory whose name only starts like the pattern's: the
#: call must not reach it
LOOKALIKE = "deep/__pycache__x/keep.txt"


@pytest.fixture()
def repo(tmp_path: Path) -> Path:
    root = _repository(tmp_path, RULES, *INSIDE, LOOKALIKE)
    assert set(INSIDE) | {LOOKALIKE} <= _tracked(
        root
    ), "the witness starts from tracked files"
    return root


# --------------------------------------------------------------------------- #
# The reach — shown by the dry run, done by the run, from either directory
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("caller", ["the root", "a subdirectory"])
def test_the_dry_run_names_what_sits_inside_a_pycache_directory(
    repo: Path, caller: str
) -> None:
    cwd = repo if caller == "the root" else repo / "scripts" / "maintenance"
    before = _tracked(repo)

    result = _run(repo, "--dry-run", cwd=cwd)

    assert result.returncode == 0, result.stderr
    out = result.stdout
    for relative in INSIDE:
        assert _lines(out, "[dry-run] serait retiré du suivi :", relative), out
    assert _lines(
        out,
        f"'{GLOB_PATTERN}' atteint 3 fichier(s) suivi(s) : 3 à retirer, 0 à conserver",
    ), out
    assert LOOKALIKE not in out, "a directory that merely starts like the pattern"
    assert _tracked(repo) == before, "a dry run changes no index"


@pytest.mark.parametrize("caller", ["the root", "a subdirectory"])
def test_the_run_untracks_what_sits_inside_and_keeps_the_lookalike(
    repo: Path, caller: str
) -> None:
    cwd = repo if caller == "the root" else repo / "scripts" / "maintenance"

    result = _run(repo, cwd=cwd)

    assert result.returncode == 0, result.stderr
    for relative in INSIDE:
        assert _lines(result.stdout, "Retiré du suivi :", relative), result.stdout
    tracked = _tracked(repo)
    for relative in INSIDE:
        assert relative not in tracked, f"{relative} is still tracked"
        assert (repo / relative).is_file(), "nothing is deleted from the disk"
    assert LOOKALIKE in tracked, "the call reached outside a __pycache__ directory"


# --------------------------------------------------------------------------- #
# The mutation control: the dead pattern put back
# --------------------------------------------------------------------------- #


def _with_the_dead_pattern(source: str) -> str:
    """The script with ``*/__pycache__`` put back where the repair put the glob.

    Nothing to put back before the repair: the control then skips, so that it is
    never red for a literal the repair has not written yet — the reach witnesses
    above are the ones that are red for the defect.
    """
    if source.count(GLOB_PATTERN) != 1:
        pytest.skip(f"'{GLOB_PATTERN}' is not in the script: nothing to put back")
    return source.replace(GLOB_PATTERN, DEAD_PATTERN)


def test_the_dead_pattern_is_seen_by_the_witness(repo: Path) -> None:
    """The mutation control, re-measured by every run.

    With ``*/__pycache__`` in the copy the temporary repository holds, the
    observations the witnesses above make on the repair are false: the dry run
    names nothing inside a ``__pycache__`` directory, and the run leaves it
    tracked.
    """
    from tests.unit.scripts.test_cleanup_untracking_3735 import SCRIPT_PATH

    target = repo / SCRIPT_PATH
    target.write_bytes(
        _with_the_dead_pattern(target.read_text(encoding="utf-8")).encode("utf-8")
    )

    dry = _run(repo, "--dry-run")

    assert dry.returncode == 0, dry.stderr
    assert _lines(
        dry.stdout, f"Aucun fichier suivi ne correspond à '{DEAD_PATTERN}'."
    ), dry.stdout
    for relative in INSIDE:
        assert relative not in dry.stdout, "the dead pattern reached a file"

    result = _run(repo)

    assert result.returncode == 0, result.stderr
    tracked = _tracked(repo)
    for relative in INSIDE:
        assert relative in tracked, "the dead pattern untracked a file"
    assert _git(repo, "ls-files", "--cached", "--", LOOKALIKE).returncode == 0
