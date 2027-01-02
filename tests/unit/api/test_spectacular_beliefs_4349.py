"""#4349 (queue row 411) — the beliefs of a run: what the page may say of them.

Three recorded states of the panel were opened by hand before these readers
were written, then all seventeen on the seat (31/12). What they hold:

- **9 arguments set aside, and one author every time** — our own fallacy
  search sets an argument to false as soon as a fallacy is placed on it.
  The cause it writes names the family it retained. What falls with the
  argument is the network's bookkeeping, and nothing else: 9 of 9.
- **5 « what rests on what » records** (a premise withdrawn on a copy of the
  network, 6 arguments losing their only support): a relation read in the
  text, and never joined to an argument set aside.
- **57 sets of arguments accepted together, 4 shapes** — every argument,
  every one but the last, the best marked, the first alone. The set meant to
  leave out the arguments a fallacy was placed on was never produced.

So the page shows the first two, by the words of the text and with their
author named, and **reports** the third without showing it: an artefact is
reported, not shown.

Since #4370 the set that leaves out the flagged arguments is formed (the
fallacy names its target by its id, and the set now reads that id): it is
the one set of the third that says something of the text. The page shows the
arguments it keeps, says what that holding is worth, and still reports the
sets formed by rank and by mark without showing them.

The record is written by the engine's own writers (``state_writers``) into
the real ``UnifiedAnalysisState``, from the shapes the engine's phases
answer. The document is synthetic and names nothing. No network, no paid
call, no JVM.
"""

import asyncio
import re
from types import SimpleNamespace
from typing import Any, Dict, Iterator, List, Optional

import pytest

from api.spectacular_service import SECTION_SPECS, spectacular_sections
from argumentation_analysis.core.shared_state import UnifiedAnalysisState
from argumentation_analysis.orchestration import invoke_callables, state_writers

#: A synthetic document: a village and its reservoir. It names nobody.
DOCUMENT = (
    "Le conseil affirme que le nouveau réservoir suffira pendant dix ans. "
    "Les riverains répondent que l'étude ne compte pas les étés secs. "
    "Le maire assure que les travaux seront finis avant l'hiver."
)

ARG_RESERVOIR = "Le nouveau réservoir suffira pendant dix ans."
QUOTE_RESERVOIR = "le nouveau réservoir suffira pendant dix ans"
ARG_ETUDE = "L'étude ne compte pas les étés secs."
QUOTE_ETUDE = "l'étude ne compte pas les étés secs"
ARG_TRAVAUX = "Les travaux seront finis avant l'hiver."

#: The family the fallacy search retained, the one it belongs to, and its
#: own words for the fault.
FAULT = "Argument d’autorité personnelle"
FAMILY = "Insuffisance"
EXPLANATION = "La promesse s'appuie sur le rang du locuteur et non sur un calendrier."

#: Our answer in words to the argument that is set aside.
COUNTER = "L'hiver dernier, les travaux de la place ont duré deux mois de plus."

#: An internal identifier, in the shape the state mints them (``arg_3``,
#: ``fallacy_1``, ``ca_1``). The document holds none.
_IDENTIFIER = re.compile(r"\b[a-z]+_\d+\b")

#: What the network calls its own beliefs. None of them is an argument of
#: the text, and none of them is shown.
_BOOKKEEPING = ("FALLACY:", "defeat:", "rebuttal:", "_CONTRADICTION_", "ATMS:")

#: The phases of a run where everything ran.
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

_BY_KEY = {spec.key: spec for spec in SECTION_SPECS}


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


def _fields(
    state: Any, key: str, phases: Optional[List[Dict[str, Any]]] = None
) -> Dict[str, Any]:
    """One section as the page receives it."""
    phases = PHASES if phases is None else phases
    section = next(
        section.model_dump()
        for section in spectacular_sections(state, phases)
        if section.key == key
    )
    return section


def _texts(section: Dict[str, Any]) -> List[str]:
    return [
        leaf
        for leaf in _leaves([field["value"] for field in section["fields"]])
        if isinstance(leaf, str)
    ]


def _field(section: Dict[str, Any], key: str) -> Dict[str, Any]:
    return next(field for field in section["fields"] if field["key"] == key)


def _chain_entry(
    unit: str, argument: str, cascaded: List[str], fault: str = FAULT
) -> Dict[str, Any]:
    """A withdrawal as the network records it: the cause our fallacy search
    writes for the argument, and the cascade's own causes."""
    name = f"{unit}:{argument}"
    causes: Dict[str, str] = {name: f"set False by fallacy {fault} on unit {unit}"}
    for fallen in cascaded:
        causes[fallen] = "cascaded through justification FALLACY:…"
    return {
        "trigger": f"FALLACY:{fault}",
        "retracted": [name],
        "cascaded": list(cascaded),
        "cascade_edges": [
            {
                "through_in": [f"FALLACY:{fault}", name],
                "conclusion": fallen,
            }
            for fallen in cascaded
        ],
        "reason": "directly set to False",
        "causes": causes,
    }


def _support(
    premise: str, premise_text: str, falls: List[Dict[str, Any]], rest: Any = True
) -> Dict[str, Any]:
    return {
        "premise": f"{premise}:{premise_text}",
        "premise_unit_id": premise,
        "text": premise_text,
        "falls": falls,
        "rest_stands": rest,
    }


