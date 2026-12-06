"""#3878 — the guard on committed documents: no living document writes a line
number inside a link URL.

A line number inside a link URL is not a line pointer, it is a broken path:
on GitHub a relative link is resolved against the document's directory, so
``:1`` is part of the path and the link resolves nowhere. The rule of #3794
does not cover it -- that rule drops a number only where the citing line
names an identifier defined in the cited file, and most of these lines name
none.

``scripts/security/verify_committed_link_numbers.py`` reads the outcome from
the index (``git grep --cached``), compares it with
``link_number_census.txt`` (``path<TAB>count``), and the census only shrinks.
The baseline is **zero**: the family was repaired in full on 2026-12-06, so
the census is empty and any new numbered URL is red on the day it is written.

The witnesses below build real commits in a temporary repository, so the
reader is exercised on what git actually stores rather than on a hand-made
table. They pass an explicit ceiling to the judge, because the census of the
repository itself is empty: the discipline (a path not in the census reddens,
a higher count reddens, a stale entry reddens) is exercised on a census that
holds something.

Seat free: a temporary directory, git, no network, no key.
"""

from __future__ import annotations

import importlib
import os
import subprocess
from pathlib import Path

import pytest

guard = importlib.import_module("scripts.security.verify_committed_link_numbers")

REPO_ROOT = Path(__file__).resolve().parents[4]

NUMBERED = "see [the worker](./worker.py:42) for the call\n"
TWO_ON_ONE_LINE = "see [a](./worker.py:42) and [b](./worker.ts:7) on one line\n"
A_RANGE = "see [the worker](./worker.py:42-57) for the call\n"
A_REFERENCE_DEFINITION = "[the worker]: ./worker.py:42\n"
NUMBER_IN_TEXT = "see [`worker.py:42`](./worker.py) for the call\n"
PORT_IN_URL = "see [the server](http://localhost:8000/docs) for the call\n"
NO_NUMBER = "the worker calls the helper\n"

# Variables that would point the fixture's git at another repository.
_SCRUBBED = (
    "GIT_DIR",
    "GIT_INDEX_FILE",
    "GIT_WORK_TREE",
    "GIT_OBJECT_DIRECTORY",
    "GIT_CONFIG",
)


