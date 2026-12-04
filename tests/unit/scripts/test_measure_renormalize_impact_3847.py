"""The witness of the renormalize measurement (#3847).

The instrument answers one question: which **committed** blobs does a
candidate attributes rule rewrite? These tests build a small checkout whose
committed bytes are known, and read the instrument's answer.

The checkout is built here rather than measured on the repository, so the
verdicts do not move when the repository's own rules move.
"""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from types import ModuleType

REPO_ROOT = Path(__file__).resolve().parents[3]
SCRIPT = REPO_ROOT / "scripts" / "security" / "measure_renormalize_impact.py"


def _load_module() -> ModuleType:
    name = "measure_renormalize_impact"
    spec = importlib.util.spec_from_file_location(name, SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    # The module has to be reachable in ``sys.modules``: its dataclasses look
    # their own module up there to resolve their annotations.
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


MODULE = _load_module()


def _git(repo: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", "-C", str(repo), *args], capture_output=True, check=True
    )
    return proc.stdout.decode("utf-8")


def _checkout(tmp_path: Path) -> Path:
    """A checkout holding one CRLF blob, one LF blob and one mirror."""
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")
    _git(repo, "config", "user.email", "witness@example.invalid")
    _git(repo, "config", "user.name", "witness")
    _git(repo, "config", "core.autocrlf", "false")
    (repo / "crlf.txt").write_bytes(b"first\r\nsecond\r\n")
    (repo / "lf.txt").write_bytes(b"first\nsecond\n")
    (repo / "mirror.csv").write_bytes(b"a,b\r\n1,2\r\n")
    _git(repo, "add", ".")
    _git(repo, "commit", "-q", "-m", "seed")
    return repo


def _candidate(tmp_path: Path, name: str, lines: list[str]) -> Path:
    path = tmp_path / name
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def test_the_repository_rules_rewrite_nothing(tmp_path: Path) -> None:
    """Without a candidate rule, no committed blob changes."""
    repo = _checkout(tmp_path)
    result = MODULE.measure(repo)
    assert result.count == 0, result.rewritten
    assert result.rewritten == ()


def test_a_text_rule_rewrites_the_crlf_blobs(tmp_path: Path) -> None:
    """``* text=auto`` rewrites every committed blob that carries a CR."""
    repo = _checkout(tmp_path)
    candidate = _candidate(tmp_path, "rule.txt", ["* text=auto"])
    result = MODULE.measure(repo, candidate)
    assert set(result.rewritten) == {"crlf.txt", "mirror.csv"}, result.rewritten
    assert "lf.txt" not in result.rewritten


def test_the_exemption_removes_exactly_the_exempted_blobs(tmp_path: Path) -> None:
    """``-text`` on one path takes that path out, and only that path."""
    repo = _checkout(tmp_path)
    candidate = _candidate(tmp_path, "rule.txt", ["* text=auto", "mirror.csv -text"])
    result = MODULE.measure(repo, candidate)
    assert set(result.rewritten) == {"crlf.txt"}, result.rewritten


def test_the_measurement_leaves_the_checkout_untouched(tmp_path: Path) -> None:
    """The measurement reads the committed bytes; it writes nothing."""
    repo = _checkout(tmp_path)
    candidate = _candidate(tmp_path, "rule.txt", ["* text=auto"])
    MODULE.measure(repo, candidate)
    assert _git(repo, "diff", "--cached", "--name-only").strip() == ""
    assert _git(repo, "status", "--porcelain").strip() == ""


def test_the_cli_renders_the_measurement_as_json(tmp_path: Path) -> None:
    """The command a reader runs prints the count and the list."""
    repo = _checkout(tmp_path)
    candidate = _candidate(tmp_path, "rule.txt", ["* text=auto"])
    proc = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--repo",
            str(repo),
            "--attributes-file",
            str(candidate),
            "--json",
        ],
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stderr
    payload = json.loads(proc.stdout)
    assert payload["count"] == 2, payload
    assert set(payload["rewritten"]) == {"crlf.txt", "mirror.csv"}, payload
    assert payload["autocrlf"] == "false", payload
