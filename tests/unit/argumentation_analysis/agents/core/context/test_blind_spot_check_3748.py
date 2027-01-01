"""Witnesses for the personas' blind-spot check (#3748).

An invented document and invented fields. The model is a scripted double: it
answers by the prompt it receives, so a prompt that stopped carrying the
document or the things would change the answer. No network, no JVM.
"""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace
from typing import Any, Dict, List, Optional

import pytest

from argumentation_analysis.agents.core.context import blind_spot_check as bsc
from argumentation_analysis.agents.core.context import speaker_party_check
from argumentation_analysis.reporting.restitution.act3_conclusion_plugin import (
    build_act3_evidence,
    build_act3_prompt,
)

DOCUMENT = (
    "The council met on Tuesday. The bridge was closed for repairs, and the "
    "ferrymen lost\n  their income for a whole winter. Nobody asked the mayor "
    "about the cost. The new road will open in spring."
)
FERRYMEN = "le sort des passeurs"
SCHOOLS = "le rôle des écoles"
FIELD = "La thèse ignore le sort des passeurs et le rôle des écoles."


class Model:
    """The scripted model: one answer per kind of prompt, every prompt kept."""

    def __init__(
        self,
        things: Any = (FERRYMEN, SCHOOLS),
        found: Optional[Dict[str, List[str]]] = None,
    ) -> None:
        self.things = things
        self.found = (
            {FERRYMEN: ["the ferrymen lost their income for a whole winter"]}
            if found is None
            else found
        )
        self.prompts: List[str] = []

    def kind(self, instruction: str) -> List[str]:
        return [p for p in self.prompts if instruction in p]

    async def __call__(self, prompt: str) -> str:
        self.prompts.append(prompt)
        if prompt.startswith(bsc.SPLIT_PROMPT):
            return json.dumps({"left_out": list(self.things)})
        assert bsc.FIND_PROMPT in prompt
        entries = []
        for line in prompt.split("THE THINGS\n", 1)[1].splitlines():
            number, thing = line.split(". ", 1)
            quotes = self.found.get(thing)
            entries.append(
                {
                    # A model numbers its entries as it likes: 1 or "2".
                    "n": int(number) if int(number) % 2 else number,
                    "spoken": "yes" if quotes else "no",
                    "quotes": quotes or [],
                }
            )
        return json.dumps({"things": entries})


async def _check(model: Any, field: str = FIELD, document: str = DOCUMENT) -> Any:
    return await bsc.check_blind_spots(document, {bsc.HISTORIAN: field}, model)


def _verdicts(record: Dict[str, Any]) -> Dict[str, str]:
    return {t["thing"]: t["verdict"] for t in record["things"]}


async def test_a_thing_the_document_speaks_of_is_found_with_its_passage() -> None:
    model = Model()

    record = await _check(model)

    assert record["status"] == {bsc.HISTORIAN: "ok"}
    assert _verdicts(record) == {FERRYMEN: bsc.SPOKEN, SCHOOLS: bsc.LEFT_OUT}
    found = record["things"][0]
    assert found["persona"] == bsc.HISTORIAN
    # The document's own words, line break included, and where they stand.
    assert found["quote"] == "the ferrymen lost\n  their income for a whole winter"
    assert DOCUMENT[found["offset"] :].startswith(found["quote"])
    search = model.kind(bsc.FIND_PROMPT)[0]
    assert DOCUMENT in search, "the WHOLE document is searched"
    assert search.index(DOCUMENT) < search.index(bsc.FIND_PROMPT), (
        "the instruction comes after the document: before it, a long document "
        "makes the search overlook things"
    )
    assert len(model.prompts) == 2, "one split, one search: nothing else is paid"


async def test_the_search_reads_the_document_to_its_last_word() -> None:
    """A thing said only at the end of a long document is not an absence.

    The unbounded interpolation this module registers in the prompt census
    (#2908) rests on this: any reading window would cut the last sentence off.
    """
    long_document = "The council talked about the budget again. " * 6000 + DOCUMENT
    model = Model()

    record = await _check(model, document=long_document)

    assert len(long_document) > 250_000
    assert model.kind(bsc.FIND_PROMPT)[0].count(long_document) == 1
    assert _verdicts(record)[FERRYMEN] == bsc.SPOKEN
    assert record["things"][0]["offset"] > 250_000


