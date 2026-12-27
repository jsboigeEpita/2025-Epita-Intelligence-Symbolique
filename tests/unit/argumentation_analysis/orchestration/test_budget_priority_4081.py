"""Witnesses for #4081: the central-claims priority on every budgeted site.

Off, every site keeps the exact selection it made before (ids, order, k of N,
coverage keys); on, the passage of a central claim that today's pick leaves out
takes a seat, at the SAME budget, and the record names the seats it took.

Every witness runs the REAL phase function of ``invoke_callables`` (or the real
``DeepSynthesisAgent.build_artifact_briefing``), not a re-implementation. All
free: synthetic text with hand-planted offsets, no model, no network, no JVM —
the route is neutralised for the whole module (``_no_model_route``) and the LLM
touches of each phase are fakes or mocks that must be awaited.

Ordering witnesses (the pre-code check of the issue) live at the bottom: no
listed site's phase runs beside the first reading, and every site whose arm
reads the reading declares a path to it.
"""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace
from typing import Any, Dict, List, Optional, Tuple
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

import argumentation_analysis.orchestration.invoke_callables as ic
from argumentation_analysis.agents.core.synthesis.deep_synthesis_agent import (
    DeepSynthesisAgent,
)
from argumentation_analysis.core.reading_window import logic_unit_budget
from argumentation_analysis.core.shared_state import UnifiedAnalysisState
from argumentation_analysis.orchestration import selection as sel

ENV = sel.BUDGET_PRIORITY_ENV_VAR
# The pillar's passage. MEASURED to be outside every unarmed pick at every
# site's budget on this state (6, 8, 10, 15, 30 and the logic budget, 12
# here) and inside the 4-unit head the logic arms hand to their fallback.
CLAIM_UNIT = "arg_6"
PILLAR_OFFSET = 1_500  # arg_6's offset: unit i sits at (i - 1) * 300
N_UNITS = 90
LOGIC_SITES = ("propositional_logic", "fol_reasoning")

#: Every variable the canonical route resolver reads (``llm_service``,
#: ``resolve_chat_endpoint``: named Anthropic route, OpenRouter toggle, OpenAI,
#: Azure). Removed for the whole module so no witness can resolve a model.
_ROUTE_VARIABLES: Tuple[str, ...] = (
    "OPENAI_API_KEY",
    "OPENAI_BASE_URL",
    "OPENROUTER_API_KEY",
    "OPENROUTER_BASE_URL",
    "ANTHROPIC_API_KEY",
    "ANTHROPIC_CHAT_MODEL_ID",
    "AZURE_OPENAI_API_KEY",
    "AZURE_OPENAI_ENDPOINT",
    "SELF_HOSTED_LLM_API_KEY",
)


@pytest.fixture(autouse=True)
def _no_model_route(monkeypatch: Any) -> Any:
    """No witness of this module can reach a model, whatever the seat holds.

    Measured on the seat this was written on (2026-12-22): the clone holds no
    ``.env`` and the shell no route variable, yet a pytest process started in
    it resolves a live OpenRouter route — the ``pytest-dotenv`` plugin
    (0.5.2) calls ``find_dotenv(usecwd=True)`` before any conftest, walks up
    from the working directory, past the checkout, and loads the first
    ``.env`` it meets above it (here the parent checkout's; its OpenRouter key
    is refused 401). The first run of the quality witness, without this
    fixture, sent 9 requests before the #3069 guard halted the session. So the
    route is neutralised here rather than presumed empty: the variables are
    removed (the resolver's no-route branch, the one keyless CI takes) and any
    SDK client construction raises.
    """
    for name in _ROUTE_VARIABLES:
        monkeypatch.delenv(name, raising=False)
    refuse = MagicMock(side_effect=RuntimeError("no LLM client in a #4081 witness"))
    with patch("openai.AsyncOpenAI", refuse), patch("openai.OpenAI", refuse):
        yield


#: The capabilities whose phase function this PR seats through the one seam.
#: The vote is absent: its options are quality's keys (witnessed with quality).
WIRED_CAPABILITIES: Tuple[str, ...] = (
    "argument_quality",
    "atms_reasoning",
    "counter_argument_generation",
    "belief_maintenance",
    "adversarial_debate",
    "governance_simulation",
    "nl_to_logic_translation",
    "propositional_logic",
    "fol_reasoning",
    "stakes_extraction",
    "deep_synthesis",
)

#: Site name (the coverage record's key) → the budget the issue counts for it.
#: PL/FOL run on ``logic_unit_budget(text length)`` — pinned separately.
BUDGETS: Dict[str, int] = {
    "quality": 8,
    "atms": 8,
    "counter": 10,
    "jtms": 10,
    "debate": 6,
    "governance": 6,
    "governance_vote": 8,  # quality's own seats: the vote's options are its keys
    "nl_to_logic": 6,
    "stakes": 30,
    "synthesis_args": 15,
}


