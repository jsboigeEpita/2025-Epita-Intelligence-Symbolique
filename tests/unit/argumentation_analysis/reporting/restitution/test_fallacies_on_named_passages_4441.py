"""#4441 — a fallacy found on a passage a reading named is told by the acts.

The first reading and « À lire d'abord » name passages the extraction never
cut. The run makes a unit of each (``reading_N``, ``warned_N``), examines it
and records the fallacies with that id as their target. The acts walked
``identified_arguments``, which does not hold these ids: 41 of the 205
fallacies of the ten documents of c30 were counted and told nowhere, and the
writer of the conclusion read eight machine ids with no text.

Synthetic document, no corpus text, no model call.
"""

import copy
import re

import pytest

from argumentation_analysis.core.shared_state import UnifiedAnalysisState
from argumentation_analysis.reporting.restitution.act2_narrative_plugin import (
    build_act2_evidence,
    build_act2_prompt,
)
from argumentation_analysis.reporting.restitution.act3_conclusion_plugin import (
    build_act3_evidence,
    build_act3_prompt,
)
from argumentation_analysis.reporting.restitution.named_passages import (
    extracted_arguments,
    reason_in_short,
    with_named_passages,
)
from argumentation_analysis.reporting.restitution.readability_gate import (
    ReadabilityGate,
)

CUT = [
    "Le port a doublé son trafic depuis cinq ans, les registres le montrent.",
    "La digue sera achevée avant l'hiver, le chantier est payé.",
]
WARNED = "les gens de la vallée sont tous des voleurs qu'il faut chasser d'ici"
NAMED = "nos pères ont toujours pêché ici, donc personne ne doit y toucher"
FILLER = " La séance suit son cours et le greffier note les présents." * 12
DOCUMENT = (
    CUT[0] + FILLER + " " + WARNED + "." + FILLER + " " + CUT[1] + FILLER
) + f" {NAMED}."
BARE_ID = re.compile(r"\b(?:arg|reading|warned)_\d+\b")


def _state(*targets):
    """Two extracted arguments, one passage of each reading, and one fallacy
    per id of ``targets``."""
    state = UnifiedAnalysisState(DOCUMENT)
    for text in CUT:
        state.add_argument(
            text, producer="llm_extract", source_quote=text, offset=DOCUMENT.index(text)
        )
    state.read_first_armed = "on"
    state.read_first = {
        "status": "ok",
        "items": [{"quote": WARNED, "offset": DOCUMENT.index(WARNED)}],
    }
    state.defining_moves = {
        "status": "ok",
        "moves": [
            {
                "kind": "claim",
                "reading": "la pêche est un droit hérité",
                "quote": NAMED,
                "offset": DOCUMENT.index(NAMED),
            }
        ],
    }
    kinds = {
        "warned_0": ("Généralisation hâtive", "Insuffisance", WARNED),
        "reading_0": ("Appel à la tradition", "Influence", NAMED),
    }
    state.identified_fallacies = {}
    for number, target in enumerate(targets, 1):
        kind, family, quote = kinds.get(
            target, ("Pétition de principe", "Tricherie", CUT[0])
        )
        state.identified_fallacies[f"fallacy_{number}"] = {
            "type": kind,
            "family": family,
            "justification": f"Motif numéro {number} relevé par le lecteur.",
            "target_argument_id": target,
            "problematic_quote": quote,
            "move_author": "speaker",
            "confidence": 0.8,
        }
    return state


def _as_dict(state):
    return {k: v for k, v in vars(state).items() if not k.startswith("_")}


def _units(evidence):
    return {a.arg_id: a for m in evidence.movements for a in m.arguments}


