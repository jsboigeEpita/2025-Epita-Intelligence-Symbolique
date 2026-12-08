"""Witness for #3903: the formal lenses examine the passages the fallacy lens
flags.

The coordinator's measurement on cycle 24: the fallacy lens flags 60
targeted units over the panel; the JTMS population, stratified by position,
holds 17 of them. A convergence is named when three lenses tell the same
passage, and on no unit did a third lens meet the fallacy lens. The lever is
a shared priority set — the units the speaker's own sophismes target —
passed to the JTMS, the ASPIC+ rule and the AF-frame selections through the
selector's existing ``priority_unit_ids`` seam. The budget never moves.

Armed like ``rests_on_armed`` (#3511): the switch resolves once at pipeline
setup, before the DAG, and rides the state as ``formal_priority_armed``; the
selection sites read that, never the environment mid-phase. Off by default —
unset or blank selects exactly as today (the first class holds it against an
independent control); an unrecognised value fails loud at setup.

Free: no key, no network, no corpus — synthetic sentences only, offsets
planted by hand.
"""

from __future__ import annotations

import asyncio
from typing import Any, Dict, List, Optional, Sequence, Set

import pytest

import argumentation_analysis.orchestration.invoke_callables as ic
from argumentation_analysis.orchestration import selection as sel

RAW_LEN = 30_000
BAND_WIDTH = RAW_LEN // 3
N_UNITS = 90
ENV = "ARGUMENTATION_FORMAL_PRIORITY"


class _State:
    """A synthetic state carrying only what the formal selections read."""

    def __init__(
        self,
        n_units: int = N_UNITS,
        targets: Sequence[str] = (),
        *,
        authors: Optional[Dict[str, str]] = None,
        arm: str = "",
    ) -> None:
        self.raw_text = "x" * RAW_LEN
        self.identified_arguments = {
            f"arg_{i}": f"unit sentence {i}" for i in range(1, n_units + 1)
        }
        self.argument_provenance = {
            f"arg_{i}": {"offset": (i - 1) * 300, "producer": "witness"}
            for i in range(1, n_units + 1)
        }
        self.identified_fallacies: Dict[str, Dict[str, Any]] = {
            f"f_{k}": {
                "target_argument_id": target,
                "move_author": (authors or {}).get(target, "speaker"),
            }
            for k, target in enumerate(targets)
        }
        self.rests_on_armed = False
        self.formal_priority_armed = arm
        self.coverage: Dict[str, Dict[str, Any]] = {}
        self.trace: List[Dict[str, Any]] = []

    def record_analysis_coverage(
        self,
        phase: str,
        k: int,
        n_total: int,
        bands_covered: int,
        bands_total: int,
        span: Optional[Any] = None,
        largest_uncovered_stretch: Optional[Any] = None,
        unit_ids: Optional[List[str]] = None,
        extra_fields: Optional[Dict[str, Any]] = None,
    ) -> None:
        self.coverage[phase] = {
            "k": k,
            "N": n_total,
            "bands_covered": bands_covered,
            "bands_total": bands_total,
            "span": span,
            "largest_uncovered_stretch": largest_uncovered_stretch,
            "unit_ids": list(unit_ids or []),
        }

    def add_trace_entry(self, **kwargs: Any) -> None:
        self.trace.append(kwargs)


def _units(state: _State) -> List[sel.SelectableUnit]:
    return sel.merged_population_units(state)


def _control(state: _State, n: int) -> sel.SelectionResult:
    """Today's selection on the same state, by the call the three sites made
    before #3903 — an independent control, no seam in between."""
    return sel.select_for_budget(_units(state), n, text_length=sel.state_text_length(state))


def _left_out(state: _State, n: int) -> List[str]:
    chosen = {u.unit_id for u in _control(state, n).selected}
    return [u.unit_id for u in _units(state) if u.unit_id not in chosen]


