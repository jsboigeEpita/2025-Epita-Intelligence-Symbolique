"""What the writers of Acts II and III receive of the record (#4322).

Synthetic text only. No model call, no network, no JVM.
"""

from __future__ import annotations

import copy
from types import SimpleNamespace

import pytest

from argumentation_analysis.agents.core.context import (
    ABSENCE_IN_THE_TEXT_RULE,
    ABSENCE_SCOPE_RULE,
)
from argumentation_analysis.agents.core.reading.coverage_review import (
    COVERAGE_PROCEDE_LEAD,
)
from argumentation_analysis.agents.core.reading.cross_passage import (
    LOCATED_CONTRADICTION_LEAD,
)
from argumentation_analysis.agents.core.reading.first_reading import (
    first_reading_moves,
    first_reading_note,
)
from argumentation_analysis.reporting.restitution.act2_narrative_plugin import (
    Act2Evidence,
    ArgEvidence,
    FallacyEvidence,
    FormalFinding,
    GovernanceVerdict,
    MovementEvidence,
    UnattachedFinding,
    build_act2_prompt,
    build_act2_retry_prompt,
)
from argumentation_analysis.reporting.restitution.act3_conclusion_plugin import (
    Act3Evidence,
    StructuredArgFinding,
    build_act3_prompt,
)
from argumentation_analysis.reporting.restitution.conclusion_salience import (
    KIND_PREFERENCE,
    PREFERENCE_CITE,
    PREFERENCE_SUFFIX,
    ConclusionSalience,
    SalienceItem,
    SurplusAssessment,
)
from argumentation_analysis.reporting.restitution.global_projection import (
    GlobalFinding,
)
from argumentation_analysis.reporting.restitution.movement_render_contract import (
    MOVEMENT_BEAT_RULE,
    MOVEMENT_COUNT_RULE,
    apply_render_contract,
)
from argumentation_analysis.reporting.restitution.native_dung import arbitration_note
from argumentation_analysis.reporting.restitution.specialist_roles import (
    ROLE_CORROBORANT,
    ROLE_NON_DISCRIMINANT,
    RoleAssignment,
)
from argumentation_analysis.reporting.restitution.writer_record import (
    SCOPE_IS_SAID_ELSEWHERE,
    WRITERS_DOCUMENT_ONLY_ENV,
    act2_document_record,
    act3_document_record,
    writers_document_only_enabled,
)

AGREEMENT = GlobalFinding(
    "convergence", "Deux méthodes affaiblissent arg_1", ("arg_1", "sophisme")
)
CONSISTENT = FormalFinding(
    "fol", "consistantes (solveur témoin)", "3 théories", tested="p, q"
)
REJECTED = FormalFinding("dung", "un argument rejeté", "graphe témoin", separates=True)


def _act2() -> Act2Evidence:
    return Act2Evidence(
        movements=[
            MovementEvidence(
                "m1",
                "Influence",
                [
                    ArgEvidence(
                        "arg_1",
                        "La dette doublera sans réforme.",
                        fallacies=[
                            FallacyEvidence(
                                "f1", "Influence", "Appel à la peur", "menace", "arg_1"
                            )
                        ],
                        coverage_lines=["Examen de couverture : ligne témoin."],
                        coverage_procedes=[
                            f"{COVERAGE_PROCEDE_LEAD}« Faux dilemme » témoin."
                        ],
                    )
                ],
            ),
            MovementEvidence(
                "m2",
                "soutiens",
                [ArgEvidence("arg_2", "Le budget est voté.", per_argument_retained=0)],
            ),
            MovementEvidence(
                "m3", "non examinés", [ArgEvidence("arg_3", "Le port reste ouvert.")]
            ),
        ],
        formal_findings=[CONSISTENT, REJECTED],
        lens_coverage=[CONSISTENT],
        global_findings=[AGREEMENT],
        role_assignments=[
            RoleAssignment(ROLE_NON_DISCRIMINANT, "rien distingué témoin", ("fol",)),
            RoleAssignment(ROLE_CORROBORANT, "appui témoin", ("arg_1",)),
        ],
        governance_verdict=GovernanceVerdict(
            "copeland", "arg_2", winner_provenance="vote_aggregate"
        ),
        governance_winner_text="Le budget est voté.",
        coverage_review="[COUVERTURE TÉMOIN] un passage nommé.",
        dung_arbitration="ARBITRAGE DUNG témoin",
        rival_readings="LECTURES RIVALES témoin",
        unattributed_fallacies=2,
        unattached_findings=[
            UnattachedFinding("f8", "Influence", "Flatterie", "", passage="cher ami"),
            UnattachedFinding("f9", "Influence", "Bromure", ""),
        ],
        args_total=3,
        passage_groups=[["arg_1"], ["arg_2"], ["arg_3"]],
        fallacy_sample_recorded=True,
        fallacy_sample_size=2,
    )


