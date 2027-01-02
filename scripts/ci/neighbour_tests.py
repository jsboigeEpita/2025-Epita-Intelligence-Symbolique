#!/usr/bin/env python
"""The neighbours of a change: the tests to run before trusting a targeted green.

A green run of the tests that name what you touched says nothing about the
tests beside them. Four gate reds came from that gap after green targeted
runs, two of them on the same guard (`docs/guides/MEASUREMENT_DISCIPLINE.md`,
§3.2). The rule was written down each time; this script derives the set, so
the rule no longer depends on being remembered.

From the files a change touches it builds three groups of test files:

``touched``
    the test files in the change, and every test under a touched ``conftest.py``.
``mentions``
    the test files whose source names a touched module or file: a ``.py``
    file by its module name, any other file by its file name. A name that
    more than ``GENERIC_THRESHOLD`` test files carry is narrowed, and the
    output says so. The narrowing keeps three things: the tests that name a
    qualified form (``parent.name``, ``parent/name``); — #4467 — the tests
    that import the module out of its package
    (``from argumentation_analysis.orchestration import invoke_callables``),
    read on the syntax tree, so several names on the line and the
    parenthesised form count as much as one; — #4479 — the tests that
    reach the file through its path
    (``ROOT / "orchestration" / "invoke_callables.py"``,
    ``"invoke_callables.py"`` as a key or a frame's name), forms where the
    quotes and the slashes come between the two words of the qualified form.
    A module of the same name imported from another package stays out: that
    is what the narrowing is for. A module the tests reach through an alias
    or a helper of their own, or name only in a comment or a docstring, is
    not seen.
``population``
    the test files that walk the tree instead of importing one module (they
    call ``git ls-files``, ``rglob``, ``os.walk``, ``glob``, ``iterdir`` or
    ``ast.parse``, or the two walkers of the shared helper
    ``tests.support.tree_walk`` — ``iter_files(`` and ``iter_tracked_files(``
    — the helper the lane's rule for the tree walks prescribes, #2607).
    Their verdict depends on files they never name, so they are neighbours
    of every change. This is a reading of the test's source, not a proof: a
    guard that walks the tree through any other helper defined elsewhere is
    not seen. ``KNOWN_POPULATION_GUARDS`` in the test file pins the ones a
    red has already been paid for.

Only the files under the paths the gate runs are kept (the positional paths
of the one pytest call of ``.github/workflows/ci.yml`` that carries the
gate's marker filter); the others are counted and listed, not run. A
test-shaped path below a directory ``pytest.ini``'s ``norecursedirs``
excludes is never selected, and the summary says how many were skipped for
that reason: ``pytest <path>`` given explicitly collects such a directory,
so handing one over would collide an archived test with its live twin
(#3812).

    python scripts/ci/neighbour_tests.py              # the set, and the command
    python scripts/ci/neighbour_tests.py --run -n 4   # run it, gate's filter on
    python scripts/ci/neighbour_tests.py --paths      # one path per line
    python scripts/ci/neighbour_tests.py --files a.py docs/b.md

The change is ``<base>...HEAD`` (default base ``origin/main``) plus what the
working tree holds that is not committed: staged, unstaged and untracked.

No model, no network. The run keeps the gate's marker filter, but the filter
is not an egress guard: read the ``LLM egress (#1787)`` line of the run before
its pass count. On a linked git worktree the JVM tests and the key-gated tests
skip in silence — read ``-rs`` (§3.3 of the same page).

``--paths`` writes LF on every seat: a consumer reads these lines as paths, and
the seat's line end is not one of them (#3733).

Exit code: 0, or pytest's with ``--run``; 2 when git cannot answer.
"""

from __future__ import annotations

