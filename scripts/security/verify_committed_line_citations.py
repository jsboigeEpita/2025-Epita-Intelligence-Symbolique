#!/usr/bin/env python3
"""The guard on committed documents: no living document gains a line-number
citation (#3794, item 91c).

The defect this exists for
--------------------------
A line number names a statement at one commit. #3794 counted 1 656 lines in
193 tracked markdown files citing a code file by line number on ``main``
``47a77bc1b``. One document was checked --
``docs/architecture/NORTHSTAR_GAP_ANALYSIS.md`` -- and its citations were
rewritten to name definitions (#3791, #3827). Every other living document that
cites code this way is in the same position or not, and nothing held the
count.

Measured on ``main`` ``9b7bf5086``: **1 617 lines in 192 tracked markdown
files carry the pattern; 796 of those lines, over 99 files, are in the living
documents this guard covers** (561 in README files, 154 in
``docs/architecture``, 50 in ``docs/guides``, 31 in ``docs/technical``).

Lowered on 2026-12-04 by the (d) tranche of the README family under
``argumentation_analysis/``: **711 lines over 98 files** (476 in README files;
the three ``docs/`` classes are unchanged). 150 citations, on 139 lines of 28
documents, lost their number: each line already named an identifier defined in
the cited file. The other 658 citations of that family stay as they are.

Lowered on 2026-12-04 by the (d) tranche of the ``docs/architecture/`` family:
**651 lines over 94 files** -- 76 citations lost their number, on 63 lines of
15 documents. Lowered on 2026-12-05 by the (d) tranche of the ``docs/guides/``
family: **640 lines over 94 files** -- 14 citations lost their number, on 14
lines of 4 documents. Lowered on 2026-12-05 by the (d) tranche of the
``docs/technical/`` family: **628 lines over 92 files** -- 14 citations lost
their number, on 12 lines of 5 documents (20 occurrences: six of them write the
number both in the link text and in its URL). Lowered on 2026-12-06 by the (d)
tranche of the gap #3868 measured in ``docs/guides/guide_developpeur.md``:
**623 lines over 92 files** -- 8 citations lost their number, on 5 lines of
that document. Same rule in all five: the number goes only where the citing
line already names an identifier defined in the cited file.

Lowered on 2026-12-06 by the tranche of #3878: **518 lines over 65 files**.
The link-URL family -- a link whose URL ends with ``:N`` -- was repaired in
full: a number inside a link URL is not a line pointer, it is a broken path.
The 105 cited lines that left the documents were the ones the URL carried;
the sibling guard ``verify_committed_link_numbers.py`` now reads the same
documents for the other form of the same defect.

Lowered on 2026-12-12 by the (d) tranche of the README family under
``argumentation_analysis/`` (#3794 item 171): **487 lines over 65 files** --
74 citations, on 31 lines of 21 documents, lost their number: each line
already named an identifier defined in the cited file. Same rule as in the
five tranches above; the numbers that were left are the ones whose line
names no identifier of the cited file.

The rule
--------
**No living document cites a code file by line number, outside the census of
the lines that do today.**

* Living documents: ``docs/architecture/``, ``docs/guides/``,
  ``docs/technical/``, and the README files. Dated records
  (``docs/reports/``, ``docs/archives/``) are out of scope: their numbers
  recorded their date.
* The index is what is read -- ``git grep --cached`` -- so the verdict does
  not depend on the working tree.
* The pattern is the issue's: ``name.ext:N`` with the ten extensions, one line
  counted once whatever its number of citations, and the approximate form
  ``name.ext:~N`` not matched.
* The census only shrinks:

  - a path that cites code by line number and is not in the census reddens;
  - a path whose line count is higher than its entry reddens;
  - an entry whose count is higher than the file's reddens, until the lower
    number is written down in the same commit;
  - the census holds at most ``CENSUS_CEILING`` cited lines in total, the
    number measured the day it was written: a new citation passes only by
    raising the ceiling, in a reviewed commit.

What this does not do
---------------------
The living-document citations that name no code identifier beside the number
are read, family by family, not rewritten here (#3794 decision (d),
narrowed). A file of the census is reported, never edited.

Exit codes: ``0`` clean, ``1`` violations found, ``2`` the guard could not run
(not a git checkout, git unavailable, unreadable census).

Usage::

    python scripts/security/verify_committed_line_citations.py
    python scripts/security/verify_committed_line_citations.py --verbose
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping

REPO_ROOT = Path(__file__).resolve().parents[2]
CENSUS_FILE = Path(__file__).with_name("line_citation_census.txt")

# The issue's pattern (#3794), kept verbatim: the same ten extensions, the
# same one-line-counts-once semantics (``git grep -c`` counts lines).
EXTENSIONS = ("py", "ts", "tsx", "js", "java", "yml", "yaml", "json", "toml", "sh")
CITE_PATTERN = r"[A-Za-z0-9_./-]+\.(" + "|".join(EXTENSIONS) + r"):[0-9]+"

# The issue's class of living documents, and the dated records left out.
LIVING_PREFIXES = ("docs/architecture/", "docs/guides/", "docs/technical/")
DATED_PREFIXES = ("docs/reports/", "docs/archives/")

# Measured on ``main`` ``9b7bf5086``: 796 cited lines in living documents.
# Lowered on 2026-12-04 (#3794 item 91d): 711 after the README family,
# 651 after the docs/architecture family.
# Lowered on 2026-12-05 (#3794 item 91e): 640 after the docs/guides family.
# Lowered on 2026-12-06 (#3794 item 91e): 623 after the gap #3868 measured in
# ``docs/guides/guide_developpeur.md``.
# Lowered on 2026-12-06 (#3878): 518 after the link-URL family -- a link URL
# that carries a line number is a broken path, so the number left the URL
# and the citation with it.
# Lowered on 2026-12-12 (#3794 item 171): 487 after the (d) tranche of the
# README family under ``argumentation_analysis/``.
# The census never grows past this number.
# Item 188: architecture citations, 487 -> 485 lines.
# 2026-12-24 (item 188): 479; 485 -> 484 on 12-22 had left the ceiling at 485.
# 2026-12-25 (item 287): 402 after the services README family, where a number
# gives way to the definition that held the line when the citation was written.
# 362 once the numbers on import lines and module comments leave too.
# 2026-12-27 (item 302): 282 after plugin README corrections.
# 2026-12-28 (item 344): 276 after the first reporting anchors.
# 2026-12-29 (item 344): 235 after reporting and core README slices.
# Adapter entry-point anchors: 235 -> 233 cited lines.
CENSUS_CEILING = 233


class GuardError(RuntimeError):
    """The guard could not run: nothing was measured."""


@dataclass(frozen=True)
class Report:
    """What the index says, compared with the census."""

    living_files: int
    cited_lines: int
    census_size: int
    census_lines: int
    new: tuple[tuple[str, int], ...]
    higher: tuple[tuple[str, int, int], ...]
    stale: tuple[tuple[str, int, int], ...]
    census_too_large: bool

    @property
    def ok(self) -> bool:
        return not (self.new or self.higher or self.stale or self.census_too_large)


def is_living(path: str) -> bool:
    """Whether a tracked path is a living document, by the issue's classes.

    A dated record wins over the README name: a README under ``docs/reports/``
    or ``docs/archives/`` recorded its date too.
    """
    if path.startswith(DATED_PREFIXES):
        return False
    if path.startswith(LIVING_PREFIXES):
        return True
    return path.rsplit("/", 1)[-1].upper().startswith("README")


def read_index_citations(repo: Path | None = None) -> dict[str, int]:
    """Every tracked markdown file that cites code by line number, with its
    count of such lines, read from the index.

    ``git grep --cached`` searches the index, not the working tree: a citation
    written and never added is invisible, and one committed stays counted after
    it is edited away in the working tree.
    """
    target = REPO_ROOT if repo is None else repo
    proc = subprocess.run(
        [
            "git",
            "-C",
            str(target),
            "grep",
            "--cached",
            "-c",
            "-E",
            CITE_PATTERN,
            "--",
            "*.md",
        ],
        capture_output=True,
        check=False,
    )
    # 1 means "no line matched": an empty index of citations, not a failure.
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
        path, separator, number = line.rpartition(":")
        if not separator or not number.isdigit():
            raise GuardError(f"unreadable record: {line[:80]!r}")
        counts[path] = int(number)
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

    ``counts`` is what the index holds; a file that is not a living document,
    or that cites nothing, is not compared.
    """
    living = {
        path: count for path, count in counts.items() if count > 0 and is_living(path)
    }
    return Report(
        living_files=len(living),
        cited_lines=sum(living.values()),
        census_size=len(census),
        census_lines=sum(census.values()),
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
        help="list every living document that cites code by line number",
    )
    args = parser.parse_args(argv)

    try:
        counts = read_index_citations()
        census, sorted_ok = load_census()
        report = judge(counts, census)
    except GuardError as exc:
        print(f"the guard could not run: {exc}", file=sys.stderr)
        return 2

    print(f"living files citing code by line number: {report.living_files}")
    print(f"cited lines in living documents: {report.cited_lines}")
    print(
        f"census: {report.census_size} files, {report.census_lines} lines "
        f"(ceiling {CENSUS_CEILING})"
    )
    print(f"new citations outside the census: {len(report.new)}")
    print(f"counts higher than the census: {len(report.higher)}")
    print(f"stale census entries: {len(report.stale)}")

    if args.verbose:
        for path, count in sorted(counts.items()):
            if is_living(path) and count > 0:
                mark = "census " if path in census else "NEW    "
                print(f"  {mark}{count:4d} {path}")

    for path, count in report.new:
        print(
            f"VIOLATION {path}: {count} line(s) cite a code file by line "
            "number and the file is not in the census -- name the definition "
            "and drop the number; do not add it to the census"
        )
    for path, count, listed in report.higher:
        print(
            f"VIOLATION {path}: {count} cited line(s), the census holds "
            f"{listed} -- a new citation names no line number"
        )
    for path, listed, count in report.stale:
        print(
            f"VIOLATION {path}: the census holds {listed} cited line(s), the "
            f"file has {count} -- write the lower number down in this commit"
        )
    if report.census_too_large:
        print(
            f"VIOLATION the census holds {report.census_lines} cited lines, "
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
