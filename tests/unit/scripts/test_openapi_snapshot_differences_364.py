"""#3533 row 364 — the helpers of the exact OpenAPI contract test, and what
"the snapshot is not what the code gives" means.

``tests/integration/api/test_openapi_contract.py`` compares the served schema
with the committed ``api/openapi.snapshot.json``. Its four older tests only
looked for removals: a changed type, a new required field or a renamed schema
passed them, and the description had drifted on 19 points with no test saying
so (#3533, row 364). The exact test it gained compares the two documents in
full, through the helpers of ``scripts/api/regenerate_openapi_snapshot.py``
tested here — the same module that writes the snapshot, so the writer and the
test cannot disagree on what the file should hold.

The real comparison is green on ``main`` today (48 paths, 93 schemas, 0
difference, measured on 29/12 under the seat's fastapi 0.135.2 and under the
gate's 0.141.1). A green test nobody has seen red proves nothing: these tests
plant differences, so that the empty list is known to mean "same file", and
each planted difference known to be named where it is. The file that carries
the real comparison plants one more, on the real documents.

Seat free: no app is built, no JVM, no file written.
"""

from __future__ import annotations

import copy
import importlib
import json
from typing import Any, Dict, List, Tuple

import pytest

regenerate = importlib.import_module("scripts.api.regenerate_openapi_snapshot")


def _planted_documents() -> List[Dict[str, Any]]:
    return [
        {"openapi": "3.1.0", "info": {"title": "A", "version": "1.0.0"}},
        {"paths": {"/a": {"get": {"summary": "one"}}}},
        {"paths": {"/a": {"get": {"summary": "one", "tags": ["x", "y"]}}}},
        {"components": {"schemas": {"A": {"type": "object"}, "Z": {"type": "string"}}}},
        {"a": [1, 2, {"b": [True, None, 1.5]}]},
    ]


def test_the_same_document_twice_gives_no_difference() -> None:
    for document in _planted_documents():
        assert regenerate.snapshot_differences(document, copy.deepcopy(document)) == []
        assert (
            regenerate.snapshot_differences(document, json.loads(json.dumps(document)))
            == []
        )
        regenerate.assert_snapshot_is_current(document, copy.deepcopy(document))


@pytest.mark.parametrize(
    "snapshot, live, expected",
    [
        pytest.param(
            {"a": 1}, {"a": 1, "b": 2}, ["/b: only in the code"], id="key-added"
        ),
        pytest.param(
            {"a": 1, "b": 2}, {"a": 1}, ["/b: only in the snapshot"], id="key-removed"
        ),
        pytest.param(
            {"info": {"version": "1.0.0"}},
            {"info": {"version": "2.0.0"}},
            ["/info/version: '1.0.0' in the snapshot, '2.0.0' in the code"],
            id="text-changed",
        ),
        pytest.param(
            {"maximum": 1},
            {"maximum": 1.0},
            ["/maximum: 1 in the snapshot, 1.0 in the code"],
            id="int-is-not-float",
        ),
        pytest.param(
            {"x": True},
            {"x": 1},
            ["/x: True in the snapshot, 1 in the code"],
            id="bool-is-not-int",
        ),
        pytest.param(
            {"required": ["text"]},
            {"required": ["text", "workflow"]},
            ["/required/1: only in the code"],
            id="list-item-added",
        ),
        pytest.param(
            {"required": ["text", "workflow"]},
            {"required": ["text"]},
            ["/required/1: only in the snapshot"],
            id="list-item-removed",
        ),
        pytest.param(
            {"tags": ["a", "b"]},
            {"tags": ["a", "c"]},
            ["/tags/1: 'b' in the snapshot, 'c' in the code"],
            id="list-item-changed",
        ),
        pytest.param(
            {"a": 1, "b": 2},
            {"b": 2, "a": 1},
            [
                "/a: place 1 in the snapshot, 2 in the code",
                "/b: place 2 in the snapshot, 1 in the code",
            ],
            id="keys-reordered",
        ),
        pytest.param(
            {"a/b~c": 1},
            {"a/b~c": 2},
            ["/a~1b~0c: 1 in the snapshot, 2 in the code"],
            id="pointer-escaped",
        ),
        pytest.param(
            {
                "paths": {
                    "/api/v1/items/{item_id}/state": {
                        "post": {
                            "requestBody": {
                                "content": {
                                    "application/json": {
                                        "schema": {"required": ["text"]}
                                    }
                                }
                            }
                        }
                    }
                }
            },
            {
                "paths": {
                    "/api/v1/items/{item_id}/state": {
                        "post": {
                            "requestBody": {
                                "content": {
                                    "application/json": {
                                        "schema": {"required": ["text", "workflow"]}
                                    }
                                }
                            }
                        }
                    }
                }
            },
            [
                "/paths/~1api~1v1~1items~1{item_id}~1state/post/requestBody/content/"
                "application~1json/schema/required/1: only in the code"
            ],
            id="the-line-the-gate-will-print",
        ),
        pytest.param(
            {"a": {"b": 1}},
            {"a": [1]},
            ["/a: {'b': 1} in the snapshot, [1] in the code"],
            id="object-became-list",
        ),
        pytest.param(
            1,
            2,
            ["the whole document: 1 in the snapshot, 2 in the code"],
            id="root-scalar",
        ),
        pytest.param(
            {"paths": {"/a": {"get": {}}}},
            {"paths": {"/a": {"get": {}}}, "webhooks": {}},
            ["/webhooks: only in the code"],
            id="top-level-key-added",
        ),
    ],
)
def test_a_planted_difference_is_named_where_it_is(
    snapshot: Any, live: Any, expected: List[str]
) -> None:
    assert regenerate.snapshot_differences(snapshot, live) == expected


