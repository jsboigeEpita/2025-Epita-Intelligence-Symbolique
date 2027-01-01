# -*- coding: utf-8 -*-
"""#4347 / #4350 — the doubles of the « Spectacular » tab say what the route
says.

The tab is seen against doubles before it is delivered: the page stub
(``scripts/serve_report_page_stub.py``) and the invented example
(``spectacularExample.js``). The first stub wrote its sections by hand and
**drifted from the reader**: it carried section and field names the route had
never answered, and the page was seen against an answer no run could produce
(#4350). The stub now calls the reader, and these tests hold it to that.

What is checked here is the agreement, not the truth of the invented text:

- the stub answers the reader's sections, in the reader's order, with the
  reader's field names, labels and kinds — because it calls the reader;
- the stub says the four states a section may hold, so the page is seen
  against all of them;
- no value the stub sends is an internal identifier, and no part is sent
  empty;
- the example carries the same closed list, and names its parts the way the
  page names them (never a name of the machinery).
"""

import importlib.util
import re
import sys
from pathlib import Path
from types import ModuleType
from typing import Any, Dict, Iterator, List

import pytest

from api.spectacular_service import SECTION_SPECS, _ITEM_LABELS, spectacular_sections
from argumentation_analysis.reporting.restitution.virtue_labels import VIRTUE_DISPLAY_FR

ROOT = Path(__file__).resolve().parents[3]
STUB = ROOT / "scripts" / "serve_report_page_stub.py"
EXAMPLE = (
    ROOT
    / "services"
    / "web_api"
    / "interface-web-argumentative"
    / "src"
    / "services"
    / "spectacularExample.js"
)

#: An internal identifier, in the shape the state mints them (``arg_3``,
#: ``fallacy_12``, ``ca_7``…).
_IDENTIFIER = re.compile(r"\b[a-z]+_\d+\b")

#: The properties that structure the answer, and are not the name of a part.
_STRUCTURAL = {
    "run_id",
    "status",
    "phases_done",
    "phases_total",
    "error",
    "started_at",
    "completed_at",
    "expires_at",
    "retention_seconds",
    "sections",
    "key",
    "title",
    "cause",
    "fields",
    "label",
    "kind",
    "value",
}

#: The properties the example writes, in the order it writes them.
_TOKEN = re.compile(r"\b(key|title|label|kind):\s*'([^']*)'")

#: A property at the start of a line: the name of a part, never a sentence
#: of the file's own comments (those lines start with a star).
_PROPERTY = re.compile(r"^\s+(?:'([^']+)'|([A-Za-zÀ-ÿ][\wÀ-ÿ \-]*))\s*:", re.MULTILINE)


def _leaves(value: Any) -> Iterator[Any]:
    if isinstance(value, dict):
        for inner in value.values():
            yield from _leaves(inner)
    elif isinstance(value, list):
        for inner in value:
            yield from _leaves(inner)
    else:
        yield value


def _example_shape(text: str) -> List[Dict[str, Any]]:
    """The example's sections: their key, their title, and their fields.

    A ``key`` is a section's when a ``title`` follows it, and a field's when
    a ``label`` follows it — that is how the file says it, without reading
    its indentation.
    """
    tokens = [(match.group(1), match.group(2)) for match in _TOKEN.finditer(text)]
    sections: List[Dict[str, Any]] = []
    section: Dict[str, Any] | None = None
    field: Dict[str, Any] | None = None
    for position, (name, value) in enumerate(tokens):
        following = tokens[position + 1][0] if position + 1 < len(tokens) else ""
        if name == "key":
            if following == "title":
                section = {"key": value, "title": None, "fields": []}
                sections.append(section)
                field = None
            elif following == "label":
                field = {"key": value, "label": None, "kind": None}
                if section is not None:
                    section["fields"].append(field)
        elif name == "title" and section is not None:
            section["title"] = value
        elif name == "label" and field is not None:
            field["label"] = value
        elif name == "kind" and field is not None:
            field["kind"] = value
    return sections


def _part_names(text: str) -> List[str]:
    """The names the example gives to the parts of its items."""
    names: List[str] = []
    for match in _PROPERTY.finditer(text):
        name = match.group(1) or match.group(2) or ""
        if name and name not in _STRUCTURAL:
            names.append(name)
    return names


