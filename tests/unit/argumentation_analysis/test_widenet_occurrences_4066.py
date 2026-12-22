"""Free witnesses for per-occurrence wide-net branches (#4066)."""

import json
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


def _plugin(service, arm="per_quote", state=None):
    plugin = FallacyWorkflowPlugin(
        master_kernel=create_autospec(Kernel, instance=True),
        llm_service=service,
        taxonomy_data=_TAXONOMY,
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
            {"name": "confirm_fallacy", "node_pk": "111", "matches": True},
            {"name": "confirm_fallacy", "node_pk": "11", "matches": True},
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
    service = _ScriptedService([_QUOTE_A, _QUOTE_B], confirm=False)
    plugin = _plugin(service)
    plugin.MAX_CANDIDATES = 1
    payload = json.loads(await plugin.run_guided_analysis(_text()))
    assert len(payload["branch_outcomes"]) == 1
    assert (
        payload["branch_outcomes"][0]["window_offset"]
        == descent_selection(_text(), _QUOTE_A).offset
    )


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


async def test_per_argument_walk_keeps_the_control_arm(monkeypatch):
    """The arm keys a passage in the coordinates of the text it was given.

    A unit's offsets cannot be compared with the document's, so the union
    would merge different passages by accident or keep one passage twice.
    The per-argument walk therefore stays ``off`` while the document run is
    armed, and its findings keep today's leaf-keyed rule in the merge.
    """
    from argumentation_analysis.orchestration import invoke_callables as ic

    calls = []

    async def walk(*args, **kwargs):
        calls.append(kwargs)
        return {"fallacies": [], "source_arg_id": args[1]}

    monkeypatch.setattr(ic, "_walk_single_fallacy_unit", walk)
    monkeypatch.setattr(
        ic, "_extract_arguments_for_parallel", lambda text, ctx: [("arg_1", "a unit")]
    )
    monkeypatch.setattr(
        "argumentation_analysis.core.llm_service.create_llm_service",
        lambda **kwargs: SimpleNamespace(ai_model_id="fake", mode="off"),
    )
    await ic._invoke_hierarchical_fallacy_per_argument(
        "a unit", {"widenet_occurrences": "per_quote"}
    )
    assert calls[0]["widenet_occurrences"] == "off"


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

    Before the occurrence merge, a higher-confidence unit answer replaced the
    document's located finding by PK alone; the reading then credited the
    document with a window that no longer belonged to its finding.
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
