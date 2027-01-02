"""#4399: the React build is checked, not assumed.

Measured on 01/01: the e2e frontend fixture accepted a build from 11/10/2026
made for another seat — ``REACT_APP_BACKEND_URL=http://localhost:8095`` —
and the three browser tests each waited their 180 seconds for a refusal that
said nothing about the build. The fixture checked only that
``build/index.html`` existed.

Two cases, two surfaces: the fixture refuses to start on such a build, and
the web app warns about it and still serves the page. Both say the same
words, and both name the command that repairs the build.

Every witness works on a made-up directory: no browser, no model. The rule
and the fixture are witnessed on every seat; the cases on the application's
lifespan need the built page (``interface_web.app`` mounts ``build/`` as it
is imported) and skip where there is none.
"""

import logging
import os
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Optional

import pytest

from interface_web import frontend_build
from tests import conftest as root_conftest

FRONTEND_DIR = Path("services") / "web_api" / "interface-web-argumentative"
ROOT = Path(__file__).resolve().parents[3]
BUILT_PAGE = ROOT / FRONTEND_DIR / "build"
ADDRESS = "http://localhost:8095"

# ``interface_web.app`` mounts ``build/`` when it is imported, so importing it
# from this module's head stopped the collection of every run that has no
# built page (the replay band of ``requires_api_band.yml``). The application
# is imported inside the cases that need it, which skip without the page as
# ``test_proxy_cors_2739.py`` does; ``automated-tests`` builds the page.
needs_built_page = pytest.mark.skipif(
    not BUILT_PAGE.exists(), reason="React build prerequisite absent"
)


def _make_project(
    root: Path, *, address: Optional[str] = None, stale: bool = False
) -> Path:
    """A made-up checkout: the React app's directory, its build, its sources."""
    frontend = root / FRONTEND_DIR
    build = frontend / "build"
    src = frontend / "src"
    build.mkdir(parents=True)
    src.mkdir(parents=True)
    (build / "index.html").write_text(
        "<div id=root>" + (address or "") + "</div>", encoding="utf-8"
    )
    (build / "static.js").write_text(
        "var API_BASE_URL = " + (address or "''") + ";", encoding="utf-8"
    )
    source = src / "App.js"
    source.write_text("export default () => null;", encoding="utf-8")
    if stale:
        # The build was written yesterday; the source was written since.
        # The two built files are named — no walk of the made-up tree
        # (the walk inventory #2607 lists every recursive walk of the tests).
        yesterday = time.time() - 86400
        for built in (build / "index.html", build / "static.js"):
            os.utime(built, (yesterday, yesterday))
    else:
        # The build was written after the sources it was made from.
        older = time.time() - 86400
        os.utime(source, (older, older))
    return root


class _App:
    """What the lifespan needs: a place to keep its client."""

    def __init__(self) -> None:
        self.state = SimpleNamespace()


def test_the_fixture_refuses_a_build_that_carries_an_absolute_address(tmp_path):
    project = _make_project(tmp_path, address=ADDRESS)

    with pytest.raises(RuntimeError) as refusal:
        root_conftest._e2e_frontend_build(project)

    message = str(refusal.value)
    assert "absolute API address" in message
    assert ADDRESS in message
    assert "npm run build" in message


def test_the_fixture_refuses_a_build_older_than_the_sources(tmp_path):
    project = _make_project(tmp_path, stale=True)

    with pytest.raises(RuntimeError) as refusal:
        root_conftest._e2e_frontend_build(project)

    message = str(refusal.value)
    assert "older than the sources" in message
    assert "npm run build" in message


def test_the_fixture_accepts_a_sound_build(tmp_path):
    """The control: a build made from the sources is the one it waits for."""
    project = _make_project(tmp_path)

    index = root_conftest._e2e_frontend_build(project)

    assert index.is_file()


@needs_built_page
@pytest.mark.parametrize(
    "case",
    [{"address": ADDRESS}, {"stale": True}],
    ids=["absolute-address", "older-than-sources"],
)
async def test_the_app_warns_and_still_serves(case, tmp_path, monkeypatch, caplog):
    from interface_web import app as web_app

    project = _make_project(tmp_path, **case)
    monkeypatch.setattr(web_app, "STATIC_FILES_DIR", project / FRONTEND_DIR / "build")
    monkeypatch.setattr(web_app, "FRONTEND_SRC_DIR", project / FRONTEND_DIR / "src")

    with caplog.at_level(logging.WARNING):
        async with web_app.lifespan(_App()):
            pass

    warnings = [
        record for record in caplog.records if record.levelno >= logging.WARNING
    ]
    assert len(warnings) == 1, [record.getMessage() for record in caplog.records]
    message = warnings[0].getMessage()
    assert "does not match the sources" in message
    assert "npm run build" in message


