"""#4114 — the whole-document reading handed to the three act writers."""

import asyncio
import inspect
import json
from types import SimpleNamespace

import pytest

from argumentation_analysis.evaluation.sanitize_state import sanitize_state
from argumentation_analysis.orchestration import invoke_callables
from argumentation_analysis.orchestration.unified_pipeline import _resolve_acts_read
from argumentation_analysis.reporting.restitution import document_reading as dr
from scripts.panel.act_replay_live import check_call_bound

PROMPT = "Tu es l'auteur de l'ACTE I.\n  - règle {{gardée}} telle quelle\n"

#: An invented council meeting: 60 filler sentences between two edges.
DOCUMENT = (
    "The council opens at nine. "
    + " ".join(f"Clause number {n} is read aloud." for n in range(60))
    + " The mayor concedes that the bridge costs more. The council closes at noon."
)


def _line(heading, finding="Un constat.", quote="Clause number 7 is read aloud."):
    return {"rubrique": heading, "constat": finding, "citation": quote}


GOOD = [
    _line("OUVERTURE", "Le conseil s'ouvre.", "The council opens at nine."),
    _line("FERMETURE", "Le conseil se ferme.", "The council closes at noon."),
    _line("CADRE", "Le document ne dit pas la date.", ""),
    _line("RÉPONSES", "Le maire admet le surcoût.", "concedes that the bridge"),
]


def _state(armed="reading", raw_text=DOCUMENT):
    return SimpleNamespace(
        acts_read_armed=armed, raw_text=raw_text, document_reading={}
    )


def _asker(*answers):
    """A caller that gives each answer in turn, and counts its calls."""
    calls = []

    async def ask(prompt):
        calls.append(prompt)
        answer = answers[min(len(calls), len(answers)) - 1]
        if isinstance(answer, Exception):
            raise answer
        return answer if isinstance(answer, str) else json.dumps({"lecture": answer})

    return ask, calls


# --- the control ------------------------------------------------------------


async def test_the_control_sends_the_prompt_as_built_and_asks_nothing():
    def never():
        raise AssertionError("the control built a caller")

    assert await dr.act_prompt(_state(""), PROMPT, never) is PROMPT
    assert await dr.act_prompt(SimpleNamespace(), PROMPT, never) is PROMPT


# --- the block --------------------------------------------------------------


async def test_the_reading_follows_the_whole_prompt_as_data():
    ask, calls = _asker(GOOD)
    state = _state()
    sent = await dr.act_prompt(state, PROMPT, lambda: ask)
    assert sent.startswith(PROMPT)
    block = sent[len(PROMPT) :]
    assert block.index(dr.BLOCK_LABEL) < block.index("OUVERTURE") < block.index("CADRE")
    assert "« The council opens at nine. »" in block
    assert "premiers mots du document : « The council opens at nine. Clause" in block
    assert "closes at noon. »" in block
    assert len(calls) == 1 and calls[0].index(DOCUMENT) < calls[0].index("rubrique")
    assert state.document_reading["status"] == "ok"
    assert len(state.document_reading["lines"]) == 4


async def test_the_block_cannot_open_a_template():
    ask, _ = _asker([_line("THÈSE", quote="avant {{$x}} après")])
    state = _state(raw_text="avant {{$x}} après")
    sent = await dr.act_prompt(state, "p", lambda: ask)
    assert "{{" not in sent


# --- what the document does not bear out ------------------------------------


@pytest.mark.parametrize(
    "line",
    [
        _line("DÉROULÉ", quote="The mayor resigns on the spot."),
        _line("THÈSE", "Le document ne propose rien.", ""),
        _line("OUVERTURE", "S'ouvre sur le pont.", "concedes that the bridge"),
        _line("FERMETURE", "Se ferme à neuf heures.", "The council opens at nine."),
        _line("AVIS"),
        _line("DÉROULÉ", finding=" "),
    ],
    ids=["invented", "bare_absence", "opening", "closing", "heading", "empty"],
)
def test_a_line_the_document_does_not_bear_out_falls(line):
    assert dr.checked_lines([line], DOCUMENT) == ([], 1)


def test_the_setting_may_say_that_the_document_is_silent():
    kept, dropped = dr.checked_lines([_line("CADRE", "Date non donnée.", "")], DOCUMENT)
    assert dropped == 0 and kept[0]["quote"] == ""


async def test_a_reading_that_loses_too_much_is_asked_once_more():
    poor = GOOD[:1] + [_line("DÉROULÉ", quote=f"never said {n}") for n in range(3)]
    ask, calls = _asker(poor, GOOD)
    record = await dr.read_document(DOCUMENT, ask)
    assert len(calls) == dr.MAX_READING_CALLS == record["calls"]
    assert (len(record["lines"]), record["dropped"]) == (4, 0)