def _act3() -> Act3Evidence:
    return Act3Evidence(
        args_total=3,
        claim_excerpts=[("arg_1", "La dette doublera sans réforme.")],
        claim_excerpts_total=1,
        governance_verdict=GovernanceVerdict(
            "copeland", "arg_2", winner_provenance="vote_aggregate"
        ),
        governance_winner_text="Le budget est voté.",
        global_findings=[AGREEMENT],
        structured_findings=[
            StructuredArgFinding("aspic", "ASPIC+", "ligne de règle 10, témoin", ""),
            StructuredArgFinding(
                "bipolar",
                "BIPOLAIRE",
                "forme longue témoin",
                "Un passage en appuie un autre.",
            ),
        ],
        salience=ConclusionSalience(
            ranked=[
                SalienceItem(
                    1,
                    "vulnerabilite",
                    "Point décisif." + PREFERENCE_SUFFIX,
                    ("arg_1", PREFERENCE_CITE),
                ),
                SalienceItem(2, KIND_PREFERENCE, "Vote témoin.", ("arg_2",)),
            ],
            surplus=SurplusAssessment([], ["inventaire témoin"]),
        ),
    )


OUR_INSTRUMENTS = (
    "solveur témoin",
    "rien distingué témoin",
    "COUVERTURE TÉMOIN",
    "Examen de couverture",
    "revue de couverture",
    "JAMAIS soumises",
    "verdict enregistré",
    "ARBITRAGE DUNG",
    "Bromure",
    "GOUVERNANCE",
    "copeland",
)


def test_unset_and_off_are_the_same_prompts(monkeypatch):
    monkeypatch.delenv(WRITERS_DOCUMENT_ONLY_ENV, raising=False)
    unset = build_act2_prompt(_act2()), build_act3_prompt(_act3())
    monkeypatch.setenv(WRITERS_DOCUMENT_ONLY_ENV, "off")
    assert (build_act2_prompt(_act2()), build_act3_prompt(_act3())) == unset
    for value in OUR_INSTRUMENTS:
        if value not in (
            "ARBITRAGE DUNG",
            "Bromure",
            "revue de couverture",
            "GOUVERNANCE",
            "copeland",
        ):
            assert value in unset[0], value
    assert "ARBITRAGE DUNG" not in unset[0]
    assert "GOUVERNANCE" not in unset[0]
    assert MOVEMENT_COUNT_RULE in unset[0]
    assert all(ABSENCE_SCOPE_RULE in prompt for prompt in unset)
    for value in ("ligne de règle 10", "SURPLUS MULTI-AGENTS"):
        assert value in unset[1], value
    assert "Vote témoin." not in unset[1]


