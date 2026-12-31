"""#2536: an undefined name fails a gate that can fail.

The CI lint step runs flake8 with ``continue-on-error: true``, so its green
says nothing about undefined names. This test is the gate for that one code:
it runs flake8's F821 check, with the repository's configuration, over every
tracked root that holds Python files, and expects no site **in a tracked
file**.

Its control is the blind spot #2536 measured. While ``.flake8`` listed F821 in
``ignore``, ``flake8 --select=F821`` printed nothing for a file with an
undefined name. The control runs the same command on such a file and expects
the site.

#2873: the sites are kept only when the file they name is in the index. flake8
walks the roots on disk, so an untracked tree under a tracked root reached the
verdict — measured on a seat holding a 3.8 GB local Octave install (0 files in
the index) under ``libs/``: hundreds of F821 sites CI can never reproduce, and
a gate that says "no tracked root has an undefined name" while measuring what
the seat happened to download. Filtering the REPORT against ``git ls-files``
rather than changing what flake8 walks keeps the configuration's exclusions
intact — passing explicit file paths instead was measured to bypass them and
resurrect 12 sites in archived/student trees that the config excludes.

#4352: the roots are still walked, but the walk no longer enters the seat's
own Python trees. A directory the index lists no Python file under is the
seat's — downloaded, built, cached — and the gate tells flake8 to leave out
the ones that hold Python files on disk, by absolute path (the form the
configuration's own path patterns take). Measured on a seat holding a local
Octave and a Node distribution under ``libs/``: 186 s of a 243 s walk, 798
sites, none in a tracked file, and a 300 s bound that reddened under load.
With the six trees left out the same walk took 68 s and read 3 328 files — the
tracked ones the configuration does not exclude — instead of 6 854. Nothing the
gate counts moves: a tree left out holds no tracked Python file, and the gate
asserts it on every run.
"""

import os
import subprocess
import sys
from collections import Counter
from pathlib import Path

import pytest

from tests.support.tree_walk import PROBE_PREFIX, iter_files

REPO = Path(__file__).resolve().parents[2]
BOUND = 300


def _git_ls_files(pattern):
    listed = subprocess.run(
        ["git", "ls-files", pattern],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=True,
        timeout=120,
    ).stdout.splitlines()
    return [path for path in listed if path.strip()]


def _tracked_python_roots():
    roots = sorted({path.split("/", 1)[0] for path in _git_ls_files("*.py")})
    # Non-vacuity: a silent index (wrong cwd, git missing, an empty checkout)
    # would otherwise make the gate pass by measuring nothing.
    assert "argumentation_analysis" in roots and "tests" in roots, roots
    return roots


def _tracked_python_files():
    files = _git_ls_files("*.py")
    assert "argumentation_analysis/core/jvm_setup.py" in files, files[:10]
    return set(files)


def _tracked_python_directories(files):
    """Every directory the index lists a Python file under, directly or not."""
    directories = set()
    for path in files:
        parts = path.split("/")
        directories.update("/".join(parts[:index]) for index in range(1, len(parts)))
    return directories


def _holds_python(tree):
    """Whether a tree holds a Python file on disk. It lists; it reads nothing.

    ``iter_files`` is the tests tree's one walker (#2607): it passes over a
    directory that vanishes mid-walk, and never enters a nested session's
    ``_probe_`` directory.
    """
    return next(iter_files(tree), None) is not None


def _trees_the_index_ignores(roots, tracked_directories, base=REPO):
    """The seat's Python trees under the tracked roots (#4352), relative and posix.

    The index is walked down from each root: a directory it lists a Python
    file under is entered, a directory it lists none under is the seat's own.
    Of those, only the ones that hold a Python file on disk are worth an
    entry — they are the ones flake8 would read; the others cost it a listing.
    A nested session's ``_probe_`` directory is neither entered nor left out:
    it is created and deleted while the suite runs (#2607).
    """
    ignored = []
    for root in roots:
        pending = [base / root]
        while pending:
            try:
                entries = list(os.scandir(pending.pop()))
            except OSError:
                continue
            for entry in entries:
                try:
                    is_directory = entry.is_dir(follow_symlinks=False)
                except OSError:
                    continue
                if not is_directory or entry.name.startswith(PROBE_PREFIX):
                    continue
                relative = Path(entry.path).relative_to(base).as_posix()
                if relative in tracked_directories:
                    pending.append(Path(entry.path))
                elif _holds_python(entry.path):
                    ignored.append(relative)
    return sorted(ignored)


