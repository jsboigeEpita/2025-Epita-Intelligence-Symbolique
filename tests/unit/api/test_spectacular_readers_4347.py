"""#4347 / #4350 — each reader of the « Spectacular » tab reads what the REAL
writer wrote.

The first reader read shapes remembered from another record. Measured on the
panel's ten recorded states, against what the tab showed (#4350): of 749
decimals, 350 changed value and 313 became ``0``; the Dung attacks (450
edges) reached the page as zero, as did 66 JTMS beliefs and 9 ranking rows;
141 fallacies lost their severity; 98 beliefs were shown as ``arg_N``; a part
without a value was drawn as « null ».

So every reader here reads a record that the engine's own writer produced —
the ``state_writers`` the pipeline calls after each phase, writing into the
real ``UnifiedAnalysisState`` — never a dict the test made up. What is
asserted is what the page receives:

- a decimal stays a decimal: a force of 0.445 is not ``0``;
- a passage is shown by its words, never by an identifier, and the writer's
  own notations (``[quote: "…"]``, ``[taxonomy:…]``, ``[trace:…]``) do not
  travel;
- a part without a value is left out — never sent as ``null``.

The document is synthetic and names nothing. No network, no paid call, no
JVM.
"""

import json
import re
from types import SimpleNamespace
from typing import Any, Dict, Iterator, List

import pytest

from api.spectacular_service import SECTION_SPECS, spectacular_sections
from argumentation_analysis.core.shared_state import UnifiedAnalysisState
from argumentation_analysis.orchestration import state_writers

#: A synthetic document: a village and its reservoir. It names nobody.
DOCUMENT = (
    "Le conseil affirme que le nouveau réservoir suffira pendant dix ans. "
    "Les riverains répondent que l'étude ne compte pas les étés secs. "
    "Le maire assure que les travaux seront finis avant l'hiver."
)

# ── What the phases answered (the shapes the engine's phases return) ──

ARG_RESERVOIR = "Le nouveau réservoir suffira pendant dix ans."
QUOTE_RESERVOIR = "le nouveau réservoir suffira pendant dix ans"
ARG_ETUDE = "L'étude ne compte pas les étés secs."
QUOTE_ETUDE = "l'étude ne compte pas les étés secs"
ARG_TRAVAUX = "Les travaux seront finis avant l'hiver."

CLAIM = "La facture des travaux double en cinq ans."
CLAIM_QUOTE = "la facture des travaux doublera en cinq ans"

EXPLANATION = "La promesse s'appuie sur le rang du locuteur et non sur un calendrier."
TAXONOMY_PK = "1.2.3"
NAVIGATION_TRACE = ["racine", "autorite", "citation"]
CONFIDENCE = 0.6
PROBLEMATIC_QUOTE = "le maire assure que"

COUNTER = "L'été dernier, le réservoir a manqué d'eau dès le mois d'août."
STRATEGY_USED = "evidence-based rebuttal"
FORCE = 0.445

ASSESSMENT = "L'argument est clair, mais il ne dit pas de quelle étude il parle."
VIRTUES = {
    "clarte": 0.8,
    "pertinence": 0.9,
    "structure_logique": 0.6,
    "presence_sources": 0.4,
    "redondance_faible": 0.5,
    "refutation_constructive": 0.5,
}
#: The sum of ``VIRTUES`` — the evaluator's ``note_finale`` is that sum.
NOTE = 3.7
PENALISED_VIRTUES = {
    "clarte": 0.7,
    "pertinence": 0.6,
    "structure_logique": 0.5,
    "presence_sources": 0.3,
    "redondance_faible": 0.7,
    "refutation_constructive": 0.4,
}
NOTE_BEFORE_PENALTY = 3.2
NOTE_AFTER_PENALTY = 2.8

POINT = (
    "Le réservoir suffit si les étés restent comparables à ceux que l'étude "
    "a mesurés."
)
REBUTTAL = (
    "L'étude ne couvre aucun été sec : sa conclusion vaut pour un climat qui "
    "n'est plus le nôtre."
)

#: A party label the model invents — never a unit, never for the page.
STAKEHOLDER_LABEL = "les commerçants du marché"

ACT_I = "## Acte I — cadrage\n\nLe texte promet, il ne démontre pas."
ACT_II = "## Acte II — récit\n\nLa promesse du réservoir ouvre le texte."
ACT_III = "## Acte III — conclusion\n\nTrois promesses, une seule date."

