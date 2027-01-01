"""The arms a cycle runs with, read by the code that reads them (#4379).

An arm switch is an environment variable that changes what the pipeline
draws (``run_cycle._PIPELINE_ARM_SWITCHES``). The seat can arm one from
its ``.env``, a launcher or a shell, and every later cycle of that seat
would then run another arm without a line saying so. Before its first
paid call the runner therefore:

- reads every switch through the code the pipeline reads it with: once
  with the variable absent (the default) and once in the environment the
  pipeline will run in (the value);
- prints and records each switch whose value differs from its default;
- stops the cycle when such a switch was not declared on the command
  line with its reason (``--arm NAME=VALUE "why"``), and on a declaration
  that does not match what the seat holds.

A switch left at its default needs nothing. This file names no document
and reads no key: it is given the environment and returns sentences.

The readers live in the pipeline's runtime, and importing that runtime
loads the checkout's ``.env`` into the process. The import is made here
and only here, and the process environment is put back as it was, so the
runner still reads the settings once, through ``pipeline_environment``,
and hands the child what it handed it before.
"""

from __future__ import annotations

import os
from typing import (
    Any,
    Callable,
    Dict,
    List,
    Mapping,
    NamedTuple,
    Optional,
    Sequence,
    Tuple,
)
from unittest.mock import patch

Reader = Callable[[], Any]


class Reading(NamedTuple):
    """One switch as its reader answers it: without the variable, and in the run's environment."""

    name: str
    default: Any
    value: Any

    @property
    def differs(self) -> bool:
        return bool(self.value != self.default)


class Arm(NamedTuple):
    """A switch the operator declares on the command line, with the reason it is armed."""

    name: str
    value: str
    why: str


def readers() -> Dict[str, Reader]:
    """The code that reads each switch. Imported here, never at module import."""
    from argumentation_analysis.agents.core.context import (
        blind_spot_check,
        speaker_party_check,
    )
    from argumentation_analysis.agents.core.counter_argument import (
        document_reply,
        objection_aim,
    )
    from argumentation_analysis.agents.core.reading import read_first
    from argumentation_analysis.orchestration import (
        invoke_callables,
        selection,
        workflows,
    )
    from argumentation_analysis.plugins import unit_cut, widenet_occurrences
    from argumentation_analysis.reporting.restitution import (
        act1_vote_setting,
        carrying_fallacies,
        opening_check,
        reference_reading,
        writer_record,
    )
    from argumentation_analysis.utils import taxonomy_loader

    return {
        "ARGUMENTATION_ACT1_VOTE_APPENDIX": act1_vote_setting.act1_vote_appendix_enabled,
        "ARGUMENTATION_ARGUMENT_MAP": reference_reading.argument_map_from_env,
        "ARGUMENTATION_BLIND_SPOT_CHECK": blind_spot_check.blind_spot_check_from_env,
        "ARGUMENTATION_BUDGET_PRIORITY": selection.budget_priority_from_env,
        "ARGUMENTATION_CARRYING_FALLACIES": carrying_fallacies.carrying_fallacies_from_env,
        "ARGUMENTATION_DOCUMENT_REPLY": document_reply.document_reply_from_env,
        "ARGUMENTATION_FORMAL_PRIORITY": invoke_callables.formal_priority_from_env,
        "ARGUMENTATION_OBJECTION_AIM": objection_aim.objection_aim_from_env,
        "ARGUMENTATION_OPENING_CHECK": opening_check.opening_check_from_env,
        "ARGUMENTATION_READ_FIRST": read_first.read_first_from_env,
        "ARGUMENTATION_RESTS_ON": invoke_callables.rests_on_enabled,
        "ARGUMENTATION_SKIP_PHASES": workflows.read_skipped_phases,
        "ARGUMENTATION_SPEAKER_PARTY_CHECK": speaker_party_check.check_from_env,
        "ARGUMENTATION_UNIT_CUT": unit_cut.unit_cut_from_env,
        "ARGUMENTATION_WIDENET_OCCURRENCES": widenet_occurrences.widenet_occurrences_from_env,
        "ARGUMENTATION_WRITERS_DOCUMENT_ONLY": writer_record.writers_document_only_enabled,
        "TAXONOMY_REGIME": taxonomy_loader.get_taxonomy_regime,
    }


def _answer(
    reader: Reader,
    environment: Mapping[str, Optional[str]],
    name: str,
    held: Optional[str],
) -> Any:
    """What ``reader`` answers when ``name`` holds ``held`` (``None``: absent).

    The reader sees the run's environment and nothing else, so a value it
    takes from another variable is the one the pipeline will take too.
    """
    values = {
        key: value
        for key, value in environment.items()
        if key != name and value is not None
    }
    if held is not None:
        values[name] = held
    with patch.dict(os.environ, values, clear=True):
        return reader()