import argparse
import ast
import configparser
import fnmatch
import re
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path, PurePosixPath
from typing import (
    Dict,
    FrozenSet,
    Iterable,
    List,
    Mapping,
    Optional,
    Sequence,
    TextIO,
    Tuple,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
CI_YML = REPO_ROOT / ".github" / "workflows" / "ci.yml"
# The collection gate's own exclusions live here; the union reads them
# rather than copying them (#3812).
PYTEST_INI = REPO_ROOT / "pytest.ini"

# The two marks of the gate's pytest call, the same ones
# tests/unit/test_band_argv_matches_gate_1867.py reads it by.
PYTEST_CALL = "--no-capture-output pytest "
GATE_FILTER = "not slow and not requires_api"

# A name carried by more test files than this is not a neighbour relation,
# it is vocabulary (`utils`, `README.md`): it is narrowed to qualified forms.
GENERIC_THRESHOLD = 150

# What a test that walks the tree calls. Read in the test's source. The two
# walkers of ``tests.support.tree_walk`` are named beside the raw calls: a
# guard that walks the tree through the helper the rule prescribes (#2607)
# showed none of them, and five of them were never run by the sweep (#4371).
POPULATION = re.compile(
    r"ls-files|\.rglob\(|os\.walk\(|\.glob\(|\.iterdir\(|ast\.parse\("
    r"|iter_files\(|iter_tracked_files\("
)

# Windows refuses a command line near 32 767 characters; pytest reads the
# rest from an @file.
MAX_COMMAND_CHARS = 24_000

EXIT_OK = 0
EXIT_GIT = 2


class GitError(RuntimeError):
    """git did not answer: there is no change to derive neighbours from."""


def norecursedirs_patterns(ini_text: str) -> Tuple[str, ...]:
    """The ``norecursedirs`` patterns of a pytest ini text.

    Read, never copied: when the project adds a directory pattern, the union
    follows it in the same commit (#3812).
    """
    parser = configparser.ConfigParser(interpolation=None)
    parser.read_string(ini_text)
    if not parser.has_option("pytest", "norecursedirs"):
        raise ValueError("[pytest] norecursedirs is absent from pytest.ini")
    return tuple(parser.get("pytest", "norecursedirs").split())


@lru_cache(maxsize=1)
def pytest_norecursedirs() -> Tuple[str, ...]:
    """The patterns the gate's pytest is actually configured with."""
    return norecursedirs_patterns(PYTEST_INI.read_text(encoding="utf-8"))


def _test_shaped(path: str) -> bool:
    """``test_*.py`` or ``*_test.py`` under ``tests/``, names only."""
    pure = PurePosixPath(path)
    if not pure.parts or pure.parts[0] != "tests" or pure.suffix != ".py":
        return False
    return pure.name.startswith("test_") or pure.stem.endswith("_test")


def is_test_file(path: str, patterns: Optional[Sequence[str]] = None) -> bool:
    """A test-shaped file below no directory ``norecursedirs`` excludes.

    ``patterns`` defaults to ``pytest.ini``'s own list. An explicit
    ``pytest <path>`` collects an excluded directory all the same, so
    selecting one would run an archived test the gate never runs — and its
    module name can collide with the live twin's (#3812).
    """
    if not _test_shaped(path):
        return False
    excluded = pytest_norecursedirs() if patterns is None else patterns
    return not any(
        fnmatch.fnmatch(part, pattern)
        for part in PurePosixPath(path).parts[1:-1]
        for pattern in excluded
    )


def is_population_guard(source: str) -> bool:
    """The test's source calls something that walks the tree."""
    return POPULATION.search(source) is not None


def under(path: str, roots: Iterable[str]) -> bool:
    """``path`` is one of ``roots`` or sits below one of them."""
    for root in roots:
        clean = root.rstrip("/")
        if path == clean or path.startswith(clean + "/"):
            return True
    return False


def gate_paths(ci_text: str) -> List[str]:
    """Positional paths of the gate's pytest call, up to its first option.

    Exactly one line of the workflow carries both marks; anything else means
    the workflow changed shape and the instrument must say so, not guess.
    """
    calls = [
        line
        for line in ci_text.splitlines()
        if PYTEST_CALL in line and GATE_FILTER in line
    ]
    if len(calls) != 1:
        raise ValueError(f"expected 1 gate pytest call in ci.yml, found {len(calls)}")
    paths: List[str] = []
    for arg in calls[0].split(PYTEST_CALL, 1)[1].split():
        if arg.startswith("-"):
            break
        paths.append(arg)
    return paths


@dataclass(frozen=True)
class Token:
    """What a touched file is called in a test's source."""

    path: str
    name: str
    qualified: Tuple[str, ...]
    word: bool  # a module name is matched as a word, a file name as written
    module: Optional[str]  # the dotted name a Python file is imported by


def dotted_module(path: str) -> Optional[str]:
    """The dotted name a Python file is imported by, or ``None``.

    ``argumentation_analysis/orchestration/invoke_callables.py`` gives
    ``argumentation_analysis.orchestration.invoke_callables``; the
    ``__init__`` of a package gives the package. Any other file, or a file
    under a directory whose name is not an identifier, gives ``None``.
    """
    pure = PurePosixPath(path)
    if pure.suffix != ".py" or not pure.name:
        return None
    parts = list(pure.parts[:-1])
    if pure.stem != "__init__":
        parts.append(pure.stem)
    if not parts or not all(part.isidentifier() for part in parts):
        return None
    return ".".join(parts)


def token_for(path: str) -> Optional[Token]:
    """The name tests use for ``path``, or ``None`` for a test file.

    A module is named by its stem (``reading_window``), a package's
    ``__init__`` by the package, any other file by its file name
    (``ci.yml``). The qualified forms are what is left when the name alone is
    vocabulary.
    """
    pure = PurePosixPath(path)
    if is_test_file(path) or not pure.name:
        return None
    parent = pure.parent.name
    module = dotted_module(path)
    qualified: Tuple[str, ...]
    if pure.suffix == ".py":
        if pure.stem == "__init__":
            if not parent:
                return None
            grand = pure.parent.parent.name
            qualified = (f"{grand}.{parent}", f"{grand}/{parent}") if grand else ()
            return Token(path, parent, qualified, True, module)
        qualified = (f"{parent}.{pure.stem}", f"{parent}/{pure.stem}") if parent else ()
        return Token(path, pure.stem, qualified, True, module)
    qualified = (f"{parent}/{pure.name}",) if parent else ()
    return Token(path, pure.name, qualified, False, module)


def _mentions(token: Token, sources: Mapping[str, str]) -> List[str]:
    if token.word:
        # A module is named bare (`import x`, `from pkg import x`), at the end
        # of a dotted path or inside a patched string: always as a word.
        pattern = re.compile(r"\b" + re.escape(token.name) + r"\b")
        return sorted(path for path, text in sources.items() if pattern.search(text))
    return sorted(path for path, text in sources.items() if token.name in text)


def _qualified_mentions(token: Token, sources: Mapping[str, str]) -> List[str]:
    return sorted(
        path
        for path, text in sources.items()
        if any(form in text for form in token.qualified)
    )


@lru_cache(maxsize=64)
def _statement_from(last: str) -> "re.Pattern[str]":
    """The start of an absolute ``from …last import`` statement, on any line.

    A cheap reading that decides which files are worth parsing; the syntax
    tree then says whether the statement is really there.
    """
    return re.compile(
        r"(?:^|;)[ \t]*from[ \t]+[\w.]*\b" + re.escape(last) + r"\b[ \t]+import\b", re.M
    )


def _names_the_same_package(written: str, package: str) -> bool:
    """One of the two dotted names is a suffix of the other, on a dot.

    The package may be written shorter (``from orchestration import …``) or
    under a namespace above it; ``other.orchestration`` is another package.
    """
    return (
        written == package
        or written.endswith("." + package)
        or package.endswith("." + written)
    )


def imports_out_of_its_package(source: str, token: Token) -> bool:
    """``source`` imports the module out of its package (#4467).

    ``from argumentation_analysis.orchestration import invoke_callables``
    binds the module as surely as ``import
    argumentation_analysis.orchestration.invoke_callables`` does, and names
    neither qualified form: narrowed, the name dropped 46 test files that
    write it, among them one the gate then failed on. The statement is read
    on the syntax tree, so the way it is written does not matter — several
    names on the line, a renaming, the parenthesised form over several
    lines — and a comment does not count.

    The statement must name the package of the touched file: a module of the
    same name imported from another package is another module, and stays
    out. A relative statement resolves against the test's own package, where
    no touched module lives: it does not count.
    """
    if token.module is None or "." not in token.module:
        return False
    package = token.module.rsplit(".", 1)[0]
    if _statement_from(package.rsplit(".", 1)[-1]).search(source) is None:
        return False
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return False
    for node in ast.walk(tree):
        if not isinstance(node, ast.ImportFrom) or node.level or not node.module:
            continue
        if not _names_the_same_package(node.module, package):
            continue
        if any(alias.name == token.name for alias in node.names):
            return True
    return False


def _literal_runs(node: ast.AST) -> List[str]:
    """The runs of string literals of a ``/`` expression, each joined by ``/``.

    ``ROOT / "a" / "b.py"`` gives ``["a/b.py"]``; ``"a" / NAME / "b.py"``
    gives ``["a", "b.py"]``; a name or a call gives ``[]``.
    """
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return [node.value]
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
        left, right = _literal_runs(node.left), _literal_runs(node.right)
        if left and right:
            return left[:-1] + [left[-1] + "/" + right[0]] + right[1:]
        return left + right
    return []


@lru_cache(maxsize=64)
def _path_parts(source: str) -> Tuple[FrozenSet[str], FrozenSet[str]]:
    """What ``source`` writes as a path (#4479).

    Its string literals that are not docstrings, and the runs of literals of
    its ``/`` expressions. An f-string counts by its constant parts; a
    comment is not in the tree.
    """
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError):
        return frozenset(), frozenset()
    docstrings = {
        id(node.body[0].value)
        for node in ast.walk(tree)
        if isinstance(
            node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)
        )
        and node.body
        and isinstance(node.body[0], ast.Expr)
        and isinstance(node.body[0].value, ast.Constant)
        and isinstance(node.body[0].value.value, str)
    }
    literals = frozenset(
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and id(node) not in docstrings
    )
    runs = frozenset(
        run
        for node in ast.walk(tree)
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div)
        for run in _literal_runs(node)
    )
    return literals, runs