@needs_built_page
async def test_the_app_says_nothing_about_a_sound_build(tmp_path, monkeypatch, caplog):
    from interface_web import app as web_app

    project = _make_project(tmp_path)
    monkeypatch.setattr(web_app, "STATIC_FILES_DIR", project / FRONTEND_DIR / "build")
    monkeypatch.setattr(web_app, "FRONTEND_SRC_DIR", project / FRONTEND_DIR / "src")

    with caplog.at_level(logging.WARNING):
        async with web_app.lifespan(_App()):
            pass

    assert [
        record for record in caplog.records if record.levelno >= logging.WARNING
    ] == []


def test_the_rule_reads_a_build_that_is_not_there():
    """A build that does not exist is not a defect here: the fixture already
    refuses when the page itself is missing."""
    assert frontend_build.absolute_api_addresses(Path("/nonexistent")) == []
    assert (
        frontend_build.build_problems(Path("/nonexistent"), Path("/nonexistent")) == []
    )


def _newer_test_file(project: Path, relative: str) -> None:
    """Write a test file of the made-up app, after its build."""
    path = project / FRONTEND_DIR / "src" / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("test('invented', () => {});", encoding="utf-8")
    tomorrow = time.time() + 86400
    os.utime(path, (tomorrow, tomorrow))


@pytest.mark.parametrize(
    "relative",
    [
        "App.test.js",
        "components/report.test.jsx",
        "api.spec.js",
        "deep/__tests__/report.js",
        "setupTests.js",
    ],
    ids=["test-js", "test-jsx", "spec-js", "under-__tests__", "setupTests"],
)
def test_a_test_file_newer_than_the_build_does_not_make_it_old(tmp_path, relative):
    """Row 458: nothing reaches a test file from the entry of the app, so none
    of them is in the build. Measured on 02/01: the nine ``*.test.js`` of the
    app carry 95 test titles, and none of the titles is in the built bundles.
    A newer one used to make the check refuse the build."""
    project = _make_project(tmp_path)
    frontend = project / FRONTEND_DIR

    _newer_test_file(project, relative)

    assert frontend_build.build_problems(frontend / "build", frontend / "src") == []
    # The control, on the same made-up app: a source written at the same
    # moment makes the build old.
    source = frontend / "src" / "report.js"
    source.write_text("export const report = () => null;", encoding="utf-8")
    tomorrow = time.time() + 86400
    os.utime(source, (tomorrow, tomorrow))

    assert frontend_build.build_problems(frontend / "build", frontend / "src") == [
        "the build is older than the sources it was made from (report.js is newer)"
    ]


@pytest.mark.parametrize(
    "relative",
    ["latest.js", "contest.js", "test.utils.js", "report.tests.js"],
    ids=["latest", "contest", "test.utils", "tests-plural"],
)
def test_a_source_whose_name_only_looks_like_a_test_is_still_a_source(
    tmp_path, relative
):
    project = _make_project(tmp_path)
    frontend = project / FRONTEND_DIR
    source = frontend / "src" / relative
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_text("export default () => null;", encoding="utf-8")
    tomorrow = time.time() + 86400
    os.utime(source, (tomorrow, tomorrow))

    problems = frontend_build.build_problems(frontend / "build", frontend / "src")

    assert len(problems) == 1
    assert problems[0].endswith(f"({relative} is newer)")


def test_the_newest_source_is_read_past_the_test_files(tmp_path):
    """The walk itself: the newest file that is not a test file is the one
    named, whatever stands above it in the tree."""
    project = _make_project(tmp_path)
    src = project / FRONTEND_DIR / "src"
    (src / "a").mkdir()
    (src / "a" / "z.test.js").write_text("test('x', () => {});", encoding="utf-8")

    newest = frontend_build._newest_file(src)

    assert newest is not None and newest.name == "App.js"
