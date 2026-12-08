#!/usr/bin/env python3
"""Every relative target of a living markdown document resolves (#3895).

The guard reads committed markdown, not the working tree. A relative file
link resolves when its target is tracked; a directory link resolves when at
least one tracked file lives below it. An untracked working-tree file is
accepted as another lane's in-flight work, matching the #3794 guard. The
dated trees docs/reports/ and docs/archives/ are excluded as sources, never
as targets: an archived file remains a valid destination.

Fenced code blocks, inline code spans, and HTML <pre> blocks are not markdown
link sources. They are removed by syntax, not through a list of known false
positives: a fence may be indented under a list item, closes on a run of its
own character at least as long as the opener, and ends when a line returns to
a shallower indentation (the list item that held it is over). HTTP(S), mailto,
root-relative, anchor-only, and image targets are out of scope. A link whose
URL carries a title or angle-bracket delimiters is handled; reference
definitions and reference uses share their target.

Exit codes: 0 clean, 1 dead targets, 2 the guard could not measure the tree.
"""

from __future__ import annotations

import argparse
import posixpath
import re
import subprocess
import sys
import urllib.parse
from collections import Counter
from pathlib import Path
from typing import Iterable, Iterator, Mapping, Sequence

REPO_ROOT = Path(__file__).resolve().parents[2]
DATED_PREFIXES = ("docs/reports/", "docs/archives/")
SKIP_SUFFIXES = (".png", ".jpg", ".jpeg", ".gif", ".svg", ".ico", ".pdf")

# A bracketed label followed by an inline destination. The destination may be
# <...> or an unwrapped run without whitespace; markdown titles are stripped
# separately. Nested brackets in a label are handled by the scanner below.
REFERENCE_DEFINITION = re.compile(
    r"^[ ]{0,3}\[([^\]]+)\]:[ \t]*(?:<([^<>]*)>|(\S+))", re.MULTILINE
)
# A fence opener may be indented: under a list item the block starts at the
# item's content column, so four leading spaces are normal in this tree. A
# backtick fence carries no backtick in its info string (CommonMark), and a
# closer repeats the same character at least as many times as the opener.
FENCE = re.compile(r"^([ ]*)(`{3,}|~{3,})(.*)$")
HTML_PRE = re.compile(r"<pre\b[^>]*>.*?</pre\s*>", re.IGNORECASE | re.DOTALL)


class GuardError(RuntimeError):
    """The index could not be read; an empty result is not a clean verdict."""


def _git_text(repo: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", "-C", str(repo), *args], capture_output=True, check=False
    )
    if proc.returncode != 0:
        raise GuardError(
            "git "
            + " ".join(args)
            + " failed: "
            + proc.stderr.decode("utf-8", "replace").strip()
        )
    return proc.stdout.decode("utf-8")


def tracked_files(repo: Path) -> set[str]:
    """The committed paths, including non-ASCII names without git quoting."""
    return {p for p in _git_text(repo, "ls-files", "-z").split("\0") if p}


def committed_documents(repo: Path) -> dict[str, str]:
    """Every tracked living markdown document and its committed text."""
    paths = sorted(
        p
        for p in tracked_files(repo)
        if p.endswith(".md") and not p.startswith(DATED_PREFIXES)
    )
    if not paths:
        raise GuardError("the index holds no living markdown document")
    documents: dict[str, str] = {}
    for path in paths:
        text = _git_text(repo, "show", f":{path}")
        documents[path] = text.replace("\r\n", "\n").replace("\r", "\n")
    return documents


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def _without_code(text: str) -> str:
    """Blank code regions while preserving line boundaries and columns.

    A fence closes on a longer-or-equal run of the same character carrying no
    info string, and also when a non-blank line returns to an indentation
    shallower than the opener: at that point the list item that held the block
    has ended, which is how a renderer reads it. A four-backtick block quoting
    a triple-backtick one is therefore never closed by the inner fence.
    """
    lines = text.split("\n")
    output: list[str] = []
    fence: tuple[str, int, int] | None = None
    in_pre = False
    for line in lines:
        match = FENCE.match(line)
        if fence is not None:
            marker, length, indent = fence
            head = line.lstrip(" ")
            if head.startswith(marker * length) and not head[length:].strip():
                fence = None
                output.append("")
                continue
            if line.strip() and _indent(line) < indent:
                # The container ended on this line: it is prose again.
                fence = None
            else:
                output.append("")
                continue
        if match and not in_pre:
            marker, length = match.group(2)[0], len(match.group(2))
            if not (marker == "`" and "`" in match.group(3)):
                fence = (marker, length, _indent(line))
                output.append("")
                continue
        # Some legacy documents contain unclosed fences. They are code through
        # EOF by markdown rule; nothing beyond the opener is inspected.
        if in_pre:
            if re.search(r"</pre\s*>", line, re.IGNORECASE):
                in_pre = False
            output.append("")
            continue
        if re.search(r"<pre\b", line, re.IGNORECASE):
            before, separator, after = line.partition("<pre")
            output.append(before)
            if not re.search(r"</pre\s*>", after, re.IGNORECASE):
                in_pre = True
            continue
        # Replace code spans with spaces so no false link is produced by their
        # contents, while a real link before or after the span stays intact.
        line = re.sub(r"(`+)(.+?)\1", lambda m: " " * len(m.group(0)), line)
        output.append(line)
    return "\n".join(output)