def _read(
    name: str, reader: Reader, environment: Mapping[str, Optional[str]]
) -> Reading:
    return Reading(
        name,
        _answer(reader, environment, name, None),
        _answer(reader, environment, name, environment.get(name)),
    )


def read_arms(environment: Mapping[str, Optional[str]]) -> List[Reading]:
    """Every switch of the run, by name, with its default and its value.

    An unknown value raises here, as the pipeline's own setup raises:
    before any call, naming the variable.
    """
    saved = dict(os.environ)
    try:
        return [
            _read(name, reader, environment)
            for name, reader in sorted(readers().items())
        ]
    finally:
        os.environ.clear()
        os.environ.update(saved)


def armed_rows(
    readings: Sequence[Reading], reasons: Optional[Mapping[str, str]] = None
) -> List[Dict[str, Any]]:
    """The switches that differ from their default, as ``pipeline.json`` records them."""
    why = reasons or {}
    return [
        {
            "name": reading.name,
            "value": reading.value,
            "default": reading.default,
            "why": why.get(reading.name, ""),
        }
        for reading in readings
        if reading.differs
    ]


def preflight(
    environment: Mapping[str, Optional[str]], arms: Sequence[Arm]
) -> Tuple[List[Dict[str, Any]], Optional[str]]:
    """The arms of this run, or the sentences that refuse the cycle.

    Nothing is refused when every switch that differs from its default is
    declared by an ``--arm`` whose value is the one the seat holds. A
    refusal names every problem at once.
    """
    saved = dict(os.environ)
    try:
        table = readers()
        declared: Dict[str, Arm] = {}
        problems: List[str] = []
        readings: Dict[str, Reading] = {}
        for name, reader in table.items():
            try:
                readings[name] = _read(name, reader, environment)
            except ValueError as exc:
                # The reader refuses the value the seat holds: the cycle is
                # stopped with a sentence, not with a traceback.
                problems.append(
                    f"{name}={show(environment.get(name))} is not a value the "
                    f"pipeline accepts: {exc}"
                )
        for arm in arms:
            if arm.name not in table:
                problems.append(
                    f"--arm {arm.name}: not a switch of the pipeline "
                    f"(switches: {', '.join(sorted(table))})"
                )
            elif arm.name in declared:
                problems.append(f"--arm {arm.name} is given twice")
            else:
                declared[arm.name] = arm
        held = {key: value for key, value in environment.items() if value is not None}
        for name in sorted(readings):
            reading = readings[name]
            declared_arm = declared.get(name)
            if not reading.differs:
                if declared_arm is not None:
                    problems.append(
                        f"{name} is at its default ({show(reading.default)}): "
                        f"the arm {declared_arm.name}={declared_arm.value} is "
                        f"not the one running"
                    )
                continue
            if declared_arm is None:
                problems.append(
                    f"{name}={show(reading.value)} differs from its default "
                    f"({show(reading.default)}) and no reason was given: pass "
                    f'--arm {name}={held.get(name, show(reading.value))} "why"'
                )
                continue
            try:
                armed_value = _answer(
                    table[name], environment, name, declared_arm.value
                )
            except ValueError as exc:
                problems.append(
                    f"--arm {name}={declared_arm.value} is not a value the "
                    f"pipeline accepts: {exc}"
                )
                continue
            if armed_value != reading.value:
                problems.append(
                    f"--arm {name}={declared_arm.value} is not what the seat "
                    f"holds ({name}={show(reading.value)})"
                )
        if problems:
            return [], "; ".join(problems)
        return (
            armed_rows(list(readings.values()), {arm.name: arm.why for arm in arms}),
            None,
        )
    finally:
        os.environ.clear()
        os.environ.update(saved)


def parse_arm(spec: str, why: str) -> Arm:
    """``NAME=VALUE`` and its reason, as the command line gives them."""
    name, separator, value = spec.partition("=")
    name, value = name.strip(), value.strip()
    if not separator or not name or not value:
        raise ValueError(f"--arm {spec!r}: expected NAME=VALUE")
    reason = why.strip()
    if not reason:
        raise ValueError(f"--arm {spec}: a reason is required, in a sentence")
    return Arm(name, value, reason)


def show(value: Any) -> str:
    """A switch's value as a line prints it and a command line takes it."""
    if value is True:
        return "on"
    if value is False:
        return "off"
    if isinstance(value, (list, tuple)):
        return ",".join(str(item) for item in value) if value else "(none)"
    return str(value)


def arm_line(row: Mapping[str, Any]) -> str:
    """The line printed for a switch that differs from its default."""
    return f"arm: {row['name']}={show(row['value'])} (default: {show(row['default'])}) — {row['why']}"