def _tracked_python_under(trees, files):
    """The tracked Python files a list of trees would hide from the walk."""
    prefixes = tuple(tree + "/" for tree in trees)
    return [path for path in files if path.startswith(prefixes)]


def _f821(*paths, exclude=()):
    command = [sys.executable, "-m", "flake8", "--select=F821"]
    if exclude:
        command.append("--extend-exclude=" + ",".join(exclude))
    return subprocess.run(
        [*command, *paths],
        cwd=REPO,
        capture_output=True,
        text=True,
        timeout=BOUND,
    )


def _f821_over_tracked_roots(roots):
    """The gate's own command: the tracked roots, minus the seat's Python trees.

    A tree left out must hold no tracked Python file, or the walk would lose
    a site the gate counts. That is asserted here, on every run, before
    flake8 is asked anything.
    """
    files = _git_ls_files("*.py")
    ignored = _trees_the_index_ignores(roots, _tracked_python_directories(files))
    hidden = _tracked_python_under(ignored, files)
    assert not hidden, "trees left out hold tracked Python files:\n" + "\n".join(hidden)
    return _f821(*roots, exclude=[str(REPO / tree) for tree in ignored])


def _site_path(line):
    """The file a flake8 line names, in the index's spelling (posix, relative)."""
    return line.split(":", 1)[0].replace("\\", "/")


def _tracked_sites(result):
    """The reported sites whose file is in the index — the gate's population."""
    tracked = _tracked_python_files()
    return [
        line
        for line in result.stdout.splitlines()
        if line.strip() and _site_path(line) in tracked
    ]


def test_the_check_sees_an_undefined_name(tmp_path):
    probe = tmp_path / "probe.py"
    probe.write_text("def f():\n    return undefined_name_2536\n", encoding="utf-8")
    result = _f821(str(probe))
    assert "F821 undefined name 'undefined_name_2536'" in result.stdout, (
        result.stdout + result.stderr
    )


def test_no_tracked_root_has_an_undefined_name():
    result = _f821_over_tracked_roots(_tracked_python_roots())
    offenders = _tracked_sites(result)
    assert not offenders, "\n".join(offenders)
    assert result.returncode in (
        0,
        1,
    ), f"flake8 did not run: rc={result.returncode}\n{result.stderr}"


def test_an_untracked_file_under_a_tracked_root_is_not_counted(tmp_path):
    """The #2873 witness: the verdict follows the index, not the disk.

    The probe is a real, untracked file inside the tracked ``tests`` root
    carrying the same undefined name the control uses. flake8 walking the root
    DOES report it (asserted below — otherwise this witness would pass for the
    wrong reason), and the gate's population drops it because no index entry
    names it. As a control of the control, a TRACKED file with the same site
    stays counted (asserted by the sibling test below — without it, a filter
    that dropped everything would pass this witness).
    """
    probe = REPO / "tests" / "_untracked_probe_2873.py"
    try:
        probe.write_text("def f():\n    return undefined_name_2873\n", encoding="utf-8")
        assert probe.is_file()
        assert probe.relative_to(REPO).as_posix() not in _tracked_python_files()

        on_disk = _f821(str(probe))
        assert (
            "undefined_name_2873" in on_disk.stdout
        ), "the probe must be a site flake8 sees when pointed at it"
        walked = _f821("tests")
        assert (
            "undefined_name_2873" in walked.stdout
        ), "flake8 walking the root must see the probe — the disk walk is real"
        assert "undefined_name_2873" not in "\n".join(_tracked_sites(walked))
    finally:
        probe.unlink()
    assert not probe.exists()


