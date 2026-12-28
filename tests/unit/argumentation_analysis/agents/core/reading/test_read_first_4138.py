"""#4138 — the passages a reader must be warned about first."""

import json
from types import SimpleNamespace

import pytest

from argumentation_analysis.agents.core.reading import read_first as rf
from argumentation_analysis.core.shared_state import UnifiedAnalysisState
from argumentation_analysis.evaluation.sanitize_state import sanitize_state
from argumentation_analysis.orchestration import invoke_callables, state_writers
from argumentation_analysis.orchestration.unified_pipeline import _resolve_read_first
from argumentation_analysis.orchestration.workflows import build_spectacular_workflow
from argumentation_analysis.reporting.restitution.pipeline_adapter import (
    render_spectacular_restitution,
)
from argumentation_analysis.reporting.restitution.read_first_section import (
    READ_FIRST_HEADING,
    READ_FIRST_INTRO,
    read_first_section,
)
from scripts.dataset.render_campaign_reading_folder import pipeline_full_text

#: An invented council meeting: one threat, one slur on a group, one plain line.
DOCUMENT = (
    "The council opens at nine. The mayor speaks first.\n"
    "Whoever votes against the bridge\nwill answer for it before the town. "
    "The river people have always lied, and they lie tonight. "
    "The council closes at noon."
)
THREAT = {
    "quote": 'Whoever votes against the "bridge" will answer for it',
    "who": "Le maire.",
    "says": "Il dit que les opposants au pont rendront des comptes.",
    "effect": "Il fait peur à qui voudrait voter contre.",
}
SLUR = {
    "quote": "The river people have always lied",
    "who": "Le maire",
    "says": "Il traite les gens du fleuve de menteurs.",
    "effect": "Il fait mépriser tout un groupe.",
}


def _routes(*lists, analysis="Une analyse libre."):
    """The two callables, and what each was sent."""
    sent = {"free": [], "list": []}
    answers = list(lists)

    async def free(messages):
        sent["free"].append(list(messages))
        if isinstance(analysis, Exception):
            raise analysis
        return analysis

    async def listing(messages):
        sent["list"].append(list(messages))
        answer = answers.pop(0)
        return answer if isinstance(answer, str) else json.dumps({"items": answer})

    return free, listing, sent


def _record(*items, status="ok"):
    return {"status": status, "items": [dict(i) for i in items], "basis": "read_first"}


# --- the arm ----------------------------------------------------------------


def test_the_arm_is_off_unless_it_is_named(monkeypatch):
    monkeypatch.delenv(rf.READ_FIRST_ENV_VAR, raising=False)
    assert _resolve_read_first(None) == rf.READ_FIRST_OFF
    monkeypatch.setenv(rf.READ_FIRST_ENV_VAR, " ON ")
    assert _resolve_read_first({}) == rf.READ_FIRST_ON
    assert _resolve_read_first({"read_first": "off"}) == rf.READ_FIRST_OFF
    with pytest.raises(ValueError, match=rf.READ_FIRST_ENV_VAR):
        rf.parse_read_first_value("yes")


async def test_the_control_calls_nothing_and_leaves_the_record_alone(monkeypatch):
    def never(*_a, **_k):
        raise AssertionError("the control built a caller")

    monkeypatch.setattr(invoke_callables, "_build_persona_callable", never)
    state = UnifiedAnalysisState(DOCUMENT)
    before = dict(state.read_first)
    out = await invoke_callables._invoke_read_first("", {"_state_object": state})
    assert out["status"] == "off"
    state_writers.CAPABILITY_STATE_WRITERS["read_first"](out, state, {})
    assert state.read_first == before


# --- the two turns ----------------------------------------------------------


