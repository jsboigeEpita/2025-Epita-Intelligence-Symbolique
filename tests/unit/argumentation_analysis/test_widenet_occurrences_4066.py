"""Free witnesses for per-occurrence wide-net branches (#4066).

The paired probe's own bounds are tested here too: no test in this file may
construct an authentic service or reach a model.
"""

import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import create_autospec

import pytest
from semantic_kernel.contents import FunctionCallContent
from semantic_kernel.kernel import Kernel

from argumentation_analysis.core.reading_window import descent_selection, locate_quote
from argumentation_analysis.core.shared_state import UnifiedAnalysisState
from argumentation_analysis.orchestration.invoke_callables import _merge_fallacy_results
from argumentation_analysis.orchestration.state_writers import (
    _write_hierarchical_fallacy_to_state,
)
from argumentation_analysis.orchestration.unified_pipeline import (
    _resolve_widenet_occurrences,
)
from argumentation_analysis.plugins.fallacy_workflow_plugin import (
    FallacyWorkflowPlugin,
)
from argumentation_analysis.plugins.widenet_occurrences import (
    occurrences_for_pool,
    parse_widenet_occurrences_value,
)

_LEAF = "11"
_NAME = "Attaque témoin"
_SECOND_NAME = "Autre témoin"
_FILLER = "la procédure suit son cours, avec plusieurs étapes; le dossier avance. "
_QUOTE_A = "Première clause distincte du témoin, avec une attaque contre la personne."
_QUOTE_B = "Seconde clause distincte du témoin, avec une autre attaque de la personne."
_TAXONOMY = [
    {
        "PK": _LEAF,
        "path": "1.1",
        "depth": "2",
        "text_fr": _NAME,
        "text_en": _NAME,
        "desc_fr": "Attaque la personne",
        "desc_en": "Attacks the person",
        "example_fr": "",
        "example_en": "",
        "nom_vulgarisé": _NAME,
    }
]
_SECOND = dict(
    _TAXONOMY[0],
    PK="12",
    path="1.2",
    text_fr=_SECOND_NAME,
    text_en=_SECOND_NAME,
    nom_vulgarisé=_SECOND_NAME,
)


def _text() -> str:
    start = 1000
    text = (_FILLER * 60)[:start] + _QUOTE_A
    text += (_FILLER * 60)[: 2600 - len(text)]
    return text + _QUOTE_B + (_FILLER * 10)


class _ScriptedService:
    """A scripted stand-in: the wide net answers with fixed (name, quote) pairs
    that occur in the chunk, the descent with a fixed plan of tool calls."""

    service_id = "occurrence-witness"

    def __init__(self, replies, confirm=True, named=None):
        self.replies = replies
        self.confirm = confirm
        self.descent_prompts = []
        self.plan = []
        # (taxonomy name, quote) pairs for a wide net that names two nodes.
        self.named = named

    async def get_chat_message_content(self, chat_history=None, **kwargs):
        prompt = str(chat_history.messages[-1].content)
        named = self.named or [(_NAME, quote) for quote in self.replies]
        return json.dumps(
            [
                {
                    "fallacy_name": name,
                    "root_category": name,
                    "confidence": 0.9,
                    "quote": quote,
                }
                for name, quote in named
                if quote in prompt
            ]
        )

    async def get_chat_message_contents(self, chat_history=None, **kwargs):
        self.descent_prompts.append(str(chat_history.messages[-1].content))
        call = None
        if self.plan:
            spec = self.plan.pop(0)
            call = (
                {
                    "name": "confirm_fallacy",
                    "arguments": {
                        key: value for key, value in spec.items() if key != "name"
                    },
                }
                if spec
                else None
            )
        elif self.confirm:
            prompt = self.descent_prompts[-1]
            quote = _QUOTE_A if _QUOTE_A in prompt else _QUOTE_B
            call = {
                "name": "confirm_fallacy",
                "arguments": {
                    "node_pk": _LEAF,
                    "matches": True,
                    "justification": quote,
                    "confidence": 0.9,
                },
            }
        if call is None:
            return []
        return [
            SimpleNamespace(
                items=[
                    FunctionCallContent(
                        name=call["name"], arguments=json.dumps(call["arguments"])
                    )
                ]
            )
        ]


class _RecordingState:
    def __init__(self):
        self.reading_window_status = {}

    def record_reading_window(self, site, selection, extra=None):
        entry = {
            "status": getattr(selection, "status", str(selection)),
            "offset": getattr(selection, "offset", 0),
            "window": getattr(selection, "window", 0),
        }
        entry.update(extra or {})
        self.reading_window_status[site] = entry