def make_state(arm: str = "off", *, reading: bool = True) -> UnifiedAnalysisState:
    """A real production state with a planted central claim OFF's pick skips.

    90 units spread over 27,000 characters, each carrying an 80-character
    source quote at its offset (``unit_extent``'s own rule). Three central
    claims at offsets 0 / 300 / 1,500, whose passages are arg_1, arg_2 and
    arg_6 — and the unarmed stratified pick takes NONE of the three at the
    budgets the sites spend. Nothing here is corpus text.
    """
    state = UnifiedAnalysisState("synthetic witness text " * 1_400)  # ~32k chars
    state.identified_arguments = {
        f"arg_{i}": f"invented unit {i} of the synthetic witness"
        for i in range(1, N_UNITS + 1)
    }
    state.argument_provenance = {
        f"arg_{i}": {
            "offset": (i - 1) * 300,
            "source_quote": "q" * 80,
            "producer": "witness",
        }
        for i in range(1, N_UNITS + 1)
    }
    if reading:
        state.defining_moves = {
            "status": "ok",
            "moves": [
                {
                    "slot": "thesis",
                    "offset": 0,
                    "quote": "q" * 80,
                    "reading": "invented thesis",
                },
                {
                    "slot": "mechanism",
                    "offset": 300,
                    "quote": "q" * 80,
                    "reading": "invented mechanism",
                },
                {
                    "slot": "pillar",
                    "offset": PILLAR_OFFSET,
                    "quote": "q" * 80,
                    "reading": "invented pillar",
                },
            ],
        }
    state.budget_priority_armed = sel.budget_priority_state_value(arm)
    return state


def priority_ids(state: UnifiedAnalysisState) -> set:
    units = sel.merged_population_units(state)
    return set(sel.central_claim_priority_ids(state, units))


def control(state: UnifiedAnalysisState, n: int) -> List[str]:
    units = sel.merged_population_units(state)
    return [
        u.unit_id
        for u in sel.select_for_budget(
            units, n, text_length=sel.state_text_length(state)
        ).selected
    ]


def budget_of(state: UnifiedAnalysisState, site: str) -> int:
    if site in LOGIC_SITES:
        return logic_unit_budget(sel.state_text_length(state) or 0)
    return BUDGETS[site]


def recorded_control(state: UnifiedAnalysisState, site: str) -> List[str]:
    """What the unarmed record names for ``site``: the whole unarmed selection
    at the site's budget, on every site witnessed here (the logic arms name
    their 4-unit head only when the NL fallback SUCCEEDS, #3030 — this
    witness's fallback answers nothing valid)."""
    return control(state, budget_of(state, site))


def assert_off_control(state: UnifiedAnalysisState, site: str) -> None:
    """The off arm kept the selection the direct call produces, and wrote no
    budget-priority key on the record."""
    record = state.analysis_coverage.get(site)
    assert record is not None, f"{site}: no coverage record"
    assert record["unit_ids"] == recorded_control(
        state, site
    ), f"{site}: off moved the picks"
    assert not [
        k for k in record if k.startswith("budget_priority")
    ], f"{site}: off wrote an arm key — the record's former shape moved"


def assert_on_seats(state: UnifiedAnalysisState, site: str) -> None:
    """Armed: the claim's passage entered, the budget did not move, and the
    record names the arm and the seats the claims took."""
    record = state.analysis_coverage.get(site)
    assert record is not None, f"{site}: no coverage record"
    n = budget_of(state, site)
    ids = record["unit_ids"]
    assert len(ids) <= n, f"{site}: the budget moved ({len(ids)} > {n})"
    assert CLAIM_UNIT in ids, f"{site}: the arm did not seat the claim's passage"
    assert ids != recorded_control(
        state, site
    ), f"{site}: on == off, the setting is inert"
    assert record[sel.BUDGET_PRIORITY_ARM_KEY] == sel.BUDGET_PRIORITY_CENTRAL_CLAIMS
    units = sel.merged_population_units(state)
    armed = {u.unit_id for u in sel.budgeted_selection(state, units, n).selected}
    taken = record[sel.BUDGET_PRIORITY_SEATS_KEY]
    assert taken == len(armed & priority_ids(state))
    assert taken >= 1
    assert sel.BUDGET_PRIORITY_NO_READING_KEY not in record
    # Coverage stays the selector's own measurement of what it holds.
    assert "bands_covered" in record and "bands_total" in record


def run(coro: Any) -> Any:
    return asyncio.run(coro)


class TestHermeticity:
    """The module's own net, stated and checked: no route resolves and no SDK
    client can be built inside a witness of this file."""

    def test_no_route_resolves_and_no_client_builds(self) -> None:
        import openai

        from argumentation_analysis.core.llm_service import (
            resolve_chat_endpoint,
        )

        api_key, _base_url, _model_id = resolve_chat_endpoint()
        assert api_key == "", "a route variable survived the neutralisation"
        assert ic._get_openai_client() == (None, "")
        assert ic._make_agentic_llm_callable() == (None, "no_route", "")
        with pytest.raises(RuntimeError, match="no LLM client"):
            openai.AsyncOpenAI(api_key="invented-never-sent")
        with pytest.raises(RuntimeError, match="no LLM client"):
            openai.OpenAI(api_key="invented-never-sent")


