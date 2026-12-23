"""A nested checkout must not inherit its parent's dotenv during collection."""

import importlib.util
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[4]
NAME = "ISSUE_4096_SYNTHETIC_PARENT_KEY"

# Exercise the early upward search even when the optional plugin is absent.
_SIMULATED_PLUGIN = """\
import pytest
from dotenv import find_dotenv, load_dotenv

def pytest_addoption(parser):
    parser.addini("env_files", type="linelist", default=[".env"], help="env files")

@pytest.hookimpl(tryfirst=True)
def pytest_load_initial_conftests(args, early_config, parser):
    for filename in early_config.getini("env_files"):
        load_dotenv(find_dotenv(filename, usecwd=True))
"""


@pytest.mark.parametrize("plugin_kind", ["real", "simulated"])
def test_pytest_collection_does_not_load_parent_dotenv(tmp_path, plugin_kind):
    if plugin_kind == "real" and importlib.util.find_spec("pytest_dotenv") is None:
        pytest.skip("pytest-dotenv is not installed; the simulated control still runs")
    parent = tmp_path / "parent"
    nested = parent / "nested"
    nested.mkdir(parents=True)
    (parent / ".env").write_text(f"{NAME}=synthetic-only\n", encoding="utf-8")
    (nested / "pytest.ini").write_text(
        (REPO / "pytest.ini").read_text(encoding="utf-8"), encoding="utf-8"
    )
    (nested / "test_probe.py").write_text(
        f"import os\nassert {NAME!r} not in os.environ\ndef test_probe(): pass\n",
        encoding="utf-8",
    )
    plugin = "pytest_dotenv.plugin"
    if plugin_kind == "simulated":
        plugin = "simulated_dotenv_plugin"
        (nested / (plugin + ".py")).write_text(_SIMULATED_PLUGIN, encoding="utf-8")
    env = {
        k: os.environ[k]
        for k in ("PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "HOME", "USERPROFILE")
        if k in os.environ
    }
    env.update(
        PYTEST_DISABLE_PLUGIN_AUTOLOAD="1",
        PYTHONNOUSERSITE="1",
        PYTHONPATH=str(nested),
    )
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "--collect-only",
            "-q",
            "-o",
            "addopts=",
            "-p",
            plugin,
        ],
        cwd=nested,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "test_probe.py::test_probe" in result.stdout
    control = subprocess.run(
        [*result.args, "-o", "env_files=.env"],
        cwd=nested,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert control.returncode == 2, control.stdout + control.stderr
    assert NAME in control.stdout and "AssertionError" in control.stdout


def test_strict_config_without_dotenv_plugin(tmp_path):
    env = {
        k: os.environ[k]
        for k in ("PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "HOME", "USERPROFILE")
        if k in os.environ
    }
    env.update(PYTEST_DISABLE_PLUGIN_AUTOLOAD="1", PYTHONNOUSERSITE="1")
    for with_conftest in (False, True):
        root = tmp_path / str(with_conftest)
        root.mkdir()
        (root / "pytest.ini").write_text("[pytest]\nenv_files =\n", encoding="utf-8")
        (root / "test_probe.py").write_text(
            "def test_probe(): pass\n", encoding="utf-8"
        )
        if with_conftest:
            (root / "conftest.py").write_text(
                (REPO / "conftest.py").read_text(encoding="utf-8"), encoding="utf-8"
            )
        result = subprocess.run(
            [sys.executable, "-m", "pytest", "--collect-only", "--strict-config", "-q"],
            cwd=root,
            env=env,
            capture_output=True,
            text=True,
            timeout=120,
        )
        if with_conftest:
            assert result.returncode == 0, result.stdout + result.stderr
            assert "test_probe.py::test_probe" in result.stdout
        else:
            assert result.returncode == 4, result.stdout + result.stderr
            assert "Unknown config option: env_files" in result.stderr
