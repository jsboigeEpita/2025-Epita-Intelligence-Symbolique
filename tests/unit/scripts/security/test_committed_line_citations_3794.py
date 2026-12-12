"""#3794 item 91c — the guard on committed documents: no living document gains
a line-number citation.

A line number names a statement at one commit. #3794 counted 1 656 lines in
193 tracked markdown files citing a code file by line number on ``main``
``47a77bc1b``; one document was checked and its citations rewritten to name
definitions (#3791, #3827). Nothing held the count for the others.

``scripts/security/verify_committed_line_citations.py`` reads the outcome from
the index (``git grep --cached``), compares it with
``line_citation_census.txt`` (``path<TAB>count``, living documents only), and
the census only shrinks.

Measured on ``main`` ``9b7bf5086``: 1 617 lines in 192 tracked markdown files
carry the pattern; 796 of those lines, over 99 files, are in the living
documents the census holds.

Lowered on 2026-12-04 by the (d) tranche of the README family (#3794 item
91d): 711 lines over 98 files, and the ceiling with it.

Lowered on 2026-12-12 by the (d) tranche of the README family under
``argumentation_analysis/`` (#3794 item 171): 487 lines over 65 files, and
the ceiling with it.

The witnesses below build real commits in a temporary repository, so the
reader is exercised on what git actually stores rather than on a hand-made
table.

Seat free: a temporary directory, git, no network, no key.
"""

from __future__ import annotations

import importlib
import os
import subprocess
from pathlib import Path

import pytest

guard = importlib.import_module("scripts.security.verify_committed_line_citations")

REPO_ROOT = Path(__file__).resolve().parents[4]

CITE = "see `worker.py:42` for the call\n"
TWO_ON_ONE_LINE = "see `worker.py:42` and `worker.ts:7` on one line\n"
APPROX = "see `worker.py:~42` for the call\n"
NO_CITE = "the worker calls the helper\n"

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
            "user.name=guard-3794",
            "-c",
            "user.email=guard-3794@example.invalid",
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


def _judge(repo: Path, census: dict[str, int]):
    return guard.judge(guard.read_index_citations(repo), census)


@pytest.fixture()
def repo(tmp_path: Path) -> Path:
    """One living document citing code by line number, and the classes around it."""
    _git(tmp_path, "init", "-q")
    _commit(tmp_path, "docs/architecture/live.md", CITE)
    return tmp_path


def test_a_matching_census_passes(repo: Path) -> None:
    report = _judge(repo, {"docs/architecture/live.md": 1})
    assert report.living_files == 1
    assert report.cited_lines == 1
    assert report.ok


def test_a_line_counts_once_whatever_its_number_of_citations(repo: Path) -> None:
    _commit(repo, "docs/architecture/two.md", TWO_ON_ONE_LINE)
    counts = guard.read_index_citations(repo)
    # ``git grep -c`` counts lines, the unit the issue counts.
    assert counts["docs/architecture/two.md"] == 1
    assert _judge(repo, {"docs/architecture/live.md": 1}).new == (
        ("docs/architecture/two.md", 1),
    )


def test_a_new_citation_in_a_living_document_reddens(repo: Path) -> None:
    # The born-red witness: a citation appears, the guard reddens.
    _commit(repo, "docs/guides/new.md", CITE)
    report = _judge(repo, {"docs/architecture/live.md": 1})
    assert report.new == (("docs/guides/new.md", 1),)
    assert not report.ok


def test_a_citation_in_a_readme_is_a_living_document(repo: Path) -> None:
    _commit(repo, "README.md", CITE)
    _commit(repo, "argumentation_analysis/plugins/README.md", CITE)
    report = _judge(repo, {"docs/architecture/live.md": 1})
    assert report.new == (
        ("README.md", 1),
        ("argumentation_analysis/plugins/README.md", 1),
    )