class TestTheSettingItself:
    def test_an_unrecognised_value_raises(self) -> None:
        with pytest.raises(ValueError, match=ENV):
            sel.parse_budget_priority_value("yes")
        with pytest.raises(ValueError, match=ENV):
            sel.parse_budget_priority_value("every_claim")

    def test_the_off_vocabulary_is_closed(self) -> None:
        for raw in ("", "  ", "off", "OFF", "0", "false", "no"):
            assert sel.parse_budget_priority_value(raw) == "off"
        assert sel.parse_budget_priority_value(" Central_Claims ") == "central_claims"

    def test_a_state_without_the_field_is_unarmed(self) -> None:
        assert sel.budget_priority_armed(SimpleNamespace()) is False
        assert sel.budget_priority_armed(None) is False
        assert sel.budget_priority_record(None, 3) is None

    def test_the_seam_reads_the_state_never_the_environment(
        self, monkeypatch: Any
    ) -> None:
        """The variable alone arms nothing: the resolved arm rides the state."""
        monkeypatch.setenv(ENV, "central_claims")
        state = make_state("off")
        result = sel.budgeted_selection(state, sel.merged_population_units(state), 8)
        assert [u.unit_id for u in result.selected] == control(state, 8)

    def test_an_armed_state_without_a_reading_says_so(self) -> None:
        """A workflow with no first_reading phase: today's selection, and the
        record names why the reading is missing instead of letting a 0 read as
        the effect.

        On a real pipeline state without the phase, ``defining_moves`` is the
        untouched default ``{"status": "no_llm", ...}`` — that status IS the
        answer; ``absent`` is the state that carries no record at all.
        """
        fresh = make_state(arm="central_claims", reading=False)
        units = sel.merged_population_units(fresh)
        result = sel.budgeted_selection(fresh, units, 8)
        assert [u.unit_id for u in result.selected] == control(fresh, 8)
        record = sel.budget_priority_record(fresh, result.priority_taken)
        assert record is not None
        assert record[sel.BUDGET_PRIORITY_NO_READING_KEY] == "no_llm"
        assert record[sel.BUDGET_PRIORITY_SEATS_KEY] == 0

        bare = SimpleNamespace(**dict(fresh.__dict__))
        del bare.defining_moves
        bare_units = sel.merged_population_units(bare)
        bare_result = sel.budgeted_selection(bare, bare_units, 8)
        bare_record = sel.budget_priority_record(bare, bare_result.priority_taken)
        assert bare_record is not None
        assert bare_record[sel.BUDGET_PRIORITY_NO_READING_KEY] == "absent"
        assert bare_record[sel.BUDGET_PRIORITY_SEATS_KEY] == 0

    def test_one_producer_of_the_priority_set(self) -> None:
        """The priority set IS ``central_claim_seats`` (#4064's seam), never a
        second geometry: three claims, three units, one id per claim."""
        state = make_state(arm="central_claims")
        units = sel.merged_population_units(state)
        seats, missing, named = sel.central_claim_seats(state, units)
        assert named == 3 and not missing
        assert sel.central_claim_priority_ids(state, units) == frozenset(seats)
        assert priority_ids(state) == {"arg_1", "arg_2", CLAIM_UNIT}

    def test_the_claim_passage_is_outside_todays_pick(self) -> None:
        """The witness can fail: the pillar's unit is NOT in the unarmed pick
        at ANY site's budget, so an armed record equal to the unarmed one is
        caught by ``assert_on_seats``. The logic budget is a function of the
        text: 12 on this one — if the reading-window rule moves it, the
        pillar's offset must be measured again (never presumed)."""
        state = make_state()
        budgets = sorted(
            set(BUDGETS.values()) | {budget_of(state, "propositional_logic")}
        )
        assert budgets == [6, 8, 10, 12, 15, 30], (
            f"the logic budget moved on this text ({budgets}): re-measure the "
            "pillar's offset before trusting the witnesses"
        )
        for n in budgets:
            assert CLAIM_UNIT not in control(state, n), f"the witness is void at n={n}"


class TestQualitySite:
    def _run(self, arm: str) -> UnifiedAnalysisState:
        state = make_state(arm)
        run(ic._invoke_quality_evaluator(state.raw_text, {"_state_object": state}))
        return state

    def test_off(self) -> None:
        assert_off_control(self._run("off"), "quality")

    def test_on(self) -> None:
        state = self._run("central_claims")
        assert_on_seats(state, "quality")
        assert "largest_uncovered_stretch" in state.analysis_coverage["quality"]
        assert "span_start" in state.analysis_coverage["quality"]


