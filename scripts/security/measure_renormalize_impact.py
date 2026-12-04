#!/usr/bin/env python3
"""Measure what a candidate attributes rule rewrites in the COMMITTED bytes.

The question this answers
-------------------------
The `.gitattributes` ``text`` rule is decided on #3727 (proposition 2 of
#3723). Its PR has to carry "the measured ``git add --renormalize .`` count",
so the count has to be a number a reader can reproduce -- and a number that
does not depend on the seat that measured it.

``git add --renormalize .`` on the working tree does not give that number.
It reads the working tree, and the working tree of a seat is not the
committed state: a seat whose checkout was made under ``core.autocrlf=true``
holds CRLF in files whose blobs hold LF, so the same command reports a
different set on two seats, for reasons that have nothing to do with the
candidate rule.

What this measures instead
--------------------------
For every tracked path, the **committed blob** (what ``HEAD`` holds) is fed
through git's clean filter *under the candidate attributes*, and the blob id
the filter produces is compared with the committed one:

* the committed blob is unchanged  -> the rule does not rewrite this file;
* the committed blob changes       -> the rule rewrites this file.

The worktree is never read, so the result is the same on every seat. The
seat's own ``core.autocrlf`` is pinned to ``false`` by default -- with no
conversion of its own, every difference measured is attributable to the
candidate rule. ``--autocrlf`` measures another frame (for instance ``input``
to see what the rule adds on top of a seat's own conversion).

Scope
-----
By default only the blobs that **carry a carriage return** are measured: a
CRLF-normalising rule cannot change a blob that holds no CR. ``--all``
measures every tracked blob, which is slower and reads the same answer for
the carriers.

Usage::

    python scripts/security/measure_renormalize_impact.py
    python scripts/security/measure_renormalize_impact.py --attributes-file rule.txt
    python scripts/security/measure_renormalize_impact.py --attributes-file rule.txt --json

Exit codes: ``0`` the measurement ran, ``2`` it could not run (not a git
checkout, git unavailable, unreadable candidate file).
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]


class MeasureError(RuntimeError):
    """The measurement could not run: nothing was measured."""


@dataclass(frozen=True)
class Measurement:
    """What the candidate rule does to the committed bytes."""

    repo: str
    autocrlf: str
    candidate: str
    scanned: int
    carriers: int
    rewritten: tuple[str, ...]
    unchanged: tuple[str, ...]

    @property
    def count(self) -> int:
        return len(self.rewritten)


def _git(
    repo: Path,
    args: list[str],
    stdin: bytes | None = None,
    config: Sequence[str] = (),
) -> bytes:
    cmd = ["git", "-C", str(repo), *config, *args]
    proc = subprocess.run(cmd, input=stdin, capture_output=True)
    if proc.returncode != 0:
        raise MeasureError(
            f"git {' '.join(args)} failed: {proc.stderr.decode('utf-8', 'replace').strip()}"
        )
    return proc.stdout


def tracked_blobs(repo: Path) -> list[tuple[str, str]]:
    """Every path tracked at HEAD with the blob id it holds."""
    listing = _git(repo, ["ls-tree", "-r", "-z", "HEAD"]).decode("utf-8")
    entries: list[tuple[str, str]] = []
    for record in listing.split("\0"):
        if not record:
            continue
        meta, _, path = record.partition("\t")
        mode, kind, blob = meta.split()
        if kind != "blob":
            continue
        if mode == "120000":  # a symlink: its blob is the link target
            continue
        entries.append((path, blob))
    return entries


class _BlobReader:
    """One ``git cat-file --batch`` process serving every blob of HEAD.

    A process per blob would cost minutes on a checkout of this size; one
    process serves the whole tree in seconds.
    """

    def __init__(self, repo: Path) -> None:
        self._proc = subprocess.Popen(
            ["git", "-C", str(repo), "cat-file", "--batch"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
        )

    def read(self, blob_id: str) -> bytes:
        assert self._proc.stdin is not None and self._proc.stdout is not None
        self._proc.stdin.write(blob_id.encode() + b"\n")
        self._proc.stdin.flush()
        header = self._proc.stdout.readline().decode().strip()
        # <sha> SP <type> SP <size> LF
        parts = header.split()
        if len(parts) != 3 or parts[1] != "blob":
            raise MeasureError(f"git cat-file --batch answered: {header}")
        size = int(parts[2])
        data = self._proc.stdout.read(size)
        self._proc.stdout.readline()  # the LF that ends the record
        if len(data) != size:
            raise MeasureError(
                f"git cat-file --batch returned {len(data)} of {size} bytes"
            )
        return data

    def close(self) -> None:
        if self._proc.stdin is not None:
            self._proc.stdin.close()
        self._proc.wait()


def filtered_blob_id(
    repo: Path,
    path: str,
    data: bytes,
    attributes_file: Path | None,
    autocrlf: str,
) -> str:
    """The blob id the clean filter produces for those bytes, under the candidate.

    ``git hash-object --path`` applies the filter the attributes give for that
    path -- that is what makes this a measurement of the rule and not of the
    working tree.
    """
    config = ["-c", f"core.autocrlf={autocrlf}"]
    if attributes_file is not None:
        config += ["-c", f"core.attributesfile={attributes_file.resolve()}"]
    out = _git(
        repo, ["hash-object", f"--path={path}", "--stdin"], stdin=data, config=config
    )
    return out.decode().strip()


def measure(
    repo: Path,
    attributes_file: Path | None = None,
    autocrlf: str = "false",
    all_blobs: bool = False,
) -> Measurement:
    """Measure the candidate rule against the committed bytes of ``repo``."""
    entries = tracked_blobs(repo)
    if not entries:
        raise MeasureError(f"{repo} holds no tracked blob at HEAD")

    rewritten: list[str] = []
    unchanged: list[str] = []
    carriers = 0
    scanned = 0
    reader = _BlobReader(repo)
    try:
        for path, blob in entries:
            data = reader.read(blob)
            if not all_blobs and b"\r" not in data:
                continue
            if b"\r" in data:
                carriers += 1
            scanned += 1
            if filtered_blob_id(repo, path, data, attributes_file, autocrlf) == blob:
                unchanged.append(path)
            else:
                rewritten.append(path)
    finally:
        reader.close()

    return Measurement(
        repo=str(repo),
        autocrlf=autocrlf,
        candidate=(
            "repository .gitattributes"
            if attributes_file is None
            else str(attributes_file)
        ),
        scanned=scanned,
        carriers=carriers,
        rewritten=tuple(rewritten),
        unchanged=tuple(unchanged),
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--repo", default=str(REPO_ROOT), help="the checkout to measure"
    )
    parser.add_argument(
        "--attributes-file",
        default=None,
        help="the candidate attributes rule; without it the repository's own rules are measured",
    )
    parser.add_argument(
        "--autocrlf",
        default="false",
        choices=("false", "input", "true"),
        help="the seat's own conversion, pinned for the measurement (default: false)",
    )
    parser.add_argument(
        "--all",
        action="store_true",
        help="measure every tracked blob, not only the ones that carry a CR",
    )
    parser.add_argument("--json", action="store_true", help="render the result as JSON")
    args = parser.parse_args(argv)

    repo = Path(args.repo).resolve()
    candidate = Path(args.attributes_file).resolve() if args.attributes_file else None
    if candidate is not None and not candidate.is_file():
        print(
            f"the candidate attributes file cannot be read: {candidate}",
            file=sys.stderr,
        )
        return 2

    try:
        result = measure(repo, candidate, args.autocrlf, args.all)
    except MeasureError as exc:
        print(f"the measurement could not run: {exc}", file=sys.stderr)
        return 2

    if args.json:
        print(
            json.dumps(
                {
                    "repo": result.repo,
                    "candidate": result.candidate,
                    "autocrlf": result.autocrlf,
                    "scanned": result.scanned,
                    "carriers": result.carriers,
                    "count": result.count,
                    "rewritten": list(result.rewritten),
                },
                indent=2,
                ensure_ascii=False,
            )
        )
        return 0

    print(f"repository: {result.repo}")
    print(f"candidate: {result.candidate}")
    print(f"core.autocrlf pinned to: {result.autocrlf}")
    print(f"blobs measured: {result.scanned} (carrying a CR: {result.carriers})")
    print(f"committed blobs the rule rewrites: {result.count}")
    for path in result.rewritten:
        print(f"  {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
