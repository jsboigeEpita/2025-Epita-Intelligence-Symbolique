"""Witnesses for the personas' blind-spot check (#3748).

An invented document and invented fields. The model is a scripted double: it
answers by the prompt it receives, so a prompt that stopped carrying the
document, the things or the passage would change the answer. No network, no JVM.
"""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace
from typing import Any, Callable, Dict, List, Optional

import pytest

from argumentation_analysis.agents.core.context import blind_spot_check as bsc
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
        vote: Callable[[str, int], str] = lambda prompt, n: "yes",
    ) -> None:
        self.things = things
        self.found = (
            {FERRYMEN: ["the ferrymen lost their income for a whole winter"]}
            if found is None
            else found
        )
        self.vote = vote
        self.prompts: List[str] = []

    def kind(self, instruction: str) -> List[str]:
        return [p for p in self.prompts if instruction in p]

    async def __call__(self, prompt: str) -> str:
        self.prompts.append(prompt)
        if prompt.startswith(bsc.SPLIT_PROMPT):
            return json.dumps({"left_out": list(self.things)})
        if bsc.FIND_PROMPT in prompt:
            listed = prompt.split("THE THINGS\n", 1)[1].splitlines()
            entries = []
            for line in listed:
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
        count = len(self.kind(bsc.CONFIRM_PROMPT))
        return json.dumps({"says": "…", "answer": self.vote(prompt, count)})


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
    votes = model.kind(bsc.CONFIRM_PROMPT)
    assert len(votes) == bsc.VOTES
    assert f"[[[{found['quote']}]]]" in votes[0], "the vote reads the passage in place"


async def test_one_vote_against_leaves_the_thing_where_it_was() -> None:
    record = await _check(Model(vote=lambda _p, n: "no" if n == 2 else "yes"))

    assert _verdicts(record)[FERRYMEN] == bsc.UNCONFIRMED


@pytest.mark.parametrize(
    "quote",
    [
        "the ferrymen went bankrupt that winter",  # the document does not hold it
        "the ferrymen lost […] a whole winter",  # two passages, not one
        "winter",  # a keyword, not a citation
        None,
    ],
)
async def test_a_quote_the_document_does_not_hold_is_never_voted(quote: Any) -> None:
    model = Model(found={FERRYMEN: [quote]})

    record = await _check(model)

    assert _verdicts(record)[FERRYMEN] == bsc.LEFT_OUT
    assert model.kind(bsc.CONFIRM_PROMPT) == []


