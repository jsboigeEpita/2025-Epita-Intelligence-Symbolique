"""Witness for #3738 — a tracked `.env` is tracked, and git says so from anywhere.

The defect: both cleanup scripts decided "is this sensitive file tracked?" with
``git status --porcelain "<path>"``, run through a shell, with no directory.
That command reports *changes* to the index or the working tree: a tracked,
unmodified file prints nothing, and the check read that silence as "correctly
ignored". Run from a subdirectory, the pathspec resolved against the caller's
directory instead of the repository root, and matched nothing at all.

The repair, measured here against temporary repositories (each script copied at
its real relative path and run as a subprocess):

- the decision is ``git ls-files --error-unmatch -- <path>``, as a list of
  arguments from the repository root (``_git``, the helper #3735 introduced):
  exit 0 means tracked, 1 means not;
- a tracked ``.env``, unmodified or modified, warns from the root **and** from a
  subdirectory;
- ``cleanup_project.check_sensitive_files`` untracks through a list of arguments
  from the root, and the file stays on the disk.

Every witness asserts a positive observation before trusting it: the temporary
repository really does track the ``.env`` it plants, so a run that saw nothing
would fail here rather than pass on the script's own report.
"""

from __future__ import annotations

import ast
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from tests.unit.scripts.test_cleanup_roots_3726 import (
    _env,
    _git,
    _install,
    _stub_package,
)

REPO_ROOT = Path(__file__).resolve().parents[3]
CLEANUP_DIR = Path("scripts") / "maintenance" / "cleanup"
SCRIPTS = {
    "cleanup_project": CLEANUP_DIR / "cleanup_project.py",
    "cleanup_repository": CLEANUP_DIR / "cleanup_repository.py",
}

ENV_PATH = "argumentation_analysis/.env"
OTHER_SENSITIVE = "argumentation_analysis/data/extract_sources.json"
SUBDIRECTORY = Path("scripts") / "maintenance"

#: what both scripts print when git's index follows the file
WARNING = "est suivi par Git!"
#: what they print when it does not — the sentence the old check could not support
NOT_TRACKED = "n'est pas suivi par Git"
#: what the dry run says the untrack would reach
DRY_RUN_UNTRACK = "[dry-run] serait retiré du suivi :"


def _tracked(root: Path) -> set[str]:
    return set(_git(root, "ls-files").stdout.split())


def _lines(output: str, *needles: str) -> list[str]:
    """The lines of ``output`` carrying every needle."""
    return [line for line in output.splitlines() if all(n in line for n in needles)]


def _repository(scratch: Path, *extra_tracked: str) -> Path:
    """A committed temporary repository: both scripts at their real path, a **tracked** `.env`."""
    root = _install(scratch / "repo")
    _stub_package(root)
    (root / ".gitignore").write_bytes(b".env\n**/.env\n")
    for relative, payload in {
        ENV_PATH: b"SECRET=witness\n",
        **{relative: b"payload\n" for relative in extra_tracked},
    }.items():
        target = root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(payload)
    _git(root, "init", "-q")
    # `-f` : la règle d'exclusion existe et le fichier est suivi quand même — l'état
    # que la règle ne protège plus, et celui que le contrôle doit signaler.
    _git(root, "add", "-f", "--all")
    _git(root, "commit", "-qm", "witness")
    assert ENV_PATH in _tracked(root), "the witness starts from a tracked .env"
    return root


def _run(
    root: Path, script: str, *args: str, cwd: Path | None = None
) -> "subprocess.CompletedProcess[str]":
    """The copied script, as a subprocess, from ``cwd`` (the repository root by default)."""
    return subprocess.run(
        [sys.executable, str(root / SCRIPTS[script]), *args],
        cwd=str(cwd or root),
        env=_env(root),
        capture_output=True,
        text=True,
        encoding="utf-8",
    )


# --------------------------------------------------------------------------- #
# Ask 2 — the four rows: tracked .env, unmodified or modified, root or subdirectory
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("script", sorted(SCRIPTS))
@pytest.mark.parametrize("state", ["unmodified", "modified"])
@pytest.mark.parametrize("caller", ["the root", "a subdirectory"])
def test_a_tracked_env_warns_from_anywhere(
    tmp_path: Path, script: str, state: str, caller: str
) -> None:
    root = _repository(tmp_path)
    if state == "modified":
        (root / ENV_PATH).write_bytes(b"SECRET=changed\n")
    cwd = root if caller == "the root" else root / SUBDIRECTORY

    result = _run(root, script, "--dry-run", cwd=cwd)

    assert result.returncode == 0, result.stderr
    assert _lines(result.stdout, WARNING), result.stdout
    assert ENV_PATH in _tracked(root), "a dry run changes no index"


