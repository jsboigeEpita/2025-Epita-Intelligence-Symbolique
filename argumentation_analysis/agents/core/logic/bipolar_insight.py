"""JVM-free structural insights over the bipolar SUPPORT relation.

The bipolar axis's singular contribution (issue #1645, section A) is the support
relation, which makes two properties computable that no attack-only framework
(Dung) and no LLM fallacy detector can express:

1. support cycles — circular authority: A backs B which backs A, with no anchor
   outside the loop;
2. articulation points — an argument that is the SOLE support of at least one
   other: removing it collapses that argument's support entirely (the "remark
   presented as incidental that structurally carries the weight").

These are pure graph properties of the ``supports`` edge list. They require NO
JVM and NO Tweety reasoner — the framework object ``BipolarHandler`` builds is
not needed. Computing them here keeps the insight available on the
honest-degraded (JVM-absent) path, where the handler never runs (#1670/#1677).

Verified firsthand (#1645 E pass 1): before this module, a planted support
cycle ``prop_alpha <-> prop_beta`` was rendered by ``_bipolar_finding`` as two
innocuous ``appuie`` pairs — byte-for-byte identical to an acyclic control pair.
The cycle was structurally present in the input and invisible in the prose
(anti-théâtre #1019). This module makes it nameable.
"""

from __future__ import annotations

from typing import Dict, List, Mapping, Optional, Sequence, Tuple

# A support edge is a [source, target] pair of opaque argument identifiers.
SupportEdge = Sequence[str]


def _build_adjacency(supports: Sequence[SupportEdge]) -> Dict[str, List[str]]:
    """Build an adjacency list (source -> targets) from [src, tgt] edges.

    Every node mentioned (as source or target) gets a key, so isolated targets
    and cycle-closing nodes are represented. Malformed edges (wrong arity,
    empty identifiers) are dropped — they carry no structural meaning.
    """
    adj: Dict[str, List[str]] = {}
    for edge in supports:
        if len(edge) != 2:
            continue
        src = str(edge[0]).strip()
        tgt = str(edge[1]).strip()
        if not src or not tgt:
            continue
        adj.setdefault(src, []).append(tgt)
        adj.setdefault(tgt, [])
    return adj


def detect_support_cycles(supports: Sequence[SupportEdge]) -> List[List[str]]:
    """Groups of arguments locked in a mutual-support cycle (circular authority).

    A group is a **non-trivial strongly connected component** of the support
    digraph: size >= 2, or a single node with a self-loop. Every node in such a
    component participates in a cycle — it is supported (directly or
    transitively) by something it itself supports, with nothing outside the loop
    grounding it. That is the structural signature of *circular authority*,
    invisible to attack-only frameworks (the argument is unattacked, so Dung
    accepts it) and to LLM fallacy detection (the vocabulary "support cycle"
    is not in the fallacy register).

    Pure graph theory — iterative Tarjan SCC, no recursion, no JVM, no reasoner.
    Returns one sorted node-list per cyclic group; the list of groups is itself
    sorted, so the result is deterministic for a given input.

    Examples:
        >>> detect_support_cycles([["a", "b"], ["b", "a"]])
        [['a', 'b']]
        >>> detect_support_cycles([["a", "b"], ["b", "c"], ["c", "a"]])
        [['a', 'b', 'c']]
        >>> detect_support_cycles([["a", "b"]])
        []
        >>> detect_support_cycles([["a", "a"]])
        [['a']]
    """
    adj = _build_adjacency(supports)

    # Iterative Tarjan strongly-connected-components.
    index_counter = [0]
    stack: List[str] = []
    on_stack: set[str] = set()
    index_of: Dict[str, int] = {}
    lowlink: Dict[str, int] = {}
    result: List[List[str]] = []

    for root in adj:
        if root in index_of:
            continue
        # Iterative DFS over two parallel stacks: work_nodes holds the path of
        # nodes being explored; work_idx holds the next-neighbor index to scan
        # for each. (Parallel stacks keep the types homogeneous for mypy.)
        work_nodes: List[str] = [root]
        work_idx: List[int] = [0]
        while work_nodes:
            v = work_nodes[-1]
            pi = work_idx[-1]
            if pi == 0:
                index_of[v] = index_counter[0]
                lowlink[v] = index_counter[0]
                index_counter[0] += 1
                stack.append(v)
                on_stack.add(v)
            neighbors = adj[v]
            recursed = False
            i = pi
            while i < len(neighbors):
                w = neighbors[i]
                if w not in index_of:
                    work_idx[-1] = i + 1
                    work_nodes.append(w)
                    work_idx.append(0)
                    recursed = True
                    break
                if w in on_stack:
                    lowlink[v] = min(lowlink[v], index_of[w])
                i += 1
            if recursed:
                continue
            # All neighbors scanned: is v an SCC root?
            if lowlink[v] == index_of[v]:
                component: List[str] = []
                while True:
                    w = stack.pop()
                    on_stack.discard(w)
                    component.append(w)
                    if w == v:
                        break
                # Non-trivial SCC: a real cycle. A lone node counts only if it
                # self-supports (v in its own out-neighbors).
                if len(component) >= 2 or (
                    len(component) == 1 and component[0] in adj.get(component[0], [])
                ):
                    result.append(sorted(component))
            work_nodes.pop()
            work_idx.pop()
            if work_nodes:
                parent = work_nodes[-1]
                lowlink[parent] = min(lowlink[parent], lowlink[v])
    result.sort()
    return result


