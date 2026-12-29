"""#4279 — an objection is marked only against the passage it objects to.

On ``main`` the evaluator read the echoed key of the offered item in place of
the passage: every stored mark of a ten-document panel was rebuilt from the key
alone, 220 of 230 relevances were zero, and the map printed a mark and
« tenue pour recevable » beside objections no evaluator had read. This witness
holds the four changes of the issue:

1. the evaluator reads ``target_passage`` — the bare passage the key
   designates — and gives no mark when the key designates nothing;
2. the map prints the aim and the objection, never a mark nor a verdict;
3. the objection printed is chosen among those whose passage is found, by the
   words it shares with that passage — the verdict is not read;
4. the records given to acts II and III carry no verdict;
5. the conversational path, which runs no evaluator, stores no mark either;
6. the passage an objection answers is the document's own words for its
   target — a sentence the extractor wrote is not a passage of the document.

The ASPIC+ gate is not changed in this pull request: its two counts go on the
pull request first, and the coordinator decides on them.
"""

import json
import re
from dataclasses import fields
from types import SimpleNamespace
from unittest.mock import patch

import pytest

import argumentation_analysis.orchestration.invoke_callables as invoke_mod
import argumentation_analysis.orchestration.state_writers as writers_mod
from argumentation_analysis.reporting.restitution.reference_map import (
    candidates,
    fill,
    join,
)

INVOKE = "argumentation_analysis.orchestration.invoke_callables"

OPENING = (
    "Mesdames, messieurs, je viens vous parler ce soir d'un sujet qui touche "
    "chaque foyer de ce pays et qui mérite mieux que les slogans."
)
OWN_PASSAGE = "La mesure protège les foyers modestes."
OTHER_PASSAGE = "Le réchauffement climatique menace les récifs coralliens."
OBJECTION = "Non : la mesure fait payer les foyers modestes, elle ne les protège pas."

FIRST = "Le premier passage affirme que la mesure protège les foyers modestes."
SECOND = "Le second passage répond que le coût retombe sur les mêmes foyers."
THIRD = "Le troisième passage conclut que la mesure doit être reportée."


# ── 1. the evaluator reads the passage the key designates ──────────────────


def _marked(passage: object, objection: str = OBJECTION, text: str = OPENING, **more):
    counter = {
        "counter_argument": objection,
        "strategy_used": "counter-example",
        "strength": "strong",
        **more,
    }
    if passage is not None:
        counter["target_passage"] = passage
    invoke_mod._evaluate_counter_arguments([counter], text)
    return counter


def test_the_same_objection_is_not_marked_alike_on_two_passages():
    """The test the issue says was missing: red on ``main``, where the
    passage is never read and both objections get the same mark."""
    own = _marked(OWN_PASSAGE)["evaluation"]
    other = _marked(OTHER_PASSAGE)["evaluation"]
    assert own["relevance"] != other["relevance"]
    assert own["relevance"] > other["relevance"]
    assert own["overall_score"] != other["overall_score"]


def test_the_opening_of_the_document_is_no_passage():
    """``input_text`` is not read: the same objection and passage mark the
    same whatever opening the document has."""
    here = _marked(OWN_PASSAGE, text=OPENING)["evaluation"]
    nowhere = _marked(OWN_PASSAGE, text="")["evaluation"]
    assert here == nowhere
    assert "not_scored" not in here


def test_no_passage_no_mark_and_the_cause_is_recorded():
    counter = _marked(
        None,
        target_unresolved_reason="echoed target 'free prose' matches no offered key",
        validation={"is_valid_attack": True},
    )
    assert counter["evaluation"] == {
        "not_scored": "echoed target 'free prose' matches no offered key"
    }
    assert "validation" not in counter


def test_no_passage_and_no_recorded_reason_names_the_absence():
    blank = _marked("   ", target_unresolved_reason="target carried no id")
    assert blank["evaluation"] == {"not_scored": "target carried no id"}
    silent = _marked(None)
    assert silent["evaluation"] == {
        "not_scored": "the key designates no passage of the document"
    }
    assert "overall_score" not in silent["evaluation"]