def test_act2_writer_receives_the_document_only(monkeypatch):
    monkeypatch.setenv(WRITERS_DOCUMENT_ONLY_ENV, "on")
    evidence = _act2()
    before = copy.deepcopy(evidence)
    prompt = build_act2_prompt(evidence)
    for value in OUR_INSTRUMENTS:
        assert value not in prompt, value
    for value in (
        "La dette doublera sans réforme.",
        "Appel à la peur",
        "Procédé : « Faux dilemme » témoin.",
        "Le budget est voté.",
        "Le port reste ouvert.",
        "un argument rejeté",
        "Deux méthodes affaiblissent",
        "appui témoin",
        "« cher ami »",
        MOVEMENT_BEAT_RULE,
        SCOPE_IS_SAID_ELSEWHERE,
        ABSENCE_IN_THE_TEXT_RULE,
    ):
        assert value in prompt, value
    assert ABSENCE_SCOPE_RULE not in prompt
    # Everything that runs after the writer keeps reading the full record.
    assert evidence == before
    # The bounded rewrite asks the same writer: it receives the same record.
    retry = build_act2_retry_prompt(evidence, [], [])
    assert not [value for value in OUR_INSTRUMENTS if value in retry]


def test_act3_writer_receives_the_document_only(monkeypatch):
    monkeypatch.setenv(WRITERS_DOCUMENT_ONLY_ENV, "on")
    evidence = _act3()
    before = copy.deepcopy(evidence)
    prompt = build_act3_prompt(evidence)
    for value in (
        "ligne de règle 10",
        "forme longue témoin",
        "Vote témoin.",
        PREFERENCE_SUFFIX,
        "vote",
        "SURPLUS",
        "DIMENSIONS NON ÉVALUÉES",
        "VERDICT GATED",
        "SOLVEUR",
        ABSENCE_SCOPE_RULE,
    ):
        assert value not in prompt, value
    for value in (
        "La dette doublera sans réforme.",
        "Un passage en appuie un autre.",
        "Point décisif.",
        "Deux méthodes affaiblissent",
        SCOPE_IS_SAID_ELSEWHERE,
        ABSENCE_IN_THE_TEXT_RULE,
    ):
        assert value in prompt, value
    assert evidence == before


def test_a_heading_goes_with_its_last_line(monkeypatch):
    """An empty section asks for a sentence about our instruments."""
    monkeypatch.setenv(WRITERS_DOCUMENT_ONLY_ENV, "on")
    act2, act3 = _act2(), _act3()
    act2.formal_findings, act2.global_findings = [CONSISTENT], []
    act2.role_assignments = act2.role_assignments[:1]
    act3.structured_findings, act3.global_findings = act3.structured_findings[:1], []
    act3.salience = ConclusionSalience(
        ranked=act3.salience.ranked[1:], surplus=act3.salience.surplus
    )
    prompt = build_act2_prompt(act2)
    for heading in ("TENUE FORMELLE", "RÔLES", "CONVERGENCES", "OBJECTIONS ET RÉPL"):
        assert heading not in prompt, heading
    prompt = build_act3_prompt(act3)
    for heading in ("CADRES STRUCTURÉS", "CONVERGENCES", "HIÉRARCHIE", "OBJECTIONS ET"):
        assert heading not in prompt, heading
    assert "des passages ci-dessus, puis dis franchement" in prompt


def test_cross_passage_block_stays_only_when_it_locates_a_pair():
    named = Act2Evidence(cross_passage="Le solveur n'a rien rendu.")
    located = Act2Evidence(cross_passage=f"{LOCATED_CONTRADICTION_LEAD}à 9 …")
    assert act2_document_record(named).cross_passage == ""
    assert act2_document_record(located).cross_passage == located.cross_passage


def test_an_item_keeps_its_finding_and_loses_the_vote():
    ranked = act3_document_record(_act3()).salience.ranked
    assert [(i.statement, i.cites) for i in ranked] == [("Point décisif.", ("arg_1",))]


