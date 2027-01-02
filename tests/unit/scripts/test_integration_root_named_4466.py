# -*- coding: utf-8 -*-
"""#4466 — every test file under ``tests/integration/`` is run by the gate.

Measured on 02/01 while working on #4454: the gate's pytest line
(``.github/workflows/ci.yml``) runs eight sub-directories of
``tests/integration/`` whole and names fourteen files at its root. Two files
were in neither list — they had been run by hand, never by the gate, so a
green gate said nothing about them. One of them is moved into a named
directory by this pull request; the other is moved by #4463.

The guard reads the gate's own line — the argument list it is — and compares
it with the tracked tree. One notion carries the whole comparison: **the test
files the gate does not run**. A file is run when the line names it, or when
the line names the directory that holds it.

- a file the gate does not run must be declared in ``KNOWN_GAPS``, with the
  reason it is not run and the ticket that carries the decision;
- a declaration that no longer covers an unrun file is stale: the debt is
  paid, the entry must go. A declaration whose state is ``closing`` is
  tolerated either way — the pull request that closes it is named, and it
  has not merged yet.

``KNOWN_GAPS`` is a triage table, not an approval: an entry names the debt
and the ticket that carries it, so the hole is written down instead of
hidden. A new un-run file or directory reddens the guard.

The population is the TRACKED files (#2821): a file not yet committed is
absent from the index, so the guard stays green on a seat and reddens on CI,
where the file exists.

The gate's line is the user's perimeter (#1867): this guard reads it, it never
writes it.
"""

from pathlib import Path

import pytest

from tests.support.tree_walk import iter_tracked_files

REPO = Path(__file__).resolve().parents[3]
WORKFLOW = REPO / ".github" / "workflows" / "ci.yml"
INTEGRATION = REPO / "tests" / "integration"

# The places under ``tests/integration/`` whose test files the gate does not
# run. Each entry names the debt and the ticket that carries it; the reason
# is a sentence, not a link.
#
#   state "open"    — the hole stands; the decision is pending.
#   state "closing" — a named pull request moves it; either state passes.
KNOWN_GAPS = {
    "tests/integration/webapp/": {
        "state": "open",
        "reason": (
            "the seven test files of this directory are not in the gate's "
            "pytest line; naming it there is the user's perimeter (#1867), so "
            "the decision is not taken here"
        ),
        "carried_by": "#4468",
    },
    "tests/integration/test_external_modal_solver_decides_2993.py": {
        "state": "closing",
        "reason": (
            "moved to tests/integration/orchestration/ by #4463, a directory "
            "the gate runs; the move is not merged yet"
        ),
        "carried_by": "#4463",
    },
}


def _gate_paths() -> tuple:
    """The paths the gate's pytest line names: ``(directories, files)``.

    The line is the one that starts the suite of the gate — the one naming
    ``tests/unit/``. If it cannot be found, or if several lines claim it, the
    guard fails loudly: a guard that reads nothing decides nothing.
    """
    lines = [
        line.strip()
        for line in WORKFLOW.read_text(encoding="utf-8").splitlines()
        if "pytest " in line and "tests/unit/" in line
    ]
    assert len(lines) == 1, (
        f"expected exactly one gate pytest line naming tests/unit/, found "
        f"{len(lines)} — the guard cannot read the line it compares"
    )
    tokens = lines[0].split()
    start = tokens.index("pytest") + 1
    named = []
    for token in tokens[start:]:
        if token.startswith("-"):
            break
        named.append(token)
    directories = {token for token in named if token.endswith("/")}
    files = {token for token in named if token.endswith(".py")}
    return directories, files


def _tracked_test_files() -> list:
    """The tracked test files under ``tests/integration/``, as relative paths.

    The collection rule is the one of ``pytest.ini`` — ``test_*.py`` and
    ``*_test.py`` — so the population is the one the collector would pick.
    """
    found = []
    for path in iter_tracked_files(INTEGRATION, "*.py"):
        name = path.name
        if not (name.startswith("test_") or name.endswith("_test.py")):
            continue
        found.append(path.relative_to(REPO).as_posix())
    return sorted(found)