def _build_supporters(supports: Sequence[SupportEdge]) -> Dict[str, List[str]]:
    """Reverse adjacency (target -> its direct supporters) from [src, tgt] edges.

    Every node mentioned gets a key. Malformed edges are dropped (mirrors
    :func:`_build_adjacency`).
    """
    supporters: Dict[str, List[str]] = {}
    for edge in supports:
        if len(edge) != 2:
            continue
        src = str(edge[0]).strip()
        tgt = str(edge[1]).strip()
        if not src or not tgt:
            continue
        supporters.setdefault(tgt, []).append(src)
        supporters.setdefault(src, [])
    return supporters


def detect_support_articulation_points(
    supports: Sequence[SupportEdge],
) -> List[Dict[str, object]]:
    """Arguments that are the SOLE support of at least one other (#1645 B-insight-3).

    A **support articulation point** is an argument whose removal would leave at
    least one other argument with no support at all — it is that argument's only
    backer. This is the digraph analogue of a graph articulation point and the
    structural signature the issue names: *"retirer le seul argument A fait
    tomber le support de plusieurs autres — alors que le texte le présente
    comme une remarque incidente"*. Like the cycle insight it is invisible to
    attack-only frameworks (the unbacked argument is still unattacked, so Dung
    accepts it) and to LLM fallacy detection.

    Pure graph theory over the ``supports`` edges — no JVM, no reasoner, no
    recursion. Deterministic: each articulation node is reported once with its
    sorted dependents, and the list is sorted by node.

    Returns one dict ``{"node": str, "dependents": [str, ...]}`` per
    articulation point, where ``dependents`` are the arguments that lose all
    support if ``node`` is removed. An argument is only an articulation point
    when it backs at least one target that it backs ALONE.

    Examples:
        >>> detect_support_articulation_points([["a", "b"]])
        [{'node': 'a', 'dependents': ['b']}]
        >>> detect_support_articulation_points([["a", "b"], ["c", "b"]])
        []
        >>> detect_support_articulation_points([["a", "b"], ["a", "c"]])
        [{'node': 'a', 'dependents': ['b', 'c']}]
        >>> detect_support_articulation_points([])
        []
    """
    supporters = _build_supporters(supports)
    result: List[Dict[str, object]] = []
    for target, srcs in supporters.items():
        # A target with exactly one direct supporter is solely backed by it.
        # That supporter is an articulation point for this target.
        if len(srcs) == 1:
            sole_backer = srcs[0]
            # Skip self-support: a self-loop is a cycle (detect_support_cycles),
            # not an articulation point — removing it does not "drop" an
            # independent argument.
            if sole_backer == target:
                continue
            _merge_dependent(result, sole_backer, target)
    result.sort(key=lambda d: str(d["node"]))
    return result


def _merge_dependent(
    result: List[Dict[str, object]], node: str, dependent: str
) -> None:
    """Record that ``node`` is the sole backer of ``dependent`` (in place)."""
    for entry in result:
        if entry["node"] == node:
            deps = entry["dependents"]
            assert isinstance(deps, list)
            if dependent not in deps:
                deps.append(dependent)
                deps.sort()
            return
    result.append({"node": node, "dependents": [dependent]})


# A run of fewer words than this does not identify a sentence: two units
# sharing it may still say two things.
_MIN_REPEATED_WORDS = 5


def _dependents_with_their_own_words(
    node: str, dependents: Sequence[str], passages: Mapping[str, str]
) -> List[str]:
    """The dependents that bring words of their own (#3544).

    Extraction records one sentence of the document as two units often enough
    that « 2 arguments rest on this passage » was one argument, counted twice.
    A dependent is dropped when its words and those already counted — the
    node's own, or a shorter dependent's — are one inside the other. A
    dependent longer than the node may quote it and go on: it stays. A unit
    with no recorded words is kept, since nothing shows that it repeats.
    """

    def words(unit: str) -> str:
        found = passages.get(unit, "")
        return found if len(found.split()) >= _MIN_REPEATED_WORDS else ""

    node_words = words(node)
    counted: List[str] = []
    kept: List[str] = []
    for unit in sorted(dependents, key=lambda u: (len(words(u)), u)):
        own = words(unit)
        if own:
            if node_words and own in node_words:
                continue
            if any(other in own or own in other for other in counted):
                continue
            counted.append(own)
        kept.append(unit)
    return sorted(kept)


def detect_multi_dependent_supports(
    supports: Sequence[SupportEdge],
    passages: Optional[Mapping[str, str]] = None,
) -> List[Dict[str, object]]:
    """Passages that at least two other passages rest on (#4060).

    The positive finding the reader can be told: a passage with two or more
    DISTINCT direct dependents in the recorded ``supports`` relation. Unlike
    the sole-support articulation point, a further support found elsewhere
    does not refute it — it says what the recorded edges hold.

    Pure graph theory over the ``supports`` edges: self-edges are excluded (a
    self-loop is a cycle, not a dependent), duplicate edges count once, and
    malformed edges are dropped (mirrors :func:`_build_adjacency`). Entries
    are ``{"node": str, "dependents": [str, ...]}`` with dependents sorted;
    the list is ordered most relied-on first (largest dependent count), then
    by node, so the result is deterministic.

    passages maps a unit id to the words it takes from the document, in
    comparison form. With it, a dependent that only repeats words already
    counted is not counted again (#3544).
    """
    ranked: List[Tuple[int, str, List[str]]] = []
    for node, targets in _build_adjacency(supports).items():
        dependents = sorted({target for target in targets if target != node})
        if passages:
            dependents = _dependents_with_their_own_words(node, dependents, passages)
        if len(dependents) >= 2:
            ranked.append((len(dependents), node, dependents))
    ranked.sort(key=lambda item: (-item[0], item[1]))
    return [{"node": node, "dependents": dependents} for _, node, dependents in ranked]
