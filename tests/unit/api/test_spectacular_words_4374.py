"""#4374 — the visitor's words: the API says « analyse », never « course ».

« course » was our calque of the English *run*: in French a visitor reads a
race. The API's readers and its field labels are the page's own words, and a
visitor reads them before anything else.

This witness reads what the API **produces** — the sections it hands to the
page, their titles, their field labels and their values — on a synthetic
state. It does not read the source files: a string that sits in the source and
never travels to the page is not what a visitor reads.

It also holds the section « Arguments acceptés ensemble » **in the API**:
it was kept there while #4370's cause stood (the page took it off), for its
reader and its trip-wire; #4370's repair forms the set, and the page shows
it again.

The document is synthetic and names nobody. No network, no paid call, no JVM.
"""

import re
from types import SimpleNamespace
from typing import Any, Dict, Iterator, List

from api.spectacular_service import SECTION_SPECS, spectacular_sections

#: The word of ours that a visitor reads as a race.
THE_WORD = re.compile(r"\bcourse\b", re.IGNORECASE)

#: A synthetic document: a village and its reservoir. It names nobody.
ARG_RESERVOIR = "Le nouveau réservoir suffira pendant dix ans."
FAULT = "Argument d’autorité personnelle"

PHASES = [
    {
        "phase_name": spec.key,
        "status": "completed",
        "capability": capability,
        "error_kind": "",
    }
    for spec in SECTION_SPECS
    for capability in spec.capabilities
]


def _chain_entry(unit: str, fault: str = FAULT) -> Dict[str, Any]:
    """A withdrawal as the network records it: the cause our fallacy search
    writes for the argument."""
    name = f"{unit}:{unit}"
    return {
        "trigger": f"FALLACY:{fault}",
        "retracted": [name],
        "cascaded": [],
        "cascade_edges": [],
        "reason": "directly set to False",
        "causes": {name: f"set False by fallacy {fault} on unit {unit}"},
    }


def _state() -> SimpleNamespace:
    """A state that makes the readers speak: one argument set aside by our own
    fallacy search, and two sets of arguments accepted together."""
    return SimpleNamespace(
        identified_arguments={"arg_1": ARG_RESERVOIR},
        jtms_retraction_chain=[_chain_entry("arg_1")],
        identified_fallacies={},
        counter_arguments=[],
        atms_contexts=[
            {"assumptions": ["arg_1", "arg_2"], "coherent": True},
            {"assumptions": ["arg_1", "arg_2", "arg_3"], "coherent": False},
        ],
    )


def _leaves(value: Any) -> Iterator[Any]:
    """Every value the page receives, parts of items included."""
    if isinstance(value, dict):
        for inner in value.values():
            yield from _leaves(inner)
    elif isinstance(value, list):
        for inner in value:
            yield from _leaves(inner)
    else:
        yield value


def _produced(state: Any = None) -> List[Dict[str, Any]]:
    """Every section, as the page receives it."""
    return [
        section.model_dump()
        for section in spectacular_sections(
            state if state is not None else _state(), PHASES
        )
    ]


def _texts(sections: List[Dict[str, Any]]) -> List[str]:
    return [
        leaf
        for leaf in _leaves(
            [
                [section["title"], section.get("cause")]
                + [field["label"] for field in section["fields"]]
                + [field["value"] for field in section["fields"]]
                for section in sections
            ]
        )
        if isinstance(leaf, str)
    ]


class TestTheWordsTheVisitorReads:
    def test_no_string_the_api_produces_says_course(self) -> None:
        produced = _produced()
        assert produced, "the API produced no section at all"
        for text in _texts(produced):
            assert not THE_WORD.search(text), text

    def test_the_bilan_says_the_analysis_and_not_the_run(self) -> None:
        section = next(one for one in _produced() if one["key"] == "retraits")
        bilan = next(field for field in section["fields"] if field["key"] == "bilan")
        assert bilan["value"].startswith("1 argument a été mis de côté")
        assert "L'analyse n'a enregistré aucun autre argument" in bilan["value"]

    def test_the_constat_of_the_sets_says_the_analysis(self) -> None:
        section = next(one for one in _produced() if one["key"] == "ensembles")
        constat = next(
            field for field in section["fields"] if field["key"] == "constat"
        )
        assert constat["value"].startswith("L'analyse a essayé 2 ensembles")
        assert constat["label"] == "Ce que l'analyse a enregistré"


class TestTheSectionOfTheSetsKeepsItsWords:
    """#4370's repair needed this reader and its trip-wire while the page
    took the section off: the API kept producing it, and still does."""

    def test_the_section_is_still_produced(self) -> None:
        keys = [section["key"] for section in _produced()]
        assert "ensembles" in keys

    def test_its_constat_still_counts_what_was_tried(self) -> None:
        section = next(one for one in _produced() if one["key"] == "ensembles")
        constat = next(
            field for field in section["fields"] if field["key"] == "constat"
        )
        assert "2 ensembles" in constat["value"]
        assert "1 tient" in constat["value"] or "1 se contredit" in constat["value"]

    def test_a_run_that_said_nothing_of_its_flagged_arguments_is_told_so(
        self,
    ) -> None:
        """This state records no flagged argument: the page names the
        absence and shows no argument as holding together."""
        section = next(one for one in _produced() if one["key"] == "ensembles")
        constat = next(
            field for field in section["fields"] if field["key"] == "constat"
        )
        assert (
            "Cette analyse n'a pas dit quels arguments retenus notre recherche "
            "de sophismes a signalés."
        ) in constat["value"]
        assert [field["key"] for field in section["fields"]] == ["constat"]