class TestAtmsSite:
    def _run(self, arm: str) -> UnifiedAnalysisState:
        state = make_state(arm)
        run(ic._invoke_atms(state.raw_text, {"_state_object": state}))
        return state

    def test_off(self) -> None:
        assert_off_control(self._run("off"), "atms")

    def test_on(self) -> None:
        assert_on_seats(self._run("central_claims"), "atms")


class TestCounterSite:
    def _run(self, arm: str) -> UnifiedAnalysisState:
        state = make_state(arm)
        captured: Dict[str, Any] = {}

        async def _capture(client, model_id, targets, **kwargs):
            captured["targets"] = list(targets)
            return []

        plugin = MagicMock()
        plugin.parse_argument.return_value = '{"premise": "witness"}'
        plugin.suggest_strategy.return_value = '{"strategy_name": "witness"}'
        with patch(
            "argumentation_analysis.agents.core.counter_argument.counter_agent."
            "CounterArgumentPlugin",
            return_value=plugin,
        ), patch.object(
            ic, "_get_openai_client", return_value=(MagicMock(), "witness-model")
        ), patch.object(
            ic, "_generate_counters_for_targets", _capture
        ):
            run(ic._invoke_counter_argument(state.raw_text, {"_state_object": state}))
        assert captured.get("targets"), "the counter built no target"
        return state

    def test_off(self) -> None:
        assert_off_control(self._run("off"), "counter")

    def test_on(self) -> None:
        assert_on_seats(self._run("central_claims"), "counter")


class TestDebateSite:
    def _run(self, arm: str) -> Tuple[UnifiedAnalysisState, List[str]]:
        state = make_state(arm)
        prompts: List[str] = []
        response = MagicMock()
        response.choices = [MagicMock()]
        response.choices[0].message.content = json.dumps(
            {"winner": "arg_1", "debate_quality": 3}
        )

        async def _fake_chat(client, **kwargs):
            prompts.append(str(kwargs.get("messages")))
            return response

        plugin = MagicMock()
        plugin.analyze_argument_quality.return_value = json.dumps(
            {"quality": "witness"}
        )
        with patch(
            "argumentation_analysis.agents.core.debate.debate_agent.DebatePlugin",
            return_value=plugin,
        ), patch.object(
            ic, "_get_openai_client", return_value=(MagicMock(), "witness-model")
        ), patch.object(
            ic, "_guarded_chat_completion", _fake_chat
        ):
            run(
                ic._invoke_debate_analysis(
                    state.raw_text,
                    {
                        "_state_object": state,
                        "phase_extract_output": {
                            "arguments": [{"text": "invented argument"}]
                        },
                    },
                )
            )
        return state, prompts

    def test_off(self) -> None:
        state, prompts = self._run("off")
        assert_off_control(state, "debate")
        assert any(
            "sélection stratifiée" in p for p in prompts
        ), "the unarmed header's words moved"

    def test_on(self) -> None:
        state, prompts = self._run("central_claims")
        assert_on_seats(state, "debate")
        assert any(
            sel.BUDGET_PRIORITY_PICK_LABEL in p for p in prompts
        ), "the prompt still calls an armed pick a stratified one"


class TestGovernanceSiteAndVote:
    """The governance conflict selection, and the vote it does NOT select for.

    The vote's options are the keys of quality's ``per_argument_scores``: the
    arm reaches the vote THROUGH quality, measured here on the real chain.
    """

    def _run(self, arm: str) -> Tuple[UnifiedAnalysisState, Dict[str, Any]]:
        state = make_state(arm)
        run(ic._invoke_quality_evaluator(state.raw_text, {"_state_object": state}))
        quality_output = {
            "per_argument_scores": {
                unit_id: {
                    "note_finale": 0.6,
                    "scores_par_vertu": {"clarte": 0.7, "pertinence": 0.5},
                }
                for unit_id in state.analysis_coverage["quality"]["unit_ids"]
            }
        }
        plugin = MagicMock()
        plugin.list_governance_methods.return_value = '["majority", "copeland"]'
        plugin.detect_conflicts_fn.return_value = "[]"
        plugin.compute_consensus_metrics.return_value = json.dumps(
            {"consensus_rate": 1.0}
        )
        with patch(
            "argumentation_analysis.plugins.governance_plugin.GovernancePlugin",
            return_value=plugin,
        ), patch.object(ic, "_get_openai_client", return_value=(None, None)), patch(
            "openai.AsyncOpenAI", side_effect=RuntimeError("no network in this witness")
        ):
            result = run(
                ic._invoke_governance(
                    state.raw_text,
                    {
                        "_state_object": state,
                        "phase_extract_output": {"arguments": [], "claims": []},
                        "phase_quality_output": quality_output,
                    },
                )
            )
        return state, result

    def test_off(self) -> None:
        state, result = self._run("off")
        assert_off_control(state, "governance")
        vote = (result.get("governance_verdict") or {}).get("vote_population")
        assert vote is not None, "the vote recorded no population"
        assert vote["unit_ids"] == state.analysis_coverage["quality"]["unit_ids"]
        assert not [k for k in vote if k.startswith("budget_priority")]
        assert not [
            k
            for k in state.analysis_coverage.get("governance_vote", {})
            if k.startswith("budget_priority")
        ]

    def test_on(self) -> None:
        state, result = self._run("central_claims")
        assert_on_seats(state, "governance")
        vote = (result.get("governance_verdict") or {}).get("vote_population")
        assert vote is not None, "the vote recorded no population"
        # The vote voted on the ARMED quality selection: the claim's passage
        # is an option, and the vote's own record counts it.
        assert CLAIM_UNIT in vote["unit_ids"]
        assert vote[sel.BUDGET_PRIORITY_ARM_KEY] == sel.BUDGET_PRIORITY_CENTRAL_CLAIMS
        assert vote[sel.BUDGET_PRIORITY_SEATS_KEY] == len(
            set(vote["unit_ids"]) & priority_ids(state)
        )
        assert (
            state.analysis_coverage["governance_vote"][sel.BUDGET_PRIORITY_SEATS_KEY]
            == vote[sel.BUDGET_PRIORITY_SEATS_KEY]
        )