#: An internal identifier, in the shape the state mints them (``arg_3``,
#: ``fallacy_12``, ``ca_7``, ``task_2``…). The document holds none.
_IDENTIFIER = re.compile(r"\b[a-z]+_\d+\b")

#: The family our fallacy search retained, and the network's own belief for
#: it — a name of the machinery, never for the page.
FALLACY_FAMILY = "Argument d’autorité personnelle"
FALLACY_BELIEF = f"FALLACY:{FALLACY_FAMILY}"

#: The phases of a run where everything ran.
PHASES = [
    {
        "phase_name": capability,
        "status": "completed",
        "capability": capability,
        "error_kind": "",
    }
    for spec in SECTION_SPECS
    for capability in spec.capabilities
]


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


def _sections(state: Any) -> List[Dict[str, Any]]:
    return [section.model_dump() for section in spectacular_sections(state, PHASES)]


def _section(state: Any, key: str) -> Dict[str, Any]:
    return next(section for section in _sections(state) if section["key"] == key)


def _items(state: Any, key: str, field: str) -> List[Dict[str, Any]]:
    section = _section(state, key)
    found = next(f for f in section["fields"] if f["key"] == field)
    values = found["value"]
    assert isinstance(values, list)
    return values


@pytest.fixture
def run() -> SimpleNamespace:
    """A state every reader reads, built by the engine's own writers.

    Each block is what a phase answered, handed to the ``state_writers``
    function the pipeline hands it to.
    """
    state = UnifiedAnalysisState(DOCUMENT)

    state_writers._write_fact_extraction_to_state(
        {
            "claims": [{"text": CLAIM, "source_quote": CLAIM_QUOTE}],
            "arguments": [
                {"text": ARG_RESERVOIR, "source_quote": QUOTE_RESERVOIR},
                {"text": ARG_ETUDE, "source_quote": QUOTE_ETUDE},
                {"text": ARG_TRAVAUX},
            ],
        },
        state,
        {},
    )
    reservoir, etude, travaux = list(state.identified_arguments)

    state_writers._write_hierarchical_fallacy_to_state(
        {
            "fallacies": [
                {
                    "type": "Argument d’autorité personnelle",
                    "family": "Insuffisance",
                    "explanation": EXPLANATION,
                    "taxonomy_pk": TAXONOMY_PK,
                    "navigation_trace": NAVIGATION_TRACE,
                    "confidence": CONFIDENCE,
                    "problematic_quote": PROBLEMATIC_QUOTE,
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
                    "target_unit_id": reservoir,
                    "target_text": ARG_RESERVOIR,
                    "strategy_used": STRATEGY_USED,
                    "evaluation": {"overall_score": FORCE},
                    "validation": {
                        "is_valid_attack": True,
                        "logical_consistency": True,
                        "counter_succeeds": False,
                        "original_survives": True,
                    },
                    "attacked_component": "inference",
                }
            ]
        },
        state,
        {},
    )

    state_writers._write_quality_to_state(
        {
            "per_argument_scores": {
                etude: {
                    "scores_par_vertu": VIRTUES,
                    "note_finale": NOTE,
                    "llm_assessment": ASSESSMENT,
                },
                travaux: {
                    "scores_par_vertu": PENALISED_VIRTUES,
                    "note_finale": NOTE_AFTER_PENALTY,
                    "fallacy_penalty": {
                        "applied": True,
                        "fallacies": 1,
                        "penalty_factor": 0.125,
                        "original_score": NOTE_BEFORE_PENALTY,
                    },
                },
            }
        },
        state,
        {},
    )

    state_writers._write_dung_extensions_to_state(
        {
            "semantics": "preferred",
            "arguments": [reservoir, etude, travaux],
            "attacks": [[reservoir, etude], [etude, reservoir], [travaux, etude]],
            "extensions": {"preferred": [[reservoir, travaux]]},
            "argument_labels": {
                reservoir: ARG_RESERVOIR,
                etude: ARG_ETUDE,
                travaux: ARG_TRAVAUX,
            },
        },
        state,
        {},
    )

    # #4349 (queue row 411) — what the two phases of beliefs answered: our
    # fallacy search set one argument aside, one argument rests on another,
    # and the run tried sets of arguments accepted together.
    state_writers._write_jtms_to_state(
        {
            "beliefs": {FALLACY_BELIEF: "True"},
            "retraction_chain": [
                {
                    "trigger": FALLACY_BELIEF,
                    "retracted": [f"{travaux}:{ARG_TRAVAUX}"],
                    "cascaded": ["_CONTRADICTION_"],
                    "cascade_edges": [],
                    "reason": "directly set to False",
                    "causes": {
                        f"{travaux}:{ARG_TRAVAUX}": (
                            f"set False by fallacy {FALLACY_FAMILY} on unit {travaux}"
                        ),
                        "_CONTRADICTION_": "cascaded through justification",
                    },
                }
            ],
            "counterfactual_withdrawals": [
                {
                    "premise": f"{reservoir}:{ARG_RESERVOIR}",
                    "premise_unit_id": reservoir,
                    "text": ARG_RESERVOIR,
                    "falls": [{"name": f"{etude}:{ARG_ETUDE}", "unit_id": etude}],
                    "rest_stands": True,
                }
            ],
        },
        state,
        {},
    )
    state_writers._write_atms_to_state(
        {
            "environments": {
                ARG_RESERVOIR: {"is_assumption": True, "environments": [[ARG_ETUDE]]}
            },
            "assumption_count": 1,
            "node_count": 1,
            "consistent_derivations": [],
            "has_contradictions": False,
            "atms_contexts": [
                {
                    "hypothesis_id": "h_full_trust",
                    "label": "All arguments accepted",
                    "assumptions": [ARG_RESERVOIR, ARG_ETUDE, ARG_TRAVAUX],
                    "coherent": True,
                    "derivable_beliefs": [CLAIM],
                    "contradicting_beliefs": [],
                    "derivation_count": 1,
                    "contradiction_count": 0,
                }
            ],
        },
        state,
        {},
    )

    state_writers._write_debate_to_state(
        {
            "llm_debate_assessment": {
                "key_exchanges": [
                    {"agent_a_point": POINT, "agent_b_rebuttal": REBUTTAL}
                ]
            },
            "winner": "Agent B",
        },
        state,
        {"input_data": DOCUMENT},
    )

    state_writers._write_governance_to_state(
        {
            # #4482 — the real producer's shape: the aggregate's own verdict.
            # The model assessment that travelled beside it (and the party's
            # influences it carried) left with its call.
            "vote_result": {
                "winner": reservoir,
                "results": {
                    "winners_per_method": {
                        "majority": reservoir,
                        "borda": reservoir,
                        "condorcet": reservoir,
                        "stv": reservoir,
                        "copeland": reservoir,
                        "schulze": reservoir,
                        "approval": reservoir,
                        "plurality": etude,
                        "quadratic": etude,
                    },
                    "n_methods_decided": 9,
                    "winner_basis": "condorcet",
                    "inter_method_disagreement": True,
                    "distinct_winners": [reservoir, etude],
                    "consensus_protocols": {
                        "byzantine": reservoir,
                        "raft": reservoir,
                    },
                },
            },
        },
        state,
        {},
    )

    state_writers._write_act1_framing_to_state({"act1_framing": ACT_I}, state, {})
    state_writers._write_act2_narrative_to_state({"act2_narrative": ACT_II}, state, {})
    state_writers._write_act3_conclusion_to_state(
        {"act3_conclusion": ACT_III}, state, {}
    )
    # #4420 — the semantic lens ran: the tab names it, with what it found.
    state_writers._write_semantic_index_to_state(
        {"status": "ran", "priority_spans": [(0, 20)]}, state, {}
    )

    return SimpleNamespace(
        state=state, reservoir=reservoir, etude=etude, travaux=travaux
    )