def reaches_by_path(source: str, token: Token) -> bool:
    """``source`` reaches the touched file through its path (#4479).

    ``ROOT / "argumentation_analysis" / "orchestration" / "invoke_callables.py"``
    names neither qualified form — the quotes and the slashes come between
    the two words — and imports nothing: narrowed, the name left the file
    out. Of 29 files left out for ``invoke_callables`` after #4467, four
    open it this way.

    Read on the syntax tree, as the ways a test writes a path: a string
    literal that is the file's name (``"invoke_callables.py"``, also as the
    key of a table or the name of a frame), or a literal — or the run of
    literals of a ``/`` expression — that ends with ``parent/name``
    (``"orchestration/invoke_callables.py"``). The name alone is kept on
    purpose: a test that writes it may open the file without naming its
    parent, and the narrowing exists to drop a bare word, not a file name.
    A docstring does not count, a comment does not count.
    """
    pure = PurePosixPath(token.path)
    literals, runs = _path_parts(source)
    if pure.name in literals:
        return True
    tail = f"{pure.parent.name}/{pure.name}"
    return any(part.rstrip("/").endswith(tail) for part in literals | runs)


@dataclass
class Neighbours:
    """The three groups, and what was left out and why."""

    touched: List[str] = field(default_factory=list)
    mentions: Dict[str, List[str]] = field(default_factory=dict)
    population: List[str] = field(default_factory=list)
    narrowed: Dict[str, int] = field(default_factory=dict)
    imported: Dict[str, int] = field(default_factory=dict)
    opened: Dict[str, int] = field(default_factory=dict)
    outside_gate: List[str] = field(default_factory=list)
    conftest_roots: List[str] = field(default_factory=list)

    def run_paths(self) -> List[str]:
        """Every path to hand to pytest, each once, directories first."""
        files = set(self.touched) | set(self.population)
        for found in self.mentions.values():
            files.update(found)
        files = {path for path in files if not under(path, self.conftest_roots)}
        return sorted(self.conftest_roots) + sorted(files)