async def test_a_second_passage_is_read_when_the_first_is_not_confirmed() -> None:
    model = Model(
        found={
            FERRYMEN: [
                "The bridge was closed for repairs",
                "the ferrymen lost their income",
            ]
        },
        vote=lambda prompt, _n: "no" if "[[[The bridge" in prompt else "yes",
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
    names = [f"chose numéro {i}" for i in range(bsc.MAX_THINGS)]
    model = Model(
        things=names,
        found={n: ["The bridge was closed", "the ferrymen lost their"] for n in names},
        vote=lambda _p, _n: "no",
    )

    async def malformed_twice(prompt: str) -> str:
        nonlocal calls
        calls += 1
        reply = await model(prompt)
        seen[prompt] = seen.get(prompt, 0) + 1
        return reply if seen[prompt] % bsc.CHECK_ATTEMPTS == 0 else "not json"

    seen: Dict[str, int] = {}
    fields = {persona: f"{FIELD} ({persona})" for persona in bsc.PERSONA_FIELDS}
    await bsc.check_blind_spots(DOCUMENT, fields, malformed_twice, budget_s=30)

    assert 0 < calls <= bsc.MAX_CALLS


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
    assert bsc.SPOKEN_BLOCK_HEAD not in control
    assert bsc.SPOKEN_CONSIGNE not in control
    for record in (
        {},
        {"status": {bsc.HISTORIAN: "timeout"}, "things": []},
        _record(bsc.LEFT_OUT, bsc.LEFT_OUT),
        _record(bsc.UNCONFIRMED, bsc.UNREAD),
    ):
        assert _prompt(blind_spot_checks=record) == control


def test_a_thing_found_moves_to_the_other_list_with_its_passage() -> None:
    prompt = _prompt(blind_spot_checks=_record(bsc.SPOKEN, bsc.LEFT_OUT))

    left_out, spoken = prompt.split(bsc.SPOKEN_BLOCK_HEAD, 1)
    assert FIELD not in prompt, "the persona's sentence still makes the refuted claim"
    assert f"  - l'historien : {SCHOOLS}\n" in left_out
    assert FERRYMEN not in left_out
    assert (
        f"  - {FERRYMEN} (relevé par l'historien) : le texte en parle — "
        "« the ferrymen lost their income »\n"
    ) in spoken
    assert bsc.SPOKEN_CONSIGNE in spoken
    assert "le stratège : Le coût du chantier." in left_out, "the other field stands"


def test_a_field_whose_every_thing_is_found_reads_as_none_named() -> None:
    prompt = _prompt(blind_spot_checks=_record(bsc.SPOKEN, bsc.SPOKEN))

    assert "  - l'historien : (aucune tache aveugle nommée" in prompt


# ---------------------------------------------------------------------------
# The switch
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("raw", ["", "off", " OFF ", "confront", "Confront"])
def test_the_setting_reads_only_its_two_arms(raw: str) -> None:
    expected = "confront" if raw.strip().lower() == "confront" else "off"

    assert bsc.parse_blind_spot_check_value(raw) == expected


@pytest.mark.parametrize("raw", ["on", "1", "true"])
def test_an_unknown_setting_is_refused(raw: str) -> None:
    with pytest.raises(ValueError, match=bsc.BLIND_SPOT_CHECK_ENV_VAR):
        bsc.parse_blind_spot_check_value(raw)


def test_the_pipeline_resolver_reads_the_context_then_the_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from argumentation_analysis.orchestration.unified_pipeline import (
        _resolve_blind_spot_check,
    )

    monkeypatch.setenv(bsc.BLIND_SPOT_CHECK_ENV_VAR, "confront")
    assert _resolve_blind_spot_check(None) == "confront"
    assert _resolve_blind_spot_check({"blind_spot_check": "off"}) == "off"
    monkeypatch.delenv(bsc.BLIND_SPOT_CHECK_ENV_VAR)
    assert _resolve_blind_spot_check({}) == "off"


@pytest.mark.parametrize("arm, recorded", [("off", ""), ("confront", "confront")])
async def test_a_run_records_the_arm_and_only_the_armed_run_checks(
    monkeypatch: pytest.MonkeyPatch, arm: str, recorded: str
) -> None:
    """The whole path: the pipeline's setup, Act III's invoker, the state."""
    from argumentation_analysis.core.capability_registry import CapabilityRegistry
    from argumentation_analysis.core.shared_state import UnifiedAnalysisState
    from argumentation_analysis.orchestration import invoke_callables as ic
    from argumentation_analysis.orchestration import unified_pipeline as up
    from argumentation_analysis.orchestration.workflow_dsl import WorkflowBuilder
    from argumentation_analysis.reporting.restitution import act3_conclusion_plugin

    model = Model()
    sites: List[str] = []
    read: List[Any] = []

    def build(site: str, max_completion_tokens: Optional[int] = None) -> Any:
        sites.append(site)
        return model, ""

    async def conclude(state: Any, llm_callable: Any = None) -> Any:
        read.append(build_act3_evidence(state).spoken_blind_spots)
        return act3_conclusion_plugin.Act3Result(narrative="Fin.", status="woven")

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
        context={"blind_spot_check": arm},
        state=state,
        create_state=False,
        render_restitution=False,
    )

    assert state.blind_spot_check_armed == recorded
    summary = state.get_state_snapshot(summarize=True)
    assert summary.get("blind_spot_check_armed", "") == recorded
    if arm == "off":
        assert sites == [] and model.prompts == []
        assert state.blind_spot_checks == {}
        assert read == [()]
        return
    assert sites == ["blind_spot_check"]
    assert state.blind_spot_checks["status"][bsc.HISTORIAN] == "ok"
    assert state.blind_spot_checks["status"][bsc.STRATEGIST] == "no_field"
    assert [thing for _label, thing, _passage in read[0]] == [FERRYMEN]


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
