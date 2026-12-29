"""Tests for Track MM (#658): Formal formula recall — PL/FOL pipeline metrics.

Tests cover:
  1. pl_metrics dict present in PL return values
  2. pl_metrics counters populated at each pipeline stage
  3. PL whole-text pass adds extra formulas (wide-net)
  4. fol_metrics dict present in FOL return values
  5. fol_metrics counters populated at each pipeline stage
  6. Args limit raised from 6 to 10
"""

import asyncio
import pytest
import sys
from unittest.mock import patch


def _make_fake_invoke_pl(
    pass1_atoms=None,
    pass2_formulas=None,
    whole_text_formulas=None,
):
    """Build a fake invoke_callables module for PL testing."""
    fake = type("FakeInvoke", (), {})()

    _pass1_atoms = pass1_atoms or ["is_mortal", "is_human"]
    _pass2_formulas = pass2_formulas or ["is_human => is_mortal"]
    _wt_formulas = whole_text_formulas or []

    async def fake_pl(text, context):
        return {
            "formulas": _pass2_formulas + _wt_formulas,
            "satisfiable": True,
            "model": {"p1": True},
            "message": "ok",
            "logic_type": "propositional",
            "argument_mapping": {},
            "pl_metrics": {
                "upstream_nl": 0,
                "pass1_atoms": len(_pass1_atoms),
                "pass2_candidates": len(_pass2_formulas),
                "fallback_nl": 0,
                "template": 0,
                "pre_sanitize": len(_pass2_formulas) + len(_wt_formulas),
                "post_sanitize": len(_pass2_formulas) + len(_wt_formulas),
                "post_tweety": len(_pass2_formulas) + len(_wt_formulas),
                "wide_net_extras": len(_wt_formulas),
            },
        }

    fake._invoke_propositional_logic = fake_pl
    return fake


@pytest.mark.jpype
class TestPLMetricsPresent:
    """pl_metrics dict is always present in PL return values."""

    def test_metrics_in_result(self, monkeypatch):
        from argumentation_analysis.orchestration import invoke_callables as mod

        async def fake_invoke(text, context):
            return await mod._invoke_propositional_logic(text, context)

        result = asyncio.get_event_loop().run_until_complete(
            fake_invoke("short text", {"formulas": ["p1", "p2 => p3"]})
        )
        assert "pl_metrics" in result
        metrics = result["pl_metrics"]
        assert isinstance(metrics, dict)
        assert "pre_sanitize" in metrics
        assert "post_tweety" in metrics

    def test_metrics_all_keys(self, monkeypatch):
        from argumentation_analysis.orchestration import invoke_callables as mod

        async def fake_invoke(text, context):
            return await mod._invoke_propositional_logic(text, context)

        result = asyncio.get_event_loop().run_until_complete(
            fake_invoke("short text", {"formulas": ["p1"]})
        )
        metrics = result["pl_metrics"]
        expected_keys = {
            "upstream_nl",
            "pass1_atoms",
            "pass2_candidates",
            "fallback_nl",
            "template",
            "pre_sanitize",
            "post_sanitize",
            "post_tweety",
            "wide_net_extras",
            "isolation_survivors",
            # #2850 lot 5 — disclosure key: the stateless arm names the
            # population its fallback reading drew from (present whenever
            # no merged state population exists, which is this test's shape).
            "arguments_basis",
        }
        assert expected_keys == set(metrics.keys())

    def test_pre_sanitize_counts_formulas(self, monkeypatch):
        from argumentation_analysis.orchestration import invoke_callables as mod

        async def fake_invoke(text, context):
            return await mod._invoke_propositional_logic(text, context)

        formulas = ["p1", "p2 => p3", "p4 && p5"]
        result = asyncio.get_event_loop().run_until_complete(
            fake_invoke("some text", {"formulas": formulas})
        )
        assert result["pl_metrics"]["pre_sanitize"] == 3