def select(
    touched: Sequence[str],
    sources: Mapping[str, str],
    gate: Sequence[str],
    threshold: int = GENERIC_THRESHOLD,
) -> Neighbours:
    """The neighbours of ``touched`` among the test files of ``sources``.

    ``sources`` maps every test file's path to its text; ``gate`` is the list
    of paths the gate runs. Pure: no git, no disk.
    """
    result = Neighbours()
    in_gate = {path: text for path, text in sources.items() if under(path, gate)}
    outside = set()

    def keep(paths: Iterable[str]) -> List[str]:
        kept = []
        for path in paths:
            if path in in_gate:
                kept.append(path)
            elif path in sources:
                outside.add(path)
        return kept

    for path in sorted(set(touched)):
        pure = PurePosixPath(path)
        if is_test_file(path):
            result.touched.extend(keep([path]))
            continue
        if pure.name == "conftest.py" and pure.parts and pure.parts[0] == "tests":
            # A conftest reaches every test below it, whatever they mention:
            # the neighbour is its directory, as far as the gate runs it. A
            # conftest above the gate's paths (tests/conftest.py) makes the
            # neighbour set the gate's own paths, never `tests/` whole.
            root = pure.parent.as_posix()
            if under(root, gate):
                result.conftest_roots.append(root)
            else:
                result.conftest_roots.extend(
                    g.rstrip("/") for g in gate if under(g.rstrip("/"), [root])
                )
            continue
        token = token_for(path)
        if token is None:
            continue
        found = _mentions(token, sources)
        if len(found) > threshold and token.qualified:
            named = _qualified_mentions(token, sources)
            # #4467 — a test that imports the module out of its package names
            # no qualified form; the narrowing was dropping it.
            already_kept = set(named)
            imported = [
                other
                for other in found
                if other not in already_kept
                and imports_out_of_its_package(sources[other], token)
            ]
            # #4479 — a test that reaches the file through its path names no
            # qualified form either.
            bound = already_kept | set(imported)
            opened = [
                other
                for other in found
                if other not in bound and reaches_by_path(sources[other], token)
            ]
            result.narrowed[path] = len(found)
            if imported:
                result.imported[path] = len(imported)
            if opened:
                result.opened[path] = len(opened)
            found = sorted(bound | set(opened))
        result.mentions[path] = keep(found)

    result.population = keep(
        path for path, text in sorted(sources.items()) if is_population_guard(text)
    )
    result.touched = sorted(set(result.touched))
    result.outside_gate = sorted(outside)
    return result