# ── the producer stamps the bare passage, not the offered wrapper ───────────


def _client_echoing(reply):
    """A model that answers each offered key with one objection built by ``reply``."""
    calls = []

    async def create(**kwargs):
        user = kwargs["messages"][1]["content"]
        calls.append(user)
        keys = re.findall(r"(?m)^\[(\S+)\]", user)
        message = SimpleNamespace(content=json.dumps([reply(key) for key in keys]))
        return SimpleNamespace(choices=[SimpleNamespace(message=message)])

    client = SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=create))
    )
    return client, calls


def _objection_for(key):
    return {
        "counter_argument": OBJECTION,
        "strategy_used": "counter-example",
        "target_argument": key,
        "strength": "strong",
        "attacked_component": "inference",
    }


async def _run_phase(context):
    client, calls = _client_echoing(_objection_for)
    with patch(f"{INVOKE}._get_openai_client", return_value=(client, "gpt-witness")):
        out = await invoke_mod._invoke_counter_argument(OPENING, context)
    return out, calls


async def test_the_passage_stamped_is_the_passage_not_the_offered_wrapper():
    out, _ = await _run_phase(
        {"phase_extract_output": {"arguments": [{"text": OWN_PASSAGE}]}}
    )
    ca = out["llm_counter_arguments"][0]
    # The offered text carries the quality band; the stamped passage is bare.
    assert ca["target_text"] == f"[quality=non mesurée] {OWN_PASSAGE}"
    assert ca["target_passage"] == OWN_PASSAGE
    assert "overall_score" in ca["evaluation"]


async def test_an_objection_answering_a_finding_without_a_passage_gets_no_mark():
    context = {
        "phase_extract_output": {"arguments": [{"text": OWN_PASSAGE}]},
        "phase_hierarchical_fallacy_output": {
            "fallacies": [
                {
                    "type": "appel à l'autorité",
                    "explanation": "La figure citée n'est jamais nommée.",
                }
            ]
        },
    }
    out, _ = await _run_phase(context)
    counters = out["llm_counter_arguments"]
    unmarked = [c for c in counters if "not_scored" in c["evaluation"]]
    marked = [c for c in counters if "not_scored" not in c["evaluation"]]
    assert [c["evaluation"]["not_scored"] for c in unmarked] == ["target carried no id"]
    assert "overall_score" not in unmarked[0]["evaluation"]
    assert "validation" not in unmarked[0]
    assert [c["target_passage"] for c in marked] == [OWN_PASSAGE]


# ── the state stores the absence, never a strength-map figure ───────────────


def test_an_unmarked_objection_reaches_the_state_without_a_mark():
    from argumentation_analysis.core.shared_state import UnifiedAnalysisState

    state = UnifiedAnalysisState(initial_text=OPENING)
    output = {
        "llm_counter_arguments": [
            {
                "counter_argument": OBJECTION,
                "strategy": "reformulation",
                "strength": "strong",  # would map to 0.9 — never reached
                "evaluation": {
                    "not_scored": "the key designates no passage of the document"
                },
            }
        ]
    }
    writers_mod._write_counter_argument_to_state(output, state, {})
    assert len(state.counter_arguments) == 1
    assert state.counter_arguments[0]["score"] is None


def test_an_unmarked_objection_prints_no_figure_in_the_synthesis():
    from argumentation_analysis.agents.core.synthesis.deep_synthesis_agent import (
        DeepSynthesisAgent,
        DeepSynthesisReport,
    )
    from argumentation_analysis.core.shared_state import UnifiedAnalysisState

    state = UnifiedAnalysisState(initial_text=OPENING)
    state.add_counter_argument(
        original_arg=OWN_PASSAGE,
        counter_content=OBJECTION,
        strategy="counter-example",
        score=None,
        target_arg_id="arg_1",
    )
    state.add_counter_argument(
        original_arg=OWN_PASSAGE,
        counter_content="Une seconde objection, marquée.",
        strategy="reformulation",
        score=0.42,
        target_arg_id="arg_1",
    )
    entries = DeepSynthesisAgent._build_counter_arguments(state)
    assert [e.score for e in entries] == [None, 0.42]
    report = DeepSynthesisReport(counter_arguments=entries)
    md = DeepSynthesisAgent.render_markdown(report)
    assert "| no mark |" in md
    assert "| 0.42 |" in md
    brief = DeepSynthesisAgent.build_artifact_briefing(state)
    assert "score=none" in brief
    assert "score=0.42" in brief