def _contexts(state: Any) -> List[Dict[str, Any]]:
    """The sets of arguments accepted together, as the engine forms them:
    by rank and by mark. Their names are the engine's own templates."""
    units = list(state.identified_arguments)
    names = [
        state.identified_arguments[unit].split(" [quote:", 1)[0][:80] for unit in units
    ]
    return [
        {
            "hypothesis_id": "h_full_trust",
            "label": "All arguments accepted",
            "assumptions": sorted(names),
            "coherent": True,
            "derivable_beliefs": ["La facture double."],
            "contradicting_beliefs": [],
            "derivation_count": 1,
            "contradiction_count": 0,
        },
        {
            "hypothesis_id": "h_partial_accept",
            "label": "Partial acceptance (last argument excluded)",
            "assumptions": sorted(names[:-1]),
            "coherent": True,
            "derivable_beliefs": [],
            "contradicting_beliefs": [],
            "derivation_count": 0,
            "contradiction_count": 0,
        },
        {
            "hypothesis_id": "h_high_quality",
            "label": "Only high-quality arguments",
            "assumptions": sorted(names[1:2]),
            "coherent": True,
            "derivable_beliefs": [],
            "contradicting_beliefs": [],
            "derivation_count": 0,
            "contradiction_count": 0,
        },
        {
            "hypothesis_id": "h_skeptical",
            "label": "Skeptical: single argument only",
            "assumptions": sorted(names[:1]),
            "coherent": False,
            "derivable_beliefs": [],
            "contradicting_beliefs": [f"CONTRA:{FAULT}"],
            "derivation_count": 0,
            "contradiction_count": 1,
        },
    ]


def _write_beliefs(
    state: Any,
    chain: List[Any],
    supports: List[Dict[str, Any]],
    contexts: List[Dict[str, Any]],
) -> None:
    """What the two phases of beliefs answered, handed to the writers the
    pipeline hands it to."""
    state_writers._write_jtms_to_state(
        {
            "beliefs": {
                "jtms_1": {
                    "name": "FALLACY:" + FAULT,
                    "valid": True,
                    "justifications": [],
                },
                "jtms_2": {
                    "name": "_CONTRADICTION_",
                    "valid": False,
                    "justifications": [{"in": ["FALLACY:" + FAULT], "out": []}],
                },
            },
            "retraction_chain": chain,
            "counterfactual_withdrawals": supports,
        },
        state,
        {},
    )
    state_writers._write_atms_to_state(
        {
            "environments": {
                name: {"is_assumption": True, "environments": [["a"], ["b"]]}
                for name in [context["label"] for context in contexts]
            },
            "assumption_count": len(contexts),
            "node_count": len(contexts),
            "consistent_derivations": [],
            "has_contradictions": any(
                context["coherent"] is False for context in contexts
            ),
            "atms_contexts": contexts,
        },
        state,
        {},
    )


@pytest.fixture
def run() -> SimpleNamespace:
    """A run where our fallacy search set one argument aside, where one
    argument rests on another, and where four sets were tried."""
    state = UnifiedAnalysisState(DOCUMENT)
    state_writers._write_fact_extraction_to_state(
        {
            "arguments": [
                {"text": ARG_RESERVOIR, "source_quote": QUOTE_RESERVOIR},
                {"text": ARG_ETUDE, "source_quote": QUOTE_ETUDE},
                {"text": ARG_TRAVAUX},
            ]
        },
        state,
        {},
    )
    reservoir, etude, travaux = list(state.identified_arguments)
    state_writers._write_hierarchical_fallacy_to_state(
        {
            "fallacies": [
                {
                    "type": FAULT,
                    "family": FAMILY,
                    "explanation": EXPLANATION,
                    "taxonomy_pk": "1.2.3",
                    "navigation_trace": ["racine", "autorite"],
                    "confidence": 0.6,
                    "problematic_quote": "le maire assure que",
                    "target_argument_id": travaux,
                }
            ]
        },
        state,
        {},
    )
    state_writers._write_counter_argument_to_state(
        {
            "llm_counter_arguments": [
                {
                    "counter_argument": COUNTER,
                    "target_unit_id": travaux,
                    "target_text": ARG_TRAVAUX,
                    "strategy_used": "evidence-based rebuttal",
                    "evaluation": {"overall_score": 0.445},
                    "validation": {
                        "is_valid_attack": True,
                        "logical_consistency": True,
                        "counter_succeeds": True,
                        "original_survives": False,
                    },
                    "attacked_component": "premise",
                }
            ]
        },
        state,
        {},
    )
    _write_beliefs(
        state,
        chain=[_chain_entry(travaux, ARG_TRAVAUX, ["_CONTRADICTION_"])],
        supports=[
            _support(
                reservoir,
                ARG_RESERVOIR,
                [{"name": f"{etude}:{ARG_ETUDE}", "unit_id": etude, "text": ARG_ETUDE}],
            )
        ],
        contexts=_contexts(state),
    )
    return SimpleNamespace(
        state=state, reservoir=reservoir, etude=etude, travaux=travaux
    )


# ── Which argument is set aside ──


