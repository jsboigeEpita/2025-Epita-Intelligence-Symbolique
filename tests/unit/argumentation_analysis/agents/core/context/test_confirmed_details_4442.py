"""#4442 — the historian tells what was at stake, and no detail it cannot show.

Over four draws read by hand, 42 statements of 246 were false: a wrong year, a
wrong town, a law dated after its vote. The prompt now asks for the stakes, and
a statement that still carries a figure or a name found neither in the document
nor in its record is withdrawn. One line may say where and when from memory, as
a country and a decade or a century.

Everything is synthetic: invented names, invented places, no corpus.
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from argumentation_analysis.agents.core.context.confirmed_details import (
    coarse_setting,
    reference_text,
    setting_last_year,
    unconfirmed_details,
)
from argumentation_analysis.agents.core.context.historian import (
    HISTORIAN_PROMPT,
    build_historical_context,
    context_note,
)
from argumentation_analysis.evaluation.sanitize_state import sanitize_state
from argumentation_analysis.orchestration.state_writers import (
    _write_historical_context_to_state,
)
from argumentation_analysis.reporting.restitution.act1_framing_plugin import (
    _format_historical_block,
)

_TEXT = (
    "Madam Speaker, the harbour of Valbourg was closed in 1931, and Orsen "
    "answered that the council would not pay. " + "A neutral sentence follows. " * 30
)


def _state(**fields):
    base = dict(
        raw_text=_TEXT,
        source_metadata={"speaker": "Dorlac"},
        stakes_and_stakeholders={
            "stakes": [{"description": "Le péage du Détroit-Neuf."}],
            "stakeholders": [],
        },
    )
    base.update(fields)
    return SimpleNamespace(**base)


def _llm(payload):
    async def _call(prompt: str) -> str:
        return json.dumps(payload)

    return _call


_REFERENCE = reference_text(_state())


@pytest.mark.parametrize(
    "statement",
    [
        "Le conseil risquait de perdre ses électeurs s'il payait.",
        "À Valbourg, chaque camp craignait de payer la fermeture de 1931.",
        "Dorlac et Orsen jouaient leur crédit devant le conseil.",
        "L'État et l'Église se disputaient la charge du péage.",
        "Le péage du Détroit-Neuf décidait de qui commandait au port.",
        "Accuser le conseil revenait à ouvrir la succession.",
        "Les Noirs du port et les Blancs du conseil ne risquaient pas autant.",
        "Après la fermeture, rien n'obligeait le conseil à céder.",
        "Enjeu de la dette : qui la porte, et pour combien de temps.",
    ],
)
def test_a_statement_the_document_can_answer_for_is_confirmed(statement):
    assert unconfirmed_details(statement, _REFERENCE) == []


@pytest.mark.parametrize(
    "statement, details",
    [
        ("Le port rouvre en 1934.", ["1934"]),
        ("La crise couvre la période 1931-1934.", ["1934"]),
        ("Le conseil siégeait à Hautmont.", ["Hautmont"]),
        ("Brenval craignait de payer.", ["Brenval"]),
        ("Brenval a promis de payer.", ["Brenval"]),
        ("Le chancelier Aldo Brenval refusa.", ["Aldo", "Brenval"]),
        ("L'accord d'Hautmont liait le conseil.", ["Hautmont"]),
        ("L'idéal du XIXe siècle pesait sur le vote.", ["XIXe"]),
        ("Le conseil céda. Brenval en tira profit.", ["Brenval"]),
    ],
)
def test_a_figure_or_a_name_found_nowhere_is_named(statement, details):
    assert unconfirmed_details(statement, _REFERENCE) == details


def test_a_detail_is_a_whole_word():
    """``193`` is not confirmed by ``1931``, nor ``Orse`` by ``Orsen``."""
    assert unconfirmed_details("Un vote à 193 voix.", _REFERENCE) == ["193"]
    assert unconfirmed_details("Le vote de Orse pesait.", _REFERENCE) == ["Orse"]


_PAYLOAD = {
    "situation": "En 1934, le conseil jouait son crédit.",
    "blind_spot": "Les dockers de Hautmont, qui payaient la fermeture.",
    "items": [
        {
            "claim": "Payer la fermeture ouvrait la porte aux autres ports.",
            "confidence": 0.7,
        },
        {"claim": "Le chancelier Brenval voulait la guerre.", "confidence": 0.9},
        {"claim": "Orsen jouait sa réélection.", "confidence": 0.6},
    ],
}


class TestTheHistorianKeepsWhatCanBeShown:
    async def test_a_statement_with_an_unknown_detail_is_withdrawn(self):
        result = await build_historical_context(_state(), _llm(_PAYLOAD))

        assert result.status == "ok"
        assert result.situation == ""
        assert result.blind_spot == ""
        assert [item.claim for item in result.items] == [
            "Payer la fermeture ouvrait la porte aux autres ports.",
            "Orsen jouait sa réélection.",
        ]

    async def test_the_record_says_what_was_withdrawn_and_why(self):
        payload = (await build_historical_context(_state(), _llm(_PAYLOAD))).to_state()

        assert payload["withdrawn"] == [
            {"field": "situation", "details": ["1934"]},
            {"field": "blind_spot", "details": ["Hautmont"]},
            {"field": "item", "details": ["Brenval"]},
        ]
        # The sentence itself is kept nowhere.
        assert "voulait la guerre" not in json.dumps(payload, ensure_ascii=False)

    async def test_nothing_withdrawn_writes_no_key(self):
        reply = {"situation": "Le conseil jouait son crédit.", "items": []}

        payload = (await build_historical_context(_state(), _llm(reply))).to_state()

        assert "withdrawn" not in payload
        assert payload["situation"] == "Le conseil jouait son crédit."

    async def test_no_reader_is_given_a_withdrawn_detail(self):
        state = _state(historical_context={})
        read = (await build_historical_context(state, _llm(_PAYLOAD))).to_state()
        _write_historical_context_to_state(read, state, {})

        assert state.historical_context["withdrawn"] == read["withdrawn"]
        for text in (
            _format_historical_block(state.historical_context),
            context_note(state),
        ):
            assert "Orsen jouait sa réélection." in text
            for detail in ("1934", "Hautmont", "Brenval"):
                assert detail not in text

    def test_the_export_boundary_counts_the_withdrawals(self):
        exported = sanitize_state(
            {
                "historical_context": {
                    "setting": "Valdovie, années 1930",
                    "items": [],
                    "withdrawn": [{"field": "item", "details": ["Hautmont"]}],
                    "status": "ok",
                }
            }
        )

        assert "Hautmont" not in json.dumps(exported, ensure_ascii=False)
        assert "Valdovie" not in json.dumps(exported, ensure_ascii=False)


@pytest.mark.parametrize(
    "country, period, setting, last_year",
    [
        ("Valdovie", "années 1930", "Valdovie, années 1930", 1939),
        ("Valdovie", "les années 1930", "Valdovie, années 1930", 1939),
        ("Valdovie", "fin des années 1930", "Valdovie, années 1930", 1939),
        ("Valdovie", "XIXe siècle", "Valdovie, XIXe siècle", 1900),
        ("Valdovie", "Au début du Ier siècle", "Valdovie, Ier siècle", 100),
        (
            "Cité d'Hautmont",
            "IVe siècle av. J.-C.",
            "Cité d'Hautmont, IVe siècle avant J.-C.",
            -301,
        ),
        ("Provinces-Unies de Valdovie", "", "Provinces-Unies de Valdovie", None),
        ("", "années 1930", "années 1930", 1939),
        ("", "", "", None),
    ],
)
def test_a_country_and_a_decade_or_a_century_are_kept(
    country, period, setting, last_year
):
    assert coarse_setting(country, period) == (setting, [])
    assert setting_last_year(setting) == last_year


@pytest.mark.parametrize(
    "country, period, setting, refused",
    [
        ("Valdovie", "1934", "Valdovie", ["1934"]),
        ("Valdovie", "années 1934", "Valdovie", ["années 1934"]),
        ("Valdovie", "mars, années 1930", "Valdovie", ["mars, années 1930"]),
        ("Valdovie", "années 1930 (1934)", "Valdovie", ["années 1930 (1934)"]),
        ("Valdovie", "XIXe siècle, 1834", "Valdovie", ["XIXe siècle, 1834"]),
        ("Hautmont, Valdovie", "années 1930", "années 1930", ["Hautmont, Valdovie"]),
        ("Valdovie (Hautmont)", "", "", ["Valdovie (Hautmont)"]),
        ("Valdovie en 1934", "", "", ["Valdovie en 1934"]),
    ],
)
def test_anything_finer_is_refused(country, period, setting, refused):
    assert coarse_setting(country, period) == (setting, refused)


def _reply(country, period):
    return {
        "setting": {"country": country, "period": period},
        "situation": "Le conseil jouait son crédit.",
        "items": [],
    }


class TestTheSettingIsTheOneLineOfWhereAndWhen:
    async def test_it_reaches_the_opening_and_the_translators(self):
        state = _state(historical_context={})
        reply = _reply("Valdovie", "années 1930")
        read = (await build_historical_context(state, _llm(reply))).to_state()
        _write_historical_context_to_state(read, state, {})

        assert state.historical_context["setting"] == "Valdovie, années 1930"
        assert "withdrawn" not in state.historical_context
        block = _format_historical_block(state.historical_context)
        assert "Cadre (pays et période, de mémoire) : Valdovie, années 1930" in block
        assert "Cadre : Valdovie, années 1930" in context_note(state)

    async def test_a_finer_form_is_withdrawn_and_named(self):
        reply = _reply("Valdovie", "mars 1934")
        payload = (await build_historical_context(_state(), _llm(reply))).to_state()

        assert payload["setting"] == "Valdovie"
        assert payload["withdrawn"] == [{"field": "setting", "details": ["mars 1934"]}]

    @pytest.mark.parametrize("setting", [None, "Valdovie, années 1930", {}, []])
    async def test_no_setting_writes_no_key(self, setting):
        reply = dict(_reply("", ""), setting=setting)
        payload = (await build_historical_context(_state(), _llm(reply))).to_state()

        assert payload["status"] == "ok"
        assert "setting" not in payload
        assert "withdrawn" not in payload

    async def test_a_period_the_document_outdates_goes_with_its_country(self):
        text = "On 14 March 1931 the council closed the harbour. " + _TEXT
        for period, kept in (("années 1920", ""), ("années 1930", "Valdovie")):
            payload = (
                await build_historical_context(
                    _state(raw_text=text), _llm(_reply("Valdovie", period))
                )
            ).to_state()
            assert payload.get("setting", "").split(",")[0] == kept
            assert ("withdrawn" in payload) == (not kept)

    def test_it_is_not_printed_beside_a_refuted_place_or_date(self):
        refuted = {
            "setting": "Valdovie, années 1930",
            "situation": "Le conseil jouait son crédit.",
            "items": [],
        }
        place = {"status": "refuted", "document": {"name": "Valbourg", "offset": 3}}
        dating = {"status": "uncertain", "refuted_by": {"year": 1941, "offset": 3}}
        for check in ({"place": place}, {"dating": dating}):
            assert "Cadre" not in _format_historical_block({**refuted, **check})


def test_the_prompt_asks_for_the_stakes_and_forbids_the_details():
    assert "tell what was at stake THEN" in HISTORIAN_PROMPT
    assert "Everywhere else, write no date, no figure, and no name" in HISTORIAN_PROMPT
    assert "the one line that says where and when" in HISTORIAN_PROMPT
    # What it used to ask for is what it got wrong.
    assert "what period, what place, which actors" not in HISTORIAN_PROMPT