# ── 2 & 3. the map: no mark, no verdict; chosen by words shared ─────────────


def _state_and_reading(counters):
    document = f"{FIRST} {SECOND} {THIRD}"
    a = len(FIRST) + 1
    b = a + len(SECOND) + 1
    reading = {
        "mouvements": [
            {"start": 0, "debut": FIRST, "role": "these_centrale"},
            {"start": a, "debut": SECOND, "role": "concession"},
            {"start": b, "debut": THIRD, "role": "pilier"},
        ]
    }
    state = {
        "raw_text": document,
        "identified_arguments": {"arg_1": FIRST, "arg_2": SECOND, "arg_3": THIRD},
        "argument_provenance": {
            "arg_1": {"offset": 0, "source_quote": FIRST},
            "arg_2": {"offset": a, "source_quote": SECOND},
            "arg_3": {"offset": b, "source_quote": THIRD},
        },
        "counter_arguments": counters,
    }
    return state, reading


def _map_text(counters, budget=10000):
    state, reading = _state_and_reading(counters)
    movements, _, _, unplaced = join(state, reading)
    text, _, _ = fill(reading, movements, unplaced, budget)
    return text


def test_the_line_names_the_aim_and_the_objection_never_a_mark_nor_a_verdict():
    counters = [
        {
            "target_arg_id": "arg_1",
            "attacked_component": "premise",
            "counter_content": "Le coût n'est pas supporté par les mêmes foyers.",
            "validation": {"is_valid_attack": True, "counter_succeeds": True},
            "score": 0.8,
        }
    ]
    text = _map_text(counters)
    assert (
        "- Objection de l'analyse (vise la prémisse) : "
        "Le coût n'est pas supporté par les mêmes foyers." in text
    )
    assert "note " not in text
    assert "recevable" not in text
    assert "0,8" not in text
    assert "0.8" not in text


def test_an_objection_without_a_recorded_aim_prints_no_parenthesis():
    text = _map_text(
        [{"target_arg_id": "arg_1", "counter_content": "Une objection nue."}]
    )
    assert "- Objection de l'analyse : Une objection nue." in text


def test_an_aim_outside_the_three_is_printed_as_recorded():
    from argumentation_analysis.reporting.restitution.reference_map import (
        component_fr,
    )

    assert component_fr("") == ""
    assert component_fr(None) == ""
    assert component_fr("conclusion") == "vise la conclusion"
    assert component_fr("evidence") == "evidence"


def test_the_objection_printed_is_the_one_that_shares_words_with_its_passage():
    """Both objections answer the second passage. The one that shares its
    words is printed, although its verdict says it failed and its mark is the
    lower one: the verdict is not read."""
    near = {
        "target_arg_id": "arg_2",
        "counter_content": "Le coût retombe sur les mêmes foyers.",
        "validation": {"is_valid_attack": False, "counter_succeeds": False},
        "score": 0.2,
    }
    far = {
        "target_arg_id": "arg_2",
        "counter_content": "Rien n'oblige à reporter la mesure.",
        "validation": {"is_valid_attack": True, "counter_succeeds": True},
        "score": 0.9,
    }
    text = _map_text([far, near])
    printed = [line for line in text.splitlines() if line.startswith("- Objection")]
    assert printed == [
        "- Objection de l'analyse : Le coût retombe sur les mêmes foyers."
    ]
    assert "Non détaillés ici : 1 objection." in text