class TestSetAside:
    def test_the_argument_is_shown_by_its_words(self, run: SimpleNamespace) -> None:
        section = _fields(run.state, "retraits")
        item = _field(section, "retraits")["value"][0]
        assert item["Argument"] == ARG_TRAVAUX

    def test_no_identifier_and_no_bookkeeping_reaches_the_page(
        self, run: SimpleNamespace
    ) -> None:
        for text in _texts(_fields(run.state, "retraits")):
            assert not _IDENTIFIER.search(text), text
            assert not text.startswith(_BOOKKEEPING), text

    def test_why_is_our_family_and_our_justification(
        self, run: SimpleNamespace
    ) -> None:
        item = _field(_fields(run.state, "retraits"), "retraits")["value"][0]
        assert item["Type"] == FAULT
        assert item["Famille"] == FAMILY
        # The writer's own tags ([taxonomy:…], [trace:…]) do not travel.
        assert item["Justification"] == EXPLANATION

    def test_our_reason_in_words_is_the_answer_to_that_argument(
        self, run: SimpleNamespace
    ) -> None:
        item = _field(_fields(run.state, "retraits"), "retraits")["value"][0]
        assert item["Contre-argument"] == [COUNTER]

    def test_nothing_else_falls_and_the_sentence_says_who_and_what(
        self, run: SimpleNamespace
    ) -> None:
        section = _fields(run.state, "retraits")
        assert "Tombe avec lui" not in _field(section, "retraits")["value"][0]
        assert _field(section, "bilan")["value"] == (
            "1 argument a été mis de côté par la recherche de sophismes. "
            "L'analyse n'a enregistré aucun autre argument qui tombe avec lui."
        )

    def test_an_argument_of_the_text_that_falls_is_named(
        self, run: SimpleNamespace
    ) -> None:
        etude = run.etude
        _write_beliefs(
            run.state,
            chain=[
                _chain_entry(
                    run.travaux,
                    ARG_TRAVAUX,
                    ["_CONTRADICTION_", f"{etude}:{ARG_ETUDE}"],
                )
            ],
            supports=[],
            contexts=[],
        )
        section = _fields(run.state, "retraits")
        item = _field(section, "retraits")["value"][0]
        assert item["Tombe avec lui"] == [ARG_ETUDE]
        assert _field(section, "bilan")["value"].endswith(
            "avec lui tombe 1 autre argument."
        )

    def test_two_set_aside_agree_in_number(self, run: SimpleNamespace) -> None:
        chain = [
            _chain_entry(run.travaux, ARG_TRAVAUX, ["_CONTRADICTION_"]),
            _chain_entry(run.etude, ARG_ETUDE, [], fault="Préjugé"),
        ]
        _write_beliefs(run.state, chain=chain, supports=[], contexts=[])
        section = _fields(run.state, "retraits")
        assert len(_field(section, "retraits")["value"]) == 2
        assert _field(section, "bilan")["value"] == (
            "2 arguments ont été mis de côté par la recherche de sophismes. "
            "L'analyse n'a enregistré aucun autre argument qui tombe avec eux."
        )

    def test_the_family_the_cause_names_is_shown_when_no_fallacy_names_the_unit(
        self, run: SimpleNamespace
    ) -> None:
        # The network kept the family the search retained at that moment; a
        # record of the descent may no longer name the unit.
        for record in run.state.identified_fallacies.values():
            record["target_argument_id"] = run.reservoir
        _write_beliefs(
            run.state,
            chain=[_chain_entry(run.travaux, ARG_TRAVAUX, [], fault="Préjugé")],
            supports=[],
            contexts=[],
        )
        item = _field(_fields(run.state, "retraits"), "retraits")["value"][0]
        assert item["Type"] == "Préjugé"
        assert "Famille" not in item
        # The answer to that argument is still the answer to it.
        assert item["Contre-argument"] == [COUNTER]

    def test_a_withdrawal_that_is_not_ours_is_not_shown_as_one(
        self, run: SimpleNamespace
    ) -> None:
        entry = _chain_entry(run.travaux, ARG_TRAVAUX, [])
        entry["causes"][
            f"{run.travaux}:{ARG_TRAVAUX}"
        ] = "set False by the formal check"
        _write_beliefs(run.state, chain=[entry], supports=[], contexts=[])
        section = _fields(run.state, "retraits")
        # The section then says the phase found nothing it can show — never
        # an empty list, never a claim about an author it does not know.
        assert section["fields"] == []
        assert section["status"] == "empty"

    def test_the_bookkeeping_set_aside_is_not_an_argument(
        self, run: SimpleNamespace
    ) -> None:
        entry = _chain_entry(run.travaux, ARG_TRAVAUX, [])
        entry["retracted"] = ["_CONTRADICTION_"]
        entry["causes"] = {
            "_CONTRADICTION_": f"set False by fallacy {FAULT} on unit {run.travaux}"
        }
        _write_beliefs(run.state, chain=[entry], supports=[], contexts=[])
        assert _fields(run.state, "retraits")["fields"] == []

    def test_a_cause_that_names_another_unit_is_not_read(
        self, run: SimpleNamespace
    ) -> None:
        entry = _chain_entry(run.travaux, ARG_TRAVAUX, [])
        entry["causes"][
            f"{run.travaux}:{ARG_TRAVAUX}"
        ] = f"set False by fallacy {FAULT} on unit {run.reservoir}"
        _write_beliefs(run.state, chain=[entry], supports=[], contexts=[])
        assert _fields(run.state, "retraits")["fields"] == []

    def test_an_argument_the_state_holds_no_words_for_is_not_shown(
        self, run: SimpleNamespace
    ) -> None:
        # The network kept the unit's name; the state no longer holds that
        # unit. Without its words the page has nothing to name: it is not an
        # item with an empty argument, and the sentence counts nothing.
        gone = _chain_entry("arg_9", "Des mots inventés.", [])
        _write_beliefs(
            run.state, chain=[gone], supports=[], contexts=_contexts(run.state)
        )
        section = _fields(run.state, "retraits")
        assert section["fields"] == []
        assert section["status"] == "empty"

    def test_an_entry_that_is_not_a_record_is_skipped_not_shown(
        self, run: SimpleNamespace
    ) -> None:
        chain: List[Any] = ["not a record", _chain_entry(run.travaux, ARG_TRAVAUX, [])]
        _write_beliefs(run.state, chain=chain, supports=[], contexts=[])
        items = _field(_fields(run.state, "retraits"), "retraits")["value"]
        assert [item["Argument"] for item in items] == [ARG_TRAVAUX]

    def test_a_withdrawal_that_cannot_be_read_fails_the_section_by_type(
        self, run: SimpleNamespace
    ) -> None:
        run.state.jtms_retraction_chain = 7
        section = _fields(run.state, "retraits")
        assert section["status"] == "failed"
        assert section["cause"] == "la lecture de cette section a échoué (TypeError)"