def _plugin(service, arm="per_quote", state=None, taxonomy=None):
    plugin = FallacyWorkflowPlugin(
        master_kernel=create_autospec(Kernel, instance=True),
        llm_service=service,
        taxonomy_data=_TAXONOMY if taxonomy is None else taxonomy,
        reading_state=state,
        widenet_occurrences=arm,
    )
    plugin.descent_sequential = True
    return plugin


async def _run(arm="per_quote", replies=None, service=None, state=None):
    service = service or _ScriptedService(replies or [_QUOTE_A, _QUOTE_B])
    plugin = _plugin(service, arm, state)
    payload = json.loads(await plugin.run_guided_analysis(_text()))
    assert "error" not in payload, payload
    return payload, service, plugin


async def test_per_quote_gives_two_windows_two_leaves_and_two_state_entries():
    payload, service, _ = await _run()
    assert payload["branches_explored"] == 2
    assert len(payload["fallacies"]) == 2
    assert {f["taxonomy_pk"] for f in payload["fallacies"]} == {_LEAF}
    offsets = {o["window_offset"] for o in payload["branch_outcomes"]}
    assert len(offsets) == 2
    assert any(_QUOTE_A in p for p in service.descent_prompts)
    assert any(_QUOTE_B in p for p in service.descent_prompts)
    state = UnifiedAnalysisState(_text())
    _write_hierarchical_fallacy_to_state(payload, state, {})
    assert len(state.identified_fallacies) == 2
    assert len({entry["type"] for entry in state.identified_fallacies.values()}) == 1


async def test_unlocated_quotes_share_only_their_normalised_identity():
    from argumentation_analysis.plugins.widenet_occurrences import WideNetOccurrence

    missing_a = WideNetOccurrence(_LEAF, "quote absent from the text, first wording")
    missing_b = WideNetOccurrence(_LEAF, "quote absent from the text, second wording")
    folded = WideNetOccurrence(_LEAF, missing_a.quote.upper())
    assert len({missing_a.key, missing_b.key}) == 2
    assert folded.key == missing_a.key
    assert folded.key != missing_b.key
    raw = {
        _LEAF: [{"quote": missing_a.quote}, {"quote": missing_b.quote}],
    }
    assert len(occurrences_for_pool(_text(), [_LEAF], {}, raw)) == 2
    raw[_LEAF].append({"quote": missing_a.quote.upper()})
    assert len(occurrences_for_pool(_text(), [_LEAF], {}, raw)) == 2


async def test_first_occurrences_precede_all_further_occurrences():
    # The other PK is unmapped on purpose: occurrence order is independent of
    # taxonomy mapping, whose spelling variants are a separate contract.
    other = "99"
    a, b = locate_quote(_text(), _QUOTE_A), locate_quote(_text(), _QUOTE_B)
    raw = {
        _LEAF: [
            {"quote": _QUOTE_A, "located_start": a, "located_end": a + len(_QUOTE_A)},
            {"quote": _QUOTE_B, "located_start": b, "located_end": b + len(_QUOTE_B)},
        ],
        other: [
            {"quote": _QUOTE_A, "located_start": a, "located_end": a + len(_QUOTE_A)},
            {"quote": _QUOTE_B, "located_start": b, "located_end": b + len(_QUOTE_B)},
        ],
    }
    pool = occurrences_for_pool(_text(), [_LEAF, other], {}, raw)
    assert [(o.pk, o.start) for o in pool] == [
        (_LEAF, a),
        (other, a),
        (_LEAF, b),
        (other, b),
    ]


async def test_off_keeps_one_branch_and_one_leaf():
    payload, service, _ = await _run("off")
    assert payload["branches_explored"] == 1
    assert len(payload["fallacies"]) == 1
    assert len({o["window_offset"] for o in payload["branch_outcomes"]}) == 1


def test_supersession_is_scoped_to_the_same_occurrence():
    tracker = FallacyWorkflowPlugin._BranchSupersessionTracker(
        SimpleNamespace(
            get_node=lambda pk: {
                "1": {"path": "1", "depth": 1},
                _LEAF: {"path": "1.1", "depth": 2},
            }[pk]
        ),
        per_occurrence=True,
    )
    tracker.register(_LEAF, 2, 0.9, "11@100:140")
    assert tracker.check_superseded("1", 1, "11@500:540") is None
    assert tracker.check_superseded("1", 1, "11@120:160") == _LEAF