# --------------------------------------------------------------------------
# git and disk
# --------------------------------------------------------------------------


def _git(args: Sequence[str], root: Path) -> List[str]:
    try:
        proc = subprocess.run(
            ["git", "-c", "core.quotepath=off", *args],
            cwd=root,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
    except OSError as exc:
        raise GitError(str(exc)) from exc
    if proc.returncode != 0:
        raise GitError(f"git {' '.join(args)}: {proc.stderr.strip()}")
    return [line for line in proc.stdout.splitlines() if line.strip()]


def changed_files(base: str, root: Path = REPO_ROOT) -> List[str]:
    """What ``base...HEAD`` touches, plus what the working tree has not committed."""
    committed = _git(["diff", "--name-only", f"{base}...HEAD"], root)
    uncommitted = _git(["diff", "--name-only", "HEAD"], root)
    untracked = _git(["ls-files", "--others", "--exclude-standard"], root)
    return sorted(set(committed) | set(uncommitted) | set(untracked))


def test_sources(
    root: Path = REPO_ROOT,
) -> Tuple[Dict[str, str], List[str]]:
    """Path -> text of every test file git knows or would add, present on disk,
    and the test-shaped paths the gate's ``norecursedirs`` excludes (#3812).

    The second list exists so the union can say how many paths it skipped for
    that reason: a path dropped without a number is a path nobody can audit.
    """
    listed = _git(["ls-files", "--", "tests"], root) + _git(
        ["ls-files", "--others", "--exclude-standard", "--", "tests"], root
    )
    sources: Dict[str, str] = {}
    excluded: List[str] = []
    for path in sorted(set(listed)):
        if not is_test_file(path):
            if _test_shaped(path):
                excluded.append(path)
            continue
        try:
            sources[path] = (root / path).read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue  # deleted in the working tree: nothing to run
    return sources, excluded


def pytest_command(paths: Sequence[str], workers: int = 0) -> List[str]:
    """The pytest call for ``paths``, the gate's marker filter on."""
    command = [sys.executable, "-m", "pytest", *paths, "-m", GATE_FILTER, "-q", "-rs"]
    if workers:
        command += ["-n", str(workers)]
    return command


def write_paths(stream: TextIO, paths: Sequence[str]) -> None:
    """One path per line, LF whatever the seat; no path is no line.

    A text stream whose newline is left unset turns each ``\\n`` written into
    ``os.linesep``: on a Windows seat a consumer reads ``tests/a.py\\r``, a path
    no file answers to, on every line of the set. The line end is the
    contract's, not the seat's, the same way #3723 fences it for a tracked
    file. With an empty set the old ``print("\\n".join(paths))`` wrote one
    empty line, that is one empty path; a line list with nothing in it is
    empty.
    """
    reconfigure = getattr(stream, "reconfigure", None)
    if reconfigure is not None:
        reconfigure(newline="\n")
    stream.write("".join(f"{path}\n" for path in paths))
    stream.flush()


def report(
    found: Neighbours,
    touched: Sequence[str],
    base: str,
    excluded: Sequence[str] = (),
) -> str:
    """What a reader needs before running: the groups, and what was left out.

    ``excluded`` are the test-shaped paths skipped because ``norecursedirs``
    excludes a directory above them — counted always, named up to five, so a
    reader sees the collection rule applied rather than a silent drop.
    """
    paths = found.run_paths()
    mention_files = sorted({p for group in found.mentions.values() for p in group})
    lines = [
        f"change: {len(touched)} file(s) against {base} (committed, staged, "
        "unstaged, untracked)",
        f"touched tests: {len(found.touched)}",
        f"tests that name a touched file: {len(mention_files)}",
        f"population guards (walk the tree): {len(found.population)}",
    ]
    if found.conftest_roots:
        lines.append(
            f"conftest touched: every test the gate runs under "
            f"{len(found.conftest_roots)} path(s) is a neighbour — "
            + ", ".join(found.conftest_roots[:4])
            + (" …" if len(found.conftest_roots) > 4 else "")
        )
    for path, count in sorted(found.narrowed.items()):
        token = token_for(path)
        forms = " or ".join(token.qualified) if token else ""
        imported = found.imported.get(path, 0)
        opened = found.opened.get(path, 0)
        lines.append(
            f"narrowed: {count} test files name `{token.name if token else path}` "
            f"— kept only those naming {forms}"
            + (
                f", and {imported} that import it out of its package"
                if imported
                else ""
            )
            + (f", and {opened} that reach it through its path" if opened else "")
        )
    silent = [path for path, group in sorted(found.mentions.items()) if not group]
    if silent:
        lines.append(
            f"no test names {len(silent)} touched file(s): "
            + ", ".join(silent[:8])
            + (" …" if len(silent) > 8 else "")
        )
    if found.outside_gate:
        lines.append(
            f"outside the gate's paths, not run: {len(found.outside_gate)} — "
            + ", ".join(found.outside_gate[:5])
            + (" …" if len(found.outside_gate) > 5 else "")
        )
    skipped = (
        " — " + ", ".join(list(excluded)[:5]) + (" …" if len(excluded) > 5 else "")
        if excluded
        else ""
    )
    lines.append(
        f"excluded by pytest.ini norecursedirs, not run: {len(excluded)}{skipped}"
    )
    lines.append(f"neighbour set: {len(paths)} path(s)")
    return "\n".join(lines)


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="The tests to run before trusting a targeted green run."
    )
    parser.add_argument("--base", default="origin/main", help="diff base")
    parser.add_argument(
        "--files", nargs="+", help="use this list instead of a git diff"
    )
    parser.add_argument("--run", action="store_true", help="run the set")
    parser.add_argument(
        "--paths", action="store_true", help="print the paths only, one per line"
    )
    parser.add_argument(
        "-n", dest="workers", type=int, default=0, help="xdist workers for --run"
    )
    args = parser.parse_args(argv)

    try:
        touched = (
            sorted({Path(name).as_posix() for name in args.files})
            if args.files
            else changed_files(args.base)
        )
        sources, excluded = test_sources()
    except GitError as exc:
        print(f"git did not answer: {exc}", file=sys.stderr)
        return EXIT_GIT
    gate = gate_paths(CI_YML.read_text(encoding="utf-8"))
    found = select(touched, sources, gate)
    paths = found.run_paths()

    if args.paths:
        write_paths(sys.stdout, paths)
        return EXIT_OK
    print(report(found, touched, args.base, excluded))
    if not paths:
        return EXIT_OK

    command = pytest_command(paths, args.workers)
    if not args.run:
        print("run it: python scripts/ci/neighbour_tests.py --run -n 4")
        print(
            f'which is: python -m pytest <the {len(paths)} paths> -m "{GATE_FILTER}" '
            "-q -rs -n 4"
        )
        return EXIT_OK

    if sum(len(arg) + 1 for arg in command) > MAX_COMMAND_CHARS:
        with tempfile.NamedTemporaryFile(
            "w", suffix=".args", delete=False, encoding="utf-8"
        ) as handle:
            handle.write("\n".join(paths))
        command = pytest_command([f"@{handle.name}"], args.workers)
    print("read the `LLM egress (#1787)` line before the pass count", flush=True)
    return subprocess.run(command, cwd=REPO_ROOT, check=False).returncode


if __name__ == "__main__":
    sys.exit(main())