def test_a_dated_record_and_a_non_living_note_are_out_of_scope(repo: Path) -> None:
    _commit(repo, "docs/reports/record.md", CITE)
    _commit(repo, "docs/archives/old/README.md", CITE)
    _commit(repo, "notes.md", CITE)
    report = _judge(repo, {"docs/architecture/live.md": 1})
    assert report.new == ()
    assert report.ok


def test_the_approximate_form_is_not_counted(repo: Path) -> None:
    _commit(repo, "docs/technical/approx.md", APPROX)
    assert _judge(repo, {"docs/architecture/live.md": 1}).new == ()


def test_a_document_that_cites_nothing_is_not_counted(repo: Path) -> None:
    _commit(repo, "docs/technical/plain.md", NO_CITE)
    assert _judge(repo, {"docs/architecture/live.md": 1}).new == ()


def test_a_higher_count_reddens(repo: Path) -> None:
    _commit(repo, "docs/architecture/live.md", CITE + CITE)
    report = _judge(repo, {"docs/architecture/live.md": 1})
    assert report.higher == (("docs/architecture/live.md", 2, 1),)
    assert not report.ok


def test_a_lower_count_reddens_until_it_is_written_down(repo: Path) -> None:
    _commit(repo, "docs/architecture/live.md", NO_CITE)
    report = _judge(repo, {"docs/architecture/live.md": 1})
    assert report.stale == (("docs/architecture/live.md", 1, 0),)
    assert not report.ok
    assert _judge(repo, {}).ok


def test_the_index_is_read_never_the_working_tree(repo: Path) -> None:
    # A citation written in the working tree and never added is invisible.
    (repo / "docs/architecture/live.md").write_text(
        NO_CITE + "see `worker.py:42`\n", encoding="utf-8", newline="\n"
    )
    assert _judge(repo, {"docs/architecture/live.md": 1}).ok
    # A citation committed and edited away in the working tree stays counted.
    (repo / "docs/architecture/live.md").write_text(
        NO_CITE, encoding="utf-8", newline="\n"
    )
    assert _judge(repo, {}).new == (("docs/architecture/live.md", 1),)


def test_the_census_only_shrinks() -> None:
    # A census at the ceiling, matched exactly by the index: clean.
    counts = {f"docs/architecture/entry{i}.md": 1 for i in range(guard.CENSUS_CEILING)}
    assert guard.judge(counts, counts).ok
    # One entry more reddens, even if that entry is matched: the total only falls.
    grown = {**counts, "docs/architecture/one-more.md": 1}
    report = guard.judge({**counts, "docs/architecture/one-more.md": 1}, grown)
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
def test_no_living_document_cites_code_by_line_number_outside_the_census() -> None:
    counts = guard.read_index_citations(REPO_ROOT)
    census, sorted_ok = guard.load_census()
    report = guard.judge(counts, census)
    print(
        f"markdown files with citations={len(counts)} "
        f"living={report.living_files} lines={report.cited_lines} "
        f"census={report.census_size}/{report.census_lines} "
        f"ceiling={guard.CENSUS_CEILING}"
    )
    assert counts, "git grep --cached listed nothing: nothing was read"
    assert sorted_ok, (
        "the census file is not sorted by path: one entry per path, sorted, so "
        "two branches that remove different entries merge without a conflict"
    )
    assert not report.new, (
        "living document(s) citing a code file by line number and not in the "
        "census:\n  "
        + "\n  ".join(f"{p} ({n})" for p, n in report.new)
        + "\nName the definition and drop the number; do not add the file to "
        "the census."
    )
    assert not report.higher, (
        "living document(s) with more cited lines than the census:\n  "
        + "\n  ".join(f"{p} ({n} > {c})" for p, n, c in report.higher)
        + "\nA new citation names a definition, not a line number."
    )
    assert not report.stale, (
        "stale census entries -- write the lower number down in this commit:\n  "
        + "\n  ".join(f"{p} ({c} > {n})" for p, c, n in report.stale)
    )
    assert not report.census_too_large, (
        f"the census holds {report.census_lines} cited lines, more than the "
        f"ceiling {guard.CENSUS_CEILING}: it only shrinks"
    )