async def test_branch_supersession_only_cuts_the_same_occurrence():
    """A leaf confirmed at passage A does not abandon its ancestor at B.

    Three levels, so the ancestor is confirmable in its own right (the funnel
    refuses a confirmation shallower than ``MIN_CONFIRM_DEPTH``). The wide net
    names the leaf at quote A and its parent at a second quote. Under
    ``per_quote`` the parent's branch reads its own window and confirms: it is
    a second fallacy, not a duplicate of the leaf's. Run in order (sequential
    descent), so the leaf's confirmation is already registered when the
    parent's branch starts.
    """

    async def run(parent_quote):
        service = _ScriptedService(
            [],
            named=[("Feuille témoin", _QUOTE_A), ("Parent témoin", parent_quote)],
        )
        plugin = FallacyWorkflowPlugin(
            master_kernel=create_autospec(Kernel, instance=True),
            llm_service=service,
            taxonomy_data=[
                {
                    "PK": "1",
                    "path": "1",
                    "depth": "1",
                    "text_fr": "Racine témoin",
                    "desc_fr": "Racine",
                },
                {
                    "PK": "11",
                    "path": "1.1",
                    "depth": "2",
                    "text_fr": "Parent témoin",
                    "desc_fr": "Parent",
                },
                {
                    "PK": "111",
                    "path": "1.1.1",
                    "depth": "3",
                    "text_fr": "Feuille témoin",
                    "desc_fr": "Feuille",
                },
            ],
            widenet_occurrences="per_quote",
        )
        plugin.descent_sequential = True
        service.plan = [
            {
                "name": "confirm_fallacy",
                "node_pk": "111",
                "matches": True,
                "justification": "motif scripté",
            },
            {
                "name": "confirm_fallacy",
                "node_pk": "11",
                "matches": True,
                "justification": "motif scripté",
            },
        ]
        payload = json.loads(await plugin.run_guided_analysis(_text()))
        assert "error" not in payload, payload
        return payload

    # Distinct passages: the parent's branch survives and confirms.
    distinct = await run(_QUOTE_B)
    assert distinct["branches_explored"] == 2
    assert [o["action"] for o in distinct["branch_outcomes"]] == [
        "confirmed",
        "confirmed",
    ]
    assert [f["taxonomy_pk"] for f in distinct["fallacies"]] == ["111", "11"]
    # Same passage: the parent's branch is abandoned, as under ``off``.
    same = await run(_QUOTE_A)
    assert [o["action"] for o in same["branch_outcomes"]] == [
        "confirmed",
        "superseded",
    ]
    assert [f["taxonomy_pk"] for f in same["fallacies"]] == ["111"]


async def test_overlapping_quotes_give_one_branch():
    service = _ScriptedService([_QUOTE_A, _QUOTE_A[5:]], confirm=False)
    payload, _, _ = await _run(service=service)
    assert len(payload["branch_outcomes"]) == 1


async def test_cap_cuts_further_occurrences_before_first_occurrences():
    """The cap keeps each node's first passage; only then a node's extras.

    The wide net answers in this order: (leaf, A), (leaf, B), (other node, A),
    and the cap is two. A cap applied to the raw order would open the leaf
    twice and never open the other node: an extra branch would cut a branch
    today's run always had.
    """
    state = _RecordingState()
    service = _ScriptedService(
        [],
        named=[(_NAME, _QUOTE_A), (_NAME, _QUOTE_B), (_SECOND_NAME, _QUOTE_A)],
        confirm=False,
    )
    plugin = _plugin(service, state=state, taxonomy=[_TAXONOMY[0], _SECOND])
    plugin.MAX_CANDIDATES = 2
    payload = json.loads(await plugin.run_guided_analysis(_text()))
    at_a = descent_selection(_text(), _QUOTE_A).offset
    assert [
        (o["start_pk"], o["window_offset"]) for o in payload["branch_outcomes"]
    ] == [
        (_LEAF, at_a),
        (_SECOND["PK"], at_a),
    ]
    b = locate_quote(_text(), _QUOTE_B)
    record = state.reading_window_status["fallacy_widenet"]
    assert record["pool_before_cap"] == 3
    assert record["dropped_occurrences_by_cap"] == [
        {"pk": _LEAF, "located": {"start": b, "end": b + len(_QUOTE_B)}}
    ]
    # Both nodes kept a branch: the cap dropped no node, so it names none.
    assert "dropped_by_cap" not in record


async def test_single_chunk_without_a_discard_keeps_the_historical_record():
    state = _RecordingState()
    service = _ScriptedService([_QUOTE_A], confirm=False)
    payload, _, _ = await _run("off", service=service, state=state)
    assert len(payload["branch_outcomes"]) == 1
    assert set(state.reading_window_status["fallacy_widenet"]) == {
        "status",
        "offset",
        "window",
    }