def test_cleanup_project_names_the_tracked_file(tmp_path: Path) -> None:
    """The warning is only useful if the reader can see which file it is about."""
    root = _repository(tmp_path)

    result = _run(root, "cleanup_project", "--dry-run")

    assert result.returncode == 0, result.stderr
    assert _lines(result.stdout, WARNING, ENV_PATH), result.stdout


# --------------------------------------------------------------------------- #
# Ask 3 — cleanup_project untracks through a list from the root, and only then
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("state", ["unmodified", "modified"])
@pytest.mark.parametrize("caller", ["the root", "a subdirectory"])
def test_cleanup_project_untracks_the_env_from_the_root(
    tmp_path: Path, state: str, caller: str
) -> None:
    root = _repository(tmp_path)
    if state == "modified":
        (root / ENV_PATH).write_bytes(b"SECRET=changed\n")
    cwd = root if caller == "the root" else root / SUBDIRECTORY

    result = _run(root, "cleanup_project", cwd=cwd)

    # The effect, not the sentence: the index and the disk are what a reader relies on.
    assert result.returncode == 0, result.stderr
    assert _lines(result.stdout, WARNING), result.stdout
    assert ENV_PATH not in _tracked(root), "the untrack did not reach the index"
    assert (root / ENV_PATH).is_file(), "the payload stays on the disk"


def test_cleanup_project_dry_run_names_the_untrack_and_leaves_the_index(
    tmp_path: Path,
) -> None:
    root = _repository(tmp_path)

    result = _run(root, "cleanup_project", "--dry-run")

    assert result.returncode == 0, result.stderr
    assert _lines(result.stdout, DRY_RUN_UNTRACK, ENV_PATH), result.stdout
    assert ENV_PATH in _tracked(root), "a dry run changes no index"


def test_the_other_sensitive_pattern_is_checked_with_the_same_instrument(
    tmp_path: Path,
) -> None:
    """The loop covers two names: a repair that only knew `.env` would leave the other blind."""
    root = _repository(tmp_path, OTHER_SENSITIVE)

    result = _run(root, "cleanup_project")

    assert result.returncode == 0, result.stderr
    assert _lines(result.stdout, WARNING, OTHER_SENSITIVE), result.stdout
    assert OTHER_SENSITIVE not in _tracked(root)
    assert (root / OTHER_SENSITIVE).is_file()


@pytest.mark.parametrize("script", sorted(SCRIPTS))
def test_an_untracked_env_is_not_reported_as_tracked(
    tmp_path: Path, script: str
) -> None:
    """The other half of the check: what it may claim when the index does not follow."""
    root = _repository(tmp_path)
    _git(root, "rm", "--cached", "--force", "-q", "--", ENV_PATH)
    _git(root, "commit", "-qm", "untracked")
    assert ENV_PATH not in _tracked(root), "the witness starts from an untracked .env"

    result = _run(root, script, "--dry-run")

    assert result.returncode == 0, result.stderr
    assert not _lines(result.stdout, WARNING), result.stdout
    assert _lines(result.stdout, NOT_TRACKED), result.stdout


# --------------------------------------------------------------------------- #
# Ask 1 — the decision, read in the source: git's index, as a list, from the root
# --------------------------------------------------------------------------- #


def _module_functions(source: str) -> dict[str, ast.FunctionDef]:
    return {
        node.name: node
        for node in ast.parse(source).body
        if isinstance(node, ast.FunctionDef)
    }


def _string_constants(node: ast.AST) -> set[str]:
    """Every string literal the code of ``node`` uses — its docstring aside."""
    values = {
        child.value
        for child in ast.walk(node)
        if isinstance(child, ast.Constant) and isinstance(child.value, str)
    }
    docstring = ast.get_docstring(node, clean=False)
    if docstring is not None:
        values.discard(docstring)
    return values


def _subprocess_run_calls(node: ast.AST) -> list[ast.Call]:
    return [
        child
        for child in ast.walk(node)
        if isinstance(child, ast.Call)
        and isinstance(child.func, ast.Attribute)
        and isinstance(child.func.value, ast.Name)
        and child.func.value.id == "subprocess"
    ]


@pytest.mark.parametrize("script", sorted(SCRIPTS))
def test_the_decision_is_git_ls_files_error_unmatch(script: str) -> None:
    functions = _module_functions(
        (REPO_ROOT / SCRIPTS[script]).read_text(encoding="utf-8")
    )
    decision = functions.get("_is_tracked")
    assert decision is not None, "the instrument the sensitive-file check reads"

    constants = _string_constants(decision)
    assert {"ls-files", "--error-unmatch", "--"} <= constants, sorted(constants)
    assert "status" not in constants, "git status answers changes, not tracking"
    assert "porcelain" not in constants, sorted(constants)
    assert "returncode == 0" in ast.unparse(decision), "exit 0 is the answer"

    calls = [
        child
        for child in ast.walk(decision)
        if isinstance(child, ast.Call)
        and isinstance(child.func, ast.Name)
        and child.func.id == "_git"
    ]
    assert len(calls) == 1, [ast.unparse(call) for call in calls]
    assert [arg.value for arg in calls[0].args if isinstance(arg, ast.Constant)][
        :3
    ] == ["ls-files", "--error-unmatch", "--"]