def test_a_tracked_file_with_the_same_site_stays_counted(tmp_path, monkeypatch):
    """The control of the control the #2873 witness promises: the population
    follows the index, so once the file is tracked the SAME site is kept.

    Hermetic: the probe is staged into a throwaway index (GIT_INDEX_FILE),
    seeded from HEAD — the checkout's real index is never written. The
    helpers inherit the environment, so the gate reads the same index this
    test staged into.
    """
    probe = REPO / "tests" / "_tracked_probe_2873.py"
    probe.write_text("def f():\n    return undefined_name_2873\n", encoding="utf-8")
    monkeypatch.setenv("GIT_INDEX_FILE", str(tmp_path / "index-2873"))
    subprocess.run(
        ["git", "read-tree", "HEAD"],
        cwd=REPO,
        check=True,
        timeout=120,
        capture_output=True,
    )
    subprocess.run(
        ["git", "add", "--", "tests/_tracked_probe_2873.py"],
        cwd=REPO,
        check=True,
        timeout=120,
        capture_output=True,
    )
    try:
        assert (
            "tests/_tracked_probe_2873.py" in _tracked_python_files()
        ), "the probe must be in the index the gate reads"
        walked = _f821("tests")
        assert (
            "undefined_name_2873" in walked.stdout
        ), "the probe is a real site — the walk must see it"
        assert "undefined_name_2873" in "\n".join(
            _tracked_sites(walked)
        ), "a TRACKED file with the same site stays counted"
    finally:
        probe.unlink()
    assert not probe.exists()


# --- #4352: the walk leaves out the seat's own Python trees -------------------


def _planted(base, *parts, text="x = 1\n"):
    """A file and the directories it needs, under ``base``; its posix path."""
    path = base.joinpath(*parts)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path.relative_to(base).as_posix()


def test_a_python_tree_the_index_ignores_is_named(tmp_path):
    """What the seat put under a tracked root: no index entry lists a Python
    file under it, and it holds one. The walk leaves it out."""
    _planted(tmp_path, "libs", "download", "deep", "tool.py")
    _planted(tmp_path, "libs", "kept", "module.py")
    index = {"libs", "libs/kept"}
    assert _trees_the_index_ignores(["libs"], index, base=tmp_path) == ["libs/download"]


def test_a_tree_the_index_ignores_without_python_is_not_named(tmp_path):
    """Nothing for flake8 to read in it: the walk stays as it was."""
    _planted(tmp_path, "libs", "data", "notes.txt")
    assert _trees_the_index_ignores(["libs"], {"libs"}, base=tmp_path) == []


def test_a_directory_the_index_knows_is_entered_not_named(tmp_path):
    """The index is followed down: a known directory is walked through, and
    only its own unknown children are named."""
    _planted(tmp_path, "libs", "kept", "module.py")
    _planted(tmp_path, "libs", "kept", "_build", "generated.py")
    index = {"libs", "libs/kept"}
    assert _trees_the_index_ignores(["libs"], index, base=tmp_path) == [
        "libs/kept/_build"
    ]


def test_a_nested_sessions_probe_directory_is_left_alone(tmp_path):
    """``tests/nested_pytest.py`` creates and deletes its ``_probe_`` directories
    while the suite runs (#2607). The walk neither enters one nor leaves one
    out — under ``tests`` as under any other tracked root."""
    _planted(tmp_path, "tests", "_probe_example", "probe.py")
    _planted(tmp_path, "libs", "data", "_probe_example", "tool.py")
    index = {"tests", "libs"}
    assert _trees_the_index_ignores(["tests", "libs"], index, base=tmp_path) == []


def test_a_root_that_is_a_file_is_skipped(tmp_path):
    """``conftest.py`` is a tracked root of this repository, and a file."""
    _planted(tmp_path, "conftest.py")
    _planted(tmp_path, "apps", "kept", "module.py")
    index = {"apps", "apps/kept"}
    assert _trees_the_index_ignores(["conftest.py", "apps"], index, base=tmp_path) == []


def test_a_tree_hides_only_the_python_files_under_it():
    files = [
        "libs/kept.py",
        "libs/portable_octave/tool.py",
        "libs/portable_octave_extra/tool.py",
        "tests/portable_octave/tool.py",
    ]
    assert _tracked_python_under(["libs/portable_octave"], files) == [
        "libs/portable_octave/tool.py"
    ]