async def test_record_counts_drops_and_carries_no_quote_text():
    state = _RecordingState()
    await _run("off", state=state)
    entry = state.reading_window_status["fallacy_widenet"]
    assert entry["raw_candidates"] == 2
    assert entry["raw_candidates_by_chunk"] == {0: 2}
    record = entry["occurrences_by_pk"][_LEAF]
    assert record["raw_count"] == 2
    assert len(record["discarded"]) == 1
    assert record["discarded"][0]["located"]["start"] == locate_quote(_text(), _QUOTE_B)
    encoded = json.dumps(entry, ensure_ascii=False)
    assert _QUOTE_A not in encoded and _QUOTE_B not in encoded
    assert "quote" not in encoded
    assert record["discarded"][0]["chunk"] == 0
    assert (
        record["discarded"][0]["located"]["end"]
        > record["discarded"][0]["located"]["start"]
    )


async def test_cap_drops_are_not_listed_as_pooled_occurrences():
    state = _RecordingState()
    service = _ScriptedService([_QUOTE_A, _QUOTE_B], confirm=False)
    plugin = _plugin(service, state=state)
    plugin.MAX_CANDIDATES = 1
    await plugin.run_guided_analysis(_text())
    record = state.reading_window_status["fallacy_widenet"]["occurrences_by_pk"][_LEAF]
    assert len(record["pooled_after_first"]) == 0
    assert len(record["discarded"]) == 1
    assert record["discarded"][0]["located"]["start"] == locate_quote(_text(), _QUOTE_B)


async def test_the_record_never_names_a_cap_cut_passage_as_kept():
    """Under ``per_quote`` the cap can cut a node's only passage.

    Two nodes, one passage each, and the cap keeps one: the second node
    loses its only branch to the cap. Its record must not present that
    passage as the one it kept, and that loss opens the record like any
    other.
    """
    state = _RecordingState()
    service = _ScriptedService(
        [],
        named=[(_NAME, _QUOTE_A), (_SECOND_NAME, _QUOTE_A)],
        confirm=False,
    )
    plugin = _plugin(service, state=state, taxonomy=[_TAXONOMY[0], _SECOND])
    plugin.MAX_CANDIDATES = 1
    await plugin.run_guided_analysis(_text())
    record = state.reading_window_status["fallacy_widenet"]
    assert record["dropped_by_cap"] == {_SECOND["PK"]: 0}
    cut = record["occurrences_by_pk"][_SECOND["PK"]]
    assert cut["raw_count"] == 1
    assert cut["kept"] == "cut by cap"
    assert cut["discarded"] == []
    assert cut["pooled_after_first"] == []
    kept = record["occurrences_by_pk"][_LEAF]
    assert kept["kept"]["chunk"] == 0
    assert kept["kept"]["located"]["start"] == locate_quote(_text(), _QUOTE_A)


async def test_off_names_a_cap_cut_node_and_keeps_its_cap_keys():
    """Under ``off`` the cap drops whole nodes; the record still says so.

    The cap record's historical keys keep their values and their place; a
    node it cut is not presented as having kept its first quote.
    """
    state = _RecordingState()
    service = _ScriptedService(
        [],
        named=[(_NAME, _QUOTE_A), (_SECOND_NAME, _QUOTE_A)],
        confirm=False,
    )
    plugin = _plugin(service, "off", state=state, taxonomy=[_TAXONOMY[0], _SECOND])
    plugin.MAX_CANDIDATES = 1
    payload = json.loads(await plugin.run_guided_analysis(_text()))
    assert [o["start_pk"] for o in payload["branch_outcomes"]] == [_LEAF]
    record = state.reading_window_status["fallacy_widenet"]
    assert record["pool_before_cap"] == 2
    assert record["dropped_by_cap"] == {_SECOND["PK"]: 0}
    assert record["raw_candidates"] == 2
    cut = record["occurrences_by_pk"][_SECOND["PK"]]
    assert cut == {
        "raw_count": 1,
        "kept": "cut by cap",
        "discarded": [],
        "pooled_after_first": [],
    }
    assert record["occurrences_by_pk"][_LEAF]["kept"]["located"]["start"] == (
        locate_quote(_text(), _QUOTE_A)
    )


def test_unknown_setting_value_refuses_before_the_dag(monkeypatch):
    assert _resolve_widenet_occurrences({}) == "off"
    assert (
        _resolve_widenet_occurrences({"widenet_occurrences": "per_quote"})
        == "per_quote"
    )
    with pytest.raises(ValueError, match="not a recognised arm"):
        parse_widenet_occurrences_value("sometimes")
    monkeypatch.setenv("ARGUMENTATION_WIDENET_OCCURRENCES", "sometimes")
    with pytest.raises(ValueError, match="ARGUMENTATION_WIDENET_OCCURRENCES"):
        _resolve_widenet_occurrences({})


