"""A test never replaces a function of the process-wide ``time`` module.

``monkeypatch.setattr(mod.time, "sleep", ...)`` and ``patch("mod.time.sleep")`` both
reach the one ``time`` module that every thread reads. Daemon threads left by other
tests then loop without a pause. On 23/12 one of them filled the recording list of a
stub faster than pytest could print it: the job ran into its 15-minute limit on two
pull requests that had not touched that test.

Replace the name in the module under test instead:
``monkeypatch.setattr(mod, "time", SimpleNamespace(sleep=...))``.
"""

import ast
import re
from pathlib import Path

import pytest

from tests.support.tree_walk import iter_files

TESTS = Path(__file__).resolve().parents[2]
CLOCK = {"sleep", "time", "perf_counter", "monotonic"}
# Read every file, parse only those that could hold such a call.
CLOCK_NAME = re.compile(
    r"\btime(?:\.|\s*,\s*[\"'])(?:sleep|time|perf_counter|monotonic)[\"']"
)


def _worth_parsing(text):
    return CLOCK_NAME.search(text) is not None


def _text(node):
    return node.value if isinstance(node, ast.Constant) else None


def _replaces_the_global_clock(call):
    """True when one call replaces an attribute of the ``time`` module itself."""
    texts = [_text(arg) for arg in call.args]
    for text in texts:
        parts = text.split(".") if isinstance(text, str) else []
        if len(parts) >= 2 and parts[-2] == "time" and parts[-1] in CLOCK:
            return True
    if len(call.args) < 2 or texts[1] not in CLOCK:
        return False
    owner = call.args[0]
    name = getattr(owner, "attr", None) or getattr(owner, "id", None)
    return name == "time"


def _patchers(tree):
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            name = getattr(node.func, "attr", None) or getattr(node.func, "id", None)
            if name in {"setattr", "patch", "object"}:
                yield node


@pytest.mark.parametrize(
    "source, caught",
    [
        ('monkeypatch.setattr(jp.time, "sleep", waited.append)', True),
        ('monkeypatch.setattr(time, "sleep", waited.append)', True),
        ('monkeypatch.setattr("time.sleep", stub)', True),
        ('patch("time.sleep", return_value=None)', True),
        ('patch("package.module.time.perf_counter")', True),
        ('patch.object(module.time, "monotonic")', True),
        ('monkeypatch.setattr(jp, "time", SimpleNamespace(sleep=stub))', False),
        ('patch("package.module.time")', False),
        ('patch("asyncio.sleep")', False),
    ],
)
def test_the_scan_tells_the_two_forms_apart(source, caught):
    assert not caught or _worth_parsing(source), "the file would not be parsed"
    calls = list(_patchers(ast.parse(source)))
    assert [_replaces_the_global_clock(call) for call in calls] == [caught]


def test_no_test_replaces_the_global_clock():
    found, read = [], 0
    for path in sorted(iter_files(TESTS)):
        text = path.read_text(encoding="utf-8-sig")
        read += 1
        if not _worth_parsing(text):
            continue
        tree = ast.parse(text)
        found += [
            f"{path.relative_to(TESTS).as_posix()}:{call.lineno}"
            for call in _patchers(tree)
            if _replaces_the_global_clock(call)
        ]
    assert read > 500, "the scan did not read the test tree"
    assert found == []