class TestTheRecordIsTheWriters:
    """The fixture is what the engine writes — checked, not assumed."""

    def test_the_stored_unit_carries_the_writers_notation(
        self, run: SimpleNamespace
    ) -> None:
        stored = run.state.identified_arguments[run.reservoir]
        assert stored == f'{ARG_RESERVOIR} [quote: "{QUOTE_RESERVOIR}"]'

    def test_the_stored_justification_carries_the_writers_tags(
        self, run: SimpleNamespace
    ) -> None:
        record = next(iter(run.state.identified_fallacies.values()))
        assert record["justification"] == (
            f"{EXPLANATION} [taxonomy:{TAXONOMY_PK}] "
            f"[trace:{'>'.join(NAVIGATION_TRACE)}]"
        )

    def test_the_stored_counter_keeps_the_machinerys_words(
        self, run: SimpleNamespace
    ) -> None:
        record = run.state.counter_arguments[0]
        assert record["strategy"] == STRATEGY_USED
        assert record["attacked_component"] == "inference"
        assert record["score"] == FORCE

    def test_the_debate_keeps_its_topic_and_its_engine_word(
        self, run: SimpleNamespace
    ) -> None:
        transcript = run.state.debate_transcripts[0]
        assert transcript["topic"] == DOCUMENT[:100]
        assert transcript["winner"] == "Agent B"

    def test_the_vote_keeps_the_unit_ids_and_no_party_label(
        self, run: SimpleNamespace
    ) -> None:
        """#4482 — the record keeps the unit the vote chose. The party's
        influences left with the model call that produced them: nothing
        carries them, and the record does not claim them."""
        decision = run.state.governance_decisions[0]
        assert decision["winner"] == run.reservoir
        assert "stakeholder_scores" not in decision

    def test_the_frame_names_its_nodes_by_their_ids(self, run: SimpleNamespace) -> None:
        frame = next(iter(run.state.dung_frameworks.values()))
        assert frame["name"] == "verification_preferred"
        assert frame["attacks"][0] == [run.reservoir, run.etude]