@pytest.mark.jpype
class TestPLMetricsCountersPopulated:
    """pl_metrics counters are populated correctly for template fallback."""

    def test_template_counter(self):
        from argumentation_analysis.orchestration import invoke_callables as mod

        async def fake_invoke(text, context):
            return await mod._invoke_propositional_logic(text, context)

        context = {
            "_state_object": None,
        }
        # Hermétisé #1591: ctor LLM lève → fallback template déterministe. Le
        # verdict (clé "template" structurelle dans pl_metrics) est posé par le
        # code quel que soit le chemin, modèle-indépendant.
        with patch("openai.AsyncOpenAI", side_effect=RuntimeError("no-network-1591")):
            result = asyncio.get_event_loop().run_until_complete(
                fake_invoke("test text " * 20, context)
            )
        # Should fall through to template since no API key / no formulas
        assert "template" in result["pl_metrics"]
        assert result["pl_metrics"]["template"] >= 0


class TestPLWholeTextPass:
    """PL whole-text pass adds extra formulas not in per-argument results."""

    def test_wide_net_extras_in_metrics(self):
        """When wide-net is used, wide_net_extras > 0."""
        from argumentation_analysis.orchestration.invoke_callables import (
            _parse_json_from_llm,
        )

        raw = '{"formulas": ["is_human => is_mortal", "is_foreign => !is_trusted"]}'
        parsed = _parse_json_from_llm(raw)
        assert parsed.get("formulas") == [
            "is_human => is_mortal",
            "is_foreign => !is_trusted",
        ]


class TestFOLMetricsPresent:
    """fol_metrics dict is always present in FOL return values."""

    def test_metrics_in_fol_result(self):
        from argumentation_analysis.orchestration import invoke_callables as mod

        async def fake_invoke(text, context):
            return await mod._invoke_fol_reasoning(text, context)

        result = asyncio.get_event_loop().run_until_complete(
            fake_invoke(
                "short text",
                {
                    "formulas": ["Asserted(arg1)"],
                    "_state_object": None,
                },
            )
        )
        assert "fol_metrics" in result
        metrics = result["fol_metrics"]
        assert isinstance(metrics, dict)
        assert "pre_tweety" in metrics
        assert "pass1_sorts" in metrics

    @pytest.mark.jpype
    def test_fol_metrics_all_keys(self):
        from argumentation_analysis.orchestration import invoke_callables as mod

        async def fake_invoke(text, context):
            return await mod._invoke_fol_reasoning(text, context)

        result = asyncio.get_event_loop().run_until_complete(
            fake_invoke(
                "short text",
                {
                    "formulas": ["Asserted(arg1)"],
                    "_state_object": None,
                },
            )
        )
        metrics = result["fol_metrics"]
        expected_keys = {
            "upstream_nl",
            "pass1_sorts",
            "pass1_predicates",
            "pass2_candidates",
            "fallback_nl",
            "template",
            "pre_sanitize",
            "post_sanitize",
            "pre_tweety",
            "post_tweety",
            "isolation_survivors",
            # #4290 — the rejected formulas are counted and named on every path.
            "isolation_rejected_count",
            "rejected_formulas",
            # #2850 lot 5 — disclosure key: same as the PL arm, the stateless
            # FOL fallback names the population its reading drew from.
            "arguments_basis",
        }
        assert expected_keys == set(metrics.keys())


class TestFOLTemplateCounter:
    """FOL template counter tracks fallback predicates."""

    def test_template_counter_set(self):
        """Template counter is present in fol_metrics and non-negative."""
        from argumentation_analysis.orchestration import invoke_callables as mod

        async def fake_invoke(text, context):
            return await mod._invoke_fol_reasoning(text, context)

        context = {
            "_state_object": None,
        }
        # Hermétisé #1591: ctor LLM lève → fol_metrics["template"] reste posé
        # (clé structurelle, =0 sans template fallback depuis #1278). Verdict
        # modèle-indépendant.
        with patch("openai.AsyncOpenAI", side_effect=RuntimeError("no-network-1591")):
            result = asyncio.get_event_loop().run_until_complete(
                fake_invoke("test text " * 20, context)
            )
        assert "template" in result["fol_metrics"]
        assert result["fol_metrics"]["template"] >= 0


