"""What the writers of Acts II and III receive of the record (#4322).

A quarter of the sentences of Act II spoke of our own instruments, because the
two prompts handed them as evidence and asked for them: the pass/fail checks of
our own synthesis, « consistent » verdicts that separate nothing, the coverage
of our own formulas, the tally of our axes, the deliberation's vote.

The two writers receive only what says something about the document. The rule is
one question per result: **does it separate something in the text** — a passage
from another, a flaw from its absence? What does not stays in the state, in the
method passage and in the appendix; the writer does not receive it.

Measured on ten recorded states, two draws a side (02/01/2027): the share of the
two acts spent on our instruments goes from 28 % to 8 %, the claims of the
document found in them from 37 % to 48 %, and the sentences false of the
document from 15 to 12.

The filters below return a COPY of the evidence. Everything that runs after the
writer (the retry's checks, the render contract, the appendix, the method
passage) keeps reading the full record. A field of the record that no prompt
line reads (the deliberation's vote, the reading bounds, the coverage of our own
lenses) needs no filter: it is not handed.
"""

from __future__ import annotations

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
from .specialist_roles import ROLE_NON_DISCRIMINANT

if TYPE_CHECKING:  # pragma: no cover — typing only, never a runtime cycle
    from .act2_narrative_plugin import Act2Evidence, ArgEvidence
    from .act3_conclusion_plugin import Act3Evidence

#: The one place where the two acts say what the run did not do is written by
#: the code, after the writer; this line tells the writer so.
SCOPE_IS_SAID_ELSEWHERE = (
    "Le récit parle du document : ce que l'analyse a lu, compté ou laissé de "
    "côté est dit ailleurs, par un passage que tu n'écris pas."
)


def _argument_for_the_writer(argument: "ArgEvidence") -> "ArgEvidence":
    """A flaw the coverage review named is handed like any other procédé.

    It is a finding about the passage: the story of which phase found it stays
    out of the line.
    """
    if not argument.coverage_procedes:
        return argument
    return replace(
        argument,
        coverage_procedes=[
            (
                "Procédé : " + line[len(COVERAGE_PROCEDE_LEAD) :]
                if line.startswith(COVERAGE_PROCEDE_LEAD)
                else line
            )
            for line in argument.coverage_procedes
        ],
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
        first_reading=first_reading_moves(evidence.first_reading),
        movements=[
            replace(
                movement,
                arguments=[_argument_for_the_writer(a) for a in movement.arguments],
            )
            for movement in evidence.movements
        ],
        formal_findings=[f for f in evidence.formal_findings if f.separates],
        role_assignments=[
            a for a in evidence.role_assignments if a.role != ROLE_NON_DISCRIMINANT
        ],
        cross_passage=(
            evidence.cross_passage
            if LOCATED_CONTRADICTION_LEAD in evidence.cross_passage
            else ""
        ),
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


def act3_document_record(evidence: "Act3Evidence") -> "Act3Evidence":
    """The Act III evidence reduced to what says something about the document.

    A structured finding already says whether it speaks of the document
    (``reader_statement``, #4115): ``""`` is a record of our frame and is not
    handed; a text is what the writer receives in place of the full form.
    """
    salience = evidence.salience
    return replace(
        evidence,
        structured_findings=[
            (
                f
                if f.reader_statement is None
                else replace(f, statement=f.reader_statement)
            )
            for f in evidence.structured_findings
            if f.reader_statement != ""
        ],
        first_reading=first_reading_moves(evidence.first_reading),
        salience=(
            None
            if salience is None
            else replace(salience, ranked=_ranked_without_the_vote(salience.ranked))
        ),
    )
