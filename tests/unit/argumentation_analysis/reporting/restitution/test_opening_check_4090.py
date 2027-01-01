"""#4090 — what an act places at the opening of the document is checked."""

import inspect
import json
from types import SimpleNamespace

import pytest

from argumentation_analysis.evaluation.sanitize_state import sanitize_state
from argumentation_analysis.orchestration import invoke_callables, state_writers
from argumentation_analysis.orchestration.unified_pipeline import _resolve_opening_check
from argumentation_analysis.reporting.restitution import opening_check as oc
from scripts.panel.act_replay_live import check_call_bound, recorded_payload

#: An invented council meeting. The bridge comes in the middle of it.
DOCUMENT = (
    "The council opens at nine. "
    + " ".join(f"Clause number {n} is read aloud." for n in range(60))
    + " The mayor concedes that the bridge costs more. The council closes at noon."
)
FALSE = "Le texte s'ouvre sur une concession : le pont coûte plus cher."
TRUE = "Le discours commence par une annonce : la séance débute à neuf heures."


def _state(armed="withdraw", raw_text=DOCUMENT):
    return SimpleNamespace(opening_check_armed=armed, raw_text=raw_text)


def _asker(answer=None):
    """A caller that finds the bridge elsewhere, or gives ``answer`` each time."""
    calls = []

    async def ask(prompt):
        calls.append(prompt)
        if isinstance(answer, Exception):
            raise answer
        if answer is not None:
            return answer
        figure = "non" if "« Le texte s'ouvre sur une concession" in prompt else "oui"
        return json.dumps({"passage": None, "figure": figure})

    return ask, calls


# --- the control ------------------------------------------------------------


async def test_the_control_returns_the_act_as_written_and_asks_nothing():
    def never():
        raise AssertionError("the control built a caller")

    for state in (_state(""), SimpleNamespace()):
        assert await oc.checked_act(state, "act2_narrative", FALSE, never) is FALSE
        assert not hasattr(state, "opening_checks")


async def test_an_act_that_places_nothing_asks_nothing():
    def never():
        raise AssertionError("no sentence, and a caller was built")

    text = "Le texte présente une concession."
    state = _state()
    assert await oc.checked_act(state, "act1_framing", text, never) == text
    assert state.opening_checks["acts"]["act1_framing"]["sentences"] == 0


# --- a refused sentence -----------------------------------------------------


async def test_a_refused_sentence_loses_its_place_and_nothing_else_moves():
    act = f"### Le fil\n\n{FALSE} Elle pèse peu.\n\n{TRUE} Puis vient la suite."
    ask, calls = _asker()
    state = _state()
    printed = await oc.checked_act(state, "act2_narrative", act, lambda: ask)
    assert printed == act.replace("s'ouvre sur une", "présente une")
    assert len(calls) == 2
    assert state.opening_checks["acts"]["act2_narrative"] == {
        "sentences": 2,
        "at_start": 1,
        "elsewhere": 1,
        "unread": 0,
    }
    assert [s["sentence"] for s in state.opening_checks["sentences"]] == [FALSE, TRUE]


