"""What the writers of Acts II and III receive of the record (#4322).

A quarter of the sentences of Act II spoke of our own instruments, because the
two prompts handed them as evidence and asked for them: the pass/fail checks of
our own synthesis, « consistent » verdicts that separate nothing, the coverage
of our own formulas, the tally of our axes, the deliberation's vote.

Under this setting the two writers receive only what says something about the
document. The rule is one question per result: **does it separate something in
the text** — a passage from another, a flaw from its absence? What does not
stays in the state, in the method passage and in the appendix; the writer does
not receive it.

The filters below return a COPY of the evidence. Everything that runs after the
writer (the retry's checks, the render contract, the appendix, the method
passage) keeps reading the full record.
"""

from __future__ import annotations

import os
from dataclasses import replace
from typing import TYPE_CHECKING, List

from argumentation_analysis.agents.core.reading.coverage_review import (
    COVERAGE_PROCEDE_LEAD,
)
from argumentation_analysis.agents.core.reading.cross_passage import (
    LOCATED_CONTRADICTION_LEAD,
)

from argumentation_analysis.agents.core.reading.first_reading import (
    first_reading_moves,
)

from .conclusion_salience import (
    KIND_PREFERENCE,
    PREFERENCE_CITE,
    PREFERENCE_SUFFIX,
    SalienceItem,
)
from .reading_record import ReadingRecord
from .specialist_roles import ROLE_NON_DISCRIMINANT

if TYPE_CHECKING:  # pragma: no cover — typing only, never a runtime cycle
    from .act2_narrative_plugin import Act2Evidence, ArgEvidence
    from .act3_conclusion_plugin import Act3Evidence

WRITERS_DOCUMENT_ONLY_ENV = "ARGUMENTATION_WRITERS_DOCUMENT_ONLY"

#: The one place where the two acts say what the run did not do is written by
#: the code, after the writer; this line tells the writer so.
SCOPE_IS_SAID_ELSEWHERE = (
    "Le récit parle du document : ce que l'analyse a lu, compté ou laissé de "
    "côté est dit ailleurs, par un passage que tu n'écris pas."
)


def writers_document_only_enabled() -> bool:
    """Off by default; reject unrecognised values rather than silently changing arms."""
    value = os.environ.get(WRITERS_DOCUMENT_ONLY_ENV, "").strip().lower()
    if value in ("", "off"):
        return False
    if value == "on":
        return True
    raise ValueError(f"{WRITERS_DOCUMENT_ONLY_ENV}: expected on or off")


def _argument_for_the_writer(argument: "ArgEvidence") -> "ArgEvidence":
    """The coverage review's own lines leave; a flaw it named stays, unattributed.

    A line « Examen de couverture » tells what a lens of ours answered about a
    passage. A flaw the review retained is a finding about the passage: it is
    handed like any other procédé, without the story of which phase found it.
    """
    if not (argument.coverage_lines or argument.coverage_procedes):
        return argument
    return replace(
        argument,
        coverage_lines=[],
        coverage_procedes=[
            (
                "Procédé : " + line[len(COVERAGE_PROCEDE_LEAD) :]
                if line.startswith(COVERAGE_PROCEDE_LEAD)
                else line
            )
            for line in argument.coverage_procedes
        ],
    )


def act2_without_vote(evidence: "Act2Evidence") -> "Act2Evidence":
    """Keep the deliberation vote in the appendix rather than the writer record."""
    verdict = evidence.governance_verdict
    vote = verdict is not None and verdict.winner_provenance == "vote_aggregate"
    return replace(
        evidence,
        governance_verdict=None if vote else verdict,
        governance_winner_text="" if vote else evidence.governance_winner_text,
        governance_divergent_texts=[] if vote else evidence.governance_divergent_texts,
        dung_arbitration="",
        rival_readings="",
    )


def act2_document_record(evidence: "Act2Evidence") -> "Act2Evidence":
    """The Act II evidence reduced to what says something about the document.

    A detection with neither an argument nor a passage leaves too: nothing in
    the text can be shown for it. It stays counted in the state.
    """
    located = [f for f in evidence.unattached_findings if f.passage]
    return replace(
        evidence,
        unattached_findings=located,
        unattributed_fallacies=len(located),
        first_reading=first_reading_moves(evidence.first_reading),
        movements=[
            replace(
                movement,
                arguments=[_argument_for_the_writer(a) for a in movement.arguments],
            )
            for movement in evidence.movements
        ],
        formal_findings=[f for f in evidence.formal_findings if f.separates],
        lens_coverage=[],
        coverage_review="",
        readings=ReadingRecord(),
        governance_verdict=None,
        governance_winner_text="",
        governance_divergent_texts=[],
        role_assignments=[
            a for a in evidence.role_assignments if a.role != ROLE_NON_DISCRIMINANT
        ],
        cross_passage=(
            evidence.cross_passage
            if LOCATED_CONTRADICTION_LEAD in evidence.cross_passage
            else ""
        ),
        dung_arbitration="",
        rival_readings="",
    )


def _ranked_without_the_vote(ranked: List[SalienceItem]) -> List[SalienceItem]:
    """The ranking without the deliberation's preference.

    The preference has two shapes (``_apply_deliberation_preference``): its own
    item, dropped, and an annotation on an item that already cites the winner,
    taken off with its anchor — the item itself is a finding and stays.
    """
    kept: List[SalienceItem] = []
    for item in ranked:
        if item.kind == KIND_PREFERENCE:
            continue
        if PREFERENCE_CITE in item.cites:
            statement = item.statement
            if statement.endswith(PREFERENCE_SUFFIX):
                statement = statement[: -len(PREFERENCE_SUFFIX)]
            item = replace(
                item,
                statement=statement,
                cites=tuple(c for c in item.cites if c != PREFERENCE_CITE),
            )
        kept.append(item)
    return kept


def act3_without_vote(evidence: "Act3Evidence") -> "Act3Evidence":
    """Remove vote material from the writer's copy, including ranked preferences."""
    salience = evidence.salience
    verdict = evidence.governance_verdict
    vote = verdict is not None and verdict.winner_provenance == "vote_aggregate"
    return replace(
        evidence,
        governance_verdict=None if vote else verdict,
        governance_winner_text="" if vote else evidence.governance_winner_text,
        governance_divergent_texts=[] if vote else evidence.governance_divergent_texts,
        salience=(
            None
            if salience is None
            else replace(salience, ranked=_ranked_without_the_vote(salience.ranked))
        ),
    )


def act3_document_record(evidence: "Act3Evidence") -> "Act3Evidence":
    """The Act III evidence reduced to what says something about the document.

    A structured finding already says whether it speaks of the document
    (``reader_statement``, #4115): ``""`` is a record of our frame and is not
    handed; a text is what the writer receives in place of the full form.
    """
    salience = evidence.salience
    return replace(
        evidence,
        governance_verdict=None,
        governance_winner_text="",
        governance_divergent_texts=[],
        structured_findings=[
            (
                f
                if f.reader_statement is None
                else replace(f, statement=f.reader_statement)
            )
            for f in evidence.structured_findings
            if f.reader_statement != ""
        ],
        absent_dimensions=[],
        first_reading=first_reading_moves(evidence.first_reading),
        readings=ReadingRecord(),
        salience=(
            None
            if salience is None
            else replace(salience, ranked=_ranked_without_the_vote(salience.ranked))
        ),
    )