class TestJtmsSite:
    def _run(self, arm: str, formal: str = "") -> UnifiedAnalysisState:
        state = make_state(arm)
        state.formal_priority_armed = formal
        run(ic._invoke_jtms(state.raw_text, {"_state_object": state}))
        return state

    def test_off(self) -> None:
        assert_off_control(self._run("off"), "jtms")

    def test_on(self) -> None:
        assert_on_seats(self._run("central_claims"), "jtms")

    def test_off_still_runs_the_formal_seam(self) -> None:
        """The #3903 arm keeps its seats when the budgeted arm is off: the new
        branch must not swallow the older one."""
        state = make_state("off")
        state.formal_priority_armed = sel.FORMAL_PRIORITY_EVERY_TARGET
        target = "arg_45"
        state.identified_fallacies = {
            "f_1": {"target_argument_id": target, "move_author": "speaker"}
        }
        run(ic._invoke_jtms(state.raw_text, {"_state_object": state}))
        ids = state.analysis_coverage["jtms"]["unit_ids"]
        assert target in ids, "the formal arm lost its seat to the new seam"
        assert not [
            k
            for k in state.analysis_coverage["jtms"]
            if k.startswith("budget_priority")
        ]


class _CapturingTranslator:
    """Records the texts the NL→logic translator was asked about. Set as the
    class attribute (an object, so never bound): the caller's texts arrive
    first, and nothing valid comes back."""

    def __init__(self) -> None:
        self.texts: List[str] = []

    async def __call__(
        self, texts, logic_type=None, check_consistency=False, context_note=""
    ):
        self.texts = list(texts)
        return SimpleNamespace(
            translations=[],
            overall_consistency=None,
            consistency_message="",
            method="witness",
        )


class TestNlToLogicSite:
    def _run(self, arm: str) -> Tuple[UnifiedAnalysisState, _CapturingTranslator]:
        state = make_state(arm)
        capture = _CapturingTranslator()
        with patch(
            "argumentation_analysis.services.nl_to_logic.NLToLogicTranslator.translate_batch",
            capture,
        ):
            run(ic._invoke_nl_to_logic(state.raw_text, {"_state_object": state}))
        return state, capture

    def test_off(self) -> None:
        state, _ = self._run("off")
        assert_off_control(state, "nl_to_logic")

    def test_on(self) -> None:
        state, capture = self._run("central_claims")
        assert_on_seats(state, "nl_to_logic")
        # The translator was asked about the SEATED units, not the off ones.
        by_id = {u.unit_id: u.text for u in sel.merged_population_units(state)}
        assert capture.texts == [
            by_id[i] for i in state.analysis_coverage["nl_to_logic"]["unit_ids"]
        ]