async def test_a_unit_walk_stays_on_the_control_arm_under_an_armed_run(monkeypatch):
    """A unit walk builds the control funnel, whatever the environment says.

    The arm keys a passage in the coordinates of the text it was given. A
    unit's offsets cannot be compared with the document's, so a unit walk
    that read the environment would file its occurrences as the document's.
    The walk pins ``off`` itself: both of its callers read a unit, the
    per-argument pass and the vote winners' reading alike.
    """
    from argumentation_analysis.orchestration import invoke_callables as ic
    from argumentation_analysis.plugins import fallacy_workflow_plugin as module

    built = []

    class _Plugin:
        def __init__(self, **kwargs):
            built.append(kwargs["widenet_occurrences"])

        async def run_guided_analysis(self, **kwargs):
            return json.dumps({"fallacies": [], "exploration_method": "wide_net"})

    class _Kernel:
        def add_service(self, service):
            return None

    monkeypatch.setattr("semantic_kernel.kernel.Kernel", _Kernel)
    monkeypatch.setattr(module, "FallacyWorkflowPlugin", _Plugin)
    monkeypatch.setenv("ARGUMENTATION_WIDENET_OCCURRENCES", "per_quote")
    result = await ic._walk_single_fallacy_unit(
        "a unit",
        "arg_1",
        SimpleNamespace(ai_model_id="fake", mode="off"),
        "taxonomy.csv",
    )
    assert built == ["off"]
    assert result["source_arg_id"] == "arg_1"
    assert "error" not in result


async def test_the_per_argument_pass_calls_the_walk_as_before(monkeypatch):
    """The call keeps the keyword surface it had before the arm existed.

    Neighbours double this walk with its own signature. A keyword added to
    the call reached every unit walk as a ``TypeError``, and the pass read
    that as a run that got no answer.
    """
    from argumentation_analysis.orchestration import invoke_callables as ic

    calls = []

    async def walk(
        arg_text,
        arg_id,
        shared_llm_service,
        taxonomy_path,
        document_statements=None,
        document_frame=None,
        stated_author=None,
    ):
        calls.append(arg_id)
        return {"fallacies": [], "source_arg_id": arg_id}

    monkeypatch.setattr(ic, "_walk_single_fallacy_unit", walk)
    monkeypatch.setattr(
        ic, "_extract_arguments_for_parallel", lambda text, ctx: [("arg_1", "a unit")]
    )
    monkeypatch.setattr(
        "argumentation_analysis.core.llm_service.create_llm_service",
        lambda **kwargs: SimpleNamespace(ai_model_id="fake", mode="off"),
    )
    result = await ic._invoke_hierarchical_fallacy_per_argument(
        "a unit", {"widenet_occurrences": "per_quote"}
    )
    assert calls == ["arg_1"]
    assert "error" not in result


def test_downstream_merge_retains_both_armed_occurrences_only():
    first = {
        "taxonomy_pk": _LEAF,
        "confidence": 0.9,
        "widenet_occurrence_key": "11@10:30",
    }
    second = {
        "taxonomy_pk": _LEAF,
        "confidence": 0.8,
        "widenet_occurrence_key": "11@500:520",
    }
    assert len(_merge_fallacy_results([first, second], [])) == 2
    unarmed = [
        dict(first, widenet_occurrence_key=""),
        dict(second, widenet_occurrence_key=""),
    ]
    assert len(_merge_fallacy_results(unarmed, [])) == 1


def test_unplaced_per_argument_detection_does_not_replace_a_located_one():
    """An armed document's passage survives an unplaced per-unit detection.

    The merge's historical rule is by confidence. Applied as is to an armed
    leaf, a higher-confidence unit answer replaced the document's located
    finding; the merged entry was then the unit's record, and the state
    entry written from it carried no passage key (``state_writers`` passes
    the key only when the record has one). Under ``off`` no record carries a
    passage, so this branch is never taken and today's rule stands.
    """
    located = {
        "taxonomy_pk": _LEAF,
        "confidence": 0.8,
        "widenet_occurrence_key": "11@500:520",
    }
    unit = {"taxonomy_pk": _LEAF, "confidence": 0.99}
    merged = _merge_fallacy_results([located], [unit])
    assert len(merged) == 1
    assert merged[0]["widenet_occurrence_key"] == "11@500:520"
    assert merged[0]["detection_paths"] == [
        "fallacy_descent",
        "fallacy_per_argument",
    ]


