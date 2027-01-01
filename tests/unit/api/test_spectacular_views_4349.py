"""#4349 — the views of the « Spectacular » tab draw the route's fields.

The tab draws most sections as a list of their fields. Three draw a view of
their own, from the same fields: the attack graph (the « Attaques entre
arguments » section), the descent by family (the « Sophismes » section), and
the arguments set aside (queue row 411, the « Arguments mis de côté »
section). Each view says which fields of its section it draws — the page
draws the others the common way, so a field is never lost and never drawn
twice.

The agreement lives between two languages: the route's closed list is
written in Python (``api.spectacular_service.SECTION_SPECS``) and the views'
claims in JavaScript. These tests read both, as the doubles' tests read the
invented example: what is checked is that the two say the same thing.

- every field the route names for a viewed section is claimed by its view:
  a field added to the route without the view would be drawn the common way
  beside it — say so, or claim it;
- a view claims nothing the route does not name: a stale claim would keep a
  field out of the common drawing, where nothing would draw it;
- the page binds each view to its own section.

No network, no paid call, no JVM.
"""

import re
from pathlib import Path
from typing import List

import pytest

from api.spectacular_service import SECTION_SPECS

VIEWS = (
    Path(__file__).resolve().parents[3]
    / "services"
    / "web_api"
    / "interface-web-argumentative"
    / "src"
    / "components"
    / "spectacular"
)

#: A list of quoted names, written on one declaration.
_NAMED_LIST = r"\[(.*?)\]"


def _claimed(file: str, declaration: str) -> List[str]:
    """The field names a view declares it draws."""
    text = (VIEWS / file).read_text(encoding="utf-8")
    match = re.search(
        rf"export const {declaration}\s*=\s*{_NAMED_LIST};", text, re.DOTALL
    )
    assert match is not None, f"{file} no longer declares {declaration}"
    return re.findall(r"'([^']+)'", match.group(1))


@pytest.mark.parametrize(
    ("section", "file", "declaration"),
    [
        ("dung", "DungGraph.js", "DUNG_FIELDS"),
        ("sophismes", "FallacyTaxonomy.js", "TAXONOMY_FIELDS"),
        ("retraits", "JtmsBeliefTree.js", "SET_ASIDE_FIELDS"),
    ],
)
def test_the_view_draws_every_field_the_route_names_for_its_section(
    section: str, file: str, declaration: str
) -> None:
    spec = next(entry for entry in SECTION_SPECS if entry.key == section)
    named = [field.key for field in spec.fields]
    claimed = _claimed(file, declaration)
    # The route's own order, and nothing twice.
    assert claimed == named


def test_the_page_binds_each_view_to_its_own_section() -> None:
    text = (VIEWS / "SpectacularDashboard.js").read_text(encoding="utf-8")
    block = re.search(r"const SECTION_VIEWS = \{(.*?)\n\};", text, re.DOTALL)
    assert block is not None, "the page no longer binds its views"
    bindings = {
        section: (view, fields)
        for section, view, fields in re.findall(
            r"^\s*(\w+):\s*\{\s*View:\s*(\w+),\s*fields:\s*(\w+)\s*\}",
            block.group(1),
            re.MULTILINE,
        )
    }
    keys = [entry.key for entry in SECTION_SPECS]
    assert set(bindings) <= set(keys), bindings
    assert bindings == {
        "dung": ("DungGraph", "DUNG_FIELDS"),
        "sophismes": ("FallacyTaxonomy", "TAXONOMY_FIELDS"),
        "retraits": ("JtmsBeliefTree", "SET_ASIDE_FIELDS"),
    }