def _inline_destinations(text: str) -> Iterator[str]:
    """Yield inline-link destinations, skipping nested brackets in labels."""
    index = 0
    while index < len(text):
        opening = text.find("[", index)
        if opening < 0:
            return
        if opening and text[opening - 1] in ("!", "\\"):
            index = opening + 1
            continue
        depth = 1
        cursor = opening + 1
        while cursor < len(text) and depth:
            if text[cursor] == "\\":
                cursor += 2
                continue
            if text[cursor] == "[":
                depth += 1
            elif text[cursor] == "]":
                depth -= 1
            cursor += 1
        if depth or cursor >= len(text) or text[cursor] != "(":
            index = opening + 1
            continue
        closing = cursor + 1
        while closing < len(text) and text[closing] != ")":
            closing += 1
        if closing < len(text):
            yield text[cursor + 1 : closing].strip()
        index = closing + 1


def _destination(raw: str) -> str:
    raw = raw.strip()
    if raw.startswith("<") and ">" in raw:
        return raw[1 : raw.index(">")]
    # An optional markdown title follows whitespace. The census's relative
    # targets are unescaped paths; percent escapes are decoded on resolution.
    return raw.split()[0] if raw else ""


def links(text: str) -> list[str]:
    """All local markdown link targets in one living document.

    A reference use resolves through its definition, which lives in the same
    document, so judging the definitions judges every use -- including one that
    is defined and never used. Targets are reported once per document.
    """
    prose = _without_code(text)
    targets = [_destination(raw) for raw in _inline_destinations(prose)]
    targets.extend(
        _destination(angle or bare or "")
        for _, angle, bare in REFERENCE_DEFINITION.findall(prose)
    )
    return list(dict.fromkeys(targets))


def _local_target(target: str) -> bool:
    clean = target.strip()
    if not clean or clean.startswith(("#", "/")):
        return False
    scheme = urllib.parse.urlsplit(clean).scheme
    if scheme or clean.startswith("//"):
        return False
    path = urllib.parse.urlsplit(clean).path
    return not path.lower().endswith(SKIP_SUFFIXES)


def resolve(document: str, target: str, tracked: set[str], repo: Path) -> bool:
    clean = urllib.parse.unquote(urllib.parse.urlsplit(target).path)
    if not clean:
        return True
    relative = posixpath.normpath(posixpath.join(posixpath.dirname(document), clean))
    if relative == ".." or relative.startswith("../"):
        return False
    if relative in tracked:
        return True
    prefix = relative.rstrip("/") + "/"
    if any(path.startswith(prefix) for path in tracked):
        return True
    # An in-flight untracked file belongs to another lane; an untracked-only
    # directory does not make a directory link valid for a clone.
    return (repo / relative).is_file()


def local_targets(documents: Mapping[str, str]) -> list[tuple[str, str]]:
    """Every local target the census is about, dead or alive."""
    return [
        (document, target)
        for document, text in documents.items()
        for target in links(text)
        if _local_target(target)
    ]


def dead_targets(
    documents: Mapping[str, str], tracked: set[str], repo: Path
) -> list[tuple[str, str]]:
    return sorted(
        (document, target)
        for document, target in local_targets(documents)
        if not resolve(document, target, tracked, repo)
    )


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--repo", type=Path, default=REPO_ROOT)
    args = parser.parse_args(argv)
    repo = args.repo.resolve()
    try:
        tracked = tracked_files(repo)
        documents = committed_documents(repo)
    except GuardError as exc:
        print(f"the guard could not run: {exc}", file=sys.stderr)
        return 2
    dead = dead_targets(documents, tracked, repo)
    counts = Counter(document for document, _ in dead)
    print(f"living markdown documents scanned: {len(documents)}")
    print(f"local targets examined: {len(local_targets(documents))}")
    print(f"dead relative targets: {len(dead)} in {len(counts)} document(s)")
    for document, target in dead:
        print(f"DEAD {document} -> {target}")
    return 1 if dead else 0


if __name__ == "__main__":
    sys.exit(main())