@pytest.mark.parametrize(
    "quote",
    [
        "the ferrymen went bankrupt that winter",  # the document does not hold it
        "the ferrymen lost […] a whole winter",  # two passages, not one
        "winter",  # a keyword, not a citation
        None,
    ],
)
async def test_a_quote_the_document_does_not_hold_withdraws_nothing(quote: Any) -> None:
    record = await _check(Model(found={FERRYMEN: [quote]}))

    assert _verdicts(record)[FERRYMEN] == bsc.LEFT_OUT


async def test_a_second_passage_is_read_when_the_document_lacks_the_first() -> None:
    model = Model(
        found={
            FERRYMEN: [
                "the ferrymen went bankrupt that winter",
                "the ferrymen lost their income",
            ]
        }
    )

    record = await _check(model)

    assert record["things"][0]["verdict"] == bsc.SPOKEN
    assert record["things"][0]["quote"].startswith("the ferrymen lost")


async def test_things_beyond_the_bound_stay_unread_and_unsearched() -> None:
    names = [f"chose numéro {i}" for i in range(bsc.MAX_THINGS + 2)]
    model = Model(things=names, found={})

    record = await _check(model)

    verdicts = _verdicts(record)
    assert verdicts[names[bsc.MAX_THINGS - 1]] == bsc.LEFT_OUT
    assert verdicts[names[bsc.MAX_THINGS]] == bsc.UNREAD
    assert names[bsc.MAX_THINGS] not in model.kind(bsc.FIND_PROMPT)[0]


async def test_what_could_not_be_checked_is_named_and_leaves_no_thing() -> None:
    async def silent(_prompt: str) -> str:
        return ""

    async def broken(_prompt: str) -> str:
        return "not json"

    async def raising(_prompt: str) -> str:
        raise RuntimeError("route down")

    async def slow(_prompt: str) -> str:
        await asyncio.sleep(5)
        return "{}"

    async def shapeless(_prompt: str) -> str:
        return json.dumps(["left_out"])

    async def status(model: Any, **kwargs: Any) -> str:
        record = await bsc.check_blind_spots(
            kwargs.pop("document", DOCUMENT),
            {bsc.HISTORIAN: kwargs.pop("field", FIELD)},
            model,
            **kwargs,
        )
        assert record["things"] == []
        return record["status"][bsc.HISTORIAN]

    assert await status(silent) == "llm_error"
    assert await status(broken) == "parse_error"
    assert await status(raising) == "llm_error"
    assert await status(shapeless) == "parse_error"
    assert await status(slow, budget_s=0.05) == "timeout"
    assert await status(None) == "no_llm"
    assert await status(Model(), document=" ") == "no_document"
    assert await status(Model(), field="") == "no_field"


async def test_words_around_the_object_do_not_cost_the_check() -> None:
    model = Model()

    async def chatty(prompt: str) -> str:
        return f"Here it is:\n```json\n{await model(prompt)}\n```\nHope this helps."

    record = await _check(chatty)

    assert record["status"] == {bsc.HISTORIAN: "ok"}
    assert _verdicts(record)[FERRYMEN] == bsc.SPOKEN


async def test_one_persona_failing_does_not_cost_the_other_its_check() -> None:
    model = Model()

    async def half(prompt: str) -> str:
        if "champ illisible" in prompt:
            raise RuntimeError("route down")
        return await model(prompt)

    record = await bsc.check_blind_spots(
        DOCUMENT, {bsc.HISTORIAN: "champ illisible", bsc.STRATEGIST: FIELD}, half
    )

    assert record["status"] == {bsc.HISTORIAN: "llm_error", bsc.STRATEGIST: "ok"}
    assert {t["persona"] for t in record["things"]} == {bsc.STRATEGIST}


async def test_the_announced_bound_covers_the_worst_document() -> None:
    """A paid re-draw prints this number before it spends."""

    calls = 0
    model = Model()

    async def malformed_twice(prompt: str) -> str:
        nonlocal calls
        calls += 1
        reply = await model(prompt)
        seen[prompt] = seen.get(prompt, 0) + 1
        return reply if seen[prompt] % bsc.CHECK_ATTEMPTS == 0 else "not json"

    seen: Dict[str, int] = {}
    fields = {persona: f"{FIELD} ({persona})" for persona in bsc.PERSONA_FIELDS}
    await bsc.check_blind_spots(DOCUMENT, fields, malformed_twice, budget_s=30)

    assert calls == bsc.MAX_CALLS


