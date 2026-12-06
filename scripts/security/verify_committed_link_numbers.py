#!/usr/bin/env python3
"""The guard on committed documents: no living document's link URL carries a
line number (#3878).

The defect this exists for
--------------------------
A markdown link whose **URL** carries a line number resolves nowhere::

    [`test_jvm_stability.py`](tests/integration/jpype_tweety/test_jvm_stability.py:1)

On GitHub a relative link is resolved against the document's directory; ``:1``
is not an anchor, it is part of the path. The link is **dead**, whatever the
cited file's existence, while the number reads as a precise pointer to a
statement.

#3878 counted the family on ``main`` ``2e60f8084``: 116 occurrences in 26
documents, under the issue's ten-extension pattern. The whole family is
larger -- ``.md:60`` and a directory written ``communication/:1`` are the
same defect -- and it also reached the non-dated documents the issue's
instrument had left outside both of its classes (``docs/projets/``,
``docs/integration/``, ``docs/reference/``).

Measured on ``main`` ``6b3fbd134`` and repaired by the tranche of #3878:
**385 occurrences in 30 living documents**, plus **98 in 8 further
non-dated documents**. Every one of them now resolves: the ``:N`` left the
URL and **nothing replaced it** -- no ``#LN`` anchor, no added name.

The rule
--------
**No living document writes a line number inside a link URL.**

* Living documents: every tracked markdown that is **not** a dated record.
  ``docs/reports/`` and ``docs/archives/`` are out of scope: their numbers
  recorded their date. This is wider than the classes of
  ``verify_committed_line_citations.py`` (``docs/architecture/``,
  ``docs/guides/``, ``docs/technical/`` and the README files), and it is
  wider on purpose: a broken path is broken wherever the reader finds it.
* The index is what is read -- ``git grep --cached`` -- so the verdict does
  not depend on the working tree.
* The pattern is a markdown link whose URL ends with ``:N`` or ``:N-M``; the
  number written in the link **text** with a plain URL is fine and is not
  counted (that is the sibling form, and the rule of #3794 governs it).
* The census only shrinks:

  - a living document that writes a numbered URL and is not in the census
    reddens;
  - a living document whose count is higher than its entry reddens;
  - an entry whose count is higher than the document's reddens, until the
    lower number is written down in the same commit;
  - the census holds at most ``CENSUS_CEILING`` numbered URLs in total.

The baseline is **zero**: the family was repaired in full, so the census is
empty and any new numbered URL is red on the day it is written. The
discipline is the one of ``verify_committed_line_citations.py`` -- a baseline
that can only shrink -- with the baseline at its floor.

Exit codes: ``0`` clean, ``1`` violations found, ``2`` the guard could not run
(not a git checkout, git unavailable, unreadable census).

Usage::

    python scripts/security/verify_committed_link_numbers.py
    python scripts/security/verify_committed_link_numbers.py --verbose
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping

REPO_ROOT = Path(__file__).resolve().parents[2]
CENSUS_FILE = Path(__file__).with_name("link_number_census.txt")

# A markdown link whose URL ends with a line number, in both forms: the
# inline link (``[text](url)``) and the reference definition (``[text]: url``).
# The URL may not carry a colon of its own (``:12`` is the only one), so a
# scheme (``http:``, ``mailto:``) or a port never matches.
LINK_NUMBER_PATTERN = (
    r"(\[[^][]*\]\([^):]*:[0-9]+(-[0-9]+)?[^)]*\))"
    r"|(^\s{0,3}\[[^][]+\]:\s*[^):]*:[0-9]+(-[0-9]+)?)"
)

# The dated records: their numbers recorded their date.
DATED_PREFIXES = ("docs/reports/", "docs/archives/")

# Measured on ``main`` ``6b3fbd134``: 483 numbered URLs in 38 living
# documents, all repaired by the tranche of #3878. The census never grows
# past this number -- it is zero.
CENSUS_CEILING = 0


class GuardError(RuntimeError):
    """The guard could not run: nothing was measured."""


@dataclass(frozen=True)
class Report:
    """What the index says, compared with the census."""

    living_files: int
    numbered_urls: int
    census_size: int
    census_urls: int
    new: tuple[tuple[str, int], ...]
    higher: tuple[tuple[str, int, int], ...]
    stale: tuple[tuple[str, int, int], ...]
    census_too_large: bool

    @property
    def ok(self) -> bool:
        return not (self.new or self.higher or self.stale or self.census_too_large)


def is_living(path: str) -> bool:
    """Whether a tracked path is a living document.

    A living document is every tracked markdown that is not a dated record.
    The dated directories win over the name: a README under ``docs/reports/``
    or ``docs/archives/`` recorded its date too.
    """
    return not path.startswith(DATED_PREFIXES)


def read_index_links(repo: Path | None = None) -> dict[str, int]:
    """Every tracked markdown file that writes a numbered URL, with its count
    of such URLs, read from the index.

    ``git grep --cached`` searches the index, not the working tree: a link
    written and never added is invisible, and one committed stays counted
    after it is edited away in the working tree.

    ``-o`` prints one line per match, so a line carrying two numbered URLs
    counts twice -- the unit the issue counted.
    """
    target = REPO_ROOT if repo is None else repo
    proc = subprocess.run(
        [
            "git",
            "-C",
            str(target),
            "grep",
            "--cached",
            "-o",
            "-E",
            LINK_NUMBER_PATTERN,
            "--",
            "*.md",
        ],
        capture_output=True,
        check=False,
    )
    # 1 means "no line matched": an empty index of numbered URLs, not a
    # failure.
    if proc.returncode not in (0, 1):
        raise GuardError(
            "git grep --cached failed: "
            + proc.stderr.decode("utf-8", "replace").strip()
        )
    try:
        listing = proc.stdout.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise GuardError(f"git grep output is not UTF-8: {exc}") from exc
    counts: dict[str, int] = {}
    for line in listing.split("\n"):
        if not line:
            continue
        path, separator, _match = line.partition(":")
        if not separator:
            raise GuardError(f"unreadable record: {line[:80]!r}")
        counts[path] = counts.get(path, 0) + 1
    return counts


def parse_census(text: str) -> tuple[dict[str, int], bool]:
    """The census as ``path -> count``, and whether the file is sorted by path.

    Format: one ``path<TAB>count`` per line; a blank line and a ``#`` comment
    are not entries. A malformed line and a path listed twice are errors: a
    repeated path would let one of its two counts stay stale unnoticed.
    """
    entries: dict[str, int] = {}
    for number, line in enumerate(text.split("\n"), 1):
        entry = line.strip()
        if not entry or entry.startswith("#"):
            continue
        path, separator, count = entry.partition("\t")
        if not separator or not path or not count.isdigit():
            raise GuardError(
                f"census line {number}: expected path<TAB>count, read {entry!r}"
            )
        if path in entries:
            raise GuardError(f"census line {number}: {path} is listed twice")
        entries[path] = int(count)
    return entries, list(entries) == sorted(entries)


def load_census(path: Path | None = None) -> tuple[dict[str, int], bool]:
    target = CENSUS_FILE if path is None else path
    try:
        text = target.read_text(encoding="utf-8")
    except OSError as exc:
        raise GuardError(f"the census cannot be read: {exc}") from exc
    return parse_census(text)


def judge(
    counts: Mapping[str, int],
    census: Mapping[str, int],
    ceiling: int = CENSUS_CEILING,
) -> Report:
    """Compare the living documents with the census: new, higher, stale, size.

    ``counts`` is what the index holds; a dated record, or a document that
    writes no numbered URL, is not compared.
    """
    living = {
        path: count for path, count in counts.items() if count > 0 and is_living(path)
    }
    return Report(
        living_files=len(living),
        numbered_urls=sum(living.values()),
        census_size=len(census),
        census_urls=sum(census.values()),
        new=tuple(sorted((p, living[p]) for p in living if p not in census)),
        higher=tuple(
            sorted(
                (p, living[p], census[p])
                for p in living
                if p in census and living[p] > census[p]
            )
        ),
        stale=tuple(
            sorted(
                (p, census[p], living.get(p, 0))
                for p in census
                if living.get(p, 0) < census[p]
            )
        ),
        census_too_large=sum(census.values()) > ceiling,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="list every living document that writes a numbered URL",
    )
    args = parser.parse_args(argv)

    try:
        counts = read_index_links()
        census, sorted_ok = load_census()
        report = judge(counts, census)
    except GuardError as exc:
        print(f"the guard could not run: {exc}", file=sys.stderr)
        return 2

    print(f"living files writing a numbered URL: {report.living_files}")
    print(f"numbered URLs in living documents: {report.numbered_urls}")
    print(
        f"census: {report.census_size} files, {report.census_urls} URLs "
        f"(ceiling {CENSUS_CEILING})"
    )
    print(f"numbered URLs outside the census: {len(report.new)}")
    print(f"counts higher than the census: {len(report.higher)}")
    print(f"stale census entries: {len(report.stale)}")

    if args.verbose:
        for path, count in sorted(counts.items()):
            if is_living(path) and count > 0:
                mark = "census " if path in census else "NEW    "
                print(f"  {mark}{count:4d} {path}")

    for path, count in report.new:
        print(
            f"VIOLATION {path}: {count} link URL(s) carry a line number and "
            "the file is not in the census -- drop the number from the URL; "
            "do not add the file to the census"
        )
    for path, count, listed in report.higher:
        print(
            f"VIOLATION {path}: {count} numbered URL(s), the census holds "
            f"{listed} -- a link URL never carries a line number"
        )
    for path, listed, count in report.stale:
        print(
            f"VIOLATION {path}: the census holds {listed} numbered URL(s), the "
            f"file has {count} -- write the lower number down in this commit"
        )
    if report.census_too_large:
        print(
            f"VIOLATION the census holds {report.census_urls} numbered URLs, "
            f"more than the ceiling {CENSUS_CEILING}: it only shrinks"
        )
    if not sorted_ok:
        print(
            "VIOLATION the census file is not sorted by path: two branches "
            "that remove different entries must merge without a conflict"
        )

    return 0 if report.ok and sorted_ok else 1


if __name__ == "__main__":
    sys.exit(main())