# ── What rests on what ──


class TestWhatRestsOnWhat:
    def test_the_premise_and_what_loses_its_support_by_words(
        self, run: SimpleNamespace
    ) -> None:
        item = _field(_fields(run.state, "retraits"), "appuis")["value"][0]
        assert item == {
            "Argument": ARG_RESERVOIR,
            "Perdrait son appui": [ARG_ETUDE],
            "Le reste": "tient",
        }

    def test_a_rest_that_does_not_stand_says_so(self, run: SimpleNamespace) -> None:
        supports = [
            _support(
                run.reservoir,
                ARG_RESERVOIR,
                [{"unit_id": run.etude, "text": ARG_ETUDE, "name": "x"}],
                rest=False,
            )
        ]
        _write_beliefs(run.state, chain=[], supports=supports, contexts=[])
        item = _field(_fields(run.state, "retraits"), "appuis")["value"][0]
        assert item["Le reste"] == "ne tient pas"

    def test_a_rest_the_run_did_not_measure_is_not_drawn(
        self, run: SimpleNamespace
    ) -> None:
        record = _support(run.reservoir, ARG_RESERVOIR, [{"unit_id": run.etude}])
        del record["rest_stands"]
        _write_beliefs(run.state, chain=[], supports=[record], contexts=[])
        item = _field(_fields(run.state, "retraits"), "appuis")["value"][0]
        assert "Le reste" not in item

    def test_what_falls_is_shown_once_however_many_times_it_is_named(
        self, run: SimpleNamespace
    ) -> None:
        falls = [{"unit_id": run.etude}, {"unit_id": run.etude}]
        supports = [_support(run.reservoir, ARG_RESERVOIR, falls)]
        _write_beliefs(run.state, chain=[], supports=supports, contexts=[])
        item = _field(_fields(run.state, "retraits"), "appuis")["value"][0]
        assert item["Perdrait son appui"] == [ARG_ETUDE]

    def test_a_fall_that_is_not_an_argument_is_not_shown(
        self, run: SimpleNamespace
    ) -> None:
        falls = [{"unit_id": "FALLACY:" + FAULT, "text": FAULT}]
        supports = [_support(run.reservoir, ARG_RESERVOIR, falls)]
        _write_beliefs(run.state, chain=[], supports=supports, contexts=[])
        assert _fields(run.state, "retraits")["fields"] == []

    def test_a_support_whose_premise_the_state_holds_no_words_for_is_not_shown(
        self, run: SimpleNamespace
    ) -> None:
        # The premise is known to the network by its unit and by a copy of its
        # words; the state no longer holds that unit. The page does not draw
        # the copy as the argument.
        falls = [{"unit_id": run.etude, "text": ARG_ETUDE, "name": "x"}]
        supports = [_support("arg_9", "Des mots inventés.", falls)]
        _write_beliefs(run.state, chain=[], supports=supports, contexts=[])
        assert _fields(run.state, "retraits")["fields"] == []

    def test_the_supports_are_a_field_of_their_own_never_a_cascade_of_the_set_aside(
        self, run: SimpleNamespace
    ) -> None:
        section = _fields(run.state, "retraits")
        set_aside = _field(section, "retraits")["value"][0]
        support = _field(section, "appuis")["value"][0]
        assert set_aside["Argument"] == ARG_TRAVAUX
        assert support["Argument"] == ARG_RESERVOIR
        assert "Tombe avec lui" not in set_aside


# ── The sets of arguments accepted together: one shown by its arguments, the
#    others reported ──
#
# Before #4370 the set meant to leave out the arguments a fallacy was placed
# on was never formed (0 of the 453 sets read on the seat on 31/12): its
# target was compared with the arguments' words, while a fallacy names its
# target by its id. It is formed now — on 159 of the 287 states that carry
# sets — and the page shows the arguments it keeps, with what that holding
# is worth. The sets formed by rank and by mark stay reported, not shown.


#: Why a set contradicts itself, when one does (measured on every state
#: recorded on the seat: 129 of the 129 incoherent sets name our own label).
_WHO_CONTRADICTS = (
    "Un ensemble ne se contredit ici que parce qu'il accepte un argument "
    "que notre recherche de sophismes a signalé."
)

#: The sets formed by rank and by mark: not shown, and why.
_RANK_SETS = (
    "Les ensembles formés par rang et par note — tous sauf le dernier, les "
    "mieux notés, le premier seul — ne sont pas montrés : ce qu'ils en "
    "concluent s'appuie sur la place des arguments dans le texte, non sur ce "
    "qu'ils disent."
)

#: What the holding of the set is worth — its limit, said.
_LIMIT = (
    "Ce que ces ensembles disent du texte vient de là : ici, un ensemble ne "
    "se contredit que s'il garde un argument signalé."
)