def test_the_passage_of_an_objection_is_the_document_s_own_words():
    """The target's own text may be a sentence written by the extractor.

    When the state records the document's words for that target, those are the
    passage the objection answers — and the objection that shares them is the
    one the map prints.
    """
    state, reading = _state_and_reading(
        [
            {
                "target_arg_id": "arg_2",
                "counter_content": "Le second passage répond que le coût retombe.",
            },
            {
                "target_arg_id": "arg_2",
                "counter_content": "Une phrase écrite par l'extracteur ne dit rien.",
            },
        ]
    )
    state["identified_arguments"][
        "arg_2"
    ] = "Cette phrase a été écrite par l'extracteur et n'est pas dans le document."
    movements, _, _, unplaced = join(state, reading)
    assert movements[1]["counter_passages"] == [SECOND, SECOND]
    text, _, _ = fill(reading, movements, unplaced, 10000)
    printed = [line for line in text.splitlines() if line.startswith("- Objection")]
    assert printed == [
        "- Objection de l'analyse : Le second passage répond que le coût retombe."
    ]


def test_a_target_the_document_carries_no_words_of_falls_back_to_the_record():
    """The passage of an objection is the document's own words for its target.

    When the state records none the document carries — the target's own text
    is a sentence the extractor wrote — the record's own quotation is the
    passage. The extractor's sentence is not a passage of the document: the
    objection that shares its words is not the one the map prints.
    """
    state, reading = _state_and_reading(
        [
            {
                "target_arg_id": "arg_2",
                "original_argument": SECOND,
                "counter_content": "Le second passage répond que le coût retombe.",
            },
            {
                "target_arg_id": "arg_2",
                "original_argument": SECOND,
                "counter_content": "Une phrase écrite par l'extracteur ne dit rien.",
            },
        ]
    )
    state["argument_provenance"]["arg_2"] = {"offset": len(FIRST) + 1}
    state["identified_arguments"][
        "arg_2"
    ] = "Cette phrase a été écrite par l'extracteur et n'est pas dans le document."
    movements, _, _, unplaced = join(state, reading)
    assert movements[1]["counter_passages"] == [SECOND, SECOND]
    text, _, _ = fill(reading, movements, unplaced, 10000)
    printed = [line for line in text.splitlines() if line.startswith("- Objection")]
    assert printed == [
        "- Objection de l'analyse : Le second passage répond que le coût retombe."
    ]


async def test_the_conversational_sweep_stores_no_mark_nobody_gave():
    """#4279 — the conversational path runs no evaluator.

    The sweep used to write ``0.0`` in place of a mark: 43 of the 48
    objections of the recorded conversational state carried it. The state
    now carries no mark at all on that path.
    """
    from unittest.mock import AsyncMock, MagicMock

    def _resp(content):
        response = MagicMock()
        choice = MagicMock()
        choice.message.content = content
        response.choices = [choice]
        return response

    async def fake_create(**kwargs):
        user_msg = kwargs["messages"][1]["content"]
        n = len([ln for ln in user_msg.splitlines() if ln.strip()])
        arr = [
            {
                "counter_argument": f"Objection {i}",
                "strategy_used": "distinction",
                "target_argument": f"target {i}",
                "strength": "moderate",
                "reasoning": "because",
            }
            for i in range(n)
        ]
        return _resp(json.dumps(arr))

    client = MagicMock()
    client.chat.completions.create = AsyncMock(side_effect=fake_create)

    state = MagicMock()
    state.identified_arguments = [{"text": "a1"}, {"text": "a2"}, {"text": "a3"}]
    state.add_counter_argument = MagicMock(return_value="ca")
    with patch.object(invoke_mod, "_get_openai_client", return_value=(client, "model")):
        result = await invoke_mod._generate_counter_arguments_from_state(state)

    assert result["added"] == 6
    marks = [call.kwargs["score"] for call in state.add_counter_argument.call_args_list]
    assert marks and all(mark is None for mark in marks)


def test_an_objection_no_evaluator_held_admissible_is_still_printed():
    text = _map_text(
        [
            {
                "target_arg_id": "arg_1",
                "counter_content": "Une objection que nul n'a tenue pour recevable.",
                "validation": {"is_valid_attack": False, "counter_succeeds": False},
                "score": 0.12,
            }
        ]
    )
    assert (
        "- Objection de l'analyse : Une objection que nul n'a tenue pour recevable."
        in text
    )