@pytest.fixture(scope="module")
def stub() -> ModuleType:
    """The page stub, loaded by its path — it is a script, not a package."""
    spec = importlib.util.spec_from_file_location("serve_report_page_stub", STUB)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    argv = list(sys.argv)
    sys.argv = [
        str(STUB),
        str(ROOT / "services" / "web_api" / "interface-web-argumentative" / "build"),
        "18399",
    ]
    try:
        spec.loader.exec_module(module)
    finally:
        sys.argv = argv
    return module


@pytest.fixture(scope="module")
def answer(stub: ModuleType) -> Dict[str, Any]:
    answer: Dict[str, Any] = stub._SPECTACULAR_ANSWER
    return answer


@pytest.fixture(scope="module")
def example_text() -> str:
    """The invented example, read as it is written."""
    return EXAMPLE.read_text(encoding="utf-8-sig")


class TestTheStubAnswersTheReader:
    """The double calls the reader — that is what keeps them together."""

    def test_the_sections_are_the_readers_in_the_readers_order(
        self, answer: Dict[str, Any]
    ) -> None:
        assert [section["key"] for section in answer["sections"]] == [
            spec.key for spec in SECTION_SPECS
        ]
        assert [section["title"] for section in answer["sections"]] == [
            spec.title for spec in SECTION_SPECS
        ]

    def test_the_fields_carry_the_readers_names_labels_and_kinds(
        self, answer: Dict[str, Any]
    ) -> None:
        specs = {spec.key: spec for spec in SECTION_SPECS}
        for section in answer["sections"]:
            spec = specs[section["key"]]
            known = {field.key: field for field in spec.fields}
            for field in section["fields"]:
                assert field["key"] in known, field
                assert field["label"] == known[field["key"]].label
                assert field["kind"] == known[field["key"]].kind

    def test_the_answer_is_the_readers_answer_on_the_stubs_own_state(
        self, stub: ModuleType, answer: Dict[str, Any]
    ) -> None:
        """The stub holds no section of its own: it holds the reader's."""
        read = [
            section.model_dump(mode="json")
            for section in spectacular_sections(stub._invented_state(), stub.PHASES)
        ]
        assert answer["sections"] == read


class TestTheStubSaysTheFourStates:
    """The page is seen against every state a section may hold."""

    def test_the_four_states_are_there(self, answer: Dict[str, Any]) -> None:
        statuses = {section["status"] for section in answer["sections"]}
        assert statuses == {"written", "empty", "failed", "phase_not_run"}

    def test_a_failed_section_names_its_cause_and_never_its_text(
        self, answer: Dict[str, Any]
    ) -> None:
        failed = [s for s in answer["sections"] if s["status"] == "failed"]
        assert failed
        for section in failed:
            assert section["cause"]
            assert "délai" in section["cause"] or "exception" in section["cause"]


class TestWhatTheStubSends:
    """Nothing of the machinery leaves, and no part is sent empty."""

    def test_no_value_is_an_internal_identifier(self, answer: Dict[str, Any]) -> None:
        for leaf in _leaves(answer["sections"]):
            if isinstance(leaf, str):
                assert not _IDENTIFIER.search(leaf), leaf

    def test_no_part_is_sent_empty(self, answer: Dict[str, Any]) -> None:
        """No part of an item travels empty — a part without a value is left
        out, and a cause without a cause is the section's own ``null``."""
        for section in answer["sections"]:
            for field in section["fields"]:
                for leaf in _leaves(field["value"]):
                    assert leaf is not None
                    if isinstance(leaf, str):
                        assert leaf.strip()

    def test_no_name_of_the_machinery_travels(self, answer: Dict[str, Any]) -> None:
        names = set()

        def collect(value: Any) -> None:
            if isinstance(value, dict):
                for key, inner in value.items():
                    names.add(str(key))
                    collect(inner)
            elif isinstance(value, list):
                for inner in value:
                    collect(inner)

        collect(answer["sections"])
        page_names = set(_ITEM_LABELS.values())
        for name in names:
            if name in {
                "key",
                "title",
                "status",
                "cause",
                "fields",
                "label",
                "kind",
                "value",
            }:
                continue
            assert name in page_names or name in set(VIRTUE_DISPLAY_FR.values()), name