def _equivalence_cases() -> List[Tuple[Any, Any]]:
    base = {
        "paths": {"/a": {"get": {}, "post": {}}},
        "n": 1,
        "f": 1.0,
        "b": True,
        "s": "x",
    }
    return [
        (base, copy.deepcopy(base)),
        (base, json.loads(json.dumps(base))),
        ({"a": 1, "b": 2}, {"b": 2, "a": 1}),
        ({"n": 1}, {"n": 1.0}),
        ({"b": True}, {"b": 1}),
        ({"s": "1"}, {"s": 1}),
        ({"s": None}, {"s": ""}),
        ({"x": []}, {"x": {}}),
        ({"x": -0.0}, {"x": 0.0}),
        ({"x": 1.5}, {"x": 1.50}),
        ({"x": 100}, {"x": 100.0}),
        ({"x": [1, 2]}, {"x": [2, 1]}),
        ({"x": [1, 2]}, {"x": [1]}),
        ({"x": {"a": 1, "b": 2}}, {"x": {"a": 1, "b": 2, "c": 3}}),
        ({"x": "é"}, {"x": "e"}),
        ({"x": "a" * 90 + "1"}, {"x": "a" * 90 + "2"}),
        ({}, {"paths": {}}),
    ]


def test_no_difference_means_the_same_printed_file() -> None:
    """The property the contract test relies on: empty list <=> same file.

    ``json.dumps`` with the defaults is how the snapshot file is written, so
    the right-hand side reads "a regeneration would not change the file".
    """
    for snapshot, live in _equivalence_cases():
        differences = regenerate.snapshot_differences(snapshot, live)
        same_file = json.dumps(snapshot) == json.dumps(live)
        assert (differences == []) == same_file, (
            snapshot,
            live,
            differences,
            same_file,
        )


def test_the_equivalence_cases_reach_both_outcomes() -> None:
    """Non-vacuity of the test above: it must not be all one side."""
    outcomes = {
        json.dumps(snapshot) == json.dumps(live)
        for snapshot, live in _equivalence_cases()
    }
    assert outcomes == {True, False}


def test_the_failure_names_the_command_and_the_places() -> None:
    snapshot = {"paths": {"/a": {"get": {"summary": "one"}}}}
    live = {"paths": {"/a": {"get": {"summary": "two"}}, "/b": {}}}

    with pytest.raises(AssertionError) as caught:
        regenerate.assert_snapshot_is_current(snapshot, live)

    message = str(caught.value)
    assert "(2 difference(s))" in message
    assert regenerate.REGENERATE_COMMAND in message
    assert (
        regenerate.REGENERATE_COMMAND
        == "python scripts/api/regenerate_openapi_snapshot.py"
    )
    assert regenerate.SNAPSHOT_RELATIVE_PATH == "api/openapi.snapshot.json"
    assert (
        "  /paths/~1a/get/summary: 'one' in the snapshot, 'two' in the code" in message
    )
    assert "  /paths/~1b: only in the code" in message
    assert "Repair the " in message


def test_a_long_drift_is_cut_and_counted() -> None:
    differences = regenerate.snapshot_differences(
        {"paths": {}}, {"paths": {f"/p{i}": {} for i in range(100)}}
    )
    assert len(differences) == 100

    message = regenerate.stale_snapshot_message(differences)

    assert "(100 difference(s))" in message
    assert message.count("only in the code") == regenerate.MAX_PRINTED_DIFFERENCES
    assert "... 60 more" in message
    assert "/p99" not in message


def test_a_long_value_is_cut_in_its_line() -> None:
    differences = regenerate.snapshot_differences(
        {"description": "a" * 300}, {"description": "b" * 300}
    )

    assert len(differences) == 1
    assert differences[0].endswith("... in the code")
    assert "a" * 300 not in differences[0] and "b" * 300 not in differences[0]
    # 80 characters a side (``_MAX_INLINE``), and the words that frame them.
    assert len(differences[0]) < 2 * 80 + 50


def test_normalise_sorts_paths_and_schemas_without_touching_its_argument() -> None:
    spec: Dict[str, Any] = {
        "openapi": "3.1.0",
        "paths": {"/b": {}, "/a": {}},
        "components": {
            "schemas": {"Z": {}, "A": {}},
            "securitySchemes": {"z": {}, "a": {}},
        },
    }

    out = regenerate.normalise(spec)

    assert list(out["paths"]) == ["/a", "/b"]
    assert list(out["components"]["schemas"]) == ["A", "Z"]
    assert list(out["components"]["securitySchemes"]) == ["z", "a"]
    assert out["openapi"] == "3.1.0"
    assert list(spec["paths"]) == ["/b", "/a"], "the argument was modified"
    assert list(spec["components"]["schemas"]) == [
        "Z",
        "A",
    ], "the argument was modified"


def test_normalise_tolerates_a_spec_without_components() -> None:
    assert list(regenerate.normalise({"paths": {"/b": {}, "/a": {}}})["paths"]) == [
        "/a",
        "/b",
    ]
    assert regenerate.normalise({"info": {}}) == {"info": {}}
    assert regenerate.normalise({"components": {"securitySchemes": {}}}) == {
        "components": {"securitySchemes": {}}
    }
