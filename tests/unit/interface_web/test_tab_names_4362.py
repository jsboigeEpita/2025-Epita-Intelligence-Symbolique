# -*- coding: utf-8 -*-
"""#4362 — the tab bar cuts the names of its tabs.

The bar was one row of nine buttons. A button could shrink below its own
name, and the button clipped what did not fit (``overflow: hidden``): at
1280 px five names of the nine were cut, at 1366 px three, at 1600 px none.
The reader saw « 🔄 Reconstru… » and could not read the tab.

A browser cannot be asked in a unit test (jsdom computes no layout), so
what is held here is the rule the stylesheet must keep, and the rule is the
repair: the row wraps, a button never shrinks below its name, a name never
breaks in the middle, and the bar never pushes the page sideways. On a
phone the bar keeps one line that scrolls, with the next name in sight.
The proof that the rule holds is a render at the widths where the defect
was seen; it is in the pull request.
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
    not the one that decides the width of a name. The first rule that
    carries the selector is the one that counts: a later rule of the same
    selector inside a media query only narrows it.
    """
    match = re.search(r"(?m)^\s*" + re.escape(selector) + r"\s*\{([^}]*)\}", css)
    assert match is not None, f"no rule for {selector} in {APP_CSS}"
    return match.group(1)


def _media(css: str, condition: str) -> str:
    """The body of the ``@media`` block whose condition is exactly that."""
    start = css.find("@media " + condition)
    assert start != -1, f"no @media {condition} in {APP_CSS}"
    opening = css.index("{", start)
    depth = 0
    for index in range(opening, len(css)):
        if css[index] == "{":
            depth += 1
        elif css[index] == "}":
            depth -= 1
            if depth == 0:
                return css[opening + 1 : index]
    raise AssertionError(f"@media {condition} is never closed")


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

    def test_on_a_phone_the_bar_keeps_one_line_and_scrolls(self) -> None:
        """Nine names under each other made a bar taller than the screen.

        Measured at 375 px: the bar stood 803 px high. It keeps one line
        there, and the line scrolls.
        """
        body = _media(_css(), "(max-width: 640px)")
        declarations = _declarations(_rule(body, ".tab-container"))
        assert declarations.get("flex-wrap") == "nowrap", declarations

    def test_on_a_phone_the_next_name_peeks_at_the_edge(self) -> None:
        """A reader has to know that the line continues.

        At 375 px the bar showed two names and nothing else: the third one
        began exactly at the edge of the bar, so the reader had nothing to
        discover. The names now take less room and the gutter closes, so the
        next name is partly in sight at every phone width (320 to 430).
        """
        body = _media(_css(), "(max-width: 640px)")
        container = _declarations(_rule(body, ".tab-container"))
        button = _declarations(_rule(body, ".tab-button"))
        assert container.get("gap") == "0", container
        assert button.get("padding") == "1rem 0.5rem", button
        assert button.get("font-size") == "0.9rem", button

    def test_on_a_narrow_screen_the_names_take_less_room(self) -> None:
        """More names stand on a line, and every name stays whole."""
        body = _media(_css(), "(max-width: 1024px)")
        declarations = _declarations(_rule(body, ".tab-button"))
        assert declarations.get("padding") == "1rem", declarations
        assert declarations.get("font-size") == "1rem", declarations

    def test_a_narrowing_rule_stands_after_the_rule_it_narrows(self) -> None:
        """A media query only wins when it comes after the rule it narrows.

        Both rules carry the same selector, so the one read last wins. Written
        above the rule it narrows, the media query would never apply: on a
        phone the nine names would stand under each other again.
        """
        css = _css()
        for condition, selector in (
            ("(max-width: 640px)", ".tab-container"),
            ("(max-width: 640px)", ".tab-button"),
            ("(max-width: 1024px)", ".tab-button"),
        ):
            base = css.find("\n" + selector + " {")
            narrowing = css.find("@media " + condition)
            assert base != -1, f"no rule for {selector} in {APP_CSS}"
            assert narrowing != -1, f"no @media {condition} in {APP_CSS}"
            assert (
                narrowing > base
            ), f"@media {condition} narrows {selector} but stands above it"

    def test_the_phone_query_stands_after_the_query_for_a_narrow_screen(
        self,
    ) -> None:
        """Two queries narrow the same selector: the narrower one wins.

        At 375 px both queries match, so the phone query has to stand after
        the one for a narrow screen, or the phone would get the wider
        screen's padding and font.
        """
        css = _css()
        assert css.find("@media (max-width: 1024px)") < css.find(
            "@media (max-width: 640px)"
        )