async def test_the_question_shows_the_first_tenth_then_the_sentence():
    ask, calls = _asker()
    long_text = "The council opens at nine. " * 400 + "The bridge costs more."
    await oc.checked_act(_state(raw_text=long_text), "a", FALSE, lambda: ask)
    head = long_text[: len(long_text) // 10]
    assert head in calls[0] and "bridge" not in calls[0]
    assert calls[0].index(head) < calls[0].index(FALSE) < calls[0].index("figure-t-il")


def test_a_short_document_shows_at_least_a_paragraph():
    assert len(oc.document_start("a" * 1000)) == oc.HEAD_MIN_CHARS
    assert oc.document_start("court") == "court"


@pytest.mark.parametrize(
    "written, printed",
    [
        ("Le texte s'ouvre sur un reproche.", "Le texte présente un reproche."),
        ("Le texte s’ouvre donc sur la dette.", "Le texte présente donc la dette."),
        ("Elle ouvre son propos par l'ironie.", "Elle présente l'ironie."),
        ("Le discours débute par « assez ».", "Le discours présente « assez »."),
        (
            "Dans ce mouvement, le texte ouvre sur des chiffres.",
            "Dans ce mouvement, le texte présente des chiffres.",
        ),
        ("L'orateur commence d'abord par ce cas.", "L'orateur présente ce cas."),
        (
            "Le texte commence par dire qu'il manque un pont.",
            "Le texte dit qu'il manque un pont.",
        ),
        ("Il commence donc par rappeler une dette.", "Il rappelle donc une dette."),
    ],
)
async def test_the_verb_is_rewritten(written, printed):
    ask, _ = _asker('{"passage": null, "figure": "non"}')
    assert await oc.checked_act(_state(), "a", written, lambda: ask) == printed


@pytest.mark.parametrize(
    "sentence",
    [
        "Le deuxième mouvement s'ouvre sur une promesse.",
        "Ce passage commence par une image.",
        "Ce passage commence par nier une dette.",
        "Le texte commence par saluer la salle.",
        "Le texte ne s'ouvre pas sur une concession.",
        "Le texte n'ouvre sur aucune suite.",
        "Le texte affirme d'emblée une dette.",
    ],
)
def test_a_wording_the_code_cannot_rewrite_is_left_alone(sentence):
    assert oc.placed_sentences(sentence) == []


# --- a failed question ------------------------------------------------------


@pytest.mark.parametrize(
    "answer",
    [RuntimeError("x"), "Je ne sais pas.", '{"figure": "peut-être"}', "[]"],
    ids=["call", "prose", "neither", "list"],
)
async def test_an_undecided_question_leaves_the_sentence(answer):
    ask, _ = _asker(answer)
    state = _state()
    assert await oc.checked_act(state, "a", FALSE, lambda: ask) == FALSE
    assert state.opening_checks["acts"]["a"]["unread"] == 1


async def test_no_route_leaves_the_act_and_names_it():
    state = _state()
    assert await oc.checked_act(state, "a", FALSE, lambda: None) == FALSE
    assert state.opening_checks["acts"]["a"]["unread"] == 1


async def test_the_sentences_over_the_bound_stay_and_are_counted():
    ask, calls = _asker('{"figure": "non"}')
    act = " ".join(f"Le texte s'ouvre sur un cas {n}." for n in range(10))
    state = _state()
    printed = await oc.checked_act(state, "a", act, lambda: ask)
    assert len(calls) == oc.MAX_SENTENCES == printed.count("présente")
    assert state.opening_checks["acts"]["a"]["unread"] == 2


async def test_a_state_without_a_document_keeps_the_act_and_asks_nothing():
    def never():
        raise AssertionError("no document, and a caller was built")

    state = _state(raw_text=" ")
    assert await oc.checked_act(state, "a", FALSE, never) == FALSE
    assert state.opening_checks["acts"]["a"]["unread"] == 1


# --- the record -------------------------------------------------------------


async def test_the_three_acts_share_one_record_and_a_second_run_replaces_its_own():
    ask, _ = _asker()
    state = _state()
    for act in ("act1_framing", "act2_narrative", "act2_narrative"):
        await oc.checked_act(state, act, FALSE, lambda: ask)
    assert [s["act"] for s in state.opening_checks["sentences"]] == [
        "act1_framing",
        "act2_narrative",
    ]


def test_a_recorded_act_gives_the_record_back():
    record = {"acts": {"act2_narrative": {"sentences": 1}}, "sentences": []}
    payload = recorded_payload(
        {"act3_conclusion": "Fin.", "opening_checks": record}, "act3_conclusion"
    )
    state = SimpleNamespace(act3_conclusion="", opening_checks={})
    state_writers._write_act3_conclusion_to_state(payload, state, {})
    assert state.opening_checks == record


def test_the_export_keeps_the_count_and_no_sentence():
    record = {
        "acts": {"act2_narrative": {"sentences": 1, "elsewhere": 1}},
        "sentences": [{"act": "act2_narrative", "sentence": FALSE, "place": "x"}],
    }
    out = json.dumps(sanitize_state({"opening_checks": record}), ensure_ascii=False)
    assert "concession" not in out and '"sentences_count": 1' in out


# --- the arm ----------------------------------------------------------------


def test_the_arm_is_named_closed_and_read_at_setup(monkeypatch):
    monkeypatch.delenv(oc.OPENING_CHECK_ENV_VAR, raising=False)
    assert _resolve_opening_check(None) == "withdraw"
    assert _resolve_opening_check({"opening_check": "off"}) == "off"
    monkeypatch.setenv(oc.OPENING_CHECK_ENV_VAR, "off")
    assert _resolve_opening_check(None) == "off"
    assert _resolve_opening_check({"opening_check": "withdraw"}) == "withdraw"
    assert oc.opening_check_state_value("off") == ""
    assert oc.opening_check_state_value("withdraw") == "withdraw"
    with pytest.raises(ValueError, match=oc.OPENING_CHECK_ENV_VAR):
        oc.parse_opening_check_value("on")


@pytest.mark.parametrize(
    "act, invoker",
    [
        ("act1_framing", "_invoke_act1_framing"),
        ("act2_narrative", "_invoke_act2_narrative"),
        ("act3_conclusion", "_invoke_act3_conclusion"),
    ],
)
def test_every_act_goes_through_the_check(act, invoker):
    source = " ".join(inspect.getsource(getattr(invoke_callables, invoker)).split())
    call = f'"{act}": await checked_act( state, "{act}", result.narrative, _opening_asker )'
    assert source.count(call) == 1


def test_the_replay_counts_the_checks_calls(monkeypatch):
    def added(arm, env=""):
        monkeypatch.setenv(oc.OPENING_CHECK_ENV_VAR, env)
        named = {} if arm is None else {"opening_check": arm}
        others = {"blind_spot_check": "off", "speaker_party_check": "off"}
        return check_call_bound({**others, **named})

    assert added("withdraw", env="off") == added(None) == oc.MAX_CALLS
    assert added("off") == added(None, env="off") == 0