class TestExtraction:
    def test_an_argument_is_shown_with_the_passage_beside_it(
        self, run: SimpleNamespace
    ) -> None:
        # #4424 — the passage is the document's words to the END of the
        # sentence: the quote the extractor carried stops before the mark,
        # and a passage that stops there reads as the end of the sentence.
        items = _items(run.state, "extraction", "arguments")
        assert items == [
            {"Argument": ARG_RESERVOIR, "Passage": QUOTE_RESERVOIR + "."},
            {"Argument": ARG_ETUDE, "Passage": QUOTE_ETUDE + "."},
            {"Argument": ARG_TRAVAUX},
        ]

    def test_a_unit_without_a_quote_has_no_passage_part(
        self, run: SimpleNamespace
    ) -> None:
        """A part without a value is left out — not sent empty, not null."""
        last = _items(run.state, "extraction", "arguments")[-1]
        assert "Passage" not in last

    def test_the_writers_notation_does_not_travel(self, run: SimpleNamespace) -> None:
        body = json.dumps(_section(run.state, "extraction"), ensure_ascii=False)
        assert '[quote: "' not in body

    def test_a_claim_is_shown_with_its_passage(self, run: SimpleNamespace) -> None:
        assert _items(run.state, "extraction", "revendications") == [
            {"Revendication": CLAIM, "Passage": CLAIM_QUOTE}
        ]


class TestFallacies:
    def test_a_fallacy_is_shown_by_what_was_seen_and_why(
        self, run: SimpleNamespace
    ) -> None:
        assert _items(run.state, "sophismes", "sophismes") == [
            {
                "Type": "Argument d’autorité personnelle",
                "Famille": "Insuffisance",
                "Passage": PROBLEMATIC_QUOTE,
                "Cible": ARG_TRAVAUX,
                "Justification": EXPLANATION,
                "Confiance": CONFIDENCE,
            }
        ]

    def test_the_justification_reaches_the_page_without_the_writers_tags(
        self, run: SimpleNamespace
    ) -> None:
        item = _items(run.state, "sophismes", "sophismes")[0]
        assert "[taxonomy:" not in item["Justification"]
        assert "[trace:" not in item["Justification"]

    def test_a_justification_made_only_of_marks_has_no_part(
        self, run: SimpleNamespace
    ) -> None:
        """What is left once the marks are removed is nothing: the part is
        left out, not sent empty."""
        stored = next(iter(run.state.identified_fallacies.values()))
        stored["justification"] = "  [taxonomy:1.2.3] [trace:racine>feuille]  "
        assert "Justification" not in _items(run.state, "sophismes", "sophismes")[0]

    def test_a_justification_that_is_not_a_text_fails_nothing(
        self, run: SimpleNamespace
    ) -> None:
        """A record that drifted is read without the part — the section does
        not fail on it, and the number is not shown as a text."""
        stored = next(iter(run.state.identified_fallacies.values()))
        stored["justification"] = 7
        section = _section(run.state, "sophismes")
        assert section["status"] == "written"
        assert "Justification" not in section["fields"][0]["value"][0]

    def test_a_fallacy_whose_target_is_not_a_unit_has_no_target_part(
        self, run: SimpleNamespace
    ) -> None:
        """A target the state cannot read by its words is left out, not named."""
        state_writers._write_hierarchical_fallacy_to_state(
            {
                "fallacies": [
                    {
                        "type": "Pente glissante",
                        "family": "Erreur de raisonnement",
                        "explanation": "Une suite d'étapes dont aucune n'est montrée.",
                        "target_argument_id": "reading_4",
                    }
                ]
            },
            run.state,
            {},
        )
        items = _items(run.state, "sophismes", "sophismes")
        assert len(items) == 2
        untargeted = next(item for item in items if item["Type"] == "Pente glissante")
        assert "Cible" not in untargeted
        assert "Confiance" not in untargeted


