"""#3907 ask 3 — a compared replay tag is read with both regimes.

A replay tag re-ran the **acts** only: its analysis phases ran under its
**source tag**'s regime. #3851's comparison read the replay's own act
record, so a cycle whose analysis had been sampled differently could be
compared with it, and the condition-2 counter chained the change as one
series. The measured instance (R1269): c24 ran the thinking pin run-wide,
c23b's analysis ran under c23 at the endpoint default, and nothing on the
comparison path said so.

The witnesses use invented tags and injected seats; nothing here reads the
corpus, pays a call or touches a network. On a tree without the reading
(:func:`act_pins.analysis_reading`), the source-tag witness and the two
refusal witnesses fail — the born-red control is the shape itself.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, Mapping

import pytest

from scripts.panel import act_pins
from scripts.panel import run_cycle
from tests.unit.scripts.panel.test_act_pins_3851 import (  # noqa: F401
    THINKING,
    _config,
    _pins,
    _plain_cycle,
    _replay_tag,
    _run,
)

#: Read through ``getattr`` with a fallback so that this file still
#: COLLECTS on a tree without the reading: the witness is then one failure
#: per behaviour (the missing call raises inside its test), not one
#: collection error that hides which behaviours are absent.
SCOPE = getattr(act_pins, "THINKING_SCOPE_PIN", "LLM_ANTHROPIC_THINKING_PHASES")
ACTS_ONLY = ",".join(
    getattr(
        act_pins,
        "ACT_PHASES",
        ("act1_framing", "act2_narrative", "act3_conclusion"),
    )
)
ANALYSIS = getattr(act_pins, "ANALYSIS_PINS", (THINKING, SCOPE))


def _seat(**values: Any) -> Dict[str, act_pins.Pin]:
    return _pins(**values)


def _replay_with_source(
    root: Path,
    tag: str = "c23b",
    source: str = "c23",
    act_values: Mapping[str, Any] | None = None,
    source_manifest: Mapping[str, Any] | None = None,
) -> Path:
    """A replay tag whose acts ran under ``act_values`` and whose analysis
    ran under ``source`` — the c23b shape, invented."""
    cycles = root / "results" / "panel_cycles"
    cycle = _replay_tag(cycles / tag, dict(act_values or {THINKING: "disabled"}))
    (cycle / "pipeline.json").write_text(
        json.dumps({"rc": 0, "stage": "live", "source_cycle": source}),
        encoding="utf-8",
    )
    _plain_cycle(
        cycles / source,
        dict(source_manifest if source_manifest is not None else {"LLM_SEED": "7"}),
    )
    return cycle


# ---------------------------------------------------------------------------
# The derived reading
# ---------------------------------------------------------------------------


class TestTheRegimeIsDerivedFromThePinAndItsScope:
    def test_an_unset_pin_leaves_the_analysis_at_the_default(self) -> None:
        regime = act_pins.regime_of(act_pins.from_entries({}))

        assert regime.pinned is False
        assert regime.describe() == act_pins.DEFAULT_REGIME

    def test_an_unscoped_pin_reaches_the_analysis(self) -> None:
        regime = act_pins.regime_of(act_pins.from_entries({THINKING: "disabled"}))

        assert (regime.pinned, regime.value, regime.scope) == (
            True,
            "disabled",
            None,
        )

    def test_a_scope_that_names_only_the_acts_keeps_the_pin_off_the_analysis(
        self,
    ) -> None:
        """The act decision, carried by the scope: the pin is SET, and the
        analysis phases still run at the endpoint default. Read as "unset",
        the two would be indistinguishable — which is the whole point."""
        pins = act_pins.from_entries({THINKING: "disabled", SCOPE: ACTS_ONLY})

        regime = act_pins.regime_of(pins)

        assert regime.pinned is False
        assert regime.describe() == act_pins.DEFAULT_REGIME

    def test_a_scope_that_names_another_phase_reaches_the_analysis(self) -> None:
        pins = act_pins.from_entries(
            {THINKING: "disabled", SCOPE: f"{ACTS_ONLY},extract"}
        )

        assert act_pins.regime_of(pins).pinned is True

    def test_a_scope_that_names_no_phase_says_nothing(self) -> None:
        """The runtime refuses such a scope at the first call, so a record
        carrying it describes no run this reading can trust."""
        pins = act_pins.from_entries({THINKING: "disabled", SCOPE: " , "})

        regime = act_pins.regime_of(pins)

        assert regime.pinned is None
        assert "names no phase" in regime.problems[0]

    def test_a_presence_only_pin_says_nothing(self) -> None:
        pins = {
            THINKING: act_pins.Pin(set=True, recorded=False),
            SCOPE: act_pins.Pin(set=False, recorded=True),
        }

        regime = act_pins.regime_of(pins)

        assert regime.pinned is None
        assert "presence only" in regime.problems[0]

    def test_a_presence_only_scope_says_nothing(self) -> None:
        pins = {
            THINKING: act_pins.Pin(set=True, value="disabled", recorded=True),
            SCOPE: act_pins.Pin(set=True, recorded=False),
        }

        regime = act_pins.regime_of(pins)

        assert regime.pinned is None
        assert "scope" in regime.problems[0]

    def test_a_manifest_verdict_of_not_applied_is_the_default(self) -> None:
        """`set but no Anthropic route resolved` is a pin that did not act:
        presenting it as the analysis regime would name a setting no call
        received."""
        pins = act_pins.from_entries(
            {
                THINKING: {
                    "value": "disabled",
                    "verdict": "set but no Anthropic route resolved — not applied",
                }
            }
        )

        assert act_pins.regime_of(pins).pinned is False


class TestTheActsAreReadPhaseByPhase:
    def test_a_scope_that_lists_only_one_act_pins_that_one(self) -> None:
        pins = act_pins.from_entries({THINKING: "disabled", SCOPE: "act2_narrative"})

        acts = act_pins.act_regime(pins)

        assert acts["act2_narrative"].set is True
        assert acts["act1_framing"].set is False
        assert acts["act3_conclusion"].set is False

    def test_a_scope_that_lists_the_acts_pins_them_as_the_raw_pin_would(self) -> None:
        """The c25 shape: pin + scope names the three acts, and the acts'
        effective regime equals an unscoped pin's. A comparison by raw value
        would call this a change; the acts did not change."""
        unscoped = act_pins.act_regime(act_pins.from_entries({THINKING: "disabled"}))
        scoped = act_pins.act_regime(
            act_pins.from_entries({THINKING: "disabled", SCOPE: ACTS_ONLY})
        )

        outcome, names = act_pins.compare_act_regimes(scoped, unscoped)

        assert outcome == act_pins.EQUAL
        assert names == ANALYSIS


# ---------------------------------------------------------------------------
# The source tag
# ---------------------------------------------------------------------------


class TestAReplayIsFollowedToItsSourceTag:
    def test_the_analysis_is_read_from_the_source_tag_not_the_acts(
        self, tmp_path: Path
    ) -> None:
        """The born-red witness: the replay's own record says the acts ran
        under ``disabled``; its source tag's manifest sets no pin. The
        analysis regime is the source's — the default — and reading the
        replay's record would say the opposite."""
        cycle = _replay_with_source(
            tmp_path,
            act_values={THINKING: "disabled"},
            source_manifest={"LLM_SEED": "7"},
        )

        regime = act_pins.analysis_reading(cycle, tmp_path / "results")

        assert regime.pinned is False
        assert "source tag c23" in regime.source

    def test_a_plain_cycle_is_read_from_its_own_signatures(
        self, tmp_path: Path
    ) -> None:
        cycle = _plain_cycle(
            tmp_path / "results" / "panel_cycles" / "c24",
            {THINKING: "disabled"},
        )

        regime = act_pins.analysis_reading(cycle, tmp_path / "results")

        assert regime.pinned is True
        assert regime.value == "disabled"
        assert regime.source == "signatures (manifest)"

    def test_a_replay_that_names_no_source_is_undecidable(self, tmp_path: Path) -> None:
        cycle = _replay_tag(
            tmp_path / "results" / "panel_cycles" / "c9", {THINKING: "disabled"}
        )

        regime = act_pins.analysis_reading(cycle, tmp_path / "results")

        assert regime.pinned is None
        assert "names no source cycle" in regime.problems[0]

    def test_a_source_tag_absent_from_this_seat_is_undecidable(
        self, tmp_path: Path
    ) -> None:
        cycles = tmp_path / "results" / "panel_cycles"
        cycle = _replay_tag(cycles / "c23b", {THINKING: "disabled"})
        (cycle / "pipeline.json").write_text(
            json.dumps({"source_cycle": "c23"}), encoding="utf-8"
        )

        regime = act_pins.analysis_reading(cycle, tmp_path / "results")

        assert regime.pinned is None
        assert "c23" in regime.problems[0]

    def test_a_replay_chain_that_loops_is_undecidable(self, tmp_path: Path) -> None:
        cycles = tmp_path / "results" / "panel_cycles"
        for tag, source in (("c1", "c2"), ("c2", "c1")):
            cycle = _replay_tag(cycles / tag, {THINKING: "disabled"})
            (cycle / "pipeline.json").write_text(
                json.dumps({"source_cycle": source}), encoding="utf-8"
            )

        regime = act_pins.analysis_reading(cycles / "c1", tmp_path / "results")

        assert regime.pinned is None
        assert "loops" in regime.problems[0]