class TestTheExampleCarriesTheClosedList:
    """The invented example answers the same shape as a run.

    The section « Arguments acceptés ensemble » was off the example while
    #4370's cause stood (the one set that was meant to say something was
    never formed); it is back with its repair, like on the page.
    """

    def test_the_sections_and_their_fields_are_the_readers(
        self, example_text: str
    ) -> None:
        """The example carries the route's closed list, in the route's order.

        A field the route would leave empty may be missing from the example
        (the route sends no empty field) — but every field it does carry is
        one the route names, with the same label and the same kind.
        """
        shape = _example_shape(example_text)
        assert [section["key"] for section in shape] == [
            spec.key for spec in SECTION_SPECS
        ]
        specs = {spec.key: spec for spec in SECTION_SPECS}
        for section in shape:
            spec = specs[section["key"]]
            assert section["title"] == spec.title
            known = {field.key: field for field in spec.fields}
            carried = [field["key"] for field in section["fields"]]
            # the route's own order
            order = [field.key for field in spec.fields]
            assert carried == [key for key in order if key in carried]
            for field in section["fields"]:
                assert field["key"] in known, field
                assert field["label"] == known[field["key"]].label
                assert field["kind"] == known[field["key"]].kind

    def test_the_parts_are_named_the_way_the_page_names_them(
        self, example_text: str
    ) -> None:
        allowed = set(_ITEM_LABELS.values()) | set(VIRTUE_DISPLAY_FR.values())
        names = _part_names(example_text)
        assert names
        for name in names:
            assert name in allowed, name


class TestTheStubsRunOfBeliefs:
    """What the stub's run says of the beliefs, said by its own words.

    Elsewhere the stub's answer is compared with the reader on the stub's
    own state: a changed stub and its answer stay together whatever the
    change. A screenshot is taken on this run, so its two sentences and its
    support are said here as the page says them (#4349).
    """

    @staticmethod
    def _section(answer: Dict[str, Any], key: str) -> Dict[str, Any]:
        return next(section for section in answer["sections"] if section["key"] == key)

    @staticmethod
    def _value(section: Dict[str, Any], key: str) -> Any:
        return next(field for field in section["fields"] if field["key"] == key)[
            "value"
        ]

    def test_the_run_went_through_both_phases_of_beliefs(
        self, stub: ModuleType
    ) -> None:
        statuses = {phase["phase_name"]: phase["status"] for phase in stub.PHASES}
        assert statuses["jtms"] == "completed"
        assert statuses["atms"] == "completed"

    def test_one_argument_is_set_aside_and_nothing_falls_with_it(
        self, answer: Dict[str, Any]
    ) -> None:
        section = self._section(answer, "retraits")
        assert section["status"] == "written"
        assert self._value(section, "bilan") == (
            "1 argument a été mis de côté par la recherche de sophismes. "
            "L'analyse n'a enregistré aucun autre argument qui tombe avec lui."
        )
        items = self._value(section, "retraits")
        assert len(items) == 1
        assert "Tombe avec lui" not in items[0]

    def test_the_support_says_the_rest_stands(self, answer: Dict[str, Any]) -> None:
        supports = self._value(self._section(answer, "retraits"), "appuis")
        assert len(supports) == 1
        assert len(supports[0]["Perdrait son appui"]) == 1
        assert supports[0]["Le reste"] == "tient"

    def test_three_sets_were_tried_and_two_hold(self, answer: Dict[str, Any]) -> None:
        assert self._value(self._section(answer, "ensembles"), "constat") == (
            "L'analyse a essayé 3 ensembles d'arguments acceptés ensemble, "
            "bâtis sur 3 arguments : 2 tiennent, 1 se contredit. "
            "Un ensemble ne se contredit ici que parce qu'il accepte un argument "
            "que notre recherche de sophismes a signalé. "
            "Notre recherche de sophismes signale 1 des 3 arguments retenus ; "
            "sans lui, les 2 autres ne se contredisent pas. "
            "L'ensemble entier, lui, se contredit. "
            "Ce que ces ensembles disent du texte vient de là : ici, un ensemble "
            "ne se contredit que s'il garde un argument signalé. "
            "Les ensembles formés par rang et par note — tous sauf le dernier, "
            "les mieux notés, le premier seul — ne sont pas montrés : ce qu'ils "
            "en concluent s'appuie sur la place des arguments dans le texte, "
            "non sur ce qu'ils disent."
        )

    def test_the_two_arguments_that_hold_together_are_shown(
        self, stub: ModuleType, answer: Dict[str, Any]
    ) -> None:
        """#4370 — the set that leaves out the flagged argument is formed;
        the page shows the two it keeps, by their words."""
        section = self._section(answer, "ensembles")
        assert self._value(section, "ensemble") == [
            {"Argument": stub._ARG_OPEN},
            {"Argument": stub._ARG_HOME},
        ]
