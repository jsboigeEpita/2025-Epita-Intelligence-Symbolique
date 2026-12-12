"""#3794 item 171 — the (d) rule, pinned on the README family under
``argumentation_analysis/``.

The guard of item 91c (``verify_committed_line_citations.py``) holds the
*count*: no living document may cite code by line number outside the
census. It does not hold the *rule* the (d) tranches apply: a citation
loses its line number where the citing line already names an identifier
defined in the cited file. Six tranches were read by hand, family by
family, and nothing checked the property they were applying.

This witness reads the index and checks the property on the family, so the
next citation that arrives with its identifier already named beside it is
red on the branch that introduces it.

The criterion, stated so the reader can disagree with it:

* the identifier must be named on the line **outside** the citation -- the
  file stem written in the path is not a name the line gives, so a
  citation that only repeats its own file name is not covered;
* the identifier must be **defined** in the cited file (``def``, ``class``
  or a constant assigned at the head of a line -- upper case, a leading
  underscore counts), not merely imported there; a lower-case module
  variable is not counted: ``config`` and ``logger`` are also words of the
  prose;
* a dunder (``__init__``) is not a name a reader searches for;
* a path that names no tracked file falls back on a file of that name only
  when exactly one is tracked. Shared by several (``main.py`` is seven),
  the witness does not guess.

A citation whose line does not meet the criterion keeps its number: the
line names nothing the reader could search for, and the number is then the
only pointer left.

The controls below are built in a temporary repository, so the criterion is
exercised on what git stores and on nothing that depends on the state of
``main``: the count the family carried before the rewrite is a measure of
the pull request, not a witness.

Seat free: the index, git, no network, no key.
"""

from __future__ import annotations

import re
import subprocess
from collections import defaultdict
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[4]

EXTENSIONS = ("py", "ts", "tsx", "js", "java", "yml", "yaml", "json", "toml", "sh")
# the issue's pattern, and the ten extensions it counts
CITE_PATTERN = r"[A-Za-z0-9_./-]+\.(" + "|".join(EXTENSIONS) + r"):[0-9]+([-,][0-9]+)*"
CITE_RE = re.compile(
    r"([A-Za-z0-9_./-]+\.(?:" + "|".join(EXTENSIONS) + r"))(:[0-9]+(?:[-,][0-9]+)*)"
)
# any mention of a file, numbered or not: it is not a name the line gives
FILE_RE = re.compile(
    r"[A-Za-z0-9_./-]+\.(?:"
    + "|".join(EXTENSIONS)
    + r"|md|rst|txt)(?::[0-9]+(?:[-,][0-9]+)*)?"
)
WORD_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
# a module reference (``api.main:app``): a path, not a name the line gives
MODULE_RE = re.compile(
    r"[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)+:[A-Za-z_][A-Za-z0-9_]*"
)
DEF_RE = re.compile(
    r"^\s*(?:async\s+)?(?:def|class)\s+([A-Za-z_][A-Za-z0-9_]*)"
    r"|^\s*([A-Z_][A-Z0-9_]*)\s*(?::[^=]+)?=",
    re.MULTILINE,
)
FAMILY = "argumentation_analysis/"

Violation = tuple[str, int, str, list[str]]


def _git(root: Path, *args: str) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        ["git", "-C", str(root), *args], capture_output=True, check=False
    )


def _tracked(root: Path, rev: str | None) -> set[str]:
    """The paths git holds: the tree of ``rev``, or the index."""
    listing = ("ls-tree", "-r", "--name-only", "-z", rev) if rev else ("ls-files", "-z")
    proc = _git(root, *listing)
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.decode("utf-8", "replace"))
    held = proc.stdout.decode("utf-8", "replace")
    return {path for path in held.split("\0") if path}