class TestPlAndFolSites:
    """The selection is computed once, before the arms: a no-formula Pass 2
    (fake client) reaches the NL fallback, which is asked about the HEAD of
    the seated units — the 4 the record then names (#3030). Same witness shape
    as ``test_logic_arms_share_selection_3030``. The client is a fake at the
    constructor: no model call, and no Tweety parse on this path."""

    @staticmethod
    def _pass1(site: str) -> Dict[str, Any]:
        if site == "propositional_logic":
            return {"propositions": ["invented_a", "invented_b"]}
        return {
            "sorts": {"Person": ["witness"]},
            "predicates": {"Mortal": ["Person"]},
        }

    def _run(self, arm: str) -> Dict[str, Tuple[UnifiedAnalysisState, List[str]]]:
        out: Dict[str, Tuple[UnifiedAnalysisState, List[str]]] = {}
        for site in LOGIC_SITES:
            state = make_state(arm)
            capture = _CapturingTranslator()
            calls: List[int] = []

            async def _create(**_kwargs):
                calls.append(1)
                payload: Dict[str, Any] = (
                    self._pass1(site) if len(calls) == 1 else {"formulas": []}
                )
                response = MagicMock()
                response.choices = [MagicMock()]
                response.choices[0].message.content = json.dumps(payload)
                return response

            client = AsyncMock()
            client.chat.completions.create = AsyncMock(side_effect=_create)
            fn = (
                ic._invoke_propositional_logic
                if site == "propositional_logic"
                else ic._invoke_fol_reasoning
            )
            # The fake key only makes the arm BUILD its client — the
            # constructor returns the fake above; the module's net still
            # refuses every other client.
            with patch("openai.AsyncOpenAI", return_value=client), patch.dict(
                "os.environ", {"OPENAI_API_KEY": "invented-witness-key"}
            ), patch(
                "argumentation_analysis.services.nl_to_logic.NLToLogicTranslator.translate_batch",
                capture,
            ):
                run(fn(state.raw_text, {"_state_object": state}))
            out[site] = (state, capture.texts)
        return out

    def test_off(self) -> None:
        for site, (state, _texts) in self._run("off").items():
            assert_off_control(state, site)

    def test_on(self) -> None:
        for site, (state, texts) in self._run("central_claims").items():
            assert_on_seats(state, site)
            by_id = {u.unit_id: u.text for u in sel.merged_population_units(state)}
            expected = [by_id[i] for i in state.analysis_coverage[site]["unit_ids"]]
            assert set(texts) <= set(
                expected
            ), f"{site}: the NL fallback was asked about units the record does not name"


class TestStakesSite:
    def _run(self, arm: str) -> UnifiedAnalysisState:
        state = make_state(arm)
        reply = SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(
                        content=json.dumps(
                            {
                                "stakes": [],
                                "stakeholders": [],
                                "rhetorical_register": "",
                                "discursive_arena": "",
                            }
                        )
                    )
                )
            ]
        )

        async def _fake_chat(client, **kwargs):
            return reply

        with patch.object(
            ic, "_get_openai_client", return_value=(object(), "witness-model")
        ), patch.object(ic, "_guarded_chat_completion", _fake_chat):
            run(ic._invoke_stakes_extractor(state.raw_text, {"_state_object": state}))
        return state

    def test_off(self) -> None:
        assert_off_control(self._run("off"), "stakes")

    def test_on(self) -> None:
        state = self._run("central_claims")
        assert_on_seats(state, "stakes")
        # The record keeps its own shape: no stretch field here, as before.
        assert "largest_uncovered_stretch" not in state.analysis_coverage["stakes"]


class TestSynthesisSite:
    def _run(self, arm: str) -> UnifiedAnalysisState:
        state = make_state(arm)
        DeepSynthesisAgent.build_artifact_briefing(state)
        return state

    def test_off(self) -> None:
        assert_off_control(self._run("off"), "synthesis_args")

    def test_on(self) -> None:
        assert_on_seats(self._run("central_claims"), "synthesis_args")


class TestPipelineSetup:
    """The setting is resolved ONCE at setup, rides the state and the summary,
    and refuses to combine with the formal lenses' priority."""

    @staticmethod
    def _run(
        monkeypatch: Any,
        env_value: Optional[str],
        context: Optional[Dict[str, Any]] = None,
        formal_env: Optional[str] = None,
    ):
        from argumentation_analysis.core.capability_registry import CapabilityRegistry
        from argumentation_analysis.orchestration.unified_pipeline import (
            run_unified_analysis,
        )

        if env_value is None:
            monkeypatch.delenv(ENV, raising=False)
        else:
            monkeypatch.setenv(ENV, env_value)
        if formal_env is None:
            monkeypatch.delenv("ARGUMENTATION_FORMAL_PRIORITY", raising=False)
        else:
            monkeypatch.setenv("ARGUMENTATION_FORMAL_PRIORITY", formal_env)
        state = UnifiedAnalysisState("Synthetic text for the budget-priority switch.")
        result = run(
            run_unified_analysis(
                state.raw_text,
                workflow_name="spectacular",
                registry=CapabilityRegistry(),  # no provider: no phase reaches a model
                state=state,
                context=context,
            )
        )
        return state, result

    def test_an_unrecognised_value_raises_at_setup(self, monkeypatch: Any) -> None:
        with pytest.raises(ValueError, match=ENV):
            self._run(monkeypatch, "some_claims")

    def test_the_control_run_records_off(self, monkeypatch: Any) -> None:
        """The control is ``""`` and names nothing — neither in the state's
        summary nor in the result: a control run keeps every byte it had
        before the arm existed (the #4079 rule the two CI guards enforce)."""
        state, result = self._run(monkeypatch, None)
        assert state.budget_priority_armed == ""
        assert "budget_priority_armed" not in result
        assert "budget_priority_armed" not in state.get_state_snapshot(summarize=True)

    def test_the_state_records_the_arm(self, monkeypatch: Any) -> None:
        state, result = self._run(monkeypatch, "central_claims")
        assert state.budget_priority_armed == "central_claims"
        assert result["budget_priority_armed"] == "central_claims"
        assert (
            state.get_state_snapshot(summarize=True)["budget_priority_armed"]
            == "central_claims"
        )

    def test_the_context_override_wins(self, monkeypatch: Any) -> None:
        state, _ = self._run(
            monkeypatch, "off", context={"budget_priority": "central_claims"}
        )
        assert state.budget_priority_armed == "central_claims"

    @pytest.mark.parametrize(
        "arm, recorded",
        [("central_claims", "central_claims"), ("off", ""), (None, "")],
    )
    def test_a_run_records_the_arm_it_was_set_to(
        self, monkeypatch: Any, arm: Optional[str], recorded: str
    ) -> None:
        """The state value and its reader, one table — the control (off or
        unset) is the empty string and reads as unarmed."""
        state, _result = self._run(monkeypatch, arm)
        assert state.budget_priority_armed == recorded
        assert sel.budget_priority_armed(state) is (arm == "central_claims")

    def test_the_two_settings_refuse_to_combine(self, monkeypatch: Any) -> None:
        with pytest.raises(ValueError) as err:
            self._run(
                monkeypatch, "central_claims", context={"formal_priority": "half_seats"}
            )
        assert ENV in str(err.value)
        assert "ARGUMENTATION_FORMAL_PRIORITY" in str(err.value)

    def test_the_refusal_also_fires_from_the_environment(
        self, monkeypatch: Any
    ) -> None:
        with pytest.raises(ValueError, match="ARGUMENTATION_FORMAL_PRIORITY"):
            self._run(monkeypatch, "central_claims", formal_env="every_target")

    def test_the_formal_arm_alone_still_runs(self, monkeypatch: Any) -> None:
        state, result = self._run(
            monkeypatch, None, context={"formal_priority": "half_seats"}
        )
        assert result["formal_priority_armed"] == "half_seats"
        assert "budget_priority_armed" not in result
        assert state.budget_priority_armed == ""