async def test_the_second_answer_is_not_kept_when_it_is_worse():
    poor = GOOD[:2] + [_line("DÉROULÉ", quote=f"never said {n}") for n in range(3)]
    ask, _ = _asker(poor, "rien")
    record = await dr.read_document(DOCUMENT, ask)
    assert (record["status"], len(record["lines"])) == ("ok", 2)


# --- a failed reading -------------------------------------------------------


@pytest.mark.parametrize(
    "answer, status",
    [("Je préfère résumer.", "unreadable"), (RuntimeError("x"), "call_failed")],
)
async def test_a_failed_reading_is_recorded_and_the_prompt_goes_as_built(
    answer, status
):
    ask, calls = _asker(answer)
    state = _state()
    assert await dr.act_prompt(state, PROMPT, lambda: ask) == PROMPT
    assert state.document_reading["status"] == status
    assert len(calls) == dr.MAX_READING_CALLS


async def test_no_route_is_named():
    state = _state()
    assert await dr.act_prompt(state, PROMPT, lambda: None) == PROMPT
    assert state.document_reading["status"] == "no_llm"


async def test_an_armed_run_without_a_document_raises():
    with pytest.raises(ValueError, match="no document"):
        await dr.act_prompt(_state(raw_text="  "), PROMPT, lambda: None)


# --- one reading per report -------------------------------------------------


async def test_acts_side_by_side_share_one_reading():
    ask, calls = _asker(GOOD)

    async def slow(prompt):
        await asyncio.sleep(0.01)
        return await ask(prompt)

    state = _state()
    sent = await asyncio.gather(
        *(dr.act_prompt(state, f"acte {n}", lambda: slow) for n in range(3))
    )
    assert len(calls) == 1
    assert all(dr.BLOCK_LABEL in text for text in sent)
    assert await dr.act_prompt(state, "relance", lambda: slow) and len(calls) == 1
    assert not dr._RUNNING


async def test_an_act_stopped_by_its_budget_leaves_the_reading_to_the_others():
    ask, calls = _asker(GOOD)

    async def slow(prompt):
        await asyncio.sleep(0.05)
        return await ask(prompt)

    state = _state()
    first = asyncio.ensure_future(dr.act_prompt(state, "a", lambda: slow))
    second = asyncio.ensure_future(dr.act_prompt(state, "b", lambda: slow))
    await asyncio.sleep(0.01)
    first.cancel()
    assert dr.BLOCK_LABEL in await second
    assert len(calls) == 1


# --- the arm ----------------------------------------------------------------


def test_the_arm_is_named_closed_and_read_at_setup(monkeypatch):
    monkeypatch.delenv(dr.ACTS_READ_ENV_VAR, raising=False)
    assert _resolve_acts_read(None) == "records"
    monkeypatch.setenv(dr.ACTS_READ_ENV_VAR, "reading")
    assert _resolve_acts_read(None) == "reading"
    assert _resolve_acts_read({"acts_read": "records"}) == "records"
    assert dr.acts_read_state_value("records") == ""
    assert dr.acts_read_state_value("reading") == "reading"
    with pytest.raises(ValueError, match=dr.ACTS_READ_ENV_VAR):
        dr.parse_acts_read_value("document")


@pytest.mark.parametrize(
    "invoker",
    ["_invoke_act1_framing", "_invoke_act2_narrative", "_invoke_act3_conclusion"],
)
def test_every_act_sends_its_prompt_through_the_seam(invoker):
    source = inspect.getsource(getattr(invoke_callables, invoker))
    assert source.count("await act_prompt(state, prompt, _document_reader)") == 1
    assert source.count("prompt=sent") == 1
    assert "prompt=prompt" not in source


def test_the_replay_counts_the_readings_calls():
    assert check_call_bound({"acts_read": "reading"}) == dr.MAX_READING_CALLS
    assert check_call_bound({"acts_read": "records"}) == 0
    both = check_call_bound({"acts_read": "reading", "blind_spot_check": "withdraw"})
    assert both > dr.MAX_READING_CALLS


def test_the_export_keeps_the_count_and_no_word_of_the_reading():
    kept, _ = dr.checked_lines(GOOD, DOCUMENT)
    record = {"status": "ok", "lines": kept, "dropped": 1, "calls": 1}
    out = json.dumps(sanitize_state({"document_reading": record}), ensure_ascii=False)
    assert "council" not in out and "surcoût" not in out
    assert '"lines_count": 4' in out
