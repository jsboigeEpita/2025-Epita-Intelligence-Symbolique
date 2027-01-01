"""#4379 — no arm without its reason: the switches a cycle runs with, read, printed, recorded.

A switch the seat arms from its ``.env`` or its shell changes every later
cycle of that seat, and no line said so. These witnesses hold the three
halves of the repair, on measured facts of this seat (01/01): the code
answers a default for each of the seventeen switches when its variable is
absent, and the c30 draw differed from the defaults on exactly two.

* the default and the value are what **the code's own reader** answers;
* a switch that differs is refused without a declared reason and armed
  with one — before the first paid call;
* c30's settings, read by the same function, name the two switches.

Nothing here pays a call, reads the corpus or touches a network: the
settings are invented or copied from a launcher, and the cycle runs on a
runner that runs nothing.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

import pytest

from scripts.panel import pipeline_arms, run_cycle

BLIND = "ARGUMENTATION_BLIND_SPOT_CHECK"
READ_FIRST = "ARGUMENTATION_READ_FIRST"

#: What the c30 launcher wrote out on the seat that drew it: nine switches
#: set by hand so that nothing left in a shell could slip in, three left
#: out on purpose. Values of switches only: no key, no document.
C30_SETTINGS: Dict[str, str] = {
    "ARGUMENTATION_UNIT_CUT": "markers",
    "ARGUMENTATION_BUDGET_PRIORITY": "off",
    "ARGUMENTATION_FORMAL_PRIORITY": "off",
    "ARGUMENTATION_WIDENET_OCCURRENCES": "off",
    "ARGUMENTATION_CARRYING_FALLACIES": "off",
    BLIND: "off",
    "ARGUMENTATION_SPEAKER_PARTY_CHECK": "on",
    READ_FIRST: "on",
    "ARGUMENTATION_OBJECTION_AIM": "on",
}

HEAD = {"head": "a" * 40, "tree": "b" * 40, "dirty": False}
CREDIT = {"usage": 0.0, "limit": 100.0, "limit_remaining": 100.0}
WHY = "paired run: the list of what is left out is read without the search"


# ---------------------------------------------------------------------------
# The readings: the default and the value are the code's answers
# ---------------------------------------------------------------------------


def test_the_table_is_the_runners_list_of_switches() -> None:
    assert set(pipeline_arms.readers()) == set(run_cycle._PIPELINE_ARM_SWITCHES)


def test_a_seat_that_sets_nothing_runs_every_default() -> None:
    readings = pipeline_arms.read_arms({})
    assert [reading.name for reading in readings] == sorted(
        run_cycle._PIPELINE_ARM_SWITCHES
    )
    assert [reading.name for reading in readings if reading.differs] == []


@pytest.mark.parametrize(
    "name, default",
    [
        (BLIND, "withdraw"),
        ("ARGUMENTATION_OPENING_CHECK", "withdraw"),
        (READ_FIRST, "off"),
        ("ARGUMENTATION_ARGUMENT_MAP", "on"),
        ("ARGUMENTATION_OBJECTION_AIM", "on"),
        ("ARGUMENTATION_SPEAKER_PARTY_CHECK", "on"),
        ("ARGUMENTATION_RESTS_ON", False),
        ("ARGUMENTATION_ACT1_VOTE_APPENDIX", True),
        ("ARGUMENTATION_WRITERS_DOCUMENT_ONLY", False),
        ("ARGUMENTATION_UNIT_CUT", "markers"),
        ("ARGUMENTATION_SKIP_PHASES", []),
        ("TAXONOMY_REGIME", "one_shot"),
    ],
)
def test_the_default_is_what_the_code_answers_without_the_variable(
    name: str, default: Any
) -> None:
    readings = {reading.name: reading for reading in pipeline_arms.read_arms({})}
    assert readings[name].default == default
    assert readings[name].value == default


@pytest.mark.parametrize(
    "name, held, value",
    [
        (BLIND, "OFF", "off"),
        (READ_FIRST, "on", "on"),
        ("ARGUMENTATION_RESTS_ON", "yes", True),
        ("ARGUMENTATION_ACT1_VOTE_APPENDIX", "off", False),
        ("ARGUMENTATION_FORMAL_PRIORITY", "Half", "half_seats"),
        ("ARGUMENTATION_SKIP_PHASES", "b, a ,b", ["b", "a"]),
        ("TAXONOMY_REGIME", "funnel", "funnel"),
    ],
)
def test_the_value_is_what_the_code_answers_for_the_seat(
    name: str, held: str, value: Any
) -> None:
    readings = {
        reading.name: reading for reading in pipeline_arms.read_arms({name: held})
    }
    assert readings[name].value == value
    assert readings[name].differs
    # One switch armed leaves the others at their default.
    assert [reading.name for reading in readings.values() if reading.differs] == [name]


def test_an_unknown_value_stops_before_any_call() -> None:
    with pytest.raises(ValueError, match=BLIND):
        pipeline_arms.read_arms({BLIND: "maybe"})


def test_a_value_the_reader_refuses_is_a_refusal_and_not_a_crash() -> None:
    """The seat holds a value the pipeline does not accept: the cycle stops
    with a sentence it can print, and the runner does not die on a traceback."""
    armed, refusal = pipeline_arms.preflight({BLIND: "maybe"}, [])
    assert armed == []
    assert refusal is not None
    assert BLIND in refusal
    assert "maybe" in refusal


def test_a_reader_sees_the_runs_environment_and_nothing_else() -> None:
    """The reader is asked under the run's environment: what the seat's shell
    holds outside it does not reach the reading."""
    saved = dict(run_cycle.os.environ)
    readings = pipeline_arms.read_arms({BLIND: "off"})
    assert [reading.name for reading in readings if reading.differs] == [BLIND]
    assert dict(run_cycle.os.environ) == saved


# ---------------------------------------------------------------------------
# The preflight: no arm without its reason
# ---------------------------------------------------------------------------


def test_a_switch_that_differs_without_a_reason_refuses_the_cycle() -> None:
    armed, refusal = pipeline_arms.preflight({BLIND: "off"}, [])
    assert armed == []
    assert refusal is not None
    assert f"{BLIND}=off differs from its default (withdraw)" in refusal
    assert f'--arm {BLIND}=off "why"' in refusal


def test_the_same_switch_with_its_reason_is_armed() -> None:
    armed, refusal = pipeline_arms.preflight(
        {BLIND: "off"}, [pipeline_arms.Arm(BLIND, "off", WHY)]
    )
    assert refusal is None
    assert armed == [{"name": BLIND, "value": "off", "default": "withdraw", "why": WHY}]
    assert (
        pipeline_arms.arm_line(armed[0])
        == f"arm: {BLIND}=off (default: withdraw) — {WHY}"
    )


def test_a_seat_that_sets_nothing_needs_no_arm() -> None:
    assert pipeline_arms.preflight({}, []) == ([], None)


def test_a_reason_that_names_another_value_refuses() -> None:
    armed, refusal = pipeline_arms.preflight(
        {BLIND: "off"}, [pipeline_arms.Arm(BLIND, "named", WHY)]
    )
    assert armed == []
    assert refusal == f"--arm {BLIND}=named is not what the seat holds ({BLIND}=off)"


def test_an_arm_on_a_switch_left_at_its_default_refuses() -> None:
    """« Remettre un interrupteur à son défaut n'exige rien » — and a
    declaration that says otherwise describes a run that is not this one."""
    armed, refusal = pipeline_arms.preflight(
        {}, [pipeline_arms.Arm(READ_FIRST, "on", WHY)]
    )
    assert armed == []
    assert (
        refusal
        == f"{READ_FIRST} is at its default (off): the arm {READ_FIRST}=on is not the one running"
    )


def test_a_name_that_is_not_a_switch_refuses() -> None:
    armed, refusal = pipeline_arms.preflight(
        {}, [pipeline_arms.Arm("ARGUMENTATION_NOPE", "on", WHY)]
    )
    assert armed == []
    assert refusal is not None
    assert "--arm ARGUMENTATION_NOPE: not a switch of the pipeline" in refusal
    assert BLIND in refusal


def test_every_problem_is_named_at_once() -> None:
    armed, refusal = pipeline_arms.preflight({BLIND: "off", READ_FIRST: "on"}, [])
    assert armed == []
    assert refusal is not None
    assert refusal.count("no reason was given") == 2
    assert BLIND in refusal and READ_FIRST in refusal


def test_a_reason_in_another_spelling_is_the_same_arm() -> None:
    """The declaration is read by the same reader as the seat's value: ``yes``
    and ``1`` name one arm."""
    armed, refusal = pipeline_arms.preflight(
        {"ARGUMENTATION_RESTS_ON": "1"},
        [pipeline_arms.Arm("ARGUMENTATION_RESTS_ON", "yes", WHY)],
    )
    assert refusal is None
    assert [row["name"] for row in armed] == ["ARGUMENTATION_RESTS_ON"]


def test_a_reason_that_no_reader_accepts_refuses() -> None:
    """A declared value the reader refuses is a refusal, not a crash: the
    cycle stops with a sentence it can print, and the reason is named."""
    armed, refusal = pipeline_arms.preflight(
        {"ARGUMENTATION_FORMAL_PRIORITY": "half_seats"},
        [pipeline_arms.Arm("ARGUMENTATION_FORMAL_PRIORITY", "maybe", WHY)],
    )
    assert armed == []
    assert refusal is not None
    assert "ARGUMENTATION_FORMAL_PRIORITY" in refusal
    assert "maybe" in refusal


def test_an_undeclared_arm_refuses_even_when_another_is_declared() -> None:
    armed, refusal = pipeline_arms.preflight(
        {BLIND: "off", READ_FIRST: "on"}, [pipeline_arms.Arm(BLIND, "off", WHY)]
    )
    assert armed == []
    assert refusal is not None
    assert READ_FIRST in refusal and "no reason was given" in refusal


def test_the_readers_leave_the_process_environment_as_it_was() -> None:
    """Importing the readers loads the checkout's ``.env``; the child the
    runner launches inherits ``os.environ``, so it must be put back."""
    saved = dict(run_cycle.os.environ)
    before = set(saved)
    pipeline_arms.preflight({BLIND: "off"}, [pipeline_arms.Arm(BLIND, "off", WHY)])
    assert dict(run_cycle.os.environ) == saved
    assert set(run_cycle.os.environ) == before


@pytest.mark.parametrize(
    "spec, why, expected",
    [
        ("A=b", "a sentence", ("A", "b", "a sentence")),
        (" A = b ", "  a sentence  ", ("A", "b", "a sentence")),
        ("A", "a sentence", None),
        ("A=", "a sentence", None),
        ("=b", "a sentence", None),
        ("A=b", "   ", None),
    ],
)
def test_the_command_line_gives_a_name_a_value_and_a_reason(
    spec: str, why: str, expected: Optional[tuple]
) -> None:
    if expected is None:
        with pytest.raises(ValueError, match="--arm"):
            pipeline_arms.parse_arm(spec, why)
    else:
        assert pipeline_arms.parse_arm(spec, why) == pipeline_arms.Arm(*expected)


# ---------------------------------------------------------------------------
# c30: the same function names the switches that differed
# ---------------------------------------------------------------------------


def test_c30s_settings_name_the_two_switches_that_differed() -> None:
    readings = pipeline_arms.read_arms(C30_SETTINGS)
    assert [reading.name for reading in readings if reading.differs] == [
        BLIND,
        READ_FIRST,
    ]
    values = {reading.name: reading for reading in readings}
    assert (values[BLIND].value, values[BLIND].default) == ("off", "withdraw")
    assert (values[READ_FIRST].value, values[READ_FIRST].default) == ("on", "off")
    # The seven other settings the launcher wrote out are the defaults.
    assert sorted(
        name for name, held in C30_SETTINGS.items() if not values[name].differs
    ) == sorted(
        [
            "ARGUMENTATION_BUDGET_PRIORITY",
            "ARGUMENTATION_CARRYING_FALLACIES",
            "ARGUMENTATION_FORMAL_PRIORITY",
            "ARGUMENTATION_OBJECTION_AIM",
            "ARGUMENTATION_SPEAKER_PARTY_CHECK",
            "ARGUMENTATION_UNIT_CUT",
            "ARGUMENTATION_WIDENET_OCCURRENCES",
        ]
    )


def test_c30_would_run_only_with_its_two_reasons() -> None:
    armed, refusal = pipeline_arms.preflight(C30_SETTINGS, [])
    assert armed == []
    assert refusal is not None and refusal.count("no reason was given") == 2
    arms = [
        pipeline_arms.Arm(BLIND, "off", "arm n of the pair: the list is not searched"),
        pipeline_arms.Arm(
            READ_FIRST, "on", "arm n of the pair: the report opens on six passages"
        ),
    ]
    armed, refusal = pipeline_arms.preflight(C30_SETTINGS, arms)
    assert refusal is None
    assert [row["name"] for row in armed] == [BLIND, READ_FIRST]
    assert [row["why"] for row in armed] == [arm.why for arm in arms]


# ---------------------------------------------------------------------------
# In the cycle: refused before the first call, recorded when declared
# ---------------------------------------------------------------------------


def _config(root: Path, **extra: Any) -> run_cycle.Config:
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
        stage="pipeline",
        results_root=root / "results",
        kb_root=root / "kb",
        **extra,
    )


def _seat(monkeypatch: pytest.MonkeyPatch, settings: Mapping[str, str]) -> None:
    """A seat whose switches are ``settings`` and nothing else: the runner's
    reading of the environment is replaced (the real one reads the
    checkout's ``.env`` and the shell that runs the tests)."""
    monkeypatch.setattr(
        run_cycle, "pipeline_environment", lambda repo_root: dict(settings)
    )


def _run(cfg: run_cycle.Config) -> Dict[str, Any]:
    calls: List[str] = []

    def runner(step: run_cycle.Step) -> int:
        calls.append(step.name)
        step.log.parent.mkdir(parents=True, exist_ok=True)
        return 0

    summary = run_cycle.run_cycle(
        cfg, runner=runner, credit=lambda: dict(CREDIT), head=lambda: dict(HEAD)
    )
    summary["_calls"] = calls
    return summary


def _events(cfg: run_cycle.Config) -> List[Dict[str, Any]]:
    path = cfg.cycle_dir / "status.jsonl"
    if not path.is_file():
        return []
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line
    ]