#: What a run that recorded none of it is told by.
_NOT_SAID = (
    "Cette analyse n'a pas dit quels arguments retenus notre recherche de "
    "sophismes a signalés."
)


def _constat(state: Any) -> str:
    return _field(_fields(state, "ensembles"), "constat")["value"]


def _placed(unit: str) -> Dict[str, Any]:
    """A detection of our fallacy search, placed on one argument."""
    return {"type": FAULT, "target_argument_id": unit}


def _units_and_names(state: Any) -> Any:
    """The arguments of the state, and the names the step gives them: the
    stored words cut at eighty (the engine's rule, no split)."""
    units = list(state.identified_arguments)
    return units, [state.identified_arguments[unit][:80] for unit in units]


def _step_record(state: Any, fallacies: List[Dict[str, Any]]) -> None:
    """What the ATMS step records on the state since #4370: the arguments it
    took, and those its own search flagged among them — by the step's own
    rule."""
    units, names = _units_and_names(state)
    flagged = [
        units[position]
        for position in invoke_callables._assumptions_flagged_by_fallacies(
            names, fallacies, units
        )
    ]
    state.record_analysis_coverage(
        "atms",
        len(units),
        len(units),
        0,
        0,
        unit_ids=units,
        extra_fields={"flagged_unit_ids": flagged},
    )


