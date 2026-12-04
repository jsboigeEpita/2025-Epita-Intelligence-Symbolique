"""#3851 — the act sampling pins: recorded by value, compared before a spend.

The defect this witnesses is a **hole in the record**, not a wrong
number: nothing wrote down the values of the settings the acts are
sampled under (``ACTING_PINS``). A replay's tag said only *that* the
seat set a pin — the gate's presence row — and a plain cycle's signature
kept the environment manifest of the run it had replayed. Two cycles
could therefore be compared while their acts had been sampled
differently, and neither the tag nor the comparison could say so.

Three asks, three witnesses, on the shape the c22a and c23 tags really
carry (measured on this seat, 04/12: ``act_replay.json`` with the gate's
``notes.pins`` rows, and signatures whose manifest holds three model ids
and no thinking pin):

* **ask 1** — the replay writes the seat's pin **values** into the tag
  (``act_replay.json``) and beside the signatures (``act_replay.act_pins``).
* **ask 2** — ``run_cycle --compare-with-tag`` reads the compared tag's
  effective pins and **refuses an undeclared mismatch before the first
  paid call**; a declared change reaches the condition-2 counter as a
  new series.
* **ask 3** — one witness per ask, plus a **mutation control**: the
  comparison is what refuses, and a comparison that always says "equal"
  makes the refusal witness fail.

Nothing here pays a call, reads the corpus or touches a network: every
fixture is invented, and the seat's pins are injected.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Mapping

import pytest

from scripts.panel import act_pins
from scripts.panel import act_replay_live as live
from scripts.panel import run_cycle
from tests.unit.scripts.panel.test_act_replay_live_3658 import (  # noqa: F401
    DOCS,
    _record,
    base,
    build_cycle,
    rig,
    salt,
    seat,
)

THINKING = "LLM_ANTHROPIC_THINKING"

HEAD = {"head": "a" * 40, "tree": "b" * 40, "dirty": False}
CREDIT = {"usage": 0.0, "limit": 100.0, "limit_remaining": 100.0}


# ---------------------------------------------------------------------------
# Fixtures: the two shapes a tag really has
# ---------------------------------------------------------------------------


def _replay_tag(cycle: Path, pins: Mapping[str, Any]) -> Path:
    """A replay tag whose record carries the pin **values** (the shape
    #3851 gives a replay)."""
    cycle.mkdir(parents=True, exist_ok=True)
    (cycle / "act_replay.json").write_text(
        json.dumps(
            {
                "provenance": {"instrument": "live act replay of a harvested cycle"},
                "ok": True,
                "act_pins": {
                    "unit": "the sampling pins the acts ran under, by value",
                    "source": "the seat that ran the acts",
                    "pins": {name: pins.get(name) for name in act_pins.ACTING_PINS},
                },
            }
        ),
        encoding="utf-8",
    )
    return cycle


def _presence_only_tag(cycle: Path) -> Path:
    """The c22a/c23 shape: the replay's gate rows, presence only.

    This is what the tags measured on 04/12 carry — ``seat: true`` for a
    pin the seat set, and no value anywhere.
    """
    cycle.mkdir(parents=True, exist_ok=True)
    (cycle / "act_replay.json").write_text(
        json.dumps(
            {
                "provenance": {"instrument": "live act replay of a harvested cycle"},
                "ok": True,
                "gate": {
                    "ok": True,
                    "refusals": [],
                    "notes": {
                        "pins": {
                            name: {
                                "recorded": False,
                                "seat": name == THINKING,
                                "equal": False,
                                "note": "not recorded: the acts run under today's default",
                            }
                            for name in act_pins.ACTING_PINS
                        }
                    },
                },
            }
        ),
        encoding="utf-8",
    )
    return cycle


def _plain_cycle(cycle: Path, pins: Mapping[str, Any]) -> Path:
    """A plain pipeline cycle: the pins live in the signatures' manifest."""
    signatures = cycle / "signatures"
    signatures.mkdir(parents=True, exist_ok=True)
    (signatures / "signature_doc_t1.json").write_text(
        json.dumps(
            {
                "opaque_id": "doc_t1",
                "provenance": {
                    "chat_model_id": "invented-model-3851",
                    "environment": {
                        "overrides": {"pinned_overrides": dict(pins)},
                    },
                },
            }
        ),
        encoding="utf-8",
    )
    return cycle


def _pins(**values: Any) -> Dict[str, act_pins.Pin]:
    """The seat's pins, built by hand: a pin set, or unset. Built through
    the entries reader, so a test that replaces ``env_pins`` on the module
    can still build its own seat."""
    return act_pins.from_entries(values)


def _unset_seat(env: Any = None) -> Dict[str, act_pins.Pin]:
    return act_pins.from_entries({})


# ---------------------------------------------------------------------------
# The reader
# ---------------------------------------------------------------------------


class TestTheReader:
    def test_a_replay_tag_is_read_from_its_own_record(self, tmp_path: Path) -> None:
        cycle = _replay_tag(tmp_path / "panel_cycles" / "c23a", {THINKING: "disabled"})

        reading = act_pins.tag_pins(cycle)

        assert reading.source == "act_replay.json:act_pins"
        pin = reading.pins[THINKING]
        assert (pin.set, pin.value, pin.recorded) == (True, "disabled", True)

    def test_a_presence_only_record_is_read_for_its_presence_not_its_value(
        self, tmp_path: Path
    ) -> None:
        """The c22a/c23 shape: the record says a pin was set, and never
        says which value. The reader must not invent one."""
        cycle = _presence_only_tag(tmp_path / "panel_cycles" / "c22a")

        reading = act_pins.tag_pins(cycle)

        assert "presence only" in reading.source
        pin = reading.pins[THINKING]
        assert pin.set is True
        assert pin.recorded is False
        assert pin.value is None

    def test_a_plain_cycle_is_read_from_its_signatures_manifest(
        self, tmp_path: Path
    ) -> None:
        cycle = _plain_cycle(tmp_path / "panel_cycles" / "c23", {THINKING: "disabled"})

        reading = act_pins.tag_pins(cycle)

        assert reading.source == "signatures (manifest)"
        assert reading.pins[THINKING].value == "disabled"
        assert reading.pins["LLM_SEED"].set is False

    def test_a_tag_that_records_no_pin_is_undecidable_never_equal(
        self, tmp_path: Path
    ) -> None:
        cycle = tmp_path / "panel_cycles" / "c0"
        cycle.mkdir(parents=True)

        reading = act_pins.tag_pins(cycle)

        assert all(pin.set is None for pin in reading.pins.values())

    def test_a_comparison_that_cannot_be_made_is_undecidable(self) -> None:
        mine = act_pins.Pin(set=True, value="disabled", recorded=True)
        theirs = act_pins.Pin(set=True, recorded=False)

        assert act_pins.compare(mine, theirs) == act_pins.UNDECIDABLE

    def test_one_side_set_and_the_other_not_is_a_certain_mismatch(self) -> None:
        mine = act_pins.Pin(set=False, recorded=True)
        theirs = act_pins.Pin(set=True, value="disabled", recorded=True)

        assert act_pins.compare(mine, theirs) == act_pins.MISMATCH

    def test_two_values_that_differ_are_a_mismatch(self) -> None:
        mine = act_pins.Pin(set=True, value="disabled", recorded=True)
        theirs = act_pins.Pin(set=True, value="enabled", recorded=True)

        assert act_pins.compare(mine, theirs) == act_pins.MISMATCH

    def test_two_values_that_agree_are_equal(self) -> None:
        mine = act_pins.Pin(set=True, value="disabled", recorded=True)
        theirs = act_pins.Pin(set=True, value="disabled", recorded=True)

        assert act_pins.compare(mine, theirs) == act_pins.EQUAL

    def test_the_seat_is_read_from_its_environment(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("LLM_SEED", "7")
        monkeypatch.delenv(THINKING, raising=False)

        pins = act_pins.env_pins()

        assert set(pins) == set(act_pins.ACTING_PINS)
        assert (pins["LLM_SEED"].set, pins["LLM_SEED"].value) == (True, "7")
        assert pins[THINKING].set is False

    def test_an_environment_string_and_a_typed_value_are_one_setting(self) -> None:
        """The seat is read as an environment string; a manifest records a
        typed value. ``"0.7"`` and ``0.7`` must not be read as a change."""
        from_env = act_pins.Pin(set=True, value="0.7", recorded=True, source="env")
        from_manifest = act_pins.Pin(set=True, value=0.7, recorded=True)
        other = act_pins.Pin(set=True, value=0.0, recorded=True)

        assert act_pins.compare(from_env, from_manifest) == act_pins.EQUAL
        assert act_pins.compare(from_env, other) == act_pins.MISMATCH

    def test_a_replayed_signature_without_a_record_is_never_read_as_its_manifest(
        self, tmp_path: Path
    ) -> None:
        """The c22a shape: the replayed signature keeps the manifest of the
        run it replayed (no thinking pin), and the replay seat set the pin.
        Read as a manifest, the tag would say "unset" — the opposite of
        what its acts ran under."""
        signatures = tmp_path / "panel_cycles" / "c22a" / "signatures"
        signatures.mkdir(parents=True)
        (signatures / "signature_doc_t1.json").write_text(
            json.dumps(
                {
                    "opaque_id": "doc_t1",
                    "provenance": {
                        "environment": {
                            "overrides": {"pinned_overrides": {"A_MODEL_ID": "m"}}
                        }
                    },
                    "act_replay": {
                        "instrument": "live act replay",
                        "source_cycle": "c22",
                    },
                }
            ),
            encoding="utf-8",
        )

        reading = act_pins.tag_pins(signatures.parent)

        assert reading.pins[THINKING].set is None
        assert "replay without a pin record" in reading.source

    def test_the_replay_record_wins_over_the_manifest_its_copies_carry(
        self, tmp_path: Path
    ) -> None:
        """Live and copied: a copied signature carries only the record's
        manifest; the tag's acts are the replay's, so the record is read."""
        signatures = tmp_path / "panel_cycles" / "tag1" / "signatures"
        signatures.mkdir(parents=True)
        (signatures / "signature_doc_t1.json").write_text(
            json.dumps(
                {
                    "opaque_id": "doc_t1",
                    "provenance": {
                        "environment": {"overrides": {"pinned_overrides": {}}}
                    },
                    "act_replay": {"act_pins": {"pins": {THINKING: "disabled"}}},
                }
            ),
            encoding="utf-8",
        )
        (signatures / "signature_doc_copy1.json").write_text(
            json.dumps(
                {
                    "opaque_id": "doc_copy1",
                    "provenance": {
                        "environment": {"overrides": {"pinned_overrides": {}}}
                    },
                }
            ),
            encoding="utf-8",
        )

        reading = act_pins.tag_pins(signatures.parent)

        assert reading.source == "signatures (record)"
        assert reading.pins[THINKING].value == "disabled"
        assert reading.pins["LLM_SEED"].set is None


# ---------------------------------------------------------------------------
# Ask 1 — the replay records what its acts ran under
# ---------------------------------------------------------------------------


class TestTheReplayRecordsItsPins:
    def test_the_tag_records_the_pins_the_acts_ran_under(
        self, tmp_path: Path, rig: tuple
    ) -> None:
        runtime, _ = rig
        cycle = build_cycle(tmp_path)
        tag = tmp_path / "panel_cycles" / "tag1"

        report = live.run(
            cycle,
            tag,
            list(DOCS),
            [],
            observed=seat(pins={THINKING: "disabled"}),
            runtime=runtime,
            results_root=tmp_path,
        )

        # The report the replay writes, and the block it carries.
        assert report["ok"] is True, report.get("refused")
        assert report["act_pins"]["pins"][THINKING] == "disabled"
        assert set(report["act_pins"]["pins"]) == set(act_pins.ACTING_PINS)
        # A pin nobody sets is recorded as unset, not as an absent key.
        assert report["act_pins"]["pins"]["LLM_SEED"] is None

    def test_the_signature_carries_the_pins_beside_its_own_record(
        self, tmp_path: Path, rig: tuple
    ) -> None:
        """The judges stage and the cycle runner read the signatures; the
        pins have to be there, not only in the report."""
        runtime, _ = rig
        cycle = build_cycle(tmp_path)
        tag = tmp_path / "panel_cycles" / "tag1"

        live.run(
            cycle,
            tag,
            list(DOCS),
            [],
            observed=seat(pins={THINKING: "disabled"}),
            runtime=runtime,
            results_root=tmp_path,
        )

        signature = _record(tag, DOCS[0], "signature")
        assert signature["act_replay"]["act_pins"]["pins"][THINKING] == "disabled"

    def test_the_tag_written_on_disk_carries_the_pins(
        self, tmp_path: Path, rig: tuple
    ) -> None:
        """What ``run_cycle`` reads is the file, not the returned dict."""
        runtime, _ = rig
        cycle = build_cycle(tmp_path)
        tag = tmp_path / "panel_cycles" / "tag1"

        report = live.run(
            cycle,
            tag,
            list(DOCS),
            [],
            observed=seat(pins={THINKING: "disabled"}),
            runtime=runtime,
            results_root=tmp_path,
        )
        (tag / live.REPORT).write_text(
            json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8"
        )

        reading = act_pins.tag_pins(tag)
        assert reading.source == "act_replay.json:act_pins"
        assert reading.pins[THINKING].value == "disabled"

    def test_a_pin_the_seat_sets_is_never_described_as_todays_default(
        self, tmp_path: Path, rig: tuple
    ) -> None:
        runtime, _ = rig
        cycle = build_cycle(tmp_path)
        tag = tmp_path / "panel_cycles" / "tag1"

        report = live.run(
            cycle,
            tag,
            list(DOCS),
            [],
            observed=seat(pins={"LLM_SEED": "7"}),
            runtime=runtime,
            results_root=tmp_path,
        )

        row = report["gate"]["notes"]["pins"]["LLM_SEED"]
        assert row["seat"] is True
        assert "run under today's default" not in row["note"]
        # And the value is recorded: a reader never has to guess.
        assert report["act_pins"]["pins"]["LLM_SEED"] == "7"


# ---------------------------------------------------------------------------
# Ask 2 — a compared cycle is refused on a pin mismatch before it spends
# ---------------------------------------------------------------------------


def _config(root: Path, compared: str = "c22a", **extra: Any) -> run_cycle.Config:
    panel_file = root / "panel.txt"
    panel_file.write_text("doc_t1\n", encoding="utf-8")
    zeroshot = root / "zeroshot"
    zeroshot.mkdir(exist_ok=True)
    (zeroshot / "doc_t1.json").write_text(
        json.dumps({"answer": "an invented zero-shot reading"}), encoding="utf-8"
    )
    return run_cycle.Config(
        tag="t1",
        panel_file=panel_file,
        zeroshot_dir=zeroshot,
        judges=[run_cycle.parse_judge("g=invented-model")],
        passes=3,
        compare_with_tag=compared,
        stage="all",
        results_root=root / "results",
        kb_root=root / "kb",
        **extra,
    )


def _run(cfg: run_cycle.Config) -> Dict[str, Any]:
    calls: List[str] = []

    def runner(step: run_cycle.Step) -> int:
        calls.append(step.name)
        step.log.parent.mkdir(parents=True, exist_ok=True)
        return 0

    summary = run_cycle.run_cycle(
        cfg,
        runner=runner,
        credit=lambda: dict(CREDIT),
        head=lambda: dict(HEAD),
    )
    summary["_calls"] = calls
    return summary


def _refusal_witness(root: Path, monkeypatch: pytest.MonkeyPatch) -> Dict[str, Any]:
    """The witness, callable: a seat that sets nothing, compared with a
    tag replayed under ``disabled``."""
    cfg = _config(root)
    _replay_tag(root / "results" / "panel_cycles" / "c22a", {THINKING: "disabled"})
    monkeypatch.setattr(act_pins, "env_pins", _unset_seat)

    summary = _run(cfg)

    assert summary["_calls"] == [], (
        "the refusal must come before the first paid call — the cycle ran "
        f"{summary['_calls']!r}"
    )
    assert summary["exit_code"] == run_cycle.EXIT_STOPPED, (
        "a seat that sets no thinking pin cannot be compared with a tag "
        f"replayed under 'disabled' — got stopped={summary['stopped']!r}"
    )
    assert THINKING in str(summary["stopped"])
    return summary


class TestTheComparedCycleIsRefusedBeforeItSpends:
    def test_a_seat_unset_against_a_tag_replayed_under_disabled_is_refused(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _refusal_witness(tmp_path, monkeypatch)

    def test_the_refusal_names_the_pin_and_the_way_out(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        summary = _refusal_witness(tmp_path, monkeypatch)

        stopped = str(summary["stopped"])
        assert THINKING in stopped
        assert "--declare-act-pin-change" in stopped

    def test_a_presence_only_compared_tag_against_an_unset_seat_is_refused(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The c22a/c23 shape: the compared tag says a pin was set, the
        seat sets none. That is a certain difference, whatever the value
        was — and it is refused."""
        cfg = _config(tmp_path, compared="c22a")
        _presence_only_tag(tmp_path / "results" / "panel_cycles" / "c22a")
        monkeypatch.setattr(act_pins, "env_pins", _unset_seat)

        summary = _run(cfg)

        assert summary["exit_code"] == run_cycle.EXIT_STOPPED
        assert THINKING in str(summary["stopped"])
        assert summary["_calls"] == []

    def test_a_presence_only_compared_tag_against_a_set_seat_is_undecidable(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Both sides set the pin, and neither records its value: no
        verdict is possible. The run is not refused — and it is not
        reported as equal either."""
        cfg = _config(tmp_path, compared="c22a")
        _presence_only_tag(tmp_path / "results" / "panel_cycles" / "c22a")
        monkeypatch.setattr(
            act_pins, "env_pins", lambda env=None: _pins(**{THINKING: "disabled"})
        )

        summary = _run(cfg)

        # The run was not refused before the pipeline: it started.
        assert "pipeline" in summary["_calls"]
        outcomes = summary["act_pins"]["outcome"]
        assert outcomes[THINKING] == act_pins.UNDECIDABLE
        assert summary["act_pins"]["undecidable"] == [THINKING]

    def test_a_compared_tag_that_records_no_pin_does_not_refuse(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A tag that says nothing about its pins cannot be compared, and
        a comparison that cannot be made is not a mismatch."""
        cfg = _config(tmp_path, compared="c22a")
        (tmp_path / "results" / "panel_cycles" / "c22a").mkdir(parents=True)
        monkeypatch.setattr(
            act_pins, "env_pins", lambda env=None: _pins(**{THINKING: "disabled"})
        )

        summary = _run(cfg)

        assert "pipeline" in summary["_calls"]
        assert summary["act_pins"]["outcome"][THINKING] == act_pins.UNDECIDABLE

    def test_the_cycle_runs_when_the_pins_agree(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        cfg = _config(tmp_path)
        _replay_tag(
            tmp_path / "results" / "panel_cycles" / "c22a", {THINKING: "disabled"}
        )
        monkeypatch.setattr(
            act_pins, "env_pins", lambda env=None: _pins(**{THINKING: "disabled"})
        )

        summary = _run(cfg)

        assert "pipeline" in summary["_calls"]
        assert summary["act_pins"]["mismatches"] == []

    def test_a_declared_change_is_accepted_and_opens_a_new_series(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        cfg = _config(tmp_path, declared_pin_changes=(THINKING,))
        _replay_tag(
            tmp_path / "results" / "panel_cycles" / "c22a", {THINKING: "disabled"}
        )
        monkeypatch.setattr(act_pins, "env_pins", _unset_seat)

        summary = _run(cfg)

        assert "pipeline" in summary["_calls"]
        assert summary["act_pins"]["declared"] == [THINKING]
        step = run_cycle.condition2_step(cfg, cfg.judges)
        assert "--new-series" in step.argv
        assert "--previous-tag" not in step.argv

    def test_a_declaration_that_names_no_change_is_refused(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A declaration the comparison does not see is a mistake, and a
        mistake must not open a new series."""
        cfg = _config(tmp_path, declared_pin_changes=("LLM_SEED",))
        _replay_tag(
            tmp_path / "results" / "panel_cycles" / "c22a", {THINKING: "disabled"}
        )
        monkeypatch.setattr(
            act_pins, "env_pins", lambda env=None: _pins(**{THINKING: "disabled"})
        )

        summary = _run(cfg)

        assert summary["exit_code"] == run_cycle.EXIT_STOPPED
        assert "LLM_SEED" in str(summary["stopped"])
        assert summary["_calls"] == []

    def test_a_declaration_of_a_pin_that_does_not_exist_is_refused_by_the_config(
        self, tmp_path: Path
    ) -> None:
        with pytest.raises(ValueError):
            _config(tmp_path, declared_pin_changes=("LLM_NOT_A_PIN",))

    def test_the_comparison_is_recorded_in_the_cycle_record(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A later invocation reads the declaration back: the pipeline
        record is where it is kept."""
        cfg = _config(tmp_path, declared_pin_changes=(THINKING,))
        _replay_tag(
            tmp_path / "results" / "panel_cycles" / "c22a", {THINKING: "disabled"}
        )
        monkeypatch.setattr(act_pins, "env_pins", _unset_seat)

        _run(cfg)

        record = json.loads(
            (cfg.cycle_dir / "pipeline.json").read_text(encoding="utf-8")
        )
        assert record["act_pins"]["declared"] == [THINKING]


class TestTheDeclarationIsThisInvocationsWord:
    def test_a_stale_recorded_declaration_does_not_refuse_a_run_that_agrees(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """An earlier invocation declared a change; the pin was then put
        back and the pipeline is run again without a flag. The pins agree:
        the stale declaration must not refuse it as naming no change."""
        cfg = _config(tmp_path)
        _replay_tag(
            tmp_path / "results" / "panel_cycles" / "c22a", {THINKING: "disabled"}
        )
        cfg.cycle_dir.mkdir(parents=True)
        (cfg.cycle_dir / "pipeline.json").write_text(
            json.dumps({"rc": 0, "act_pins": {"declared": [THINKING]}}),
            encoding="utf-8",
        )
        monkeypatch.setattr(
            act_pins, "env_pins", lambda env=None: _pins(**{THINKING: "disabled"})
        )

        summary = _run(cfg)

        assert "pipeline" in summary["_calls"]
        assert summary["act_pins"]["declared"] == []

    def test_a_resumed_stage_reads_the_recorded_declaration(
        self, tmp_path: Path
    ) -> None:
        """The judges stage may be another invocation: the declaration the
        pipeline recorded is the one the counter is given."""
        cfg = _config(tmp_path)
        cfg.cycle_dir.mkdir(parents=True)
        (cfg.cycle_dir / "pipeline.json").write_text(
            json.dumps({"rc": 0, "act_pins": {"declared": [THINKING]}}),
            encoding="utf-8",
        )

        step = run_cycle.condition2_step(cfg, cfg.judges)

        assert "--new-series" in step.argv
        assert "--previous-tag" not in step.argv


class TestTheSeatIsTheEnvironmentTheChildRunsIn:
    def test_a_pin_the_checkout_dotenv_sets_is_read_as_set(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The pipeline child loads the checkout's ``.env`` itself. A seat
        read from the shell alone would call that pin unset — and refuse a
        run that in fact runs under it."""
        for name in act_pins.ACTING_PINS:
            monkeypatch.delenv(name, raising=False)
        (tmp_path / ".env").write_text(
            f"{THINKING}=disabled\nLLM_SEED=7\n", encoding="utf-8"
        )
        monkeypatch.setattr(run_cycle.c, "REPO_ROOT", tmp_path)

        pins = act_pins.env_pins(run_cycle.seat_environment())

        assert (pins[THINKING].set, pins[THINKING].value) == (True, "disabled")
        assert (pins["LLM_SEED"].set, pins["LLM_SEED"].value) == (True, "7")
        assert pins["LLM_TEMPERATURE"].set is False

    def test_an_exported_value_wins_over_the_file(self, tmp_path: Path) -> None:
        monkeypatch_env = {"LLM_SEED": "11"}
        (tmp_path / ".env").write_text("LLM_SEED=7\n", encoding="utf-8")
        original = dict(run_cycle.os.environ)

        try:
            for name in act_pins.ACTING_PINS:
                run_cycle.os.environ.pop(name, None)
            run_cycle.os.environ.update(monkeypatch_env)
            previous = run_cycle.c.REPO_ROOT
            run_cycle.c.REPO_ROOT = tmp_path
            try:
                env = run_cycle.seat_environment()
            finally:
                run_cycle.c.REPO_ROOT = previous
        finally:
            run_cycle.os.environ.clear()
            run_cycle.os.environ.update(original)

        assert env["LLM_SEED"] == "11"

    def test_a_seat_without_a_dotenv_is_read_from_the_shell_alone(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        for name in act_pins.ACTING_PINS:
            monkeypatch.delenv(name, raising=False)
        monkeypatch.setattr(run_cycle.c, "REPO_ROOT", tmp_path)

        assert run_cycle.seat_environment() == {}

    def test_a_pin_the_checkout_dotenv_sets_does_not_refuse_a_run_under_it(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The defect this class covers, through the refusal itself.

        The pipeline child loads the checkout's ``.env``; a seat read from
        the shell alone called the pin **unset**, so a cycle that in fact
        ran under the pin was refused against a tag replayed under it. The
        run must reach the pipeline: the two sides agree."""
        for name in act_pins.ACTING_PINS:
            monkeypatch.delenv(name, raising=False)
        (tmp_path / ".env").write_text(f"{THINKING}=disabled\n", encoding="utf-8")
        monkeypatch.setattr(run_cycle.c, "REPO_ROOT", tmp_path)
        cfg = _config(tmp_path)
        _replay_tag(
            tmp_path / "results" / "panel_cycles" / "c22a", {THINKING: "disabled"}
        )

        summary = _run(cfg)

        assert summary["act_pins"]["outcome"][THINKING] == act_pins.EQUAL
        assert "pipeline" in summary["_calls"], (
            "the seat runs under the pin the checkout's .env sets, and the "
            f"compared tag agrees: the cycle must not be refused — stopped="
            f"{summary.get('stopped')!r}"
        )


# ---------------------------------------------------------------------------
# Ask 3 — the mutation control: the comparison is what refuses
# ---------------------------------------------------------------------------


class TestTheMutationControl:
    def test_a_comparison_that_always_agrees_makes_the_refusal_witness_fail(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The comparison is what refuses: a comparison that always agrees
        lets the cycle spend. (On a tree where the check does not exist yet
        the witness fails too — the control becomes a real one when the
        wiring lands.)"""
        monkeypatch.setattr(act_pins, "compare", lambda ours, theirs: act_pins.EQUAL)

        with pytest.raises(AssertionError) as caught:
            _refusal_witness(tmp_path, monkeypatch)

        assert "the refusal must come before the first paid call" in str(caught.value)

    def test_a_comparison_that_always_differs_makes_the_agreement_witness_fail(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(act_pins, "compare", lambda ours, theirs: act_pins.MISMATCH)
        cfg = _config(tmp_path)
        _replay_tag(
            tmp_path / "results" / "panel_cycles" / "c22a", {THINKING: "disabled"}
        )
        monkeypatch.setattr(
            act_pins, "env_pins", lambda env=None: _pins(**{THINKING: "disabled"})
        )

        summary = _run(cfg)

        assert summary["exit_code"] == run_cycle.EXIT_STOPPED
        assert summary["_calls"] == []