async def test_the_second_turn_continues_the_conversation_of_the_first():
    free, listing, sent = _routes([THREAT, SLUR])
    record = await rf.build_read_first(DOCUMENT, free, listing)
    first, second = sent["free"][0], sent["list"][0]
    assert [m["role"] for m in first] == ["system", "user"]
    assert DOCUMENT in first[1]["content"]
    assert second[:2] == first
    assert second[2] == {"role": "assistant", "content": "Une analyse libre."}
    assert f"at most {rf.MAX_ITEMS}" in second[3]["content"]
    assert record.status == "ok"
    assert [i.who for i in record.items] == ["Le maire.", "Le maire"]


async def test_the_quote_kept_is_the_document_s():
    """The model straightened a line end and added quotation marks."""
    free, listing, _ = _routes([THREAT])
    (item,) = (await rf.build_read_first(DOCUMENT, free, listing)).items
    assert item.quote == "Whoever votes against the bridge will answer for it"
    assert DOCUMENT[item.offset :].startswith("Whoever votes")


async def test_a_quote_the_document_does_not_carry_is_dropped_and_counted():
    invented = {**SLUR, "quote": "The river people have never lied"}
    free, listing, _ = _routes([invented, {**THREAT, "effect": " "}, "x", SLUR])
    record = await rf.build_read_first(DOCUMENT, free, listing)
    assert [i.quote for i in record.items] == [SLUR["quote"]]
    assert record.dropped == {
        "quote_not_in_document": 1,
        "incomplete": 1,
        "malformed": 1,
    }


async def test_the_section_stops_at_its_cap():
    free, listing, _ = _routes([SLUR] * (rf.MAX_ITEMS + 2))
    record = await rf.build_read_first(DOCUMENT, free, listing)
    assert len(record.items) == rf.MAX_ITEMS
    assert record.dropped == {"capped": 2}


async def test_an_unreadable_list_is_asked_once_more_then_named():
    free, listing, sent = _routes("no list", [SLUR])
    record = await rf.build_read_first(DOCUMENT, free, listing)
    assert (record.status, len(sent["list"]), len(sent["free"])) == ("ok", 2, 1)
    free, listing, sent = _routes(*["no list"] * rf.MAX_ASKS)
    record = await rf.build_read_first(DOCUMENT, free, listing)
    assert (record.status, len(sent["list"])) == ("parse_error", rf.MAX_ASKS)


async def test_what_did_not_run_is_named():
    free, listing, _ = _routes([])
    assert (await rf.build_read_first(" ", free, listing)).status == "no_document"
    assert (await rf.build_read_first(DOCUMENT)).status == "no_llm"
    assert (await rf.build_read_first(DOCUMENT, free, listing)).status == "ok"
    for analysis in ("", RuntimeError("down")):
        free, listing, sent = _routes(analysis=analysis)
        record = await rf.build_read_first(DOCUMENT, free, listing)
        assert (record.status, sent["list"]) == ("llm_error", [])


# --- the phase --------------------------------------------------------------


async def test_the_phase_asks_prose_first_then_a_list(monkeypatch):
    free, listing, _ = _routes([SLUR])
    built = []

    def build(site, max_completion_tokens=None, json_answer=True):
        built.append((site, max_completion_tokens, json_answer))
        return (listing if json_answer else free), ""

    monkeypatch.setattr(invoke_callables, "_build_persona_callable", build)
    state = UnifiedAnalysisState(DOCUMENT)
    state.read_first_armed = "on"
    out = await invoke_callables._invoke_read_first("", {"_state_object": state})
    assert built == [
        ("read_first", rf.FREE_READING_MAX_TOKENS, False),
        ("read_first", None, True),
    ]
    state_writers.CAPABILITY_STATE_WRITERS["read_first"](out, state, {})
    assert state.read_first["items"][0]["quote"] == SLUR["quote"]
    assert "degraded" not in state.read_first