@pytest.mark.parametrize("script", sorted(SCRIPTS))
def test_git_is_a_list_from_the_root(script: str) -> None:
    functions = _module_functions(
        (REPO_ROOT / SCRIPTS[script]).read_text(encoding="utf-8")
    )
    assert "_git" in functions, "the helper #3735 introduced"

    calls = _subprocess_run_calls(functions["_git"])
    assert calls, "a guard that read no call proves nothing"
    for call in calls:
        assert call.func.attr == "run", ast.unparse(call)
        assert isinstance(
            call.args[0], ast.List
        ), "a shell reads a string; git reads a list"
        keywords = {keyword.arg: keyword.value for keyword in call.keywords}
        assert "shell" not in keywords, ast.unparse(call)
        cwd = keywords.get("cwd")
        assert isinstance(cwd, ast.Name) and cwd.id == "PROJECT_ROOT", ast.unparse(call)


@pytest.mark.parametrize("script", sorted(SCRIPTS))
def test_no_git_call_goes_through_a_shell(script: str) -> None:
    """The whole module: a shell form left anywhere keeps a caller's directory deciding."""
    tree = ast.parse((REPO_ROOT / SCRIPTS[script]).read_text(encoding="utf-8"))

    calls = _subprocess_run_calls(tree)
    assert calls, "a guard that read no call proves nothing"
    for call in calls:
        assert isinstance(call.args[0], ast.List), ast.unparse(call)
        assert "shell" not in {keyword.arg for keyword in call.keywords}, ast.unparse(
            call
        )


# --------------------------------------------------------------------------- #
# Ask 4 — the mutation controls: born red, re-measured by every run
# --------------------------------------------------------------------------- #


def _replace_body(source: str, name: str, body: str) -> str:
    """``source`` with the body of the module-level function ``name`` replaced."""
    node = _module_functions(source)[name]
    lines = source.splitlines(keepends=True)
    returns = f" -> {ast.unparse(node.returns)}" if node.returns else ""
    signature = f"def {node.name}({ast.unparse(node.args)}){returns}:\n"
    return "".join(
        [
            *lines[: node.lineno - 1],
            signature,
            textwrap.indent(textwrap.dedent(body).strip("\n"), "    ") + "\n",
            *lines[node.end_lineno :],
        ]
    )


@pytest.mark.parametrize("script", sorted(SCRIPTS))
def test_the_status_instrument_is_seen_by_the_witness(
    tmp_path: Path, script: str
) -> None:
    """The old instrument put back: a tracked, unmodified `.env` reads as ignored."""
    root = _repository(tmp_path)
    target = root / SCRIPTS[script]
    target.write_bytes(
        _replace_body(
            target.read_text(encoding="utf-8"),
            "_is_tracked",
            'return bool(_git("status", "--porcelain", "--", relative_path).stdout.strip())',
        ).encode("utf-8")
    )

    result = _run(root, script, "--dry-run")

    assert result.returncode == 0, result.stderr
    assert not _lines(
        result.stdout, WARNING
    ), "git status prints nothing for an unmodified file"
    assert _lines(result.stdout, NOT_TRACKED), result.stdout


@pytest.mark.parametrize("script", sorted(SCRIPTS))
def test_a_git_call_without_the_root_is_seen_by_the_witness(
    tmp_path: Path, script: str
) -> None:
    """``cwd`` removed: the pathspec answers for the caller's directory, not the root."""
    root = _repository(tmp_path)
    target = root / SCRIPTS[script]
    # `locals().get("stdin")` : the body must fit both signatures — only
    # ``cleanup_repository.py``'s helper takes a stdin.
    target.write_bytes(
        _replace_body(
            target.read_text(encoding="utf-8"),
            "_git",
            "return subprocess.run(\n"
            '    ["git", *args], input=locals().get("stdin"), capture_output=True\n'
            ")",
        ).encode("utf-8")
    )

    result = _run(root, script, "--dry-run", cwd=root / SUBDIRECTORY)

    assert result.returncode == 0, result.stderr
    assert "Erreur non gérée" not in result.stdout, result.stdout
    assert not _lines(
        result.stdout, WARNING
    ), "from a subdirectory, the pathspec no longer names the file"
    assert _lines(result.stdout, NOT_TRACKED), result.stdout
    assert ENV_PATH in _tracked(root)