class TestActTwoTellsThem:
    def test_each_fallacy_comes_with_its_passage(self):
        state = _state("arg_1", "warned_0", "reading_0")
        evidence = build_act2_evidence(state)
        units = _units(evidence)

        assert {"warned_0", "reading_0"} <= set(units)
        assert [f.type for f in units["warned_0"].fallacies] == [
            "Généralisation hâtive"
        ]
        assert [f.type for f in units["reading_0"].fallacies] == [
            "Appel à la tradition"
        ]
        prompt = build_act2_prompt(evidence)
        for number in (1, 2, 3):
            assert f"Motif numéro {number}" in prompt
        assert WARNED in prompt and NAMED in prompt
        assert not BARE_ID.search(prompt)

    def test_the_fallacies_of_one_named_passage_are_one_line(self):
        state = _state("warned_0", "warned_0", "warned_0", "arg_1", "arg_1")
        for number, name in enumerate(("Amalgame", "Préjugé", "Essentialisme"), 1):
            finding = state.identified_fallacies[f"fallacy_{number}"]
            finding["type"] = name
            finding["justification"] += " Aucun autre nœud ne convient mieux."
        prompt = build_act2_prompt(build_act2_evidence(state))

        together = [line for line in prompt.splitlines() if "Motif numéro 1" in line]
        assert len(together) == 1
        for number, name in enumerate(("Amalgame", "Préjugé", "Essentialisme"), 1):
            name_at = together[0].index(f"{number}. « {name} »")
            assert name_at < together[0].index(f"Motif numéro {number} ")
        assert "Aucun autre nœud" not in prompt
        # An argument the extraction cut keeps one line for each.
        for number in (4, 5):
            (alone,) = [
                line for line in prompt.splitlines() if f"Motif numéro {number}" in line
            ]
            assert alone.strip().startswith("Procédé :")

    def test_a_state_read_back_from_its_record_tells_the_same(self):
        state = _state("warned_0", "reading_0")
        assert build_act2_prompt(build_act2_evidence(_as_dict(state))) == (
            build_act2_prompt(build_act2_evidence(state))
        )

    def test_the_objection_to_it_follows(self):
        state = _state("warned_0")
        state.counter_arguments = [
            {
                "counter_content": "Rien ne montre que tous ses habitants volent.",
                "source_fallacy_id": "fallacy_1",
            }
        ]
        unit = _units(build_act2_evidence(state))["warned_0"]
        assert len(unit.counter_args) == 1

    def test_a_passage_where_nothing_was_found_is_no_unit(self):
        # « À lire d'abord » warns about it: « nothing kept » would read as
        # « holds ».
        units = _units(build_act2_evidence(_state("reading_0")))
        assert "reading_0" in units and "warned_0" not in units

    def test_a_target_that_names_no_unit_is_told_as_unattached(self):
        evidence = build_act2_evidence(_state("warned_7"))
        assert evidence.unattributed_fallacies == 1
        assert "Motif numéro 1" in build_act2_prompt(evidence)


class TestTheCountsStay:
    def test_the_arguments_counted_are_the_extracted_ones(self):
        with_passages = build_act2_evidence(_state("arg_1", "warned_0", "reading_0"))
        without = build_act2_evidence(_state("arg_1"))
        assert with_passages.args_total == without.args_total == 2
        assert with_passages.fallacies_total == 3


class TestActThree:
    def test_the_writer_reads_the_passage_and_no_machine_id(self):
        state = _state("warned_0", "reading_0")
        prompt = build_act3_prompt(build_act3_evidence(state))
        assert not BARE_ID.search(prompt)
        assert "Généralisation hâtive" in prompt
        assert WARNED in prompt


class TestTheView:
    def test_the_record_is_not_touched(self):
        state = _state("arg_1", "warned_0", "reading_0")
        before = copy.deepcopy(_as_dict(state))
        view = with_named_passages(state)
        build_act2_evidence(state)
        build_act3_evidence(state)

        assert _as_dict(state) == before
        assert view.identified_arguments["warned_0"] == WARNED
        assert view.argument_provenance["reading_0"]["offset"] == DOCUMENT.index(NAMED)
        assert list(extracted_arguments(view)) == ["arg_1", "arg_2"]

    @pytest.mark.parametrize("targets", [(), ("arg_1",), ("warned_7",)])
    def test_the_state_itself_when_nothing_is_missing(self, targets):
        state = _state(*targets)
        assert with_named_passages(state) is state


@pytest.mark.parametrize(
    "reason, short",
    [
        ("Il vise un groupe. C'est un amalgame.", "Il vise un groupe."),
        (
            "Il fait de « si cela ... continue » une loi. Rien ne l'établit.",
            "Il fait de « si cela ... continue » une loi.",
        ),
        ("Il cite « un mot. Et s'arrête.", "Il cite « un mot. Et s'arrête."),
        ("", ""),
    ],
)
def test_the_short_reason_is_a_whole_sentence(reason, short):
    assert reason_in_short(reason) == short


def test_a_machine_id_of_a_passage_on_the_page_is_reported():
    page = "## Acte II\n\nLe passage reading_12 généralise à partir d'un cas."
    assert "reading_12" in " ".join(ReadabilityGate().check_body(page).reasons)