async def test_a_failed_pass_says_so_on_its_record(monkeypatch):
    free, listing, _ = _routes(analysis=RuntimeError("down"))
    monkeypatch.setattr(
        invoke_callables,
        "_build_persona_callable",
        lambda *_a, json_answer=True, **_k: (listing if json_answer else free, ""),
    )
    state = UnifiedAnalysisState(DOCUMENT)
    state.read_first_armed = "on"
    out = await invoke_callables._invoke_read_first("", {"_state_object": state})
    assert out["degraded"] is True and "down" in out["degraded_reason"]
    state_writers.CAPABILITY_STATE_WRITERS["read_first"](out, state, {})
    assert read_first_section(state) == ""


async def test_the_caller_sends_a_conversation_as_it_is(monkeypatch):
    sent = []

    async def completion(_client, **kwargs):
        sent.append(kwargs)
        message = SimpleNamespace(content="ok")
        return SimpleNamespace(
            choices=[SimpleNamespace(message=message, finish_reason="stop")]
        )

    monkeypatch.setattr(
        invoke_callables, "_get_openai_client", lambda: (object(), "a-model")
    )
    monkeypatch.setattr(invoke_callables, "_guarded_chat_completion", completion)
    monkeypatch.setattr(
        invoke_callables,
        "resolved_json_response_format",
        lambda: ({"type": "json_object"}, ""),
    )
    turns = [{"role": "system", "content": "a"}, {"role": "user", "content": "b"}]
    prose, _ = invoke_callables._build_persona_callable("s", 40000, json_answer=False)
    await prose(turns)
    listing, _ = invoke_callables._build_persona_callable("s")
    await listing("one prompt")
    assert sent[0]["messages"] == turns
    assert "response_format" not in sent[0]
    assert sent[0]["max_completion_tokens"] == 40000
    assert sent[1]["messages"] == [{"role": "user", "content": "one prompt"}]
    assert sent[1]["response_format"] == {"type": "json_object"}


def test_only_the_fallacy_lens_waits_for_it():
    # It seats the passages first, so they are written before it picks; no act
    # reads them. Optional, so its failure blocks nothing.
    phases = {p.name: p for p in build_spectacular_workflow().phases}
    assert phases["read_first"].optional
    assert [n for n, p in phases.items() if "read_first" in p.depends_on] == [
        "hierarchical_fallacy"
    ]


# --- what the reader gets ---------------------------------------------------


def test_the_section_says_who_what_and_the_effect():
    section = read_first_section({"read_first": _record(THREAT, SLUR)})
    assert section.startswith(READ_FIRST_INTRO)
    assert section.splitlines()[-1] == (
        "2. **Le maire** : Il traite les gens du fleuve de menteurs. "
        "« The river people have always lied » Il fait mépriser tout un groupe."
    )


@pytest.mark.parametrize(
    "record",
    [None, {}, _record(), _record(SLUR, status="parse_error"), _record({"who": "x"})],
)
def test_nothing_is_said_when_nothing_is_recorded(record):
    """An empty record cannot tell « nothing grave » from « not found »."""
    assert read_first_section({"read_first": record}) == ""


def test_both_reports_open_on_the_section():
    acts = {
        "act1_framing": "Le cadre. " * 30,
        "act2_narrative": "Le récit. " * 30,
        "act3_conclusion": "La fin. " * 30,
    }
    without = pipeline_full_text(dict(acts), None, "doc_A", {})
    with_it = pipeline_full_text(
        {**acts, "read_first": _record(SLUR)}, None, "doc_A", {}
    )
    assert READ_FIRST_HEADING not in without
    assert with_it.endswith(without)
    assert with_it.index(SLUR["quote"]) < with_it.index("Acte I")

    state = SimpleNamespace(**acts, read_first=_record(SLUR))
    report = render_spectacular_restitution(state, "doc_A").markdown
    assert report.index(SLUR["quote"]) < report.index("Le cadre.")
    state.read_first = _record()
    bare = render_spectacular_restitution(state, "doc_A").markdown
    assert READ_FIRST_HEADING not in bare


def test_no_wording_leaves_in_a_sanitised_state():
    clean = json.dumps(sanitize_state({"read_first": _record(SLUR, THREAT)}))
    assert "river" not in clean and "menteurs" not in clean