def test_two_passages_stay_two_whichever_list_they_arrive_in():
    """A passage-keyed detection is keyed by its passage, never by its leaf.

    Today the pipeline's second list is never armed, so it does not produce
    this order; the merge is a general function, and placing a passage-keyed
    entry on its leaf's first entry filed one passage under another's key.
    """
    first = {
        "taxonomy_pk": _LEAF,
        "confidence": 0.9,
        "widenet_occurrence_key": "11@100:140",
    }
    second = {
        "taxonomy_pk": _LEAF,
        "confidence": 0.9,
        "widenet_occurrence_key": "11@500:520",
    }
    unit = {"taxonomy_pk": _LEAF, "confidence": 0.99}
    for merged in (
        _merge_fallacy_results([first, second], [unit]),
        _merge_fallacy_results([unit], [first, second]),
    ):
        assert {
            f["widenet_occurrence_key"]
            for f in merged
            if f.get("widenet_occurrence_key")
        } == {"11@100:140", "11@500:520"}


def test_the_state_keeps_the_key_that_survived_the_merge():
    """The located document finding keeps its key after the merge and the write."""
    located = {
        "taxonomy_pk": _LEAF,
        "confidence": 0.8,
        "widenet_occurrence_key": "11@500:520",
    }
    unit = {"taxonomy_pk": _LEAF, "confidence": 0.99}
    state = UnifiedAnalysisState(_text())
    _write_hierarchical_fallacy_to_state(
        {"fallacies": _merge_fallacy_results([located], [unit])}, state, {}
    )
    assert len(state.identified_fallacies) == 1
    assert next(iter(state.identified_fallacies.values()))[
        "widenet_occurrence_key"
    ] == ("11@500:520")