def _violations(rev: str | None = None, root: Path = REPO_ROOT) -> list[Violation]:
    """The citations whose citing line names an identifier of the cited file."""
    tracked = _tracked(root, rev)
    by_basename: dict[str, list[str]] = defaultdict(list)
    for path in tracked:
        by_basename[path.rsplit("/", 1)[-1]].append(path)

    texts: dict[str, str] = {}

    def read(path: str) -> str:
        if path not in texts:
            proc = _git(root, "show", f"{rev}:{path}" if rev else f":{path}")
            if proc.returncode != 0:
                raise RuntimeError(proc.stderr.decode("utf-8", "replace"))
            texts[path] = proc.stdout.decode("utf-8", "replace")
        return texts[path]

    def identifiers(path: str) -> set[str]:
        found = set()
        for match in DEF_RE.finditer(read(path)):
            name = match.group(1) or match.group(2)
            if name.strip("_"):
                found.add(name)
        return found

    def targets_of(cited: str, doc: str) -> list[str]:
        """The files the citation can designate, by the paths documents use:
        beside the document, under each of its ancestors, then from the root
        -- every one that exists is read (``api/main.py`` written from the
        package is the file at the root, not ``argumentation_analysis/api``).
        A path that names no file falls back on a file of that name only
        when exactly one is tracked: shared by several, the witness does not
        guess (``main.py`` is seven files)."""
        cited = cited.strip().strip("`")
        if cited.startswith("./"):
            cited = cited[2:]
        parts = doc.rsplit("/", 1)[0].split("/") if "/" in doc else []
        resolved = [
            "/".join(parts[:cut] + [cited]) for cut in range(len(parts), -1, -1)
        ]
        held = [path for path in resolved if path in tracked]
        if held:
            return held
        known = by_basename.get(cited.rsplit("/", 1)[-1], [])
        return known if len(known) == 1 else []

    # the revision comes after the pattern: ``git grep <rev> -n`` reads ``-n``
    # as a revision and fails.
    args = ["grep", "-n", "-E", CITE_PATTERN]
    if rev:
        args.append(rev)
    else:
        args.insert(1, "--cached")
    args += ["--", "*.md"]
    proc = _git(root, *args)
    listing = proc.stdout.decode("utf-8", "replace")

    found: list[Violation] = []
    for row in listing.split("\n"):
        if not row:
            continue
        if rev and row.startswith(rev + ":"):
            row = row[len(rev) + 1 :]
        doc, _, rest = row.partition(":")
        number, _, text = rest.partition(":")
        if not doc.startswith(FAMILY):
            continue
        if not doc.rsplit("/", 1)[-1].upper().startswith("README"):
            continue
        # the names the line gives, outside every file mention
        outside = MODULE_RE.sub(" ", FILE_RE.sub(" ", text))
        names = {
            name
            for name in WORD_RE.findall(outside)
            if name.strip("_") and not name.startswith("__")
        }
        for cited, suffix in CITE_RE.findall(text):
            targets = targets_of(cited, doc)
            if not targets:
                continue
            hit = sorted(
                {name for target in targets for name in names & identifiers(target)}
            )
            if hit:
                found.append((doc, int(number), cited + suffix, hit))
    return found


def test_no_citation_of_the_family_names_the_identifier_it_cites() -> None:
    violations = _violations()
    assert not violations, (
        "a citation names, on its own line, an identifier defined in the "
        "cited file -- drop the number, the name is already there:\n  "
        + "\n  ".join(
            f"{doc}:{number} {cited} names={hit}"
            for doc, number, cited, hit in violations
        )
    )


MODULE = """\
from elsewhere import only_imported

PUBLIC = 1
_PRIVATE = 2


class Thing:
    def __init__(self):
        self.ready = False


def mod():
    \"\"\"The file stem: counted as a name if the stem rule fails.\"\"\"


def defined_here():
    raise NotImplementedError
"""


def _stage(root: Path, relative: str, text: str) -> None:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    assert _git(root, "add", "--", relative).returncode == 0


@pytest.fixture
def family_repo(tmp_path: Path) -> Path:
    """A repository of one package: a module, and the README that cites it."""
    root = tmp_path / "repo"
    root.mkdir(parents=True)
    assert _git(root, "init", "-q").returncode == 0
    _stage(root, "argumentation_analysis/pkg/mod.py", MODULE)
    return root


PKG_README = "argumentation_analysis/pkg/README.md"


def _readme_violations(root: Path, line: str) -> list[Violation]:
    _stage(root, PKG_README, line + "\n")
    return _violations(root=root)


def test_a_citation_whose_line_names_a_definition_is_flagged(family_repo: Path) -> None:
    """The witness is not a tautology: the rule it pins reddens."""
    found = _readme_violations(family_repo, "voir `mod.py:16` : `defined_here` leve.")
    assert found == [(PKG_README, 1, "mod.py:16", ["defined_here"])], found