def _engine_sets(state: Any, fallacies: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """The sets the engine forms on this state — by its own function — and
    whether each holds: a set contradicts itself when it keeps an argument
    our search flagged, which is where the step puts its contradiction.

    Used with detections that all sit in the step's head of four; beyond
    it, the step itself decides (``TestThePageSaysWhatTheStepRecords``).
    """
    units, names = _units_and_names(state)
    flagged = {
        names[position]
        for position in invoke_callables._assumptions_flagged_by_fallacies(
            names, fallacies, units
        )
    }
    sets: List[Dict[str, Any]] = []
    for hypothesis in invoke_callables._generate_hypotheses(
        names, [], fallacies, {}, arg_ids=units
    ):
        keeps = any(name in flagged for name in hypothesis["assumptions"])
        sets.append(
            {
                "hypothesis_id": hypothesis["id"],
                "label": hypothesis["label"],
                "assumptions": list(hypothesis["assumptions"]),
                "coherent": not keeps,
                "derivable_beliefs": [],
                "contradicting_beliefs": [f"CONTRA:{FAULT}"] if keeps else [],
                "derivation_count": 0,
                "contradiction_count": 1 if keeps else 0,
            }
        )
    return sets


def _run_since(state: Any, fallacies: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """A run made since #4370: the step recorded what it flagged, and
    formed its sets with its own rule."""
    _step_record(state, fallacies)
    sets = _engine_sets(state, fallacies)
    _write_beliefs(state, chain=[], supports=[], contexts=sets)
    return sets


class TestTheSetTheSearchForms:
    """#4370 — the set that leaves out the arguments our fallacy search
    flagged is formed; the page shows the arguments it keeps."""

    @pytest.fixture
    def formed(self, run: SimpleNamespace) -> SimpleNamespace:
        """The third argument is flagged: the set without it is formed."""
        sets = _run_since(run.state, [_placed(run.travaux)])
        return SimpleNamespace(sets=sets, **vars(run))

    def test_it_is_formed_second_and_holds_where_the_whole_set_falls(
        self, formed: SimpleNamespace
    ) -> None:
        assert [(one["hypothesis_id"], one["coherent"]) for one in formed.sets] == [
            ("h_full_trust", False),
            ("h_fallacy_excluded", True),
            ("h_skeptical", True),
        ]

    def test_the_constat_counts_what_was_tried(self, formed: SimpleNamespace) -> None:
        assert _constat(formed.state).startswith(
            "L'analyse a essayé 3 ensembles d'arguments acceptés ensemble, "
            "bâtis sur 3 arguments : 2 tiennent, 1 se contredit. " + _WHO_CONTRADICTS
        )

    def test_it_says_how_many_were_flagged_and_that_the_others_hold(
        self, formed: SimpleNamespace
    ) -> None:
        assert (
            "Notre recherche de sophismes signale 1 des 3 arguments retenus ; "
            "sans lui, les 2 autres ne se contredisent pas."
        ) in _constat(formed.state)

    def test_it_says_whether_the_whole_set_holds(self, formed: SimpleNamespace) -> None:
        assert "L'ensemble entier, lui, se contredit." in _constat(formed.state)

    def test_it_says_what_the_holding_is_worth(self, formed: SimpleNamespace) -> None:
        # The set holds because a flagged argument was taken out, not
        # because the text agrees with itself: the page says the limit.
        assert _LIMIT in _constat(formed.state)

    def test_it_says_why_the_rank_sets_are_not_shown(
        self, formed: SimpleNamespace
    ) -> None:
        assert _constat(formed.state).endswith(_RANK_SETS)

    def test_the_constat_is_the_whole_sentence_and_nothing_else(
        self, formed: SimpleNamespace
    ) -> None:
        assert _constat(formed.state) == (
            "L'analyse a essayé 3 ensembles d'arguments acceptés ensemble, "
            "bâtis sur 3 arguments : 2 tiennent, 1 se contredit. "
            + _WHO_CONTRADICTS
            + " Notre recherche de sophismes signale 1 des 3 arguments retenus ; "
            "sans lui, les 2 autres ne se contredisent pas. "
            "L'ensemble entier, lui, se contredit. " + _LIMIT + " " + _RANK_SETS
        )

    def test_the_arguments_left_by_the_set_are_shown_by_their_words(
        self, formed: SimpleNamespace
    ) -> None:
        section = _fields(formed.state, "ensembles")
        assert [field["key"] for field in section["fields"]] == ["constat", "ensemble"]
        members = _field(section, "ensemble")
        assert (
            members["label"]
            == "Les arguments qui restent quand on écarte ceux que notre recherche signale"
        )
        assert members["kind"] == "items"
        # The argument that is flagged is not among them: it is on the page
        # in its own section, with why.
        assert members["value"] == [
            {"Argument": ARG_RESERVOIR},
            {"Argument": ARG_ETUDE},
        ]

    def test_two_flagged_leave_one_shown_and_the_count_agrees(
        self, run: SimpleNamespace
    ) -> None:
        _run_since(run.state, [_placed(run.reservoir), _placed(run.travaux)])
        text = _constat(run.state)
        assert (
            "Notre recherche de sophismes signale 2 des 3 arguments retenus ; "
            "sans eux, l'autre ne se contredit pas."
        ) in text
        assert "bâtis sur 3 arguments : 1 tient, 2 se contredisent." in text
        members = _field(_fields(run.state, "ensembles"), "ensemble")
        assert members["value"] == [{"Argument": ARG_ETUDE}]

    def test_no_identifier_and_no_name_of_the_machinery_reaches_the_page(
        self, formed: SimpleNamespace
    ) -> None:
        text = _constat(formed.state)
        for said in _texts(_fields(formed.state, "ensembles")):
            assert not _IDENTIFIER.search(said), said
            assert not said.startswith(_BOOKKEEPING), said
        for one in formed.sets:
            assert one["label"] not in text
            assert one["hypothesis_id"] not in text
            for derived in one["derivable_beliefs"]:
                assert derived not in text
            for named in one["contradicting_beliefs"]:
                assert named not in text

    def test_when_no_argument_taken_is_flagged_it_says_so(
        self, run: SimpleNamespace
    ) -> None:
        sets = _run_since(run.state, [])
        assert "h_fallacy_excluded" not in [one["hypothesis_id"] for one in sets]
        section = _fields(run.state, "ensembles")
        assert [field["key"] for field in section["fields"]] == ["constat"]
        assert _constat(run.state).endswith(
            "Aucun des 3 arguments retenus n'est signalé par notre recherche "
            "de sophismes : il n'y a rien à laisser de côté. " + _RANK_SETS
        )

    def test_when_every_argument_taken_is_flagged_it_says_so(
        self, run: SimpleNamespace
    ) -> None:
        _run_since(
            run.state, [_placed(unit) for unit in run.state.identified_arguments]
        )
        assert (
            "Notre recherche de sophismes signale les 3 arguments retenus : "
            "il ne reste aucun ensemble à accepter ensemble."
        ) in _constat(run.state)
        assert [
            field["key"] for field in _fields(run.state, "ensembles")["fields"]
        ] == ["constat"]

    def test_when_one_was_flagged_and_no_set_was_formed_it_says_so(
        self, run: SimpleNamespace
    ) -> None:
        """The step's record names a flagged argument, but no set leaves it
        out (two taken arguments may share their first eighty characters):
        the page says both facts, and shows nothing as holding."""
        _step_record(run.state, [_placed(run.travaux)])
        _write_beliefs(run.state, chain=[], supports=[], contexts=_contexts(run.state))
        assert _constat(run.state).endswith(
            "Notre recherche de sophismes signale 1 des 3 arguments retenus, "
            "mais l'analyse n'a pas formé d'ensemble qui le laisse de côté. "
            + _RANK_SETS
        )
        assert [
            field["key"] for field in _fields(run.state, "ensembles")["fields"]
        ] == ["constat"]

    def test_an_argument_the_state_holds_no_words_for_is_not_shown(
        self, formed: SimpleNamespace
    ) -> None:
        # The record names a unit the state no longer holds: without its
        # words the page has nothing to show of it, and counts it no less.
        first = formed.reservoir
        words = formed.state.identified_arguments.pop(first)
        members = _field(_fields(formed.state, "ensembles"), "ensemble")
        assert members["value"] == [{"Argument": ARG_ETUDE}]
        assert "sans lui, les 2 autres ne se contredisent pas." in _constat(
            formed.state
        )
        formed.state.identified_arguments[first] = words


class TestTheCountOfTheSets:
    """A run that recorded its sets by rank and by mark, and did not say
    which arguments its search flagged (a run made before #4370): the page
    counts, names the absence, and shows no argument as holding."""

    def test_one_sentence_and_nothing_of_what_the_sets_hold(
        self, run: SimpleNamespace
    ) -> None:
        section = _fields(run.state, "ensembles")
        assert [field["key"] for field in section["fields"]] == ["constat"]
        assert section["fields"][0]["kind"] == "text"
        texts = _texts(section)
        assert len(texts) == 1

    def test_the_names_of_the_machinery_never_travel(
        self, run: SimpleNamespace
    ) -> None:
        text = _texts(_fields(run.state, "ensembles"))[0]
        for context in run.state.atms_contexts:
            assert context["label"] not in text
            assert context["hypothesis_id"] not in text
            for assumption in context["assumptions"]:
                assert assumption not in text
            for derived in context["derivable_beliefs"]:
                assert derived not in text
            for named in context["contradicting_beliefs"]:
                assert named not in text

    def test_the_sentence_counts_what_the_run_recorded(
        self, run: SimpleNamespace
    ) -> None:
        assert _constat(run.state) == (
            "L'analyse a essayé 4 ensembles d'arguments acceptés ensemble, "
            "bâtis sur 3 arguments : 3 tiennent, 1 se contredit. "
            + _WHO_CONTRADICTS
            + " "
            + _NOT_SAID
            + " "
            + _RANK_SETS
        )

    def test_a_set_that_contradicts_itself_says_whose_label_it_contradicts(
        self, run: SimpleNamespace
    ) -> None:
        # A count alone would let the text take the blame for our own label.
        assert _WHO_CONTRADICTS in _constat(run.state)

    def test_the_absence_of_the_record_is_named_not_filled(
        self, run: SimpleNamespace
    ) -> None:
        assert _NOT_SAID in _constat(run.state)
        # No number is invented for what was not recorded.
        assert "retenus" not in _constat(run.state).replace(_NOT_SAID, "")

    def test_no_set_contradicts_itself_needs_no_reason(
        self, run: SimpleNamespace
    ) -> None:
        contexts = _contexts(run.state)
        for context in contexts:
            context["coherent"] = True
        _write_beliefs(run.state, chain=[], supports=[], contexts=contexts)
        text = _constat(run.state)
        assert _WHO_CONTRADICTS not in text
        assert text.startswith(
            "L'analyse a essayé 4 ensembles d'arguments acceptés ensemble, "
            "bâtis sur 3 arguments : les 4 tiennent."
        )

    def test_the_sentence_says_why_the_rank_sets_are_not_shown(
        self, run: SimpleNamespace
    ) -> None:
        text = _constat(run.state)
        assert text.startswith("L'analyse a essayé ")
        assert _RANK_SETS in text

    @pytest.mark.parametrize(
        ("held", "failed", "said"),
        [
            (4, 0, " : les 4 tiennent"),
            (0, 4, " : les 4 se contredisent"),
            (2, 1, " : 2 tiennent, 1 se contredit"),
            (1, 1, " : 1 tient, 1 se contredit"),
            (0, 0, ""),
        ],
    )
    def test_the_count_agrees_in_number(
        self, run: SimpleNamespace, held: int, failed: int, said: str
    ) -> None:
        contexts = _contexts(run.state)
        for index, context in enumerate(contexts):
            context["coherent"] = (
                True if index < held else None if index >= held + failed else False
            )
        _write_beliefs(run.state, chain=[], supports=[], contexts=contexts)
        assert _constat(run.state).startswith(
            "L'analyse a essayé 4 ensembles d'arguments acceptés ensemble, "
            "bâtis sur 3 arguments" + said + "."
        )

    def test_one_set_agrees_in_number(self, run: SimpleNamespace) -> None:
        contexts = _contexts(run.state)[:2]
        del contexts[1]
        _write_beliefs(run.state, chain=[], supports=[], contexts=contexts)
        assert _constat(run.state).startswith(
            "L'analyse a essayé 1 ensemble d'arguments acceptés ensemble, "
            "bâti sur 3 arguments : il tient."
        )

    def test_a_set_is_read_when_the_record_is_missing(
        self, run: SimpleNamespace
    ) -> None:
        """The set is there and the record is not: the page says what the
        set holds, and counts no flagged argument it was not told of."""
        sets = _engine_sets(run.state, [_placed(run.travaux)])
        _write_beliefs(run.state, chain=[], supports=[], contexts=sets)
        text = _constat(run.state)
        assert (
            "Sans les arguments que notre recherche de sophismes a signalés, "
            "les 2 autres ne se contredisent pas. "
            "L'ensemble entier, lui, se contredit."
        ) in text
        assert "retenus" not in text
        # Nothing is shown as holding: the record that names them is missing.
        assert [
            field["key"] for field in _fields(run.state, "ensembles")["fields"]
        ] == ["constat"]

    def test_a_run_without_sets_says_the_phase_found_nothing(
        self, run: SimpleNamespace
    ) -> None:
        _write_beliefs(run.state, chain=[], supports=[], contexts=[])
        section = _fields(run.state, "ensembles")
        assert section["status"] == "empty"
        assert section["fields"] == []

    def test_a_phase_that_did_not_run_is_said_not_run(
        self, run: SimpleNamespace
    ) -> None:
        phases = [phase for phase in PHASES if phase["capability"] != "atms_reasoning"]
        section = _fields(run.state, "ensembles", phases)
        # The section names the cause of its absence, as every section does.
        assert section["status"] == "phase_not_run"
        assert section["cause"] is None

    def test_a_phase_that_failed_names_its_section(self, run: SimpleNamespace) -> None:
        phases = [
            (
                dict(phase, status="failed", error_kind="timeout")
                if phase["capability"] == "belief_maintenance"
                else phase
            )
            for phase in PHASES
        ]
        section = _fields(run.state, "retraits", phases)
        assert section["status"] == "failed"
        assert section["cause"] == (
            "la phase « Arguments mis de côté » n'a pas abouti (délai dépassé)"
        )

    def test_the_belief_phase_names_its_own_section_when_it_did_not_run(
        self, run: SimpleNamespace
    ) -> None:
        phases = [
            phase for phase in PHASES if phase["capability"] != "belief_maintenance"
        ]
        assert _fields(run.state, "retraits", phases)["status"] == "phase_not_run"
        # The sets are another phase's: that one ran.
        assert _fields(run.state, "ensembles", phases)["status"] == "written"


# ── The reason the page gives is still true of the producer ──


class TestTheReasonStillHolds:
    def test_the_producer_still_forms_the_rank_sets_by_rank_and_by_mark(
        self, run: SimpleNamespace
    ) -> None:
        """The page tells the visitor why the rank sets are not drawn.

        When the producer stops forming them that way, this test goes red:
        the sentence of ``_ensembles_constat`` is then wrong, and it is the
        reader to revisit — not this test to edit.
        """
        units, names = _units_and_names(run.state)
        fallacies = [{"type": FAULT, "target_argument_id": "arg_9"}]
        scores = {units[1]: {"overall": 3.7}}
        hypotheses = invoke_callables._generate_hypotheses(
            names, [], fallacies, scores, arg_ids=units
        )
        assert [hypothesis["id"] for hypothesis in hypotheses] == [
            "h_full_trust",
            "h_partial_accept",
            "h_high_quality",
            "h_skeptical",
        ]
        assert [hypothesis["assumptions"] for hypothesis in hypotheses] == [
            names,
            names[:-1],
            names[1:2],
            names[:1],
        ]

    def test_the_producer_forms_the_set_without_the_flagged_argument(
        self, run: SimpleNamespace
    ) -> None:
        """The page shows the arguments the set keeps.

        When the producer stops forming it, or leaves out another argument
        than the one our search flagged, this test goes red.
        """
        units, names = _units_and_names(run.state)
        fallacies = [_placed(run.travaux)]
        hypotheses = invoke_callables._generate_hypotheses(
            names, [], fallacies, {}, arg_ids=units
        )
        assert [hypothesis["id"] for hypothesis in hypotheses] == [
            "h_full_trust",
            "h_fallacy_excluded",
            "h_skeptical",
        ]
        assert hypotheses[1]["assumptions"] == [names[0], names[1]]


class TestThePageSaysWhatTheStepRecords:
    """The step itself, on a real state: it records what its search flagged
    and forms its sets; the writer writes them; the page reads them. Nothing
    here is written by the test between the step and the page."""

    @staticmethod
    def _step(state: Any, fallacies: List[Dict[str, Any]]) -> Dict[str, Any]:
        result = asyncio.run(
            invoke_callables._invoke_atms(
                DOCUMENT,
                {
                    "_state_object": state,
                    "phase_extract_output": {"arguments": [], "claims": []},
                    "phase_hierarchical_fallacy_output": {"fallacies": fallacies},
                },
            )
        )
        state_writers._write_atms_to_state(result, state, {})
        return result

    def test_the_step_records_the_argument_its_search_flagged(
        self, run: SimpleNamespace
    ) -> None:
        self._step(run.state, [{"type": FAULT, "target_argument": run.travaux}])
        record = run.state.analysis_coverage["atms"]
        assert sorted(record["unit_ids"]) == sorted(
            [run.reservoir, run.etude, run.travaux]
        )
        assert record["flagged_unit_ids"] == [run.travaux]

    def test_the_whole_set_contradicts_itself_and_the_set_without_it_holds(
        self, run: SimpleNamespace
    ) -> None:
        self._step(run.state, [{"type": FAULT, "target_argument": run.travaux}])
        contexts = {
            context["hypothesis_id"]: context for context in run.state.atms_contexts
        }
        assert contexts["h_full_trust"]["coherent"] is False
        assert contexts["h_fallacy_excluded"]["coherent"] is True
        assert "h_partial_accept" not in contexts

    def test_the_page_says_what_the_step_formed(self, run: SimpleNamespace) -> None:
        self._step(run.state, [{"type": FAULT, "target_argument": run.travaux}])
        assert _constat(run.state) == (
            "L'analyse a essayé 3 ensembles d'arguments acceptés ensemble, "
            "bâtis sur 3 arguments : 2 tiennent, 1 se contredit. "
            + _WHO_CONTRADICTS
            + " Notre recherche de sophismes signale 1 des 3 arguments retenus ; "
            "sans lui, les 2 autres ne se contredisent pas. "
            "L'ensemble entier, lui, se contredit. " + _LIMIT + " " + _RANK_SETS
        )
        members = _field(_fields(run.state, "ensembles"), "ensemble")
        assert members["value"] == [
            {"Argument": ARG_RESERVOIR},
            {"Argument": ARG_ETUDE},
        ]

    def test_when_nothing_taken_is_flagged_the_page_says_so(
        self, run: SimpleNamespace
    ) -> None:
        self._step(run.state, [{"type": FAULT, "target_argument": "arg_9"}])
        assert run.state.analysis_coverage["atms"]["flagged_unit_ids"] == []
        assert _constat(run.state).endswith(
            "Aucun des 3 arguments retenus n'est signalé par notre recherche "
            "de sophismes : il n'y a rien à laisser de côté. " + _RANK_SETS
        )
        assert [
            field["key"] for field in _fields(run.state, "ensembles")["fields"]
        ] == ["constat"]

    def test_when_the_whole_set_holds_too_the_page_says_so(
        self, run: SimpleNamespace
    ) -> None:
        """A detection fifth in the order leaves its argument out of the set
        (the rule reads six) and contradicts no whole set (the step's
        contradiction reads four): both are the step's, and the page says
        both."""
        elsewhere = [{"type": FAULT, "target_argument": "arg_9"} for _ in range(4)]
        self._step(
            run.state,
            elsewhere + [{"type": FAULT, "target_argument": run.travaux}],
        )
        assert run.state.analysis_coverage["atms"]["flagged_unit_ids"] == [run.travaux]
        contexts = {
            context["hypothesis_id"]: context for context in run.state.atms_contexts
        }
        assert contexts["h_full_trust"]["coherent"] is True
        assert contexts["h_fallacy_excluded"]["coherent"] is True
        assert "L'ensemble entier ne se contredit pas non plus." in _constat(run.state)