def _probe_args(**overrides):
    values = {
        "model": "claude-haiku-5-5",
        "draws": 2,
        "documents": 1,
        "max_cost_usd": 100.0,
        "confirm_spend": True,
        "out_dir": Path("unused"),
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def test_probe_bound_is_one_formula_for_plan_and_paid(monkeypatch):
    from scripts.dataset import widenet_occurrence_probe as probe

    # Fixed prices: what this checks is the request arithmetic and the shared
    # term, not a live quote or the price table's contents.
    monkeypatch.setattr(probe, "_bound_arguments", lambda args: (100, 200, 3))
    monkeypatch.setattr(probe, "_price", lambda *args: 0.01)
    monkeypatch.setattr(probe, "_descent_call_budget", lambda: 240)
    monkeypatch.setattr(probe, "_chunks_for", lambda chars: 2)
    args = _probe_args()
    texts = [{"label": "x0", "chars": 12}]
    assert probe._requests_per_arm(2) == 246
    plan = probe._plan(texts, args)
    expected_requests = 2 * 2 * 246 * 3
    assert plan["max_requests"] == expected_requests
    assert plan["cost_upper_estimate_usd"] == pytest.approx(
        probe._paid_upper_cost(texts, args)
    )
    assert plan["prompt_tokens"] == 100 * expected_requests
    assert plan["completion_tokens"] == 200 * expected_requests


def test_probe_outcome_counts_the_two_occurrences_and_only_located_windows():
    from scripts.dataset import widenet_occurrence_probe as probe

    raw = json.dumps(
        {
            "branches_explored": 3,
            "descent_calls_made": 7,
            "fallacies": [
                {
                    "taxonomy_pk": "11",
                    "widenet_occurrence_key": "11@10:40",
                    "confidence": 0.8,
                },
                {
                    "taxonomy_pk": "11",
                    "widenet_occurrence_key": "11@900:930",
                    "confidence": 0.7,
                },
            ],
            "branch_outcomes": [
                {"start_pk": "11", "quote_located": True, "window_offset": 0},
                {"start_pk": "11", "quote_located": True, "window_offset": 500},
                {"start_pk": "12", "quote_located": False, "window_offset": 0},
            ],
        }
    )
    outcome = probe._outcome(raw)
    assert outcome["branches"] == 3
    assert outcome["confirmed_fallacies"] == 2
    assert outcome["confirmed_leaves"] == 1
    assert outcome["located_passages"] == 2
    assert outcome["windows"] == 2
    assert outcome["descent_calls"] == 7


def test_probe_provenance_redacts_text_paths_and_unlisted_values():
    from scripts.dataset import widenet_occurrence_probe as probe

    argv = [
        "--paid",
        "--text",
        "a synthetic sentence that must never be repeated",
        "--states-dir=private/source/path",
        "--draws",
        "5",
        "--model=claude-haiku-5-5",
        "--confirm-spend",
    ]
    joined = " ".join(probe._redacted_argv(argv))
    for secret in ("a synthetic sentence", "private/source/path"):
        assert secret not in joined
    assert "--text <value>" in joined
    assert "--states-dir=<value>" in joined
    assert "--draws 5" in joined
    assert "--model=claude-haiku-5-5" in joined


async def test_probe_refuses_a_wrong_route_before_a_service_exists(monkeypatch):
    from scripts.dataset import widenet_occurrence_probe as probe
    from argumentation_analysis.core import llm_service

    created = []
    monkeypatch.setenv("LLM_CACHE_MODE", "off")
    monkeypatch.setenv("ANTHROPIC_CHAT_MODEL_ID", probe.DEFAULT_MODEL)
    monkeypatch.setattr(
        probe,
        "_route",
        lambda: {"provider": "api.anthropic.com", "model": "another-model"},
    )
    monkeypatch.setattr(
        llm_service,
        "create_llm_service",
        lambda *args, **kwargs: created.append((args, kwargs)),
    )
    with pytest.raises(probe.Refused, match="the route answers as"):
        await probe._paid(
            [{"label": "x0", "text": "synthetic", "chars": 9}], _probe_args()
        )
    assert created == []


def _refusing_price(model, prompt_tokens, completion_tokens):
    """A model the price table does not know: the bound cannot be checked."""
    from scripts.dataset.widenet_occurrence_probe import Refused

    raise Refused(f"{model!r} has no price row: the cost bound cannot be checked")


async def test_probe_refuses_an_unpriced_route_before_a_service_exists(monkeypatch):
    from scripts.dataset import widenet_occurrence_probe as probe
    from argumentation_analysis.core import llm_service

    created = []
    monkeypatch.setenv("LLM_CACHE_MODE", "off")
    monkeypatch.setenv("ANTHROPIC_CHAT_MODEL_ID", probe.DEFAULT_MODEL)
    monkeypatch.setattr(
        probe,
        "_route",
        lambda: {"provider": "api.anthropic.com", "model": probe.DEFAULT_MODEL},
    )
    monkeypatch.setattr(probe, "_price", _refusing_price)
    monkeypatch.setattr(
        llm_service,
        "create_llm_service",
        lambda *args, **kwargs: created.append((args, kwargs)),
    )
    with pytest.raises(probe.Refused, match="no price row"):
        await probe._paid(
            [{"label": "x0", "text": "synthetic", "chars": 9}], _probe_args()
        )
    assert created == []


def test_probe_reads_route_through_the_canonical_resolver(monkeypatch):
    from scripts.dataset import widenet_occurrence_probe as probe
    from argumentation_analysis.core import llm_service

    # Key-shaped test values are never returned or written: the route names
    # only the provider host and the resolved model, as move_author_probe does.
    monkeypatch.setattr(
        llm_service,
        "resolve_chat_endpoint",
        lambda: ("", "https://api.anthropic.com/v1", "claude-haiku-5-5"),
    )
    assert probe._route() is None
    monkeypatch.setattr(
        llm_service,
        "resolve_chat_endpoint",
        lambda: ("test-key", "https://api.anthropic.com/v1", "claude-haiku-5-5"),
    )
    route = probe._route()
    assert route == {
        "provider": "api.anthropic.com",
        "model": "claude-haiku-5-5",
    }
    assert "test-key" not in repr(route)


async def test_probe_guard_stops_the_real_funnel_before_the_refused_request():
    """One request leaves; the funnel's next one is refused before it is sent.

    The plugin is the production one and the service the scripted stand-in of
    the funnel witnesses, so this measures where the funnel calls, not a mock
    of it. The one-shot fallback and the second branch both ask after the
    refusal and both are stopped without a request.
    """
    from scripts.dataset import widenet_occurrence_probe as probe

    inner = _ScriptedService([_QUOTE_A, _QUOTE_B])
    sent = []
    answer = inner.get_chat_message_content

    async def counted(chat_history=None, **kwargs):
        sent.append(1)
        return await answer(chat_history=chat_history, **kwargs)

    inner.get_chat_message_content = counted

    def clear(in_flight):
        return "bound reached" if sent else None

    result, _ = await probe._run_one(
        _text(), "per_quote", paid=False, service=inner, clear=clear
    )
    assert sent == [1]
    assert result["outcome"] == "error"


async def test_probe_guard_prices_every_request_still_in_flight():
    from scripts.dataset import widenet_occurrence_probe as probe

    seen = []

    async def answer(*args, **kwargs):
        return "ok"

    inner = SimpleNamespace(get_chat_message_content=answer)
    guard = probe._GuardedService(inner, lambda in_flight: seen.append(in_flight))
    assert await guard.get_chat_message_content() == "ok"
    assert seen == [0]
    assert guard.tripped is None
    assert guard._in_flight == 0
    with pytest.raises(probe.Refused, match="stop"):
        await probe._GuardedService(
            inner, lambda in_flight: "stop"
        ).get_chat_message_content()


async def test_probe_paid_draw_without_accounted_calls_is_not_a_draw(monkeypatch):
    """A service that answers outside the accounting produces no free draw."""
    from argumentation_analysis.services import llm_cache
    from scripts.dataset import widenet_occurrence_probe as probe

    stats = {"computed_cost_usd": None, "unpriced_calls": {}}
    monkeypatch.setattr(llm_cache, "get_usage_stats", lambda: dict(stats))
    service = _ScriptedService([_QUOTE_A], confirm=False)
    result, _ = await probe._run_one(_text(), "off", paid=True, service=service)
    assert result["usage"]["calls"] == 0
    assert result["stop_reason"] == "no live call was accounted for this draw"


@pytest.mark.parametrize(
    "bucket, unpriced",
    [
        ({"calls": 1, "calls_without_usage": 1, "prompt_tokens": 0}, {}),
        ({"calls": 1, "calls_without_usage": 0, "prompt_tokens": 50}, {"m": 1}),
    ],
)
async def test_probe_stops_when_a_call_spend_is_not_measured(
    monkeypatch, bucket, unpriced
):
    """Usage not reported, or a model without a price row: neither is a zero."""
    from argumentation_analysis.services import llm_cache
    from scripts.dataset import widenet_occurrence_probe as probe

    # The accounting before the draw is empty; after it, the draw's bucket.
    empty = {"calls": 0, "calls_without_usage": 0, "prompt_tokens": 0}
    states = iter(
        [
            {"computed_cost_usd": 0.0, "unpriced_calls": {}, "draw": empty},
            {"computed_cost_usd": 0.0, "unpriced_calls": unpriced, "draw": bucket},
        ]
    )
    monkeypatch.setattr(llm_cache, "get_usage_stats", lambda: dict(next(states)))
    service = _ScriptedService([_QUOTE_A], confirm=False)
    result, _ = await probe._run_one(_text(), "off", paid=True, service=service)
    assert result["usage"]["cost_usd"] == 0.0
    assert result["stop_reason"] == "a live call's spend is not fully accounted"


def test_probe_summary_sums_calls_leaves_passages_and_tokens_per_arm():
    from scripts.dataset import widenet_occurrence_probe as probe

    def draw(arm, fallacies, located):
        return {
            "label": "x0",
            "arm": arm,
            "draw": 1,
            "branches": 2,
            "confirmed_fallacies": fallacies,
            "confirmed_leaves": 1,
            "located_passages": located,
            "windows": located + 1,
            "descent_calls": 3,
            "usage": {
                "calls": 4.0,
                "calls_without_usage": 0.0,
                "prompt_tokens": 900.0,
                "completion_tokens": 120.0,
                "cost_usd": 0.001,
                "unpriced_calls": 0.0,
            },
        }

    records = [draw("off", 1, 1), draw("per_quote", 2, 2), draw("per_quote", 2, 2)]
    rows = {
        row["arm"]: row
        for row in probe._summary({"records": records}, [{"label": "x0"}])
    }
    assert (rows["off"]["llm_calls"], rows["off"]["confirmed_fallacies"]) == (4, 1)
    assert (
        rows["per_quote"]["llm_calls"],
        rows["per_quote"]["confirmed_fallacies"],
    ) == (8, 4)
    assert rows["per_quote"]["located_passages"] == 4
    assert rows["per_quote"]["prompt_tokens"] == 1800
    assert rows["per_quote"]["draws"] == 2


def test_probe_paid_needs_an_explicit_bound(capsys):
    from scripts.dataset import widenet_occurrence_probe as probe

    with pytest.raises(SystemExit) as stopped:
        probe.main(["--paid", "--text", "synthetic", "--confirm-spend"])
    assert stopped.value.code == 2
    assert "--max-cost-usd" in capsys.readouterr().err


def test_probe_plan_runs_free_and_prints_no_text(tmp_path, capsys, monkeypatch):
    """The real plan path: production taxonomy, real price row, no service."""
    from argumentation_analysis.core import llm_service
    from scripts.dataset import widenet_occurrence_probe as probe

    def no_service(*args, **kwargs):
        raise AssertionError("a plan must not build an LLM service")

    monkeypatch.setattr(llm_service, "create_llm_service", no_service)
    code = probe.main(
        [
            "--plan",
            "--text",
            _text(),
            "--draws",
            "1",
            "--documents",
            "1",
            "--max-cost-usd",
            "1000",
            "--out-dir",
            str(tmp_path / "plan"),
        ]
    )
    shown = capsys.readouterr().out
    assert code == 0
    assert _QUOTE_A not in shown and _QUOTE_B not in shown
    assert "x0 (" in shown
    assert "no LLM call was made" in shown
    plan = json.loads((tmp_path / "plan" / "plan.json").read_text(encoding="utf-8"))
    assert plan["plan"]["priced"] is True
    assert plan["plan"]["texts"][0]["label"] == "x0"
    assert _QUOTE_A not in json.dumps(plan)