def _unrun_files() -> list:
    """The tracked test files the gate does not run.

    A file is run when the line names it, or when the line names one of its
    ancestor directories — a named directory is run whole, with everything it
    holds. Everything else is invisible to the gate.
    """
    directories, files = _gate_paths()
    unrun = []
    for rel in _tracked_test_files():
        if rel in files:
            continue
        parts = rel.split("/")
        ancestors = ["/".join(parts[:index]) + "/" for index in range(1, len(parts))]
        if any(ancestor in directories for ancestor in ancestors):
            continue
        unrun.append(rel)
    return unrun


def _covers(entry: str, rel: str) -> bool:
    """Whether the declared gap ``entry`` covers the un-run file ``rel``."""
    if entry.endswith("/"):
        return rel.startswith(entry)
    return rel == entry


class TestTheGateLineIsRead:
    def test_the_line_is_read(self) -> None:
        directories, files = _gate_paths()
        assert "tests/unit/" in directories, (
            "the gate's line does not name tests/unit/ — the parsed line is "
            f"not the gate's suite line: {sorted(directories)[:5]}"
        )
        assert files, "the gate's line names no file — the parse is empty"

    def test_the_population_is_not_empty(self) -> None:
        assert _tracked_test_files(), (
            "no tracked test file under tests/integration/ — the index read "
            "is empty, so the guard would decide nothing"
        )


class TestEveryTestFileIsRun:
    def test_no_unrun_test_file_is_undeclared(self) -> None:
        unrun = _unrun_files()
        undeclared = [
            rel for rel in unrun if not any(_covers(entry, rel) for entry in KNOWN_GAPS)
        ]
        assert not undeclared, (
            f"test file(s) the gate never runs: {undeclared} — move them into "
            "a directory the gate runs, or name them in the gate's pytest "
            "line (#4466)"
        )


class TestTheDeclaredGaps:
    def test_every_gap_states_its_reason_and_its_ticket(self) -> None:
        for entry, declaration in KNOWN_GAPS.items():
            reason = declaration.get("reason", "")
            assert reason.strip(), f"{entry} is declared without a reason"
            assert "http" not in reason, (
                f"{entry} points at a URL instead of a ticket — the reason is "
                "carried by an issue, not by a link"
            )
            assert str(declaration.get("carried_by", "")).startswith(
                "#"
            ), f"{entry} does not name the ticket that carries it (#4466)"
            assert declaration.get("state") in {"open", "closing"}, (
                f"{entry} has an unknown state {declaration.get('state')!r} — "
                "the states are 'open' and 'closing' (#4466)"
            )

    def test_an_open_gap_still_covers_an_unrun_file(self) -> None:
        """A debt that is paid must leave the table, not sit in it."""
        unrun = _unrun_files()
        stale = [
            entry
            for entry, declaration in KNOWN_GAPS.items()
            if declaration.get("state") == "open"
            and not any(_covers(entry, rel) for rel in unrun)
        ]
        assert not stale, (
            f"KNOWN_GAPS declares {stale} that covers no un-run file any "
            "more — the hole is closed, remove the entry (#4466)"
        )

    def test_a_closing_gap_is_either_at_its_place_or_gone(self) -> None:
        """A ``closing`` gap waits for its pull request: both states pass.

        The file may still sit where the gate does not run it (the pull
        request has not merged) or have moved into a named directory (it has).
        What it may not do is disappear, or land in a place the gate still
        does not run.
        """
        directories, files = _gate_paths()
        for entry, declaration in KNOWN_GAPS.items():
            if declaration.get("state") != "closing":
                continue
            rel = entry.rstrip("/")
            parent = rel.rsplit("/", 1)[0] + "/"
            still_here = rel in _tracked_test_files()
            moved = parent in directories
            named = rel in files
            assert still_here or moved or named, (
                f"{entry} is declared as closing but the file is neither at "
                "its place nor in a place the gate runs — the declaration "
                "does not describe the tree (#4466)"
            )


@pytest.mark.parametrize("entry", sorted(KNOWN_GAPS))
def test_a_gap_is_written_in_the_guard(entry: str) -> None:
    """Each declared gap names the ticket that carries it."""
    assert KNOWN_GAPS[entry]["carried_by"].startswith(
        "#"
    ), f"{entry} does not name the ticket that carries the decision (#4466)"