# ---------------------------------------------------------------------------
# What Act III reads
# ---------------------------------------------------------------------------


def _act3_state(**over: Any) -> SimpleNamespace:
    base: Dict[str, Any] = dict(
        raw_text=DOCUMENT,
        identified_arguments={"arg_1": "The ferrymen lost their income."},
        historical_context={"blind_spot": FIELD},
        strategic_read={"blind_spot": "Le coût du chantier."},
    )
    base.update(over)
    return SimpleNamespace(**base)


def _record(*verdicts: str) -> Dict[str, Any]:
    things = []
    for thing, verdict in zip((FERRYMEN, SCHOOLS), verdicts):
        entry = {"persona": bsc.HISTORIAN, "thing": thing, "verdict": verdict}
        if verdict == bsc.SPOKEN:
            entry.update(quote="the ferrymen lost\n  their income", offset=78)
        things.append(entry)
    return {"status": {bsc.HISTORIAN: "ok"}, "things": things}


def _prompt(**over: Any) -> str:
    return build_act3_prompt(build_act3_evidence(_act3_state(**over)))


def test_a_check_that_found_nothing_leaves_the_prompt_byte_identical() -> None:
    control = _prompt()

    assert FIELD in control
    for record in (
        {},
        {"status": {bsc.HISTORIAN: "timeout"}, "things": []},
        _record(bsc.LEFT_OUT, bsc.LEFT_OUT),
        _record(bsc.LEFT_OUT, bsc.UNREAD),
    ):
        assert _prompt(blind_spot_checks=record) == control


def test_a_thing_found_is_withdrawn_and_act_iii_hears_nothing_of_it() -> None:
    control = _prompt()

    prompt = _prompt(blind_spot_checks=_record(bsc.SPOKEN, bsc.LEFT_OUT))

    # The persona's line is the ONLY thing that moves: neither the withdrawn
    # thing nor its passage reaches the writer, who would relay a wrong find.
    assert prompt == control.replace(
        f"  - l'historien : {FIELD}\n", f"  - l'historien : {SCHOOLS}\n"
    )
    assert prompt != control


def test_a_field_whose_every_thing_is_found_reads_as_none_named() -> None:
    prompt = _prompt(blind_spot_checks=_record(bsc.SPOKEN, bsc.SPOKEN))

    assert "  - l'historien : (aucune tache aveugle nommée" in prompt


# ---------------------------------------------------------------------------
# The switch
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("", "withdraw"),
        ("off", "off"),
        (" OFF ", "off"),
        ("withdraw", "withdraw"),
        ("Withdraw", "withdraw"),
        ("Named", "named"),
    ],
)
def test_the_setting_reads_only_its_three_arms(raw: str, expected: str) -> None:
    assert bsc.parse_blind_spot_check_value(raw) == expected


@pytest.mark.parametrize("raw", ["on", "1", "true", "confront"])
def test_an_unknown_setting_is_refused(raw: str) -> None:
    with pytest.raises(ValueError, match=bsc.BLIND_SPOT_CHECK_ENV_VAR):
        bsc.parse_blind_spot_check_value(raw)


def test_the_pipeline_resolver_reads_the_context_then_the_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from argumentation_analysis.orchestration.unified_pipeline import (
        _resolve_blind_spot_check,
    )

    monkeypatch.setenv(bsc.BLIND_SPOT_CHECK_ENV_VAR, "off")
    assert _resolve_blind_spot_check(None) == "off"
    assert _resolve_blind_spot_check({"blind_spot_check": "withdraw"}) == "withdraw"
    monkeypatch.delenv(bsc.BLIND_SPOT_CHECK_ENV_VAR)
    assert _resolve_blind_spot_check({}) == "withdraw"