def _git(repo: Path, *args: str) -> bytes:
    """Run git in the fixture repository, with the seat's settings out of it."""
    env = {k: v for k, v in os.environ.items() if k not in _SCRUBBED}
    proc = subprocess.run(
        [
            "git",
            "-C",
            str(repo),
            "-c",
            "core.autocrlf=false",
            "-c",
            "commit.gpgsign=false",
            "-c",
            "core.hooksPath=" + str(repo / ".no-hooks"),
            "-c",
            "user.name=guard-3878",
            "-c",
            "user.email=guard-3878@example.invalid",
            *args,
        ],
        capture_output=True,
        env=env,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr.decode("utf-8", "replace")
    return proc.stdout


def _commit(repo: Path, name: str, text: str) -> None:
    target = repo / name
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8", newline="\n")
    _git(repo, "add", "--", name)
    _git(repo, "commit", "-q", "-m", f"add {name}")


def _judge(repo: Path, census: dict[str, int], ceiling: int = 0):
    """Judge the index of the fixture repository against a census.

    The ceiling is explicit: the census of the repository is empty, so a
    witness that holds an entry would be a violation there.
    """
    return guard.judge(guard.read_index_links(repo), census, ceiling)


@pytest.fixture()
def repo(tmp_path: Path) -> Path:
    """One living document with a numbered link URL, and the classes around it."""
    _git(tmp_path, "init", "-q")
    _commit(tmp_path, "docs/architecture/live.md", NUMBERED)
    return tmp_path


def test_a_matching_census_passes(repo: Path) -> None:
    report = _judge(repo, {"docs/architecture/live.md": 1}, ceiling=1)
    assert report.living_files == 1
    assert report.numbered_urls == 1
    assert report.ok


def test_two_urls_on_one_line_count_two(repo: Path) -> None:
    # The unit of the issue is the occurrence, not the line.
    _commit(repo, "docs/architecture/two.md", TWO_ON_ONE_LINE)
    counts = guard.read_index_links(repo)
    assert counts["docs/architecture/two.md"] == 2
    assert _judge(repo, {"docs/architecture/live.md": 1}, ceiling=1).new == (
        ("docs/architecture/two.md", 2),
    )


def test_a_range_is_a_numbered_url(repo: Path) -> None:
    _commit(repo, "docs/architecture/range.md", A_RANGE)
    assert _judge(repo, {"docs/architecture/live.md": 1}, ceiling=1).new == (
        ("docs/architecture/range.md", 1),
    )


def test_a_reference_definition_is_a_numbered_url(repo: Path) -> None:
    # The other markdown form of a link: the target is the same URL.
    _commit(repo, "docs/architecture/ref.md", A_REFERENCE_DEFINITION)
    assert _judge(repo, {"docs/architecture/live.md": 1}, ceiling=1).new == (
        ("docs/architecture/ref.md", 1),
    )


def test_a_new_numbered_url_in_a_living_document_reddens(repo: Path) -> None:
    # The born-red witness: a numbered URL appears, the guard reddens.
    _commit(repo, "docs/guides/new.md", NUMBERED)
    report = _judge(repo, {"docs/architecture/live.md": 1}, ceiling=1)
    assert report.new == (("docs/guides/new.md", 1),)
    assert not report.ok


def test_a_readme_is_a_living_document(repo: Path) -> None:
    _commit(repo, "README.md", NUMBERED)
    _commit(repo, "argumentation_analysis/plugins/README.md", NUMBERED)
    report = _judge(repo, {"docs/architecture/live.md": 1}, ceiling=1)
    assert report.new == (
        ("README.md", 1),
        ("argumentation_analysis/plugins/README.md", 1),
    )


def test_a_dated_record_is_out_of_scope(repo: Path) -> None:
    _commit(repo, "docs/reports/record.md", NUMBERED)
    _commit(repo, "docs/archives/old/README.md", NUMBERED)
    report = _judge(repo, {"docs/architecture/live.md": 1}, ceiling=1)
    assert report.new == ()
    assert report.ok


def test_a_number_in_the_text_with_a_plain_url_is_not_counted(repo: Path) -> None:
    # The sibling form, which the rule of #3794 governs: fine.
    _commit(repo, "docs/technical/text.md", NUMBER_IN_TEXT)
    assert _judge(repo, {"docs/architecture/live.md": 1}, ceiling=1).new == ()


def test_a_port_in_a_url_is_not_counted(repo: Path) -> None:
    _commit(repo, "docs/technical/port.md", PORT_IN_URL)
    assert _judge(repo, {"docs/architecture/live.md": 1}, ceiling=1).new == ()


def test_a_document_that_links_nothing_is_not_counted(repo: Path) -> None:
    _commit(repo, "docs/technical/plain.md", NO_NUMBER)
    assert _judge(repo, {"docs/architecture/live.md": 1}, ceiling=1).new == ()


def test_a_higher_count_reddens(repo: Path) -> None:
    _commit(repo, "docs/architecture/live.md", NUMBERED + TWO_ON_ONE_LINE)
    report = _judge(repo, {"docs/architecture/live.md": 1}, ceiling=1)
    assert report.higher == (("docs/architecture/live.md", 3, 1),)
    assert not report.ok


def test_a_lower_count_reddens_until_it_is_written_down(repo: Path) -> None:
    _commit(repo, "docs/architecture/live.md", NO_NUMBER)
    report = _judge(repo, {"docs/architecture/live.md": 1}, ceiling=1)
    assert report.stale == (("docs/architecture/live.md", 1, 0),)
    assert not report.ok
    assert _judge(repo, {}, ceiling=0).ok


def test_the_index_is_read_never_the_working_tree(repo: Path) -> None:
    # A numbered URL written in the working tree and never added is invisible.
    (repo / "docs/architecture/live.md").write_text(
        NO_NUMBER + NUMBERED, encoding="utf-8", newline="\n"
    )
    assert _judge(repo, {"docs/architecture/live.md": 1}, ceiling=1).ok
    # A numbered URL committed and edited away in the working tree stays counted.
    (repo / "docs/architecture/live.md").write_text(
        NO_NUMBER, encoding="utf-8", newline="\n"
    )
    assert _judge(repo, {}, ceiling=0).new == (("docs/architecture/live.md", 1),)


def test_the_census_only_shrinks() -> None:
    # A census at the ceiling, matched exactly by the index: clean.
    counts = {f"docs/architecture/entry{i}.md": 1 for i in range(3)}
    assert guard.judge(counts, counts, ceiling=3).ok
    # One entry more reddens, even if that entry is matched: the total only falls.
    grown = {**counts, "docs/architecture/one-more.md": 1}
    report = guard.judge({**counts, "docs/architecture/one-more.md": 1}, grown, 3)
    assert report.census_too_large
    assert not report.ok


def test_the_baseline_of_the_repository_is_zero() -> None:
    # The family was repaired in full: the census is empty, so any entry in it
    # is a violation of its own -- the baseline may only shrink.
    assert guard.CENSUS_CEILING == 0
    report = guard.judge({}, {"docs/architecture/live.md": 1}, ceiling=0)
    assert report.census_too_large
    assert not report.ok


def test_a_census_that_lists_a_path_twice_is_an_error() -> None:
    with pytest.raises(guard.GuardError):
        guard.parse_census(
            "docs/architecture/live.md\t1\ndocs/architecture/live.md\t2\n"
        )


def test_a_malformed_census_line_is_an_error() -> None:
    with pytest.raises(guard.GuardError):
        guard.parse_census("docs/architecture/live.md 3\n")


def test_parse_census_ignores_comments_and_blank_lines() -> None:
    entries, sorted_ok = guard.parse_census(
        "# a comment\n\ndocs/a.md\t2\n  \ndocs/b.md\t1\n"
    )
    assert entries == {"docs/a.md": 2, "docs/b.md": 1}
    assert sorted_ok
    _, unsorted = guard.parse_census("docs/b.md\t1\ndocs/a.md\t2\n")
    assert not unsorted


# --------------------------------------------------------------------------
# the repository itself
# --------------------------------------------------------------------------
def test_no_living_document_writes_a_numbered_link_url() -> None:
    counts = guard.read_index_links(REPO_ROOT)
    census, sorted_ok = guard.load_census()
    report = guard.judge(counts, census)
    print(
        f"markdown files with numbered URLs={len(counts)} "
        f"living={report.living_files} urls={report.numbered_urls} "
        f"census={report.census_size}/{report.census_urls} "
        f"ceiling={guard.CENSUS_CEILING}"
    )
    assert not report.new, (
        "living document(s) writing a line number inside a link URL and not "
        "in the census:\n  "
        + "\n  ".join(f"{p} ({n})" for p, n in report.new)
        + "\nDrop the number from the URL; do not add the file to the census."
    )
    assert not report.higher, (
        "living document(s) with more numbered URLs than the census:\n  "
        + "\n  ".join(f"{p} ({n} > {c})" for p, n, c in report.higher)
        + "\nA link URL never carries a line number."
    )
    assert not report.stale, (
        "stale census entries -- write the lower number down in this commit:\n  "
        + "\n  ".join(f"{p} ({c} > {n})" for p, c, n in report.stale)
    )
    assert not report.census_too_large, (
        f"the census holds {report.census_urls} numbered URLs, more than the "
        f"ceiling {guard.CENSUS_CEILING}: it only shrinks"
    )
    assert sorted_ok, (
        "the census file is not sorted by path: one entry per path, sorted, so "
        "two branches that remove different entries merge without a conflict"
    )
