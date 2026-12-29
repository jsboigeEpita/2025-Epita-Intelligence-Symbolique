"""Count a thresholded Dung counterfactual from an archive of recorded states.

Run with Python's isolated mode: python -I scripts/panel/weak_attack_counterfactual_4277.py ARCHIVE
Only aggregate results and opaque positions are printed; no archive files are extracted.
In the measured run the model proposed attacks it believed in: recorded weights
were 0.70–0.90, so the 0.5 threshold could remove none. The records do not
independently establish how each weight was proposed.
"""

import argparse
import json
import math
import tarfile
from typing import Any

THRESHOLD = 0.5


def grounded(nodes: set[str], edges: set[tuple[str, str]]) -> set[str]:
    """Compute the least fixed point of Dung's characteristic function."""
    accepted: set[str] = set()
    while True:
        defended = {
            node
            for node in nodes
            if all(
                any((defender, attacker) in edges for defender in accepted)
                for attacker in nodes
                if (attacker, node) in edges
            )
        }
        if defended == accepted:
            return defended
        accepted = defended


def measure(state: Any) -> dict[str, Any]:
    if not isinstance(state, dict) or not isinstance(
        state.get("dung_frameworks"), dict
    ):
        return {"measurable": False, "reason": "missing frameworks"}
    graphs = [
        graph
        for graph in state["dung_frameworks"].values()
        if isinstance(graph, dict) and graph.get("name") == "weighted_grounded"
    ]
    if len(graphs) != 1:
        return {"measurable": False, "reason": "weighted framework absent or ambiguous"}
    graph = graphs[0]
    nodes, edges = graph.get("arguments"), graph.get("attacks")
    sidecar = graph.get("formalism_specific", {})
    if not isinstance(sidecar, dict):
        return {"measurable": False, "reason": "invalid sidecar"}
    weights = sidecar.get("attack_weights", [])
    if (
        not isinstance(nodes, list)
        or not nodes
        or not all(isinstance(node, str) and node for node in nodes)
        or len(set(nodes)) != len(nodes)
        or not isinstance(edges, list)
        or not isinstance(weights, list)
    ):
        return {"measurable": False, "reason": "invalid nodes or edges"}
    try:
        pairs = [
            (edge[0], edge[1])
            for edge in edges
            if isinstance(edge, list) and len(edge) == 2
        ]
        if len(pairs) != len(edges) or not all(
            isinstance(a, str) and isinstance(b, str) for a, b in pairs
        ):
            raise ValueError
        edge_set = set(pairs)
        weight_map = {(w["source"], w["target"]): w["weight"] for w in weights}
        if (
            len(edge_set) != len(edges)
            or len(weight_map) != len(weights)
            or set(weight_map) != edge_set
            or any(a not in nodes or b not in nodes for a, b in edge_set)
            or any(
                isinstance(w, bool)
                or not isinstance(w, (int, float))
                or not math.isfinite(w)
                or not 0 <= w <= 1
                for w in weight_map.values()
            )
        ):
            raise ValueError
    except (TypeError, KeyError, ValueError):
        return {"measurable": False, "reason": "invalid or missing weights"}
    before = grounded(set(nodes), edge_set)
    after = grounded(
        set(nodes), {edge for edge, weight in weight_map.items() if weight >= THRESHOLD}
    )
    return {
        "measurable": True,
        "nodes": len(nodes),
        "attacks": len(edge_set),
        "weak_attacks": sum(w < THRESHOLD for w in weight_map.values()),
        "newly_accepted": len(after - before),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive")
    args = parser.parse_args()
    with tarfile.open(args.archive, "r:*") as archive:
        members = sorted(
            (
                m
                for m in archive
                if m.isfile() and "/states/" in m.name and m.name.endswith(".json")
            ),
            key=lambda m: m.name,
        )
        results = []
        for member in members:
            try:
                stream = archive.extractfile(member)
                if stream is None:
                    raise ValueError("unreadable member")
                results.append(measure(json.load(stream)))
            except (ValueError, UnicodeDecodeError, OSError):
                results.append({"measurable": False, "reason": "unreadable state"})
    measurable = sum(result["measurable"] for result in results)
    unique_members = len({member.name for member in members}) == len(members)
    complete = len(results) == 10 and measurable == 10 and unique_members
    print(
        json.dumps(
            {
                "state_count": len(results),
                "measurable": measurable,
                "complete": complete,
                "newly_accepted": (
                    sum(result.get("newly_accepted", 0) for result in results)
                    if complete
                    else None
                ),
                "states": results,
            },
            indent=2,
        )
    )
    return 0 if complete else 1


if __name__ == "__main__":
    raise SystemExit(main())