class TestOrderingBeforeTheReading:
    """The issue's pre-code check: the arm is never inert for want of a reading.

    1. In every workflow that HAS a first reading, each wired site's phase sits
       at a level AFTER the reading's, and a declared path joins them (the
       NL-to-logic branch followed by level order only before this PR).
    2. An executor run with stub providers proves the reading is on the state
       when a wired site's phase starts — and a tampered twin (no writer)
       proves the check can fail.
    """

    @staticmethod
    def _paths(wf: Any) -> Dict[str, bool]:
        wired = {p.name for p in wf.phases if p.capability in WIRED_CAPABILITIES}

        def reaches(phase: str, seen: set) -> bool:
            if phase == "first_reading":
                return True
            if phase in seen:
                return False
            seen.add(phase)
            node = wf.get_phase(phase)
            return any(reaches(d, seen) for d in (node.depends_on if node else []))

        return {p: reaches(p, set()) for p in wired}

    def test_every_wired_site_runs_after_and_depends_on_the_reading(self) -> None:
        from argumentation_analysis.orchestration.workflows import (
            get_workflow_catalog,
            reset_workflow_catalog,
        )

        reset_workflow_catalog()
        catalog = get_workflow_catalog()
        assert "spectacular" in catalog
        for name, wf in catalog.items():
            if "first_reading" not in {p.name for p in wf.phases}:
                # Nothing to seat: the record says "absent" (witnessed above).
                continue
            levels = wf.get_execution_order()
            where = {p: i for i, level in enumerate(levels) for p in level}
            paths = self._paths(wf)
            assert paths, f"[{name}] no wired site measured"
            for phase, reached in paths.items():
                assert (
                    where[phase] > where["first_reading"]
                ), f"[{name}] {phase} runs beside or before the reading"
                assert reached, f"[{name}] {phase} declares no path to the reading"

    @staticmethod
    def _registry(wf: Any) -> Any:
        """One stub provider per capability. Each wired provider asserts the
        reading is on the state when its phase starts."""
        from argumentation_analysis.core.capability_registry import CapabilityRegistry

        registry = CapabilityRegistry()
        seen: set = set()
        calls: List[str] = []

        def make(capability: str):
            async def invoke(text: str, context: Dict[str, Any]) -> Dict[str, Any]:
                state = context.get("_state_object")
                if capability == "first_reading":
                    calls.append(capability)
                    return {"status": "ok", "moves": []}
                if capability in WIRED_CAPABILITIES:
                    calls.append(capability)
                    record = getattr(state, "defining_moves", None)
                    assert (
                        isinstance(record, dict) and record.get("status") == "ok"
                    ), f"{capability} started before the reading was on the state"
                return {"status": "ok"}

            return invoke

        for phase in wf.phases:
            if phase.capability in seen:
                continue
            seen.add(phase.capability)
            registry.register_service(
                name=f"stub_{phase.capability}",
                service_class=type(f"stub_{phase.capability}", (), {}),
                capabilities=[phase.capability],
                invoke=make(phase.capability),
            )
        registry._witness_calls = calls  # the witness's own trace
        return registry

    @staticmethod
    def _write_reading(output: Any, state: Any, _ctx: Any) -> None:
        # The real writer's contract, reduced to what the check reads: the
        # record lands on the state only when the executor applies the writers.
        state.defining_moves = {"status": output.get("status"), "moves": []}

    def test_the_executor_applies_the_reading_before_any_site(self) -> None:
        from argumentation_analysis.orchestration.workflow_dsl import WorkflowExecutor
        from argumentation_analysis.orchestration.workflows import (
            build_spectacular_workflow,
        )

        wf = build_spectacular_workflow()

        async def _go(with_writer: bool) -> Tuple[Any, List[str]]:
            registry = self._registry(wf)
            state = UnifiedAnalysisState("Synthetic ordering witness text.")
            results = await WorkflowExecutor(registry).execute(
                wf,
                state.raw_text,
                state=state,
                state_writers=(
                    {"first_reading": self._write_reading} if with_writer else None
                ),
            )
            return results, registry._witness_calls

        results, calls = run(_go(True))
        for phase in ("quality", "nl_to_logic", "pl", "fol", "jtms", "stakes"):
            assert (
                results[phase].status.name == "COMPLETED"
            ), f"{phase}: {results[phase].error}"
        assert "first_reading" in calls and "argument_quality" in calls
        # Tampered control: no writer, the reading never lands, the check fires.
        tampered, _ = run(_go(False))
        assert tampered["quality"].status.name == "FAILED"
        assert "before the reading" in (tampered["quality"].error or "")