def _targets(n: int, count: int, *, spread: bool = True) -> List[str]:
    """``count`` unit ids the default selection of ``n`` leaves out."""
    state = _State()
    left = _left_out(state, n)
    if spread:
        step = max(1, len(left) // count)
        return [left[i] for i in range(0, len(left), step)][:count]
    return left[:count]


def _bands_of(selected: Sequence[sel.SelectableUnit]) -> Set[int]:
    return {
        sel._text_band(int(u.offset or 0), RAW_LEN, 3)
        for u in selected
        if u.offset is not None
    }


def _spy(monkeypatch) -> List[Dict[str, Any]]:
    """Capture every selector call the seam makes, and run the real one."""
    calls: List[Dict[str, Any]] = []
    real = sel.select_for_budget

    def _select(units, n, *args, **kwargs):
        # ``None`` is recorded when the call passed no priority set at all —
        # the unarmed call's exact shape.
        calls.append(
            {"n": n, "priority_unit_ids": kwargs.get("priority_unit_ids"), **kwargs}
        )
        return real(units, n, *args, **kwargs)

    monkeypatch.setattr(sel, "select_for_budget", _select)
    return calls


class TestThePrioritySetNamesTheSpeakersTargets:
    def test_it_keeps_the_targets_that_are_units(self):
        state = _State(targets=["arg_3", "arg_40", "not_a_unit"])

        assert sel.speaker_target_unit_ids(state, _units(state)) == {
            "arg_3",
            "arg_40",
        }

    @pytest.mark.parametrize(
        "author", ["reported", "character", "audience", "editorial"]
    )
    def test_a_move_that_is_not_the_speakers_earns_no_seat(self, author):
        """The convergence reader counts the fallacy lens on the speaker's
        moves only (``lens_signals``); a target nobody counts there earns
        no seat here."""
        state = _State(targets=["arg_3"], authors={"arg_3": author})

        assert sel.speaker_target_unit_ids(state, _units(state)) == frozenset()

    def test_a_state_without_a_detection_names_nothing(self):
        assert sel.speaker_target_unit_ids(_State(), _units(_State())) == frozenset()
        bare = _State()
        del bare.identified_fallacies
        assert sel.speaker_target_unit_ids(bare, _units(bare)) == frozenset()


class TestUnarmedIsTodaysSelection:
    """The default arm, held against an independent control at the three
    production budgets (JTMS 10, ASPIC+ 4, AF frame 40)."""

    @pytest.mark.parametrize("arm", ["", sel.FORMAL_PRIORITY_OFF])
    @pytest.mark.parametrize("budget", [10, 4, 40])
    def test_ids_order_and_coverage_are_the_control(self, arm, budget):
        state = _State(targets=_targets(budget, 3), arm=arm)
        control = _control(state, budget)

        result = sel.formal_lens_selection(state, _units(state), budget, arm)

        assert [u.unit_id for u in result.selected] == [
            u.unit_id for u in control.selected
        ]
        assert result == control

    @pytest.mark.parametrize(
        "arm", [sel.FORMAL_PRIORITY_HALF_SEATS, sel.FORMAL_PRIORITY_EVERY_TARGET]
    )
    def test_no_target_leaves_every_arm_at_the_control(self, arm):
        state = _State()

        assert sel.formal_lens_selection(
            state, _units(state), 10, arm
        ) == _control(state, 10)

    def test_an_unknown_arm_fails_loud(self):
        with pytest.raises(ValueError, match="unknown arm"):
            sel.formal_lens_selection(_State(), _units(_State()), 10, "maybe")


class TestEveryTarget:
    def test_each_target_left_out_takes_a_seat_at_the_same_budget(self, monkeypatch):
        targets = _targets(10, 3)
        state = _State(targets=targets, arm=sel.FORMAL_PRIORITY_EVERY_TARGET)
        calls = _spy(monkeypatch)

        result = sel.formal_lens_selection(
            state, _units(state), 10, sel.FORMAL_PRIORITY_EVERY_TARGET
        )

        chosen = [u.unit_id for u in result.selected]
        assert set(targets) <= set(chosen)
        assert len(chosen) == 10 == result.k
        assert result.n_total == N_UNITS
        assert result.priority_taken == 3
        assert calls and calls[-1]["priority_unit_ids"] == frozenset(targets)

    def test_more_targets_than_seats_never_raise_the_budget(self):
        targets = _targets(10, 14, spread=False)
        state = _State(targets=targets)

        result = sel.formal_lens_selection(
            state, _units(state), 10, sel.FORMAL_PRIORITY_EVERY_TARGET
        )

        assert result.k == 10
        assert {u.unit_id for u in result.selected} <= set(targets)

    def test_the_coverage_is_measured_on_the_units_finally_held(self):
        """Eight targets in the first third take the seats of the earliest
        non-targets: the whole second band is given away. The record must
        say so. Written while ``stratified_position`` counted a band from
        the picks it made BEFORE the priority swap and this arm recomputed
        the figure over its units: #3915 repaired the reader, the arm now
        returns the selector's own figure, and the witness holds either
        way."""
        state = _State()
        first_band = [
            u.unit_id for u in _units(state) if _bands_of([u]) == {0}
        ]
        targets = [u for u in _left_out(state, 10) if u in first_band][:8]
        assert len(targets) == 8, "the fixture needs eight left-out targets"
        state = _State(targets=targets)

        result = sel.formal_lens_selection(
            state, _units(state), 10, sel.FORMAL_PRIORITY_EVERY_TARGET
        )

        held = _bands_of(result.selected)
        assert 1 not in held
        assert result.bands_covered == len(held)
        figure = sel.coverage_figure(result.selected, RAW_LEN)
        assert (
            result.bands_covered,
            result.bands_total,
            result.span,
            result.largest_uncovered_stretch,
        ) == figure
        assert result.largest_uncovered_stretch >= 1 / 3

    def test_the_selection_stays_in_text_order(self):
        state = _State(targets=_targets(10, 5))

        result = sel.formal_lens_selection(
            state, _units(state), 10, sel.FORMAL_PRIORITY_EVERY_TARGET
        )

        offsets = [int(u.offset or 0) for u in result.selected]
        assert offsets == sorted(offsets)


class TestHalfSeats:
    def test_half_the_seats_go_to_the_targets_and_half_to_the_rest(self):
        targets = _targets(10, 6)
        state = _State(targets=targets)

        result = sel.formal_lens_selection(
            state, _units(state), 10, sel.FORMAL_PRIORITY_HALF_SEATS
        )

        chosen = [u.unit_id for u in result.selected]
        assert len(chosen) == 10 == result.k
        assert sum(1 for c in chosen if c in targets) == 5
        assert result.priority_taken == 5
        assert len(set(chosen)) == 10
        offsets = [int(u.offset or 0) for u in result.selected]
        assert offsets == sorted(offsets)

    def test_a_seat_a_family_cannot_fill_returns_to_the_other(self):
        targets = _targets(10, 2)
        state = _State(targets=targets)

        result = sel.formal_lens_selection(
            state, _units(state), 10, sel.FORMAL_PRIORITY_HALF_SEATS
        )

        chosen = [u.unit_id for u in result.selected]
        assert len(chosen) == 10
        assert set(targets) <= set(chosen)

    def test_targets_alone_take_the_whole_budget(self):
        state = _State(n_units=12)
        state.identified_fallacies = {
            f"f_{i}": {"target_argument_id": f"arg_{i}"} for i in range(1, 13)
        }

        result = sel.formal_lens_selection(
            state, _units(state), 10, sel.FORMAL_PRIORITY_HALF_SEATS
        )

        assert result.k == 10
        assert result.priority_taken == 10

    def test_both_families_keep_their_bands(self):
        """The seats of each family are stratified over the text: the
        largest uncovered stretch stays under what giving the earliest
        non-targets away measures (the every-target arm, above)."""
        targets = _targets(40, 6)
        state = _State(targets=targets)

        half = sel.formal_lens_selection(
            state, _units(state), 40, sel.FORMAL_PRIORITY_HALF_SEATS
        )
        every = sel.formal_lens_selection(
            state, _units(state), 40, sel.FORMAL_PRIORITY_EVERY_TARGET
        )

        assert _bands_of(half.selected) == {0, 1, 2}
        assert (
            half.largest_uncovered_stretch is not None
            and every.largest_uncovered_stretch is not None
            and half.largest_uncovered_stretch < every.largest_uncovered_stretch
        )


class TestTheJtmsSite:
    def _run(self, state: _State) -> Dict[str, Any]:
        return asyncio.run(ic._invoke_jtms(state.raw_text, {"_state_object": state}))

    def test_unarmed_the_site_records_todays_selection(self, monkeypatch):
        state = _State(targets=_targets(10, 3))
        calls = _spy(monkeypatch)
        control = _control(state, 10)

        self._run(state)

        record = state.coverage["jtms"]
        assert record["unit_ids"] == [u.unit_id for u in control.selected]
        assert (record["k"], record["N"]) == (10, N_UNITS)
        assert record["bands_covered"] == control.bands_covered
        assert record["span"] == control.span
        assert record["largest_uncovered_stretch"] == control.largest_uncovered_stretch
        assert calls and all(c["priority_unit_ids"] is None for c in calls)

    def test_armed_the_site_passes_the_targets_through_the_seam(self, monkeypatch):
        targets = _targets(10, 3)
        state = _State(
            targets=targets, arm=sel.FORMAL_PRIORITY_EVERY_TARGET
        )
        calls = _spy(monkeypatch)

        result = self._run(state)

        assert set(targets) <= set(state.coverage["jtms"]["unit_ids"])
        assert state.coverage["jtms"]["k"] == 10
        assert calls and calls[-1]["priority_unit_ids"] == frozenset(targets)
        # The beliefs are the units selected: the lens reads retractions on
        # the units the phase examined, by their own id.
        assert set(state.coverage["jtms"]["unit_ids"]) == {
            name.split(":", 1)[0] for name in result["beliefs"]
        }

    def test_the_switch_alone_decides_the_population(self):
        """The mutation: one state, the field toggled, nothing else."""
        targets = _targets(10, 3)
        control = _State(targets=targets)
        armed = _State(targets=targets, arm=sel.FORMAL_PRIORITY_EVERY_TARGET)

        self._run(control)
        self._run(armed)

        before = set(control.coverage["jtms"]["unit_ids"])
        after = set(armed.coverage["jtms"]["unit_ids"])
        assert len(before) == len(after) == 10
        assert before != after
        assert (set(targets) & before) == set() and set(targets) <= after


class TestTheAfFrameSite:
    def _frame(self, state: _State) -> List[str]:
        return [unit_id for unit_id, _ in ic._af_frame_pairs(_units(state), state)]

    def test_unarmed_the_frame_is_todays(self):
        state = _State(targets=_targets(40, 3))

        assert self._frame(state) == [u.unit_id for u in _control(state, 40).selected]

    def test_armed_every_target_is_a_node_at_the_same_budget(self):
        targets = _targets(40, 5)
        state = _State(targets=targets, arm=sel.FORMAL_PRIORITY_EVERY_TARGET)

        nodes = self._frame(state)

        assert len(nodes) == 40
        assert set(targets) <= set(nodes)
        assert state.coverage["af_family_frame"]["unit_ids"] == nodes

    def test_at_or_under_the_budget_the_arm_changes_nothing(self):
        """The frame then holds every unit: each target is already a node."""
        state = _State(n_units=30, arm=sel.FORMAL_PRIORITY_EVERY_TARGET)
        state.identified_fallacies = {
            "f_1": {"target_argument_id": "arg_7"},
            "f_2": {"target_argument_id": "arg_22"},
        }

        assert self._frame(state) == [f"arg_{i}" for i in range(1, 31)]


class TestTheAspicSiteStaysJoinSafe:
    """The rules cite atoms the frame holds — never a unit beyond its 40
    nodes, which ``_atom`` would rewrite (an identity break)."""

    def _run(self, state: _State, monkeypatch) -> List[List[str]]:
        from argumentation_analysis.agents.core.logic import aspic_handler
        from argumentation_analysis.orchestration import structured_arg_translator as sat

        captured: Dict[str, Any] = {}

        class _Handler:
            def analyze_aspic_framework(self, strict, defeasible, axioms):
                captured["unit_rules"] = [
                    list(r["body"]) for r in defeasible if r["name"].startswith("def_arg_")
                ]
                return {}

        async def _no_rules(input_text, arguments, atomizer=None):
            return sat.TranslationResult(
                relations=[], cause=sat.CAUSE_TRANSLATOR_UNCONFIGURED
            )

        monkeypatch.setattr(aspic_handler, "ASPICHandler", _Handler)
        monkeypatch.setattr(sat, "translate_to_aspic_rules", _no_rules)
        asyncio.run(ic._invoke_aspic(state.raw_text, {"_state_object": state}))
        return captured["unit_rules"]

    def test_unarmed_the_rules_cite_todays_four_units(self, monkeypatch):
        state = _State(targets=_targets(4, 2))
        frame = [u.unit_id for u in _control(state, 40).selected]
        expected = [
            str(u.unit_id)
            for u in sel.select_for_budget(
                [u for u in _units(state) if u.unit_id in frame], 4, text_length=RAW_LEN
            ).selected
        ]

        bodies = self._run(state, monkeypatch)

        assert bodies == [[unit] for unit in expected]
        assert state.coverage["aspic"]["unit_ids"] == expected

    def test_armed_no_rule_names_a_unit_beyond_the_frame(self, monkeypatch):
        targets = _targets(4, 3)
        state = _State(targets=targets, arm=sel.FORMAL_PRIORITY_EVERY_TARGET)

        bodies = self._run(state, monkeypatch)

        frame = set(state.coverage["af_family_frame"]["unit_ids"])
        assert len(frame) == 40
        assert len(bodies) == 4
        cited = {atom for body in bodies for atom in body}
        assert cited <= frame
        assert set(targets) <= cited
        assert state.coverage["aspic"]["unit_ids"] == [body[0] for body in bodies]


class TestTheSwitch:
    def test_the_parser_reads_a_closed_vocabulary(self):
        for raw in ("", "  ", "off", "OFF", "0", "false", "no"):
            assert ic.parse_formal_priority_value(raw) == sel.FORMAL_PRIORITY_OFF
        assert ic.parse_formal_priority_value(" half_seats ") == "half_seats"
        assert ic.parse_formal_priority_value("Half") == "half_seats"
        assert ic.parse_formal_priority_value("every_target") == "every_target"
        assert ic.parse_formal_priority_value("Every") == "every_target"

    @pytest.mark.parametrize("raw", ["ture", "1", "true", "yes", "on", "all", "targets"])
    def test_a_value_that_names_no_arm_fails_loud(self, raw):
        """With two arms a bare yes names neither: guessing one would run an
        arm nobody asked for."""
        with pytest.raises(ValueError, match=ENV):
            ic.parse_formal_priority_value(raw)

    def test_the_environment_half_reads_the_variable(self, monkeypatch):
        monkeypatch.delenv(ENV, raising=False)
        assert ic.formal_priority_from_env() == sel.FORMAL_PRIORITY_OFF
        monkeypatch.setenv(ENV, "every_target")
        assert ic.formal_priority_from_env() == "every_target"

    @pytest.mark.parametrize(
        "arm", [sel.FORMAL_PRIORITY_HALF_SEATS, sel.FORMAL_PRIORITY_EVERY_TARGET]
    )
    def test_the_seam_reads_the_state_never_the_environment(self, monkeypatch, arm):
        """The variable set alone arms nothing: the resolved arm rides the
        state (#3511 review, point 1)."""
        monkeypatch.setenv(ENV, arm)
        state = _State(targets=_targets(10, 3))

        result = sel.formal_lens_selection(state, _units(state), 10, state.formal_priority_armed)

        assert result == _control(state, 10)


class TestTheSwitchResolvesBeforeTheDag:
    """#3903 — the switch resolves ONCE, at pipeline setup, BEFORE the DAG,
    where ``rests_on`` and the phase skip resolve theirs."""

    ENV = ENV

    @staticmethod
    def _run(monkeypatch, env_value, context=None):
        from argumentation_analysis.core.capability_registry import (
            CapabilityRegistry,
        )
        from argumentation_analysis.core.shared_state import UnifiedAnalysisState
        from argumentation_analysis.orchestration.unified_pipeline import (
            run_unified_analysis,
        )

        if env_value is None:
            monkeypatch.delenv(ENV, raising=False)
        else:
            monkeypatch.setenv(ENV, env_value)
        text = "Synthetic text for the formal-priority switch witness."
        state = UnifiedAnalysisState(text)
        # An empty registry: no provider resolves, so no phase reaches a
        # model — the run exercises the wiring, not the analysis (the #3377
        # witness shape).
        result = asyncio.run(
            run_unified_analysis(
                text,
                workflow_name="spectacular",
                registry=CapabilityRegistry(),
                state=state,
                context=context,
            )
        )
        return state, result

    def test_an_unrecognised_value_raises_at_setup(self, monkeypatch):
        with pytest.raises(ValueError, match=ENV):
            self._run(monkeypatch, "everyting")

    def test_the_state_records_the_arm(self, monkeypatch):
        state, result = self._run(monkeypatch, "every_target")

        assert state.formal_priority_armed == "every_target"
        assert result["formal_priority_armed"] == "every_target"
        snapshot = state.get_state_snapshot(summarize=False)
        assert snapshot["formal_priority_armed"] == "every_target"
        assert (
            state.get_state_snapshot(summarize=True)["formal_priority_armed"]
            == "every_target"
        )

    def test_the_control_run_records_off(self, monkeypatch):
        state, result = self._run(monkeypatch, None)

        assert state.formal_priority_armed == "off"
        assert result["formal_priority_armed"] == "off"

    def test_the_context_override_wins_over_the_environment(self, monkeypatch):
        state, _ = self._run(
            monkeypatch, "off", context={"formal_priority": "half_seats"}
        )

        assert state.formal_priority_armed == "half_seats"
