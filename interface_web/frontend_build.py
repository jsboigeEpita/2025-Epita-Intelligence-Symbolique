"""What the React build carries, and when it was made.

Measured on 01/01 (#4399): a seat served a build from 11/10/2026, made with
``REACT_APP_BACKEND_URL=http://localhost:8095``. The browser then called the
API directly — without the token the proxy adds — and the three e2e tests
waited three minutes each for a refusal. Nothing said the build was stale:
``_e2e_frontend_build`` checked only that ``build/index.html`` existed.

Two defects, one place:

- the build carries an absolute API address: it was made for another seat;
- the build is older than the sources it was made from.

The rule lives here so that the e2e fixture (which refuses to start on such a
build) and the web app (which serves it, and warns) say the same thing.

What makes a build old is a source the build is made of. The files that only
the test runner reads are not among them: nothing reaches them from the
entry of the app. On 02/01 (row 458) the app's nine ``*.test.js`` carried 95
test titles, and none of the titles was in the built bundles. The check read
every file of the tree, so a test file written after the build made it call
the build old, and the e2e fixture refuse to start. Test files are left out
of the comparison.
"""

import re
from pathlib import Path
from typing import List, Optional, Sequence

# An absolute address to a local API. The browser would call it directly, and
# the proxy's token would not be there.
_ABSOLUTE_LOCAL_ADDRESS = re.compile(
    r"https?://(?:localhost|127\.0\.0\.1|\[::1\])(?::\d+)?"
)

# The files a build is made of: the page, and the bundles it loads.
_BUILT_SUFFIXES = (".html", ".js", ".css", ".json", ".map")

# The files that only the test runner reads: Jest's own patterns (a
# ``*.test.*`` or ``*.spec.*`` file, anything under ``__tests__``, the
# ``setupTests`` file).
_TEST_ONLY_NAME = re.compile(r"(\.(test|spec)|^setupTests)\.[cm]?[jt]sx?$")

REPAIR_COMMAND = "npm ci && npm run build"


def _test_only(path: Path) -> bool:
    """A file that only the test runner reads: never in a build."""
    if "__tests__" in path.parts:
        return True
    return _TEST_ONLY_NAME.search(path.name) is not None


def _newest_file(directory: Path) -> Optional[Path]:
    """The newest file of a directory tree that a build is made of, or
    ``None`` when there is none."""
    if not directory.is_dir():
        return None
    newest: Optional[Path] = None
    newest_time = 0.0
    for path in directory.rglob("*"):
        if not path.is_file() or _test_only(path):
            continue
        mtime = path.stat().st_mtime
        if mtime > newest_time:
            newest_time = mtime
            newest = path
    return newest


def _built_files(build_dir: Path) -> List[Path]:
    """The built files, in a stable order."""
    if not build_dir.is_dir():
        return []
    return [
        path
        for path in sorted(build_dir.rglob("*"))
        if path.is_file() and path.suffix in _BUILT_SUFFIXES
    ]


def absolute_api_addresses(build_dir: Path) -> List[str]:
    """The absolute local addresses the built files carry.

    A build made for another seat carries one; a build made for the proxy
    carries none, because the page calls relative paths.
    """
    found = set()
    for path in _built_files(build_dir):
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for address in _ABSOLUTE_LOCAL_ADDRESS.findall(text):
            found.add(address)
    return sorted(found)


def newest_built_time(build_dir: Path) -> Optional[float]:
    """When the build was written, or ``None`` when there is none."""
    times = [path.stat().st_mtime for path in _built_files(build_dir)]
    if not times:
        return None
    return max(times)


def build_problems(build_dir: Path, src_dir: Path) -> List[str]:
    """What is wrong with the build, in sentences. Empty when it is sound."""
    problems: List[str] = []

    addresses = absolute_api_addresses(build_dir)
    if addresses:
        problems.append(
            "the build carries an absolute API address ("
            + ", ".join(addresses)
            + "), so the browser would call that address directly, without the "
            "token the proxy adds"
        )

    built_time = newest_built_time(build_dir)
    newest_source = _newest_file(src_dir)
    if built_time is not None and newest_source is not None:
        if newest_source.stat().st_mtime > built_time:
            problems.append(
                "the build is older than the sources it was made from ("
                + newest_source.name
                + " is newer)"
            )

    return problems


def repair_message(problems: Sequence[str], frontend_dir: Optional[Path] = None) -> str:
    """The sentence a refusal and a warning carry.

    It ends with the command that repairs the build, because the operator
    needs the way out, not only the cause.
    """
    where = frontend_dir.as_posix() if frontend_dir is not None else "the frontend"
    return (
        "The React build does not match the sources ("
        + "; ".join(problems)
        + "). Rebuild it: in "
        + where
        + ", run `"
        + REPAIR_COMMAND
        + "`."
    )