class TestCounterArguments:
    def test_a_counter_is_shown_with_its_force_and_what_it_aims_at(
        self, run: SimpleNamespace
    ) -> None:
        assert _items(run.state, "contre_arguments", "contre_arguments") == [
            {
                "Contre-argument": COUNTER,
                "Argument": ARG_RESERVOIR,
                "Vise": "le raisonnement",
                "Force": FORCE,
            }
        ]

    def test_the_force_is_the_decimal_the_evaluator_gave(
        self, run: SimpleNamespace
    ) -> None:
        force = _items(run.state, "contre_arguments", "contre_arguments")[0]["Force"]
        assert force == 0.445
        assert force != 0
        assert isinstance(force, float)

    def test_the_machinerys_words_do_not_travel(self, run: SimpleNamespace) -> None:
        body = json.dumps(_section(run.state, "contre_arguments"), ensure_ascii=False)
        assert STRATEGY_USED not in body
        assert "inference" not in body
        assert "counter_succeeds" not in body
        assert "original_survives" not in body

    def test_a_counter_no_evaluator_scored_has_no_force_part(
        self, run: SimpleNamespace
    ) -> None:
        """The evaluator ran and gave no mark (#4279): no force is shown."""
        state_writers._write_counter_argument_to_state(
            {
                "llm_counter_arguments": [
                    {
                        "counter_argument": "Le calendrier des travaux n'a jamais été publié.",
                        "target_unit_id": run.travaux,
                        "target_text": ARG_TRAVAUX,
                        "strategy_used": STRATEGY_USED,
                        "evaluation": {"not_scored": True},
                    }
                ]
            },
            run.state,
            {},
        )
        items = _items(run.state, "contre_arguments", "contre_arguments")
        assert len(items) == 2
        unscored = items[1]
        assert "Force" not in unscored
        assert "Vise" not in unscored


class TestQuality:
    def test_the_mark_is_shown_on_its_own_scale(self, run: SimpleNamespace) -> None:
        items = _items(run.state, "qualite", "scores")
        assert items[0] == {
            "Argument": ARG_ETUDE,
            "Note": "3,70 sur 6",
            "Vertus": {
                "clarté": 0.8,
                "pertinence": 0.9,
                "structure logique": 0.6,
                "présence de sources": 0.4,
                "faible redondance": 0.5,
                "réfutation constructive": 0.5,
            },
            "Appréciation": ASSESSMENT,
        }

    def test_a_penalised_mark_says_so_and_says_from_what(
        self, run: SimpleNamespace
    ) -> None:
        penalised = _items(run.state, "qualite", "scores")[1]
        assert penalised["Argument"] == ARG_TRAVAUX
        assert penalised["Note"] == "2,80 sur 6 après pénalité (3,20 avant)"

    def test_the_virtues_keep_their_decimals_and_speak_french(
        self, run: SimpleNamespace
    ) -> None:
        virtues = _items(run.state, "qualite", "scores")[0]["Vertus"]
        assert virtues["clarté"] == 0.8
        assert virtues["présence de sources"] == 0.4
        body = json.dumps(_section(run.state, "qualite"), ensure_ascii=False)
        assert "clarte" not in body
        assert "presence_sources" not in body


