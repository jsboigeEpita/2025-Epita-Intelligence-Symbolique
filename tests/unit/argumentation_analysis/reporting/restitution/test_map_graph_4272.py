"""#4272 (step 3) — the builder: from a recorded argument map to the graph.

The link question is not run yet on the nine maps (State of 28/12, row 352):
these tests plant their own maps. The four situations the queue names, one
test each: a support that carries everything, a loop, a claim left without an
answer, an empty map. Seat-free: no model call, no JVM, no corpus.
"""

from __future__ import annotations

from typing import Any, Dict, List

from argumentation_analysis.agents.core.logic.bipolar_insight import (
    detect_multi_dependent_supports,
    detect_support_articulation_points,
    detect_support_cycles,
)
from argumentation_analysis.reporting.restitution.map_graph import (
    ArgumentMapGraph,
    MapLink,
    build_argument_graph,
)


def _record(movements: List[Dict[str, Any]], links: Dict[Any, Any]) -> Dict[str, Any]:
    return {"mouvements": movements, "liens": links}


def test_a_support_that_carries_everything_names_one_source_for_several_targets() -> (
    None
):
    record = _record(
        [{"these": "La thèse."}, {}, {}, {}],
        {"1": {"role": "reason", "targets": ["2", "3", "4"]}},
    )
    graph = build_argument_graph(record)
    assert graph.supports == (("1", "2"), ("1", "3"), ("1", "4"))
    assert graph.kinds == (("1", "reason"),)
    assert [link.kind for link in graph.links] == ["reason", "reason", "reason"]
    # The existing handler reads the graph: the one source is the sole backer.
    assert detect_support_articulation_points(graph.as_supports()) == [
        {"node": "1", "dependents": ["2", "3", "4"]}
    ]
    assert detect_multi_dependent_supports(graph.as_supports()) == [
        {"node": "1", "dependents": ["2", "3", "4"]}
    ]


def test_a_loop_is_kept_as_a_loop() -> None:
    record = _record(
        [{}, {}, {}],
        {
            "1": {"role": "reason", "targets": ["2"]},
            "2": {"role": "reason", "targets": ["3"]},
            "3": {"role": "reason", "targets": ["1"]},
        },
    )
    graph = build_argument_graph(record)
    assert graph.supports == (("1", "2"), ("2", "3"), ("3", "1"))
    assert graph.loops == (("1", "2", "3"),)
    assert detect_support_cycles(graph.as_supports()) == [["1", "2", "3"]]


def test_a_claim_left_without_an_answer_stays_without_one() -> None:
    record = _record(
        [
            {"these": "La thèse.", "repond_a": None},
            {"role": "reponse_adversaire", "repond_a": "  La position\n adverse.  "},
        ],
        {},
    )
    graph = build_argument_graph(record)
    assert graph.answers == (("2", "La position adverse."),)
    assert "1" not in [node for node, _ in graph.answers]
    assert build_argument_graph(_record([{"these": "Seule."}], {})).answers == ()


def test_an_empty_map_gives_an_empty_graph() -> None:
    records: List[Dict[str, Any]] = [
        {},
        {"mouvements": []},
        {"mouvements": [], "liens": {}},
    ]
    for record in records:
        graph = build_argument_graph(record)
        assert graph == ArgumentMapGraph(
            nodes=(), kinds=(), links=(), answers=(), flagged=(), loops=()
        )


def test_a_limitation_is_a_kind_and_limits_what_it_names() -> None:
    record = _record(
        [{}, {}, {}],
        {
            "1": {"role": "limitation", "targets": []},
            "2": {"role": "limitation", "targets": ["3"]},
            "3": {"role": "claim", "targets": []},
        },
    )
    graph = build_argument_graph(record)
    assert graph.kinds == (("1", "limitation"), ("2", "limitation"), ("3", "claim"))
    assert graph.limits == (("2", "3"),)
    assert graph.supports == ()
    assert graph.loops == ()


def test_the_other_kinds_are_kept_and_do_not_support() -> None:
    record = _record(
        [{}, {}, {}, {}],
        {
            "1": {"role": "background", "targets": []},
            "2": {"role": "illustration", "targets": []},
            "3": {"role": "restatement", "targets": []},
            "4": {"role": "call_to_action", "targets": []},
        },
    )
    graph = build_argument_graph(record)
    assert [kind for _, kind in graph.kinds] == [
        "background",
        "illustration",
        "restatement",
        "call_to_action",
    ]
    assert graph.links == () and graph.supports == () and graph.limits == ()


def test_a_fallacy_joined_to_a_movement_flags_it_and_the_caller_can_name_them() -> None:
    record = _record(
        [{}, {"fallacies": [{"id": "f1"}]}, {}],
        {},
    )
    assert build_argument_graph(record).flagged == ("2",)
    assert build_argument_graph(record, flagged=["3", "99"]).flagged == ("3",)


def test_the_answer_may_sit_on_the_movement_and_unknown_targets_are_ignored() -> None:
    record = {
        "mouvements": [
            {"lien": {"role": "reason", "targets": ["2", "99"]}},
            {},
        ]
    }
    graph = build_argument_graph(record)
    assert graph.supports == (("1", "2"),)
    assert graph.links == (MapLink("1", "2", "reason"),)
    # Keys given as numbers name the same nodes.
    numbered = _record([{}, {}], {1: {"role": "reason", "targets": [2]}})
    assert build_argument_graph(numbered).supports == (("1", "2"),)


def test_nodes_take_their_recorded_id_or_their_number_from_one() -> None:
    record = {
        "mouvements": [{"id": "m_a"}, {"id": "m_b"}, {}],
        "liens": {"m_a": {"role": "reason", "targets": ["m_b", "3"]}},
    }
    graph = build_argument_graph(record)
    assert graph.nodes == ("m_a", "m_b", "3")
    assert graph.supports == (("m_a", "m_b"), ("m_a", "3"))