def test_the_gate_refuses_a_tree_holding_a_tracked_python_file(monkeypatch):
    """The control of the ignore list. A named tree that holds a file the index
    lists would take a site away from the verdict: the gate refuses before it
    asks flake8 anything."""
    monkeypatch.setattr(
        sys.modules[__name__],
        "_trees_the_index_ignores",
        lambda roots, tracked_directories, base=REPO: ["tests/unit"],
    )
    with pytest.raises(AssertionError) as refused:
        _f821_over_tracked_roots(["tests"])
    assert "tests/unit/test_undefined_names_gate_2536.py" in str(refused.value)


def test_the_gate_leaves_out_a_python_tree_the_index_ignores():
    """The #4352 witness, on disk: the gate's own command does not walk a tree
    the seat added under a tracked root, and still walks what sits next to it.

    The tree is planted under the smallest tracked root, with a real undefined
    name in it; a second probe with another undefined name sits in the root's
    own directory. The plain walk of the root sees both (asserted first —
    otherwise this witness would pass for the wrong reason); the gate's own
    command sees the second only.
    """
    counts = Counter(
        path.split("/", 1)[0] for path in _git_ls_files("*.py") if "/" in path
    )
    root = min(counts, key=lambda name: (counts[name], name))
    tree = root + "/_untracked_tree_4352"
    hold = _planted(
        REPO,
        tree,
        "hold.py",
        text="def f():\n    return undefined_name_4352_tree\n",
    )
    side = REPO / root / "_untracked_probe_4352.py"
    try:
        side.write_text(
            "def f():\n    return undefined_name_4352_side\n", encoding="utf-8"
        )
        files = _git_ls_files("*.py")
        assert hold not in files and side.relative_to(REPO).as_posix() not in files

        plain = _f821(root)
        assert plain.returncode == 1, plain.stdout + plain.stderr
        assert (
            "undefined_name_4352_tree" in plain.stdout
        ), "the plain walk sees the tree"
        assert "undefined_name_4352_side" in plain.stdout

        ignored = _trees_the_index_ignores([root], _tracked_python_directories(files))
        assert tree in ignored
        assert _tracked_python_under([tree], files) == []

        gated = _f821_over_tracked_roots([root])
        assert gated.returncode == 1, gated.stdout + gated.stderr
        assert "undefined_name_4352_tree" not in gated.stdout
        assert "undefined_name_4352_side" in gated.stdout
    finally:
        for path in (REPO / hold, side):
            if path.exists():
                path.unlink()
        (REPO / tree).rmdir()
    assert not (REPO / tree).exists() and not side.exists()


def test_a_tree_the_configuration_excludes_stays_out_of_the_walk(tmp_path, monkeypatch):
    """The #2873 lesson, kept through #4352: the gate hands flake8 the ROOTS,
    so the configuration still prunes the trees it excludes.

    ``docs/archives`` is tracked and excluded by ``.flake8``, and every tracked
    Python file under ``docs`` is in it. A file staged there with an undefined
    name is a site when its path is passed to flake8 (asserted first), and no
    command of the gate reports it: handing flake8 the tracked files instead
    of the roots — the form #2873 measured — would.

    Hermetic: the probe is staged into a throwaway index (GIT_INDEX_FILE),
    seeded from HEAD — the checkout's real index is never written.
    """
    relative = "docs/archives/_tracked_probe_4352.py"
    probe = REPO / relative
    probe.write_text(
        "def f():\n    return undefined_name_4352_archived\n", encoding="utf-8"
    )
    monkeypatch.setenv("GIT_INDEX_FILE", str(tmp_path / "index-4352"))
    for command in (["read-tree", "HEAD"], ["add", "--", relative]):
        subprocess.run(
            ["git", *command],
            cwd=REPO,
            check=True,
            timeout=120,
            capture_output=True,
        )
    try:
        assert relative in _git_ls_files(
            "*.py"
        ), "the probe must be in the gate's index"
        pointed = _f821(str(probe))
        assert (
            "undefined_name_4352_archived" in pointed.stdout
        ), "its path passed, a site"
        walked = _f821_over_tracked_roots(["docs"])
        assert walked.returncode in (0, 1), walked.stderr
        assert "undefined_name_4352_archived" not in walked.stdout
    finally:
        probe.unlink()
    assert not probe.exists()
