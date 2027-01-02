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