def test_the_cycle_stops_before_its_first_call_on_an_undeclared_arm(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = _config(tmp_path)
    _seat(monkeypatch, {BLIND: "off"})

    summary = _run(cfg)

    assert summary["_calls"] == [], "nothing may run before the reason is given"
    assert summary["exit_code"] == run_cycle.EXIT_STOPPED
    assert summary["stopped"] is not None
    assert BLIND in summary["stopped"] and "no reason was given" in summary["stopped"]
    events = [event["event"] for event in _events(cfg)]
    assert "arm_refused" in events
    assert "pipeline_start" not in events
    assert not (cfg.cycle_dir / run_cycle.PIPELINE_RECORD).exists()


def test_the_cycle_runs_with_the_reason_and_records_the_arm(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    cfg = _config(tmp_path, arms=(pipeline_arms.Arm(BLIND, "off", WHY),))
    _seat(monkeypatch, {BLIND: "off"})

    summary = _run(cfg)

    assert summary["_calls"] == [run_cycle.pipeline_step(cfg).name]
    record = json.loads(
        (cfg.cycle_dir / run_cycle.PIPELINE_RECORD).read_text(encoding="utf-8")
    )
    assert record["arms"] == [
        {"name": BLIND, "value": "off", "default": "withdraw", "why": WHY}
    ]
    lines = [
        line
        for line in capsys.readouterr().out.splitlines()
        if line.startswith("arm: ")
    ]
    assert lines == [f"arm: {BLIND}=off (default: withdraw) — {WHY}"]


def test_a_cycle_whose_seat_sets_nothing_prints_no_arm_and_records_none(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    cfg = _config(tmp_path)
    _seat(monkeypatch, {})

    summary = _run(cfg)

    assert summary["_calls"] == [run_cycle.pipeline_step(cfg).name]
    record = json.loads(
        (cfg.cycle_dir / run_cycle.PIPELINE_RECORD).read_text(encoding="utf-8")
    )
    assert record["arms"] == []
    assert [
        line
        for line in capsys.readouterr().out.splitlines()
        if line.startswith("arm: ")
    ] == []


def test_a_seat_whose_dotenv_arms_a_switch_is_caught(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The defect: a line in the seat's ``.env`` arms every later cycle."""
    for name in run_cycle._PIPELINE_ARM_SWITCHES:
        monkeypatch.delenv(name, raising=False)
    (tmp_path / ".env").write_text(f"{READ_FIRST}=on\n", encoding="utf-8")
    real = run_cycle.pipeline_environment
    monkeypatch.setattr(run_cycle, "pipeline_environment", lambda root: real(tmp_path))
    cfg = _config(tmp_path)

    summary = _run(cfg)

    assert summary["_calls"] == []
    assert summary["exit_code"] == run_cycle.EXIT_STOPPED
    assert READ_FIRST in str(summary["stopped"])

    cfg = run_cycle.Config(
        **{**cfg.__dict__, "arms": (pipeline_arms.Arm(READ_FIRST, "on", WHY),)}
    )
    summary = _run(cfg)
    assert summary["_calls"] == [run_cycle.pipeline_step(cfg).name]


def test_the_plan_does_not_read_the_switches(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Reading the switches loads the pipeline's runtime; the plan does not."""

    def forbidden() -> Dict[str, Any]:
        raise AssertionError("--plan must not import the pipeline's runtime")

    monkeypatch.setattr(pipeline_arms, "readers", forbidden)
    panel_file = tmp_path / "panel.txt"
    panel_file.write_text("doc_t1\n", encoding="utf-8")
    zeroshot = tmp_path / "zeroshot"
    zeroshot.mkdir()
    (zeroshot / "doc_t1.json").write_text("{}", encoding="utf-8")

    code = run_cycle.main(
        [
            "--tag",
            "t1",
            "--panel-file",
            str(panel_file),
            "--zeroshot-dir",
            str(zeroshot),
            "--stage",
            "pipeline",
            "--plan",
            "--arm",
            f"{BLIND}=off",
            WHY,
        ]
    )

    assert code == 0


def test_a_malformed_arm_stops_at_the_command_line(tmp_path: Path) -> None:
    panel_file = tmp_path / "panel.txt"
    panel_file.write_text("doc_t1\n", encoding="utf-8")
    zeroshot = tmp_path / "zeroshot"
    zeroshot.mkdir()

    with pytest.raises(SystemExit) as stopped:
        run_cycle.main(
            [
                "--tag",
                "t1",
                "--panel-file",
                str(panel_file),
                "--zeroshot-dir",
                str(zeroshot),
                "--stage",
                "pipeline",
                "--arm",
                BLIND,
                WHY,
            ]
        )

    assert stopped.value.code == 2