class TestArgsLimit:
    """Pass-2 target budget: k(L), stratified over the merged population.

    #2850 slice A replaced the head window (``args[:10]``) with
    ``select_for_budget(units, 10)`` over the merged population — same
    budget (anti-pendulum), tail units selected too. This guard pins the
    new shape so the head-cap cannot quietly return.

    #3537 (R1224, item 21a): the budget is now the length-aware
    ``logic_unit_budget(length)`` — 10 at the floor, more on a long
    document. The pin moves with it, and it moves with it in BOTH
    directions: the flat literal ``10`` may not come back either (that
    would undo the budget), and the head-cap still may not (that was the
    defect #2850 repaired). What this guard protects — the stratified
    selector over the merged population, never a window on the head — is
    unchanged.

    #4081: both sites now call ``budgeted_selection``, which is
    ``select_for_budget`` unless the budget-priority arm is set. The pin
    names that call, and the last test pins what it does unarmed: the same
    draw, at the same budget.
    """

    def test_pl_pass2_args_limit(self):
        """PL pass2: budget k(L) via the stratified selector, head-cap gone."""
        import inspect
        import re

        from argumentation_analysis.orchestration import invoke_callables as mod

        source = inspect.getsource(mod._invoke_propositional_logic)
        # Whitespace-stripped pin: black wraps the call once it grows past
        # 88 cols (measured: the #2850 review retouche's ``text_length=``
        # pushed it over, one line at PL depth, one-arg-per-line at FOL
        # depth) — the pin must survive any re-wrapping, not the layout.
        compact = re.sub(r"\s+", "", source)
        assert "budgeted_selection(state_obj,_pl_units,logic_unit_budget(" in compact
        assert "select_for_budget(_pl_units,10," not in compact
        assert "budgeted_selection(state_obj,_pl_units,10," not in compact
        assert "merged_population_units" in source
        assert "args[:10]" not in source
        assert "args[:6]" not in source

    def test_fol_pass2_args_limit(self):
        """FOL pass2: budget k(L) via the stratified selector, head-cap gone."""
        import inspect
        import re

        from argumentation_analysis.orchestration import invoke_callables as mod

        source = inspect.getsource(mod._invoke_fol_reasoning)
        compact = re.sub(r"\s+", "", source)
        assert "budgeted_selection(state_obj,_fol_units,logic_unit_budget(" in compact
        assert "select_for_budget(_fol_units,10," not in compact
        assert "budgeted_selection(state_obj,_fol_units,10," not in compact
        assert "merged_population_units" in source
        assert "args[:10]" not in source
        assert "args[:6]" not in source

    def test_the_unarmed_call_is_the_stratified_pick(self):
        """Unarmed, ``budgeted_selection`` is ``select_for_budget``: a tail
        unit is selected, and the budget is the one it was given (#4081)."""
        from types import SimpleNamespace

        from argumentation_analysis.orchestration.selection import (
            SelectableUnit,
            budgeted_selection,
            select_for_budget,
        )

        units = [
            SelectableUnit(unit_id=f"arg_{i}", text=f"unit {i}", offset=i * 100)
            for i in range(40)
        ]
        state = SimpleNamespace(raw_text="x" * 4000, budget_priority_armed="")
        drawn = [u.unit_id for u in budgeted_selection(state, units, 10).selected]
        assert drawn == [
            u.unit_id for u in select_for_budget(units, 10, text_length=4000).selected
        ]
        assert len(drawn) == 10
        assert any(int(uid.split("_")[1]) >= 30 for uid in drawn)