def test_no_count_is_printed_in_the_act_and_the_motif_keeps_it():
    evidence = _act2()
    narrative = "La dette doublera sans réforme : l'appel à la peur domine."
    kept, motif = apply_render_contract(
        narrative, evidence, SimpleNamespace(), counts_in_the_act=False
    )
    assert kept == narrative
    printed, _ = apply_render_contract(narrative, evidence, SimpleNamespace())
    assert printed != narrative
    assert "mouvement" in motif


def _reading(**record):
    moves = [
        {
            "slot": "thesis" if i == 0 else "",
            "kind": "claim",
            "reading": f"Geste {i}.",
            "quote": f"mots {i}",
            "offset": 10 * i,
            "anchor": "verbatim",
        }
        for i in range(record.pop("n_moves", 2))
    ]
    return SimpleNamespace(
        defining_moves={
            "status": "ok",
            "read_scope": {"whole_document": True, "text_length": 1000},
            "moves": moves,
            **record,
        }
    )


@pytest.mark.parametrize("n_moves", (2, 40))
def test_first_reading_keeps_its_moves_and_loses_its_counts(n_moves):
    state = _reading(
        n_moves=n_moves,
        dropped_quotes=2,
        malformed_moves=1,
        dropped_slots=[{"slot": "mechanism", "reason": "x"}],
    )
    note = first_reading_note(state)
    for count in ("Portée : ", "écarté(s)", "illisible(s)", "aucun geste retenu"):
        assert count in note, count
    moves = first_reading_moves(note)
    assert "Geste 0." in moves and "« mots 1 »" in moves
    for count in (
        "Portée",
        "écarté(s)",
        "illisible(s)",
        "aucun geste retenu",
        "gestes nommés",
        "lentille",
        "instrument",
    ):
        assert count not in moves, count
    assert moves.count("\n  - ") == note.count("\n  - ") - 1


def test_a_bounded_reading_keeps_its_window():
    state = _reading(read_scope={"window": 500, "offset": 0, "text_length": 1000})
    assert "Portée : fenêtre lue" in first_reading_moves(first_reading_note(state))


def test_a_reading_without_moves_says_nothing_of_the_document():
    assert first_reading_moves(first_reading_note(_reading(moves=[]))) == ""
    assert first_reading_moves("") == ""


def _arbitrated(surviving, eliminated, attacks):
    return SimpleNamespace(
        identified_arguments={"arg_1": "Le port reste ouvert."},
        dung_frameworks={
            "d": {
                "name": "dung_arbitration",
                "attacks": attacks,
                "extensions": {
                    "enabled": True,
                    "candidates_provenance": [
                        {"id": c, "target_argument": "arg_1", "fallacy_type": name}
                        for c, name in (("a", "Bromure"), ("b", "Flatterie"))
                    ],
                    "surviving_ids": surviving,
                    "eliminated_ids": eliminated,
                },
            }
        },
    )


def test_a_contest_reaches_the_writer_when_one_reading_wins():
    won = _arbitrated(["a"], {"b": "x"}, [["a", "b"], ["b", "a"], ["a", "z"]])
    note = arbitration_note(won, decided_only=True)
    # Told once, and a name the taxonomy knows comes with its definition (#4309).
    assert note.count("» résiste à « ") == 1
    assert "(Bromure) »" in note and "(Flatterie) »" in note
    assert "1 concours sans unité commune établie" in arbitration_note(won)
    assert "sans unité commune établie" not in note
    neither = _arbitrated([], {"a": "x", "b": "x"}, [["a", "b"]])
    assert "écarte" in arbitration_note(neither)
    assert arbitration_note(neither, decided_only=True) == ""
    assert arbitration_note(_arbitrated(["a", "b"], {}, []), decided_only=True) == ""


def test_the_setting_rejects_a_misspelling(monkeypatch):
    monkeypatch.setenv(WRITERS_DOCUMENT_ONLY_ENV, " ON ")
    assert writers_document_only_enabled()
    monkeypatch.setenv(WRITERS_DOCUMENT_ONLY_ENV, "onn")
    with pytest.raises(ValueError):
        build_act2_prompt(_act2())