@pytest.mark.parametrize(
    "context, recorded",
    [
        ({"blind_spot_check": "off"}, ""),
        ({}, "withdraw"),
        ({"blind_spot_check": "named"}, "named"),
    ],
    ids=["off", "nothing named", "named"],
)
async def test_a_run_checks_unless_it_is_told_not_to(
    monkeypatch: pytest.MonkeyPatch, context: Dict[str, str], recorded: str
) -> None:
    """The whole path: the pipeline's setup, Act III's invoker, the state."""
    from argumentation_analysis.core.capability_registry import CapabilityRegistry
    from argumentation_analysis.core.shared_state import UnifiedAnalysisState
    from argumentation_analysis.orchestration import invoke_callables as ic
    from argumentation_analysis.orchestration import unified_pipeline as up
    from argumentation_analysis.orchestration.workflow_dsl import WorkflowBuilder
    from argumentation_analysis.reporting.restitution import act3_conclusion_plugin

    model = Namer({SCHOOLS: ("le maire", "the mayor")})
    sites: List[str] = []
    read: List[Any] = []

    def build(site: str, max_completion_tokens: Optional[int] = None) -> Any:
        sites.append(site)
        return model, ""

    async def conclude(state: Any, llm_callable: Any = None) -> Any:
        read.append(build_act3_evidence(state).historical_blind_spot)
        return act3_conclusion_plugin.Act3Result(narrative="Fin.", status="woven")

    monkeypatch.delenv(bsc.BLIND_SPOT_CHECK_ENV_VAR, raising=False)
    # The check of speaker, parties and place (#3556) runs by default too, on
    # the same callable: this witness counts the calls of its own check only.
    monkeypatch.setenv(speaker_party_check.CHECK_ENV_VAR, "off")
    monkeypatch.setattr(ic, "_build_persona_callable", build)
    monkeypatch.setattr(act3_conclusion_plugin, "build_act3_conclusion", conclude)
    registry = CapabilityRegistry()
    registry.register_service(
        name="act3",
        service_class=type("act3", (), {}),
        capabilities=["act3_conclusion"],
        invoke=ic._invoke_act3_conclusion,
    )
    workflow = (
        WorkflowBuilder("witness")
        .add_phase("act3_conclusion", capability="act3_conclusion")
        .build()
    )
    state = UnifiedAnalysisState(DOCUMENT)
    state.historical_context = {"blind_spot": FIELD}

    await up.run_unified_analysis(
        DOCUMENT,
        custom_workflow=workflow,
        registry=registry,
        context=dict(context),
        state=state,
        create_state=False,
        render_restitution=False,
    )

    assert state.blind_spot_check_armed == recorded
    summary = state.get_state_snapshot(summarize=True)
    assert summary.get("blind_spot_check_armed", "") == recorded
    if not recorded:
        assert sites == [] and model.prompts == []
        assert state.blind_spot_checks == {}
        assert read == [FIELD]
        return
    assert sites == ["blind_spot_check"]
    assert state.blind_spot_checks["status"][bsc.HISTORIAN] == "ok"
    assert state.blind_spot_checks["status"][bsc.STRATEGIST] == "no_field"
    assert read == [SCHOOLS]
    named = [t.get("actor_named") for t in state.blind_spot_checks["things"]]
    assert named == ([None, True] if recorded == "named" else [None, None])


# ---------------------------------------------------------------------------
# The named arm: does the document name the actor of a thing kept on the list?
# ---------------------------------------------------------------------------