def test_a_line_that_names_nothing_of_the_file_keeps_its_number(
    family_repo: Path,
) -> None:
    assert not _readme_violations(
        family_repo, "voir `mod.py:16` (la derniere fonction du module)."
    )


def test_a_name_the_cited_file_only_imports_is_not_a_definition(
    family_repo: Path,
) -> None:
    assert not _readme_violations(family_repo, "voir `mod.py:1` (`only_imported`).")


def test_the_file_stem_is_not_a_name_the_line_gives(family_repo: Path) -> None:
    assert not _readme_violations(family_repo, "voir `mod.py:12` et `mod.py`.")


def test_a_module_reference_is_a_path_not_a_name(family_repo: Path) -> None:
    assert not _readme_violations(
        family_repo, "voir `argumentation_analysis.pkg.mod:defined_here`, `mod.py:16`."
    )


def test_a_dunder_is_not_a_name_a_reader_searches_for(family_repo: Path) -> None:
    assert not _readme_violations(family_repo, "voir `mod.py:8` (`__init__`).")


def test_a_private_constant_and_a_dotted_name_count_as_definitions(
    family_repo: Path,
) -> None:
    assert _readme_violations(family_repo, "voir `mod.py:4` (`_PRIVATE`).") == [
        (PKG_README, 1, "mod.py:4", ["_PRIVATE"])
    ]
    assert _readme_violations(family_repo, "voir `mod.py:8` (`Thing.__init__`).") == [
        (PKG_README, 1, "mod.py:8", ["Thing"])
    ]


def test_a_relative_path_is_read_from_the_ancestors(family_repo: Path) -> None:
    """``pkg/mod.py``, written from a README that sits elsewhere."""
    line = "voir `pkg/mod.py:16` (`defined_here`)."
    _stage(family_repo, "argumentation_analysis/other/README.md", line + "\n")
    assert _violations(root=family_repo) == [
        ("argumentation_analysis/other/README.md", 1, "pkg/mod.py:16", ["defined_here"])
    ]


def test_a_file_name_shared_by_several_files_is_not_guessed(
    family_repo: Path,
) -> None:
    """The witness reads the file the path names; a name shared by several
    files and named by no path is left alone (``main.py`` is seven files)."""
    _stage(family_repo, "argumentation_analysis/a/twin.py", "OTHER = 1\n")
    _stage(
        family_repo,
        "argumentation_analysis/b/twin.py",
        "def defined_in_the_twin():\n    return 1\n",
    )
    line = "voir `twin.py:1` (`defined_in_the_twin`)."
    _stage(family_repo, "argumentation_analysis/c/README.md", line + "\n")
    assert not _violations(root=family_repo)


def test_a_file_named_once_is_read_wherever_it_lives(family_repo: Path) -> None:
    """A path that names no file: the one file of that name is the cited one."""
    _stage(
        family_repo,
        "argumentation_analysis/elsewhere/solo.py",
        "def only_one():\n    return 1\n",
    )
    line = "voir `solo.py:1` (`only_one`)."
    _stage(family_repo, "argumentation_analysis/c/README.md", line + "\n")
    assert _violations(root=family_repo) == [
        ("argumentation_analysis/c/README.md", 1, "solo.py:1", ["only_one"])
    ]


def test_a_path_written_from_the_root_reaches_the_root_file(
    family_repo: Path,
) -> None:
    """``api/main.py`` written from a package is the file at the root."""
    _stage(family_repo, "argumentation_analysis/api/main.py", "PACKAGE = 1\n")
    _stage(family_repo, "api/main.py", "ROOT_ONLY = 1\n")
    line = "voir `api/main.py:1` (`ROOT_ONLY`)."
    _stage(family_repo, "argumentation_analysis/pkg/README.md", line + "\n")
    assert _violations(root=family_repo) == [
        (PKG_README, 1, "api/main.py:1", ["ROOT_ONLY"])
    ]


def test_a_readme_outside_the_family_is_not_read(family_repo: Path) -> None:
    line = "voir `argumentation_analysis/pkg/mod.py:16` (`defined_here`)."
    _stage(family_repo, "docs/README.md", line + "\n")
    assert not _violations(root=family_repo)