class TestDung:
    def test_who_attacks_whom_is_shown_by_their_words(
        self, run: SimpleNamespace
    ) -> None:
        assert _items(run.state, "dung", "attaques") == [
            {"Attaque": ARG_RESERVOIR, "Cible": ARG_ETUDE},
            {"Attaque": ARG_ETUDE, "Cible": ARG_RESERVOIR},
            {"Attaque": ARG_TRAVAUX, "Cible": ARG_ETUDE},
        ]

    def test_the_verdict_says_who_is_left_standing_and_who_is_rejected(
        self, run: SimpleNamespace
    ) -> None:
        section = _section(run.state, "dung")
        bilan = next(f for f in section["fields"] if f["key"] == "bilan")
        assert bilan["value"] == (
            "2 des 3 arguments du graphe restent debout ; "
            "1 est écarté par une attaque."
        )
        écartés = next(f for f in section["fields"] if f["key"] == "écartés")
        assert écartés["value"] == [ARG_ETUDE]

    def test_the_standing_arguments_are_named_and_not_only_counted(
        self, run: SimpleNamespace
    ) -> None:
        # #4349 — the sentence counts them; the page has to show which ones.
        debout = next(
            f for f in _section(run.state, "dung")["fields"] if f["key"] == "debout"
        )
        assert debout["value"] == [ARG_RESERVOIR, ARG_TRAVAUX]

    def test_nothing_in_suspens_means_no_such_field(self, run: SimpleNamespace) -> None:
        section = _section(run.state, "dung")
        assert [f["key"] for f in section["fields"]] == [
            "attaques",
            "bilan",
            "debout",
            "écartés",
        ]

    def test_the_solvers_name_is_not_shown(self, run: SimpleNamespace) -> None:
        body = json.dumps(_section(run.state, "dung"), ensure_ascii=False)
        assert "verification_preferred" not in body
        assert "preferred" not in body


class TestDebate:
    def test_the_debate_is_shown_as_a_defence_an_objection_and_how_it_ended(
        self, run: SimpleNamespace
    ) -> None:
        assert _items(run.state, "debat", "débats") == [
            {
                "Échanges": [{"Défense": POINT, "Objection": REBUTTAL}],
                "Issue": "celui qui le conteste",
            }
        ]

    def test_the_text_the_run_was_given_does_not_come_back(
        self, run: SimpleNamespace
    ) -> None:
        section = _section(run.state, "debat")
        assert DOCUMENT[:100] not in json.dumps(section, ensure_ascii=False)

    def test_the_engines_word_for_the_winner_does_not_travel(
        self, run: SimpleNamespace
    ) -> None:
        body = json.dumps(_section(run.state, "debat"), ensure_ascii=False)
        assert "Agent B" not in body
        assert "agent_b_rebuttal" not in body

    def test_a_draw_is_said_in_french(self, run: SimpleNamespace) -> None:
        state_writers._write_debate_to_state(
            {
                "llm_debate_assessment": {
                    "key_exchanges": [{"agent_a_point": POINT, "agent_b_rebuttal": ""}]
                },
                "winner": "draw",
            },
            run.state,
            {"input_data": DOCUMENT},
        )
        items = _items(run.state, "debat", "débats")
        assert items[1] == {
            "Échanges": [{"Défense": POINT}],
            "Issue": "match nul",
        }

    def _last_exchange(self, run: SimpleNamespace, argument_id: str) -> Dict[str, Any]:
        state_writers._write_debate_to_state(
            {
                "llm_debate_assessment": {
                    "key_exchanges": [
                        {
                            "argument_id": argument_id,
                            "agent_a_point": POINT,
                            "agent_b_rebuttal": REBUTTAL,
                        }
                    ]
                },
                "winner": "Agent B",
            },
            run.state,
            {"input_data": DOCUMENT},
        )
        exchange = _items(run.state, "debat", "débats")[-1]["Échanges"][0]
        assert isinstance(exchange, dict)
        return exchange

    def test_an_exchange_opens_on_the_passage_it_is_about(
        self, run: SimpleNamespace
    ) -> None:
        """#4431 — an objection is read against the words it answers."""
        exchange = self._last_exchange(run, run.reservoir)
        assert list(exchange) == ["Passage", "Défense", "Objection"]
        assert exchange["Passage"] == QUOTE_RESERVOIR + "."

    def test_an_argument_that_quotes_nothing_is_its_own_passage(
        self, run: SimpleNamespace
    ) -> None:
        run.state.identified_arguments[run.etude] = ARG_ETUDE
        assert self._last_exchange(run, run.etude)["Passage"] == ARG_ETUDE

    def test_a_position_the_speaker_reports_says_so(self, run: SimpleNamespace) -> None:
        run.state.argument_provenance = {run.reservoir: {"move_author": "reported"}}
        passage = self._last_exchange(run, run.reservoir)["Passage"]
        assert passage == f"{QUOTE_RESERVOIR}. (position rapportée)"

    def test_an_argument_the_state_does_not_hold_gives_no_passage(
        self, run: SimpleNamespace
    ) -> None:
        assert list(self._last_exchange(run, "arg_99")) == ["Défense", "Objection"]