# ---------------------------------------------------------------------------
# The cycle stops before the first paid call
# ---------------------------------------------------------------------------


def _refusal(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Dict[str, Any]:
    """The c23b/c24 shape, invented: the seat pins the acts run-wide, the
    compared replay's acts agree, and its analysis ran at the default."""
    cfg = _config(tmp_path, compared="c23b")
    _replay_with_source(tmp_path)
    monkeypatch.setattr(
        act_pins, "env_pins", lambda env=None: _seat(**{THINKING: "disabled"})
    )

    return _run(cfg)


class TestACertainAnalysisMismatchStopsTheCycle:
    def test_the_acts_agree_and_the_analysis_does_not(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        summary = _refusal(tmp_path, monkeypatch)

        act_pins_reading = summary["act_pins"]
        assert act_pins_reading["outcome"][THINKING] == act_pins.EQUAL
        assert act_pins_reading["analysis"]["outcome"] == act_pins.MISMATCH

    def test_the_cycle_stops_before_the_first_paid_call(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        summary = _refusal(tmp_path, monkeypatch)

        assert summary["_calls"] == [], (
            "the analysis refusal must come before the first paid call — "
            f"the cycle ran {summary['_calls']!r}"
        )
        assert summary["exit_code"] == run_cycle.EXIT_STOPPED

    def test_the_refusal_names_the_analysis_and_the_way_out(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        stopped = str(_refusal(tmp_path, monkeypatch)["stopped"])

        assert "ANALYSIS" in stopped
        assert "source tag c23" in stopped
        assert "--declare-act-pin-change" in stopped
        assert THINKING in stopped

    def test_a_scope_that_lists_the_acts_agrees_with_the_source_tag(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The c25 shape: the seat pins the acts through the scope, the
        analysis stays at the endpoint default, and the compared replay's
        analysis ran at the default too. No declaration, no new series."""
        cfg = _config(tmp_path, compared="c23b")
        _replay_with_source(tmp_path)
        monkeypatch.setattr(
            act_pins,
            "env_pins",
            lambda env=None: _seat(**{THINKING: "disabled", SCOPE: ACTS_ONLY}),
        )

        summary = _run(cfg)

        assert "pipeline" in summary["_calls"], (
            "the seat's acts are pinned by its scope and its analysis runs at "
            f"the default, like the source tag: stopped={summary['stopped']!r}"
        )
        assert summary["act_pins"]["analysis"]["outcome"] == act_pins.EQUAL
        assert summary["act_pins"]["faces"]["acts"] == act_pins.EQUAL

    def test_a_declared_analysis_change_runs_and_opens_a_new_series(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        cfg = _config(tmp_path, compared="c23b", declared_pin_changes=(THINKING,))
        _replay_with_source(tmp_path)
        monkeypatch.setattr(
            act_pins, "env_pins", lambda env=None: _seat(**{THINKING: "disabled"})
        )

        summary = _run(cfg)

        assert "pipeline" in summary["_calls"]
        assert summary["act_pins"]["declared"] == [THINKING]
        step = run_cycle.condition2_step(cfg, cfg.judges)
        assert "--new-series" in step.argv
        assert "--previous-tag" not in step.argv

    def test_the_comparison_is_recorded_with_both_faces(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        cfg = _config(tmp_path, compared="c23b", declared_pin_changes=(THINKING,))
        _replay_with_source(tmp_path)
        monkeypatch.setattr(
            act_pins, "env_pins", lambda env=None: _seat(**{THINKING: "disabled"})
        )

        _run(cfg)

        record = json.loads(
            (cfg.cycle_dir / "pipeline.json").read_text(encoding="utf-8")
        )
        assert record["act_pins"]["analysis"]["outcome"] == act_pins.MISMATCH
        assert record["act_pins"]["analysis"]["read_from"].startswith("source tag c23")
        assert record["act_pins"]["declared"] == [THINKING]


# ---------------------------------------------------------------------------
# The mutation control: the comparison is what refuses
# ---------------------------------------------------------------------------


class TestTheMutationControl:
    def test_a_comparison_that_always_agrees_makes_the_refusal_fail(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(
            act_pins, "compare_regimes", lambda ours, theirs: act_pins.EQUAL
        )

        summary = _refusal(tmp_path, monkeypatch)

        assert "pipeline" in summary["_calls"], (
            "a comparison that always agrees must let the cycle spend — the "
            "refusal is what stops it"
        )

    def test_a_comparison_that_always_differs_makes_the_agreement_fail(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        cfg = _config(tmp_path, compared="c23b")
        _replay_with_source(tmp_path)
        monkeypatch.setattr(
            act_pins,
            "env_pins",
            lambda env=None: _seat(**{THINKING: "disabled", SCOPE: ACTS_ONLY}),
        )
        monkeypatch.setattr(
            act_pins, "compare_regimes", lambda ours, theirs: act_pins.MISMATCH
        )

        summary = _run(cfg)

        assert summary["exit_code"] == run_cycle.EXIT_STOPPED
        assert summary["_calls"] == []