def _assert_synthesis_selector_sites(source: str) -> None:
    """Account for every direct selector call, including confidence ordering."""
    import ast
    import textwrap

    tree = ast.parse(textwrap.dedent(source))
    calls = sorted(
        (
            node
            for node in ast.walk(tree)
            if isinstance(node, ast.Call)
            and (
                isinstance(node.func, ast.Name)
                and node.func.id == "select_for_budget"
                or isinstance(node.func, ast.Attribute)
                and node.func.attr == "select_for_budget"
            )
        ),
        key=lambda node: (node.lineno, node.col_offset),
    )
    expected = (
        "select_for_budget(_f_units, max_items_per_field, text_length=state_text_length(state))",
        "select_for_budget(_firm, _seats, text_length=state_text_length(state))",
        "select_for_budget(_low, max(0, _seats - len(_chosen_firm)), text_length=state_text_length(state))",
        "select_for_budget(_ordered, len(_ordered), text_length=state_text_length(state))",
    )
    assert [ast.dump(call) for call in calls] == [
        ast.dump(ast.parse(call, mode="eval").body) for call in expected
    ], "synthesis selector sites or their budgets changed; account for every site"


class TestSourceCensus:
    """Every budgeted site #4081 lists is wired through the ONE seam, at its
    unchanged budget; the sites deliberately left out still call the selector."""

    def test_the_budgets_match_the_sites(self) -> None:
        import inspect

        source = inspect.getsource(ic)
        for literal in (
            "budgeted_selection(state_obj, _population, 8)",
            "budgeted_selection(_deb_state, _deb_units, 6)",
            "budgeted_selection(_gov_state, _gov_units, 6)",
            "budgeted_selection(_jtms_state, _jtms_units, 10)",
            "budgeted_selection(_ntl_state, _ntl_units, 6)",
            "budgeted_selection(state, _stakes_units, 30)",
        ):
            assert (
                literal in source
            ), f"a listed site lost its seam or its budget: {literal}"
        stakes = inspect.getsource(ic._invoke_stakes_extractor)
        # The keyword, not the words: the function's comment names the field
        # to say the record does not carry it.
        assert "largest_uncovered_stretch=" not in stakes
        # Synthesis: arguments armed, fallacy lines untouched.
        briefing = inspect.getsource(DeepSynthesisAgent.build_artifact_briefing)
        assert "budgeted_selection(" in briefing
        _assert_synthesis_selector_sites(briefing)

    def test_synthesis_census_rejects_an_extra_site_and_changed_budget(self) -> None:
        import inspect

        briefing = inspect.getsource(DeepSynthesisAgent.build_artifact_briefing)
        with pytest.raises(AssertionError, match="selector sites"):
            _assert_synthesis_selector_sites(
                briefing + "\n    select_for_budget(_syn_units, 15)\n"
            )
        with pytest.raises(AssertionError, match="selector sites"):
            _assert_synthesis_selector_sites(
                briefing.replace(
                    "_f_units, max_items_per_field, text_length=state_text_length(state)",
                    "_f_units, 999, text_length=state_text_length(state)",
                )
            )

    def test_the_replay_covers_every_listed_site(self) -> None:
        from scripts.panel import budget_priority_replay as replay

        for site in BUDGETS:
            assert site in replay.SITES
        for site in ("propositional_logic", "fol_reasoning"):
            assert site in replay.SITES