class TestVote:
    def test_the_winner_is_shown_by_its_words_with_its_support(
        self, run: SimpleNamespace
    ) -> None:
        decisions = _items(run.state, "vote", "décisions")
        assert len(decisions) == 1
        decision = decisions[0]
        assert decision["Gagnant"] == ARG_RESERVOIR
        # #4482 — the tab names the vote that ran.
        assert decision["Vote"] == "agrégation formelle"
        assert decision["Origine"] == "le vote de la délibération"
        assert decision["Soutien"] == (
            "par une large majorité des scrutins "
            "(7 des 9 scrutins : majorité, Borda, Condorcet, vote unique "
            "transférable, Copeland, Schulze, vote par approbation)"
            ", plus deux protocoles de consensus"
        )
        assert decision["Autres gagnants"] == [ARG_ETUDE]

    def test_the_ids_and_the_party_label_do_not_travel(
        self, run: SimpleNamespace
    ) -> None:
        body = json.dumps(_section(run.state, "vote"), ensure_ascii=False)
        assert run.reservoir not in body
        assert run.etude not in body
        assert STAKEHOLDER_LABEL not in body

    def test_a_model_assessment_writes_no_second_decision(
        self, run: SimpleNamespace
    ) -> None:
        """#4482 — a model's assessment in the payload names no winner: the
        call that produced it is gone, and the record it used to feed
        (a strategy presented as the winner) with it."""
        state_writers._write_governance_to_state(
            {
                "llm_governance_assessment": {
                    "recommended_resolution": "compromise",
                    "recommended_method": "majority",
                }
            },
            run.state,
            {},
        )
        decisions = _items(run.state, "vote", "décisions")
        assert len(decisions) == 1, "the assessment wrote no decision"
        body = json.dumps(decisions, ensure_ascii=False)
        assert "compromise" not in body
        assert "recommandation" not in body


class TestTheThreeActs:
    def test_the_acts_are_shown_as_the_run_wrote_them(
        self, run: SimpleNamespace
    ) -> None:
        section = _section(run.state, "actes")
        assert section["status"] == "written"
        assert [(f["key"], f["label"], f["value"]) for f in section["fields"]] == [
            ("acte_i", "Acte I — cadrage", ACT_I),
            ("acte_ii", "Acte II — récit", ACT_II),
            ("acte_iii", "Acte III — conclusion", ACT_III),
        ]

    def test_an_act_the_run_did_not_write_is_not_replaced(
        self, run: SimpleNamespace
    ) -> None:
        state_writers._write_act2_narrative_to_state(
            {"act2_narrative": "", "status": "refused"}, run.state, {}
        )
        keys = [f["key"] for f in _section(run.state, "actes")["fields"]]
        assert keys == ["acte_i", "acte_iii"]


class TestAMachineryNameInProse:
    """A model's own words may quote the machinery's name of a thing.

    Measured on the panel's ten recorded states (#4350): one document's
    second exchange cited ``arg_46`` in its reply. The page shows what the
    thing says, never the name the machinery gave it — and the absence is
    named when the state holds no words for it.
    """

    def test_a_reply_that_quotes_an_identifier_shows_the_arguments_words(
        self, run: SimpleNamespace
    ) -> None:
        state_writers._write_debate_to_state(
            {
                "llm_debate_assessment": {
                    "key_exchanges": [
                        {
                            "agent_a_point": POINT,
                            "agent_b_rebuttal": (
                                f"Comme {run.reservoir} l'établit, la promesse "
                                "n'est pas étayée."
                            ),
                        }
                    ]
                },
                "winner": "Agent B",
            },
            run.state,
            {"input_data": DOCUMENT},
        )
        reply = _items(run.state, "debat", "débats")[-1]["Échanges"][0]["Objection"]
        assert run.reservoir not in reply
        assert ARG_RESERVOIR in reply

    def test_an_identifier_the_state_does_not_hold_is_a_named_absence(
        self, run: SimpleNamespace
    ) -> None:
        state_writers._write_debate_to_state(
            {
                "llm_debate_assessment": {
                    "key_exchanges": [
                        {
                            "agent_a_point": POINT,
                            "agent_b_rebuttal": "L'argument arg_99 l'établit mal.",
                        }
                    ]
                },
                "winner": "Agent B",
            },
            run.state,
            {"input_data": DOCUMENT},
        )
        reply = _items(run.state, "debat", "débats")[-1]["Échanges"][0]["Objection"]
        assert "arg_99" not in reply
        assert "un argument" in reply

    def test_the_acts_are_read_the_same_way(self, run: SimpleNamespace) -> None:
        state_writers._write_act3_conclusion_to_state(
            {"act3_conclusion": f"La conclusion tient sur {run.travaux}."},
            run.state,
            {},
        )
        body = json.dumps(_section(run.state, "actes"), ensure_ascii=False)
        assert run.travaux not in body
        assert ARG_TRAVAUX in body