def test_the_counts_no_longer_say_how_many_were_held_admissible():
    """Three objections answer the second passage, one of them alone
    admissible. The map prints one and counts the other two; no count says
    how many were held admissible (it used to read « 3 objections (1
    recevable) »)."""
    counters = [
        {
            "target_arg_id": "arg_2",
            "counter_content": f"Objection numéro {i} sur le coût pour les foyers.",
            "validation": {"is_valid_attack": i == 0, "counter_succeeds": i == 0},
            "score": 0.5 + i / 10,
        }
        for i in range(3)
    ]
    text = _map_text(counters)
    assert text.count("- Objection de l'analyse") == 1
    assert "Non détaillés ici : 2 objections." in text
    assert "recevable" not in text
    assert " objection (" not in text
    # The grouped entry of a narrative run counts them the same way.
    from argumentation_analysis.reporting.restitution.reference_map import (
        group_entry,
    )

    state, reading = _state_and_reading(counters)
    movements, _, _, _ = join(state, reading)
    grouped = "\n".join(group_entry(movements, 1, 2))
    assert "3 objections" in grouped
    assert "recevable" not in grouped
    assert " objection (" not in grouped


def test_an_objection_whose_passage_is_not_found_is_not_printed():
    state, reading = _state_and_reading(
        [
            {
                "target_arg_id": "arg_1",
                "counter_content": "Une objection sans passage.",
                "score": 0.8,
            }
        ]
    )
    del state["identified_arguments"]
    for entry in state["argument_provenance"].values():
        entry.pop("source_quote", None)
    movements, _, _, unplaced = join(state, reading)
    assert movements[0]["counters"] and movements[0]["objection"] is None
    assert ("obj", 0, 0) not in candidates(movements)
    text, _, _ = fill(reading, movements, unplaced, 10000)
    assert "Objection de l'analyse" not in text
    # Situated on its movement, still counted: the absence is not a burial.
    assert "Non détaillés ici : 1 objection." in text


# ── 4. the records given to acts II and III carry no verdict ────────────────


def test_the_record_act_ii_is_given_carries_no_verdict():
    from argumentation_analysis.reporting.restitution.act2_narrative_plugin import (
        CounterEvidence,
    )

    assert {f.name for f in fields(CounterEvidence)} == {
        "strategy",
        "target_arg_id",
        "snippet",
        "reply_note",
        # #4288 — the note saying the objection rests on a fact from outside
        # the text: a note, not a verdict.
        "outside_note",
    }
    with pytest.raises(TypeError):
        CounterEvidence(
            strategy="s", target_arg_id="arg_1", snippet="x", is_valid_attack=True
        )


def test_act_ii_evidence_carries_the_objection_without_any_verdict():
    from argumentation_analysis.reporting.restitution.act2_narrative_plugin import (
        build_act2_evidence,
    )

    state = SimpleNamespace(
        identified_arguments={"arg_1": FIRST},
        identified_fallacies={},
        argument_quality_scores={},
        argument_provenance={"arg_1": {"offset": 0, "source_quote": FIRST}},
        counter_arguments=[
            {
                "target_arg_id": "arg_1",
                "strategy": "counter-example",
                "counter_content": OBJECTION,
                "validation": {"is_valid_attack": True, "counter_succeeds": True},
                "score": 0.9,
            }
        ],
    )
    ev = build_act2_evidence(state)
    seen = [ca for mv in ev.movements for a in mv.arguments for ca in a.counter_args]
    assert len(seen) == 1
    assert seen[0].snippet == OBJECTION
    assert {f.name for f in fields(seen[0])} == {
        "strategy",
        "target_arg_id",
        "snippet",
        "reply_note",
        # #4288 — the note saying the objection rests on a fact from outside
        # the text: a note, not a verdict.
        "outside_note",
    }
    assert not hasattr(seen[0], "is_valid_attack")
    assert not hasattr(seen[0], "counter_succeeds")