class Namer(Model):
    """The scripted model, which also answers the naming question."""

    def __init__(self, actors: Dict[str, Any], **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.actors = actors

    async def __call__(self, prompt: str) -> str:
        if bsc.NAMED_PROMPT not in prompt:
            return await super().__call__(prompt)
        self.prompts.append(prompt)
        entries = []
        for line in prompt.split("THE THINGS\n", 1)[1].splitlines():
            number, thing = line.split(". ", 1)
            if thing in self.actors:
                actor, words = self.actors[thing]
                entries.append({"n": int(number), "actor": actor, "words": words})
        return json.dumps({"things": entries})


async def _named(model: Any, **kwargs: Any) -> Dict[str, Any]:
    return await bsc.check_blind_spots(
        kwargs.get("document", DOCUMENT),
        {bsc.STRATEGIST: FIELD},
        model,
        name_actors=True,
    )


async def test_a_thing_kept_says_that_the_document_names_its_actor() -> None:
    model = Namer({SCHOOLS: ("le maire", "the mayor")})

    record = await _named(model)

    spoken, kept = record["things"]
    assert record["naming"] == "ok"
    assert kept["actor"] == "le maire" and kept["actor_named"] is True
    assert kept["actor_words"] == "the mayor"
    assert DOCUMENT[kept["actor_offset"] :].startswith("the mayor")
    assert "actor" not in spoken, "a thing withdrawn is not listed: not asked"
    asked = model.kind(bsc.NAMED_PROMPT)
    assert len(asked) == 1 and DOCUMENT in asked[0]
    assert FERRYMEN not in asked[0]
    assert asked[0].index(DOCUMENT) < asked[0].index(bsc.NAMED_PROMPT)


@pytest.mark.parametrize(
    "actor, words, expected",
    [
        ("les enseignants", "", {"actor": "les enseignants", "actor_named": False}),
        ("", "", {"actor": ""}),
        # words the document does not hold settle nothing
        ("le préfet", "the prefect", {"actor": "le préfet"}),
        # "men" stands inside "ferrymen": a name is read as whole words only
        ("les hommes", "men", {"actor": "les hommes"}),
    ],
)
async def test_what_the_record_says_of_an_actor(
    actor: str, words: str, expected: Dict[str, Any]
) -> None:
    record = await _named(Namer({SCHOOLS: (actor, words)}))

    kept = record["things"][1]
    assert {k: v for k, v in kept.items() if k.startswith("actor")} == expected


async def test_a_name_inside_a_word_is_passed_over_for_the_whole_word() -> None:
    document = DOCUMENT + " Two men waited."

    record = await _named(Namer({SCHOOLS: ("les hommes", "men")}), document=document)

    kept = record["things"][1]
    assert kept["actor_offset"] == document.index("Two men") + 4


async def test_a_naming_call_that_fails_leaves_the_check_as_it_was() -> None:
    model = Model()

    async def broken(prompt: str) -> str:
        return "not json" if bsc.NAMED_PROMPT in prompt else await model(prompt)

    record = await _named(broken)

    assert record["naming"] == "parse_error"
    assert _verdicts(record) == {FERRYMEN: bsc.SPOKEN, SCHOOLS: bsc.LEFT_OUT}
    assert all("actor" not in thing for thing in record["things"])


async def test_without_the_arm_nothing_more_is_asked_or_written() -> None:
    model = Namer({SCHOOLS: ("le maire", "the mayor")})

    record = await _check(model)

    assert model.kind(bsc.NAMED_PROMPT) == []
    assert set(record) == {"status", "things"}


def test_act_iii_reads_the_same_prompt_with_the_actors_on_the_record() -> None:
    record = _record(bsc.SPOKEN, bsc.LEFT_OUT)
    control = _prompt(blind_spot_checks=record)
    record["things"][1].update(actor="le maire", actor_named=True, actor_words="x")
    record["naming"] = "ok"

    assert _prompt(blind_spot_checks=record) == control


def test_each_arm_announces_its_calls() -> None:
    assert bsc.blind_spot_check_calls("off") == 0
    assert bsc.blind_spot_check_calls("withdraw") == bsc.MAX_CALLS
    assert bsc.blind_spot_check_calls("named") == bsc.MAX_CALLS + bsc.CHECK_ATTEMPTS


# ---------------------------------------------------------------------------
# The cap: a field never ends inside a word
# ---------------------------------------------------------------------------


def test_a_field_under_the_cap_is_untouched() -> None:
    assert bsc.cap_blind_spot("  Le coût du chantier. ") == "Le coût du chantier."
    assert bsc.cap_blind_spot(None) == ""


def test_a_field_over_the_cap_ends_on_its_last_whole_sentence() -> None:
    whole = ("Une phrase entière qui se tient. " * 9).strip()
    text = f"{whole} Une dernière phrase {'interminable ' * 20}"

    capped = bsc.cap_blind_spot(text)

    assert capped == f"{whole} […]"
    assert len(capped) <= bsc.BLIND_SPOT_CAP


def test_a_single_long_sentence_ends_on_a_whole_word() -> None:
    text = "passeurs " * 80

    capped = bsc.cap_blind_spot(text)

    assert len(capped) <= bsc.BLIND_SPOT_CAP
    assert set(capped.removesuffix(" […]").split()) == {"passeurs"}