class TestWhatThePageReceives:
    """The whole answer, on a run where every section was written."""

    def test_no_value_is_an_internal_identifier(self, run: SimpleNamespace) -> None:
        body = json.dumps(_sections(run.state), ensure_ascii=False)
        found = sorted(set(_IDENTIFIER.findall(body)))
        assert found == []

    def test_no_part_is_null(self, run: SimpleNamespace) -> None:
        sections = _sections(run.state)
        nulls = [
            (section["key"], field["key"], leaf)
            for section in sections
            for field in section["fields"]
            for leaf in _leaves(field["value"])
            if leaf is None
        ]
        assert nulls == []

    def test_no_empty_part_is_sent(self, run: SimpleNamespace) -> None:
        """An empty string, list or object is an absence: it is left out."""

        def _empties(value: Any) -> List[Any]:
            if isinstance(value, dict):
                found = [key for key, inner in value.items() if inner in ("", [], {})]
                for inner in value.values():
                    found.extend(_empties(inner))
                return found
            if isinstance(value, list):
                found = []
                for inner in value:
                    found.extend(_empties(inner))
                return found
            return []

        found = [
            (section["key"], empties)
            for section in _sections(run.state)
            for field in section["fields"]
            for empties in [_empties(field["value"])]
            if empties
        ]
        assert found == []

    def test_every_section_is_written_and_says_so(self, run: SimpleNamespace) -> None:
        sections = _sections(run.state)
        assert [section["key"] for section in sections] == [
            spec.key for spec in SECTION_SPECS
        ]
        assert all(section["status"] == "written" for section in sections)
        assert all(section["fields"] for section in sections)

    def test_no_part_of_an_item_is_a_key_of_the_machinery(
        self, run: SimpleNamespace
    ) -> None:
        """The names a reader writes are renamed for the page, all of them."""
        machine_keys = {
            "argument",
            "attaque",
            "cible",
            "confiance",
            "contre",
            "famille",
            "force",
            "justification",
            "le_reste",
            "note",
            "origine",
            "passage",
            "perd_appui",
            "défense",
            "objection",
            "revendication",
            "soutien",
            "tombe_avec",
            "type",
            "vise",
            "vertus",
            "vainqueur",
            "appréciation",
        }

        def _keys(value: Any) -> Iterator[str]:
            if isinstance(value, dict):
                for key, inner in value.items():
                    yield key
                    yield from _keys(inner)
            elif isinstance(value, list):
                for inner in value:
                    yield from _keys(inner)

        keys = {
            key
            for section in _sections(run.state)
            for field in section["fields"]
            for key in _keys(field["value"])
        }
        assert keys & machine_keys == set()

    def test_the_text_the_run_was_given_does_not_come_back_whole(
        self, run: SimpleNamespace
    ) -> None:
        body = json.dumps(_sections(run.state), ensure_ascii=False)
        assert DOCUMENT not in body


class TestAStateTheRunLeftEmpty:
    def test_an_empty_state_draws_no_part_and_names_nothing_false(
        self,
    ) -> None:
        state = UnifiedAnalysisState(DOCUMENT)
        sections = _sections(state)
        assert all(section["status"] == "empty" for section in sections)
        assert all(section["fields"] == [] for section in sections)

    @pytest.mark.parametrize(
        "stored",
        [None, 3, {"a": 1}, "", "   "],
    )
    def test_a_unit_that_is_not_text_is_not_drawn(self, stored: Any) -> None:
        """A drift in the state's shape is not turned into a passage."""
        state = SimpleNamespace(
            identified_arguments={"arg_1": "Un argument lisible.", "arg_2": stored},
            extracts=[],
        )
        items = _items(state, "extraction", "arguments")
        assert items == [{"Argument": "Un argument lisible."}]
