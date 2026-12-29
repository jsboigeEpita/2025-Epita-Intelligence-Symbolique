"""The graph a recorded argument map yields, for the formal lenses (#4272, step 3).

The recorded argument map (#4203) says, movement by movement, what a passage
does, what it wants admitted, and what it answers. The second link question of
#4272 (State of 28/12, row 352) adds, for each statement, which statements
would lose a reason if it were false -- none, one or several -- and the kind of
the statement: reason, claim, background, limitation, illustration,
restatement, call to action.

``build_argument_graph`` is the one pure function of step 3: it reads such a
record and returns the graph the existing formal handlers read -- nodes,
supports (a passage may support several others), limits, the answers to an
adversary, the flagged nodes, and the support loops kept whole as loops. No
model call, no new solver, no line for the report.

The record is the map's own JSON: ``mouvements`` (the readings of the panel,
movements numbered from 1 as the reading prompt numbers them), plus the answer
of the link question keyed by that number::

    {"mouvements": [...],
     "liens": {"3": {"role": "reason", "targets": ["5", "6"]}, ...}}

This is the answer shape the #4272 witness already scores (``role`` and
``targets``). A movement that carries its own ``lien`` mapping is read the same
way. The previous ``sert`` link is deliberately not read: the links of the
recorded maps are not reasons yet (State of 28/12).

A node is flagged when a recorded fallacy is joined to it -- the ``fallacies``
list ``reference_map.join`` writes on the movement -- or when the caller names
it. The unsaid premise is not a link and is not read here.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Iterable, Mapping, Optional

from argumentation_analysis.agents.core.logic.bipolar_insight import (
    detect_support_cycles,
)

#: The kind of a relation: the source is a stated reason for its targets.
REASON_KIND = "reason"
#: The kind of a relation that limits its target rather than grounding it.
LIMIT_KIND = "limitation"


@dataclass(frozen=True)
class MapLink:
    """One relation the record states: ``source`` is a ``kind`` reason for ``target``."""

    source: str
    target: str
    kind: str


@dataclass(frozen=True)
class ArgumentMapGraph:
    """The graph a recorded argument map yields (#4272, step 3).

    ``links`` carries every relation with its kind; ``supports`` and ``limits``
    are views on it. ``kinds`` is the kind the link question gave each source
    statement (a limitation that names no target is a kind and no edge).
    ``answers`` pairs a node with the opposing claim the map records it answers
    (``repond_a``). ``flagged`` is sorted in the map's order. ``loops`` are the
    support cycles as recorded -- a loop stays a loop, it is never broken into
    a tree.
    """

    nodes: tuple[str, ...]
    kinds: tuple[tuple[str, str], ...]
    links: tuple[MapLink, ...]
    answers: tuple[tuple[str, str], ...]
    flagged: tuple[str, ...]
    loops: tuple[tuple[str, ...], ...]

    @property
    def supports(self) -> tuple[tuple[str, str], ...]:
        """The reason edges, source first: what would lose a reason if false."""
        return tuple(
            (link.source, link.target)
            for link in self.links
            if link.kind == REASON_KIND
        )

    @property
    def limits(self) -> tuple[tuple[str, str], ...]:
        """The limitation edges, source first: what limits its target."""
        return tuple(
            (link.source, link.target) for link in self.links if link.kind == LIMIT_KIND
        )

    def as_supports(self) -> list[list[str]]:
        """The support edges in the shape ``bipolar_insight`` reads."""
        return [[source, target] for source, target in self.supports]


def _one_line(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def _node_id(movement: Mapping[str, Any], index: int) -> str:
    """The movement's id, or its number from 1 as the reading prompt numbers it."""
    raw = movement.get("id")
    return str(raw) if raw not in (None, "") else str(index + 1)


def _answer_of(
    node: str, movement: Mapping[str, Any], links: Mapping[str, Any]
) -> Optional[Mapping[str, Any]]:
    """The link question's answer for one node, from the record or the movement."""
    found = links.get(node)
    if isinstance(found, Mapping):
        return found
    local = movement.get("lien")
    return local if isinstance(local, Mapping) else None


def _is_flagged(movement: Mapping[str, Any]) -> bool:
    """A recorded fallacy was joined to this movement, or the record flags it."""
    return bool(movement.get("flagged")) or bool(movement.get("fallacies"))


def build_argument_graph(
    record: Mapping[str, Any],
    *,
    flagged: Optional[Iterable[Any]] = None,
) -> ArgumentMapGraph:
    """The graph a recorded argument map yields (#4272, step 3).

    ``record`` holds the map's ``mouvements`` and the link answer under
    ``liens`` keyed by node id (or each movement's own ``lien``). A target that
    is not one of the map's nodes is ignored, as the handlers ignore an edge to
    an argument they do not hold. A map with no movement yields an empty graph.
    When ``flagged`` is given it is the flagged set (unknown ids ignored);
    otherwise a movement is flagged when a recorded fallacy is joined to it.
    """
    movements = [
        movement
        for movement in (record.get("mouvements") or [])
        if isinstance(movement, Mapping)
    ]
    ids = [_node_id(movement, index) for index, movement in enumerate(movements)]
    known = set(ids)
    raw_links = record.get("liens")
    links_map: Mapping[str, Any] = (
        {str(key): value for key, value in raw_links.items()}
        if isinstance(raw_links, Mapping)
        else {}
    )

    kinds: list[tuple[str, str]] = []
    links: list[MapLink] = []
    answers: list[tuple[str, str]] = []
    for node, movement in zip(ids, movements):
        said = _one_line(movement.get("repond_a"))
        if said:
            answers.append((node, said))
        answer = _answer_of(node, movement, links_map)
        if answer is None:
            continue
        kind = _one_line(answer.get("role"))
        if kind:
            kinds.append((node, kind))
        targets = answer.get("targets")
        if not isinstance(targets, (list, tuple)):
            continue
        for target in targets:
            other = str(target)
            if other in known:
                links.append(MapLink(node, other, kind))

    supports = [
        [link.source, link.target] for link in links if link.kind == REASON_KIND
    ]
    loops = tuple(tuple(group) for group in detect_support_cycles(supports))

    if flagged is not None:
        flagged_ids = tuple(
            dict.fromkeys(str(node) for node in flagged if str(node) in known)
        )
    else:
        flagged_ids = tuple(
            node for node, movement in zip(ids, movements) if _is_flagged(movement)
        )

    return ArgumentMapGraph(
        nodes=tuple(ids),
        kinds=tuple(kinds),
        links=tuple(links),
        answers=tuple(answers),
        flagged=flagged_ids,
        loops=loops,
    )
