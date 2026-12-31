# -*- coding: utf-8 -*-
"""#4362 — the tab bar cuts the names of its tabs.

The bar was one row of nine buttons. A button could shrink below its own
name, and the button clipped what did not fit (``overflow: hidden``): at
1280 px five names of the nine were cut, at 1366 px three, at 1600 px none.
The reader saw « 🔄 Reconstru… » and could not read the tab.

A browser cannot be asked in a unit test (jsdom computes no layout), so
what is held here is the rule the stylesheet must keep, and the rule is the
repair: the row wraps, a button never shrinks below its name, a name never
breaks in the middle, and the bar never pushes the page sideways. The proof
that the rule holds is a render at the widths where the defect was seen; it
is in the pull request.
"""

import re
from pathlib import Path
from typing import Dict

ROOT = Path(__file__).resolve().parents[3]
APP_CSS = (
    ROOT / "services" / "web_api" / "interface-web-argumentative" / "src" / "App.css"
)

_COMMENT = re.compile(r"/\*.*?\*/", re.DOTALL)


def _rule(css: str, selector: str) -> str:
    """The body of the rule whose selector is exactly ``selector``.

    A pseudo-selector (``.tab-button:hover``) is a different rule and is
    not the one that decides the width of a name.
    """
    match = re.search(r"(?m)^" + re.escape(selector) + r"\s*\{([^}]*)\}", css)
    assert match is not None, f"no rule for {selector} in {APP_CSS}"
    return match.group(1)


def _declarations(body: str) -> Dict[str, str]:
    """The declarations of a rule body: property -> value."""
    body = _COMMENT.sub("", body)
    declarations = {}
    for chunk in body.split(";"):
        if ":" not in chunk:
            continue
        name, _, value = chunk.partition(":")
        declarations[name.strip()] = value.strip()
    return declarations


def _css() -> str:
    return APP_CSS.read_text(encoding="utf-8-sig")


class TestTheTabNamesAreWhole:
    def test_the_row_of_tabs_wraps_instead_of_squeezing(self) -> None:
        """A name that does not fit moves to the next line, it is not cut."""
        declarations = _declarations(_rule(_css(), ".tab-container"))
        assert declarations.get("flex-wrap") == "wrap", declarations

    def test_a_button_never_shrinks_below_its_own_name(self) -> None:
        """This is what cut the names: the buttons shared one row's width."""
        declarations = _declarations(_rule(_css(), ".tab-button"))
        assert declarations.get("flex-shrink") == "0", declarations

    def test_a_name_never_breaks_in_the_middle(self) -> None:
        declarations = _declarations(_rule(_css(), ".tab-button"))
        assert declarations.get("white-space") == "nowrap", declarations

    def test_the_bar_never_pushes_the_page_sideways(self) -> None:
        """A very narrow screen scrolls the bar, not the page."""
        declarations = _declarations(_rule(_css(), ".tab-container"))
        assert declarations.get("overflow-x") == "auto", declarations
