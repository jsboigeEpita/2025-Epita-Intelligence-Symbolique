"""The act sampling pins: what the acts ran under, recorded by value.

#3851. A cycle's acts are sampled under a handful of settings — the
``ACTING_PINS`` — and **nothing recorded their values**. A replay's tag
said only *that* the seat set a pin (the gate's presence row), never
which value; a pipeline cycle's signature kept the environment manifest
of the run it replayed. So two cycles could be compared — their
consensus, their condition-2 counter — while their acts had been sampled
differently, and neither the tag nor the comparison could say so. The
measured instance: a cycle launched without the thinking pin, and the
pair it was compared with replayed under the pin set explicitly.

This module is the one place that knows how to answer three questions,
and it answers them from **files**, never from a live call:

1. **What does this seat set?** :func:`env_pins` reads the seat's own
   environment: every pin is named, ``None`` meaning *not set*.
2. **What did a tag's acts run under?** :func:`tag_pins` reads a tag —
   the replay's own record when the tag is a replay (``act_replay.json``,
   then the ``act_replay`` block of the live signatures), the
   signatures' environment manifest when it is a plain cycle. A record
   that predates the field is read for the presence it carries, and says
   so instead of pretending to a value.
3. **Do two readings agree?** :func:`compare` answers per pin, with
   three outcomes and never two: ``equal``, ``mismatch`` (a certain
   difference) and ``undecidable`` (one side records no value, so no
   verdict is possible).

The comparison is a **reading**, not a verdict: a pin the records do
not carry is undecidable — never equal, never a mismatch. The callers
decide what an undecidable pin means (the cycle runner names it, and
stops only on a certain mismatch).

A fourth question was added by #3907 ask 3: **what regime did a tag's
ANALYSIS phases run under?** The acts are not the whole cycle. A replay
tag re-ran the acts only, so its analysis ran under its **source tag**'s
regime — while its act record names the replay seat's. Reading a replay
tag as its own signals therefore compared two cycles whose analysis had
been sampled differently without the comparison seeing it. The analysis
regime is a *derived* setting (the thinking pin applied through its phase
scope), not a pin read off the manifest: :func:`analysis_reading` follows
the replay to its source tag, and :func:`compare_regimes` answers with the
same three outcomes, refusing to invent a verdict it cannot make.

The module is deliberately import-light: the standard library only, no
project import, so the launcher and the cycle runner can both read it
before anything else happens.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

#: The sampling pins the signature's environment manifest records
#: (``env_manifest._probe_overrides``): the settings that decide how the
#: acts are sampled, and that a comparison of two cycles must hold equal.
ACTING_PINS: Tuple[str, ...] = (
    "LLM_DETERMINISTIC_MODE",
    "LLM_TEMPERATURE",
    "LLM_SEED",
    "LLM_REASONING_EFFORT",
    "LLM_ANTHROPIC_THINKING",
    "LLM_ANTHROPIC_THINKING_BUDGET",
    # #3907 — the phases the thinking pin applies to: the same pin under
    # two scopes samples the acts (or the analysis) differently.
    "LLM_ANTHROPIC_THINKING_PHASES",
)

#: The three answers a comparison can give. Never two.
EQUAL = "equal"
MISMATCH = "mismatch"
UNDECIDABLE = "undecidable"

#: The report the replay writes (``act_replay.json``), and the field the
#: signatures carry beside their own record (``act_replay.act_pins``).
REPORT = "act_replay.json"
FIELD = "act_pins"

#: The directory the signatures live in, under a cycle's own directory.
SIGNATURES = "signatures"


@dataclass(frozen=True)
class Pin:
    """One sampling pin, as one side of a comparison records it.

    ``set`` is three-valued: ``True`` the pin was set, ``False`` it was
    not, ``None`` the record does not say. ``recorded`` says whether the
    **value** was recorded — a presence-only record (the shape the c22a
    and c23 tags carry) sets a pin without naming its value.
    """

    set: Optional[bool]
    value: Any = None
    recorded: bool = False
    verdict: Optional[str] = None
    source: str = ""

    @property
    def known(self) -> bool:
        """Whether the record says anything about this pin."""
        return self.set is not None

    def describe(self) -> str:
        """The pin in words — for a refusal that has to name it."""
        if self.set is None:
            return "not recorded"
        if not self.set:
            return "unset"
        if not self.recorded:
            return "set, value not recorded"
        return f"set to {self.value!r}"


@dataclass(frozen=True)
class TagReading:
    """What a tag's acts ran under, and where that was read."""

    pins: Dict[str, Pin]
    source: str
    problems: Tuple[str, ...] = ()


def entry_value(entry: Any) -> Tuple[Any, Optional[str]]:
    """A manifest entry's value, and the verdict the probe attached.

    The manifest writes a bare value, or a dict wrapping the value with
    the probe's verdict (``LLM_REASONING_EFFORT`` is inert on the
    Anthropic route, and the manifest says so rather than presenting a
    bare value that would read as applied).
    """
    if isinstance(entry, Mapping) and "value" in entry:
        verdict = entry.get("verdict")
        return entry["value"], (str(verdict) if verdict else None)
    return entry, None


def from_entries(entries: Mapping[str, Any]) -> Dict[str, Pin]:
    """The pins a set of manifest entries describes, every one named.

    An entry that is absent means the pin was **not set** — the manifest
    lists every pin the run set, so its absence is a reading and not a
    hole. An entry that carries a verdict keeps it: the value alone would
    read as applied.
    """
    out: Dict[str, Pin] = {}
    for name in ACTING_PINS:
        if name not in entries:
            out[name] = Pin(set=False, recorded=True, source="entry")
            continue
        value, verdict = entry_value(entries[name])
        out[name] = Pin(
            set=True,
            value=value,
            recorded=True,
            verdict=verdict,
            source="entry",
        )
    return out


def env_pins(env: Optional[Mapping[str, str]] = None) -> Dict[str, Pin]:
    """What this seat sets, read from its own environment.

    Every pin is named: ``set=False`` means the seat does not set it, so
    the reading is complete — the environment is read here, now, and
    nothing is inferred.
    """
    source: Mapping[str, str] = os.environ if env is None else env
    out: Dict[str, Pin] = {}
    for name in ACTING_PINS:
        raw = source.get(name)
        if raw is None:
            out[name] = Pin(set=False, recorded=True, source="env")
        else:
            out[name] = Pin(set=True, value=raw, recorded=True, source="env")
    return out


def record(pins: Mapping[str, Pin]) -> Dict[str, Any]:
    """The block a tag carries: the pins **by value**, every one named.

    ``null`` means the pin was not set — the value is recorded, so a
    reader never has to guess what an absent key meant. The block is
    settings, not text: no passage, no act, no document.

    It **raises** ``ValueError`` on a pin it cannot write by value (#3859):
    one the reading does not name, one whose state it does not say
    (``set is None``), or one it says is set without naming the value.
    Each of them would be written as the same ``null`` that says *not set*,
    and the reader reads "unknown" back as "unset". The pins that can be
    written come from ``env_pins`` (the seat that ran the acts) or
    ``from_entries`` (its manifest): a reading that says less is not a
    reading this block can carry.
    """
    values: Dict[str, Any] = {}
    verdicts: Dict[str, str] = {}
    for name in ACTING_PINS:
        pin = pins.get(name)
        if pin is None or pin.set is None or (pin.set and not pin.recorded):
            state = "absent from the reading" if pin is None else pin.describe()
            raise ValueError(
                f"cannot record the acting pin {name} by value: {state} — the "
                "block writes null for 'not set', so a pin the reading does "
                "not know would be read as unset; pass the pins of "
                "`env_pins` (the seat) or `from_entries` (the manifest)"
            )
        values[name] = pin.value if pin.set else None
        if pin.verdict:
            verdicts[name] = pin.verdict
    block: Dict[str, Any] = {
        "unit": "the sampling pins the acts ran under, by value; null = not set",
        "source": "the seat that ran the acts (its environment manifest)",
        "pins": values,
    }
    if verdicts:
        block["verdicts"] = verdicts
    return block


def reading_from_record(block: Any) -> Dict[str, Pin]:
    """A recorded block read back as pins.

    A pin the block does not name is **not recorded** — never "unset",
    never "equal": the difference between the two is the whole point of
    the field (#3851).
    """
    pins = block.get("pins") if isinstance(block, Mapping) else None
    pins = pins if isinstance(pins, Mapping) else {}
    verdicts = block.get("verdicts") if isinstance(block, Mapping) else None
    verdicts = verdicts if isinstance(verdicts, Mapping) else {}
    out: Dict[str, Pin] = {}
    for name in ACTING_PINS:
        if name not in pins:
            out[name] = Pin(set=None, source="record")
            continue
        value = pins[name]
        out[name] = Pin(
            set=value is not None,
            value=value,
            recorded=True,
            verdict=(str(verdicts[name]) if name in verdicts else None),
            source="record",
        )
    return out


def _presence_pins(rows: Mapping[str, Any]) -> Dict[str, Pin]:
    """The presence-only reading.

    A replay record written before #3851 names the pins the seat set
    (``seat: true``) but not their values. That is a reading of the
    *presence*, and the value stays unknown: a record that says "a pin
    was set" must not be read as saying "it was set to X".
    """
    out: Dict[str, Pin] = {}
    for name in ACTING_PINS:
        row = rows.get(name)
        seat = row.get("seat") if isinstance(row, Mapping) else None
        if seat is True:
            out[name] = Pin(set=True, recorded=False, source="gate")
        elif seat is False:
            out[name] = Pin(set=False, recorded=True, source="gate")
        else:
            out[name] = Pin(set=None, source="gate")
    return out


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _stable(value: Any) -> str:
    """A value as a comparable key: a pin's value is JSON, and may be a list."""
    return json.dumps(value, sort_keys=True, default=str)


def _agree(first: Mapping[str, Pin], second: Mapping[str, Pin]) -> bool:
    """Whether two readings say the same thing, pin by pin."""
    return all(
        first[name].set == second[name].set
        and first[name].recorded == second[name].recorded
        and _stable(first[name].value) == _stable(second[name].value)
        for name in ACTING_PINS
    )


def _unknown(source: str, problem: str) -> TagReading:
    """A reading that says nothing about the pins, and says so."""
    return TagReading({name: Pin(set=None) for name in ACTING_PINS}, source, (problem,))


def _signature_pins(cycle: Path) -> TagReading:
    """The pins the signatures carry, read from the cycle's own directory.

    Three shapes, and the order between them is the point:

    * a **replayed** signature (one with an ``act_replay`` block) that
      names its pins (``act_replay.act_pins``) is a record — read first,
      because the tag's acts are the replay's;
    * a replayed signature that names none says the tag is a replay whose
      pins were not recorded: **unknown**, never its manifest — the
      manifest a replayed signature keeps is the one of the run it
      replayed, not of the seat that replayed it (the c22a shape: c22's
      manifest on c22a);
    * a plain signature (no block) is the run's own environment manifest.

    Two signatures of one shape that disagree are a problem, named — never
    averaged, never silently resolved.
    """
    directory = cycle / SIGNATURES
    if not directory.is_dir():
        return _unknown("no signature", "the tag records no signature")
    records: List[Dict[str, Pin]] = []
    manifests: List[Dict[str, Pin]] = []
    replayed_without_record = 0
    problems: List[str] = []
    for path in sorted(directory.glob("signature_*.json")):
        data = _read_json(path)
        if not isinstance(data, Mapping):
            problems.append(f"{path.name}: unreadable")
            continue
        replay = data.get("act_replay")
        if isinstance(replay, Mapping):
            block = replay.get(FIELD)
            if isinstance(block, Mapping):
                records.append(reading_from_record(block))
            else:
                replayed_without_record += 1
            continue
        provenance = data.get("provenance")
        provenance = provenance if isinstance(provenance, Mapping) else {}
        environment = provenance.get("environment")
        environment = environment if isinstance(environment, Mapping) else {}
        overrides = environment.get("overrides")
        overrides = overrides if isinstance(overrides, Mapping) else {}
        pinned = overrides.get("pinned_overrides")
        if isinstance(pinned, Mapping):
            manifests.append(from_entries(pinned))
    if problems:
        return _unknown("unreadable signature", "; ".join(problems))
    for source, readings in (("record", records), ("manifest", manifests)):
        if not readings:
            continue
        if source == "manifest" and replayed_without_record:
            break
        if any(not _agree(readings[0], other) for other in readings[1:]):
            return _unknown(
                "inconsistent signatures",
                f"the tag's signatures carry different pin {source}s",
            )
        return TagReading(readings[0], f"signatures ({source})")
    if replayed_without_record:
        return _unknown(
            "replay without a pin record",
            "the tag is a replay whose pins were not recorded",
        )
    return _unknown("no pin record", "the tag's signatures record no pin")


def tag_pins(cycle_dir: Path) -> TagReading:
    """A tag's effective act pins, read from the files it carries.

    The order is the issue's: the **replay's own record** when the tag is
    a replay, the **signatures' manifest** otherwise. A record that
    predates the field is read for the presence it carries, and the
    reading says so — a tag whose record is presence-only is not a tag
    whose pins are unknown.
    """
    cycle = Path(cycle_dir)
    if not cycle.is_dir():
        return _unknown("absent", f"{cycle.name}: no such tag")
    report_path = cycle / REPORT
    if report_path.is_file():
        report = _read_json(report_path)
        if isinstance(report, Mapping):
            block = report.get(FIELD)
            if isinstance(block, Mapping):
                return TagReading(reading_from_record(block), f"{REPORT}:{FIELD}")
            gate = report.get("gate")
            gate = gate if isinstance(gate, Mapping) else {}
            notes = gate.get("notes")
            notes = notes if isinstance(notes, Mapping) else {}
            rows = notes.get("pins")
            if isinstance(rows, Mapping):
                return TagReading(
                    _presence_pins(rows),
                    f"{REPORT}:gate (presence only)",
                )
        return _unknown(f"{REPORT} (no pin record)", "the record names no pin")
    return _signature_pins(cycle)


def _same_value(ours: Any, theirs: Any) -> bool:
    """Whether two recorded values are the same setting.

    One side may be an environment string and the other a typed value
    from the manifest (``"0.7"`` and ``0.7`` are the same setting); a
    value that is not a number is compared as it is.
    """
    if ours == theirs:
        return True
    try:
        return float(ours) == float(theirs)
    except (TypeError, ValueError):
        return False


def compare(ours: Pin, theirs: Pin) -> str:
    """One pin, two readings: ``equal``, ``mismatch`` or ``undecidable``.

    * a pin one side does not record at all is **undecidable** — no
      verdict is possible, and neither ``equal`` nor ``mismatch`` may be
      invented;
    * one side set and the other not is a **mismatch** — certain,
      whatever the values are;
    * both set: equal when both values are recorded and equal,
      **undecidable** when one of them is presence-only.
    """
    if ours.set is None or theirs.set is None:
        return UNDECIDABLE
    if ours.set != theirs.set:
        return MISMATCH
    if not ours.set:
        return EQUAL
    if not (ours.recorded and theirs.recorded):
        return UNDECIDABLE
    return EQUAL if _same_value(ours.value, theirs.value) else MISMATCH


def compare_maps(ours: Mapping[str, Pin], theirs: Mapping[str, Pin]) -> Dict[str, str]:
    """The outcome per pin, over the whole pin list."""
    out: Dict[str, str] = {}
    for name in ACTING_PINS:
        mine = ours.get(name)
        other = theirs.get(name)
        if mine is None or other is None:
            out[name] = UNDECIDABLE
        else:
            out[name] = compare(mine, other)
    return out


def mismatches(outcomes: Mapping[str, str]) -> Tuple[str, ...]:
    """The pins whose two readings certainly differ."""
    return tuple(name for name in ACTING_PINS if outcomes.get(name) == MISMATCH)


def undecidable(outcomes: Mapping[str, str]) -> Tuple[str, ...]:
    """The pins no verdict is possible about."""
    return tuple(name for name in ACTING_PINS if outcomes.get(name) == UNDECIDABLE)


def declared_names(names: Sequence[str]) -> Tuple[str, ...]:
    """The declared pin names, deduplicated and in the pin list's order.

    A name that is not a pin is refused here, not silently ignored: a
    declaration that names nothing the comparison can see is a mistake,
    and a mistake must not open a new series.
    """
    wanted = {str(name) for name in names}
    unknown = sorted(wanted - set(ACTING_PINS))
    if unknown:
        raise ValueError(
            "declared act pin(s) "
            + ", ".join(repr(name) for name in unknown)
            + ": not one of "
            + ", ".join(ACTING_PINS)
        )
    return tuple(name for name in ACTING_PINS if name in wanted)


# ---------------------------------------------------------------------------
# #3907 ask 3 — the ANALYSIS regime, and the source tag a replay inherits it
# ---------------------------------------------------------------------------

#: The thinking pin, and the scope that decides which phases it reaches.
#: Together they are the whole of the analysis regime: every other
#: ``ACTING_PINS`` entry applies to every call alike, so the act comparison
#: already holds those equal.
THINKING_PIN = "LLM_ANTHROPIC_THINKING"
THINKING_SCOPE_PIN = "LLM_ANTHROPIC_THINKING_PHASES"
ANALYSIS_PINS: Tuple[str, ...] = (THINKING_PIN, THINKING_SCOPE_PIN)

#: The three phases a live act replay re-runs — the names ``llm_usage``
#: attributes their calls to (measured on a recorded state). A scope that
#: names only these leaves every analysis phase at the endpoint default,
#: which is exactly the regime the R1224 act decision intends.
ACT_PHASES: Tuple[str, ...] = (
    "act1_framing",
    "act2_narrative",
    "act3_conclusion",
)

#: What the analysis phases run at when the pin does not reach them.
DEFAULT_REGIME = "endpoint default"

#: Where a replay names the tag its analysis ran under: the pipeline
#: record first (``c23b`` carries ``source_cycle`` there), then the cycle
#: record, then the replay block of a signature.
PIPELINE = "pipeline.json"
CYCLE = "cycle.json"
SOURCE_FIELD = "source_cycle"

#: The longest chain of replays :func:`analysis_reading` follows before it
#: calls the source undecidable — a guard against a record that loops.
MAX_REPLAY_HOPS = 4


@dataclass(frozen=True)
class Regime:
    """What the analysis phases of a run were sampled under.

    ``pinned`` is three-valued: ``True`` the thinking pin reached the
    analysis phases, ``False`` they ran at the endpoint default, ``None``
    the record does not say which. ``value`` is the pin's value when it
    reached them, ``scope`` the recorded scope string (``None`` when the
    pin applied run-wide), ``source`` where the reading came from.
    """

    pinned: Optional[bool]
    value: Any = None
    scope: Optional[str] = None
    source: str = ""
    problems: Tuple[str, ...] = ()

    @property
    def known(self) -> bool:
        """Whether the record says anything about the analysis regime."""
        return self.pinned is not None

    def describe(self) -> str:
        """The regime in words — for a refusal that has to name it."""
        if self.pinned is None:
            return "not recorded"
        if not self.pinned:
            return DEFAULT_REGIME
        if self.scope:
            return f"{self.value!r} on the listed phases only"
        return f"{self.value!r} on every phase"


def _not_applied(pin: Pin) -> bool:
    """Whether the manifest's own verdict says the pin did not act.

    A pin recorded with the verdict *not applied* (no Anthropic route, a
    budget without ``enabled``) is not a regime: the analysis phases ran at
    the endpoint default whatever value the pin carries.
    """
    return bool(pin.verdict) and "not applied" in str(pin.verdict)


def _phase_names(scope: Optional[str]) -> Optional[frozenset]:
    """The phases a recorded scope names, or ``None`` for a run-wide pin."""
    if scope is None:
        return None
    return frozenset(part.strip() for part in str(scope).split(",") if part.strip())


def regime_of(pins: Mapping[str, Pin], source: str = "") -> Regime:
    """The analysis regime a set of pins commands (#3907 ask 3).

    The pin reaches the analysis phases when it is set, accepted, and
    either unscoped (the pre-#3907 run-wide behaviour) or scoped to at
    least one phase that is not one of :data:`ACT_PHASES`. A scope that
    names only the act phases is how the act decision is kept off the
    analysis phases — it reads as :data:`DEFAULT_REGIME`, not as "unset":
    the pin is set, it simply does not reach the analysis.

    Everything the reading cannot establish is ``pinned=None`` with the
    reason named: a presence-only record, a scope recorded without its
    value, a pin the record does not name.
    """
    thinking = pins.get(THINKING_PIN)
    scope_pin = pins.get(THINKING_SCOPE_PIN)
    if thinking is None or thinking.set is None:
        return Regime(
            None, source=source, problems=("the thinking pin is not recorded",)
        )
    if not thinking.set:
        # A scope with no pin commands nothing (the runtime refuses it at the
        # first call), so the analysis phases run at the endpoint default.
        return Regime(False, source=source)
    if not thinking.recorded:
        return Regime(
            None,
            source=source,
            problems=("the thinking pin is recorded by presence only",),
        )
    if _not_applied(thinking):
        return Regime(False, source=source)
    if scope_pin is None or scope_pin.set is None:
        return Regime(
            None, source=source, problems=("the phase scope is not recorded",)
        )
    if scope_pin.set and not scope_pin.recorded:
        return Regime(
            None,
            source=source,
            problems=("the phase scope is recorded by presence only",),
        )
    if not scope_pin.set:
        return Regime(True, value=thinking.value, source=source)
    if _not_applied(scope_pin):
        # The scope was refused by the manifest's own verdict: the pin, if it
        # acted at all, acted run-wide.
        return Regime(True, value=thinking.value, source=source)
    raw = str(scope_pin.value if scope_pin.value is not None else "")
    names = _phase_names(raw) or frozenset()
    if not names:
        # The runtime refuses a scope that names no phase at the first call,
        # so such a record describes no run this reading can trust.
        return Regime(
            None,
            source=source,
            problems=("the phase scope names no phase",),
        )
    if names <= frozenset(ACT_PHASES):
        return Regime(False, scope=raw, source=source)
    return Regime(True, value=thinking.value, scope=raw, source=source)


def compare_regimes(ours: Regime, theirs: Regime) -> str:
    """Two analysis regimes: ``equal``, ``mismatch`` or ``undecidable``.

    Only a **certain** difference is a mismatch: the pin reaches the
    analysis on one side and not the other, or both reach it with
    different values. The same value under two different scopes is
    undecidable — each scope may pin a phase the other leaves at the
    default, and the record alone cannot say whether that phase is one the
    two cycles share. An undecidable regime is named, never a mismatch.
    """
    if ours.pinned is None or theirs.pinned is None:
        return UNDECIDABLE
    if not ours.pinned and not theirs.pinned:
        return EQUAL
    if ours.pinned != theirs.pinned:
        return MISMATCH
    if not _same_value(ours.value, theirs.value):
        return MISMATCH
    if _scope_names(ours) == _scope_names(theirs):
        return EQUAL
    return UNDECIDABLE


def _scope_names(regime: Regime) -> Optional[frozenset]:
    return _phase_names(regime.scope)


def _thinking_for(pins: Mapping[str, Pin], phase: str) -> Pin:
    """The thinking setting one phase runs under, as a derived reading.

    The pin and its scope together decide it, so the act face is read the
    same way the analysis face is: a scope that names only ``act2_narrative``
    pins the acts there and leaves the other two at the endpoint default —
    a difference the raw pin values cannot show. Presence-only and
    not-recorded readings stay unknown (``set=None``), never "unset".
    """
    thinking = pins.get(THINKING_PIN)
    scope_pin = pins.get(THINKING_SCOPE_PIN)
    if thinking is None or thinking.set is None:
        return Pin(set=None, source="derived")
    if not thinking.set or _not_applied(thinking):
        return Pin(set=False, recorded=True, source="derived")
    if not thinking.recorded:
        return Pin(set=True, recorded=False, source="derived")
    if scope_pin is None or scope_pin.set is None:
        return Pin(set=None, source="derived")
    if scope_pin.set and not scope_pin.recorded:
        return Pin(set=None, source="derived")
    if scope_pin.set and not _not_applied(scope_pin):
        names = _phase_names(
            str(scope_pin.value if scope_pin.value is not None else "")
        )
        if not names:
            return Pin(set=None, source="derived")
        if phase not in names:
            return Pin(set=False, recorded=True, source="derived")
    return Pin(set=True, value=thinking.value, recorded=True, source="derived")


def act_regime(pins: Mapping[str, Pin]) -> Dict[str, Pin]:
    """The thinking setting each act phase runs under, one derived pin each.

    #3907 ask 3 — the act face is compared **effectively**, not by raw pin
    value: a scope that lists the three act phases pins the acts exactly as
    an unscoped pin does, and the two must not be read as a change (the
    scope is how the act decision is kept off the analysis phases). The
    other ``ACTING_PINS`` apply to every call alike and are compared raw.
    """
    return {phase: _thinking_for(pins, phase) for phase in ACT_PHASES}


def describe_act_regime(pins: Mapping[str, Pin]) -> str:
    """The act regime in words: per phase, the setting or the default."""
    parts = []
    for phase in ACT_PHASES:
        pin = pins.get(phase)
        if pin is None or pin.set is None:
            settings = "not recorded"
        elif not pin.set:
            settings = DEFAULT_REGIME
        elif not pin.recorded:
            settings = "set, value not recorded"
        else:
            settings = repr(pin.value)
        parts.append(f"{phase}={settings}")
    return ", ".join(parts)


def compare_act_regimes(
    ours: Mapping[str, Pin], theirs: Mapping[str, Pin]
) -> Tuple[str, Tuple[str, ...]]:
    """The acts' effective thinking regime: the outcome, and the pins that
    explain a difference.

    A mismatch names **both** pins of the pair as acceptable declarations:
    the record cannot always say whether the value or the scope moved, and a
    declaration that names one of them has named the setting that decides
    the acts. An agreement names them too, so a declaration against an
    agreeing regime is caught as naming no change.
    """
    outcomes = [compare(ours[phase], theirs[phase]) for phase in ACT_PHASES]
    if any(outcome == MISMATCH for outcome in outcomes):
        return MISMATCH, ANALYSIS_PINS
    if any(outcome == UNDECIDABLE for outcome in outcomes):
        return UNDECIDABLE, ()
    return EQUAL, ANALYSIS_PINS


def _is_replay(cycle: Path) -> bool:
    """Whether the tag is a replay: its report, or a signature's block."""
    if (cycle / REPORT).is_file():
        return True
    directory = cycle / SIGNATURES
    if not directory.is_dir():
        return False
    for path in sorted(directory.glob("signature_*.json")):
        data = _read_json(path)
        if isinstance(data, Mapping) and isinstance(data.get("act_replay"), Mapping):
            return True
    return False


def _source_tag(cycle: Path) -> Tuple[Optional[str], str]:
    """The tag a replay's analysis ran under, and where the name was read."""
    for name in (PIPELINE, CYCLE):
        data = _read_json(cycle / name)
        if not isinstance(data, Mapping):
            continue
        value = data.get(SOURCE_FIELD)
        if not value and isinstance(data.get("pipeline"), Mapping):
            value = data["pipeline"].get(SOURCE_FIELD)
        if isinstance(value, str) and value.strip():
            return value.strip(), f"{name}:{SOURCE_FIELD}"
    directory = cycle / SIGNATURES
    if directory.is_dir():
        for path in sorted(directory.glob("signature_*.json")):
            data = _read_json(path)
            replay = data.get("act_replay") if isinstance(data, Mapping) else None
            if isinstance(replay, Mapping):
                value = replay.get(SOURCE_FIELD)
                if isinstance(value, str) and value.strip():
                    return value.strip(), f"{path.name}:act_replay.{SOURCE_FIELD}"
    return None, ""


def analysis_reading(cycle_dir: Path, results_root: Path) -> Regime:
    """The regime a tag's analysis phases ran under (#3907 ask 3).

    A **plain** cycle ran them itself: its own signatures' environment
    manifest, the same reading :func:`tag_pins` makes. A **replay** tag
    ran them under its **source tag** — the replay re-ran the acts only,
    so the manifest its signatures carry describes the run it replayed,
    not the seat that replayed it. Whoever the source names is followed
    there in ``results_root/panel_cycles``; a chain of replays is followed
    too, up to :data:`MAX_REPLAY_HOPS`.

    A source tag that is absent from this seat, a replay that names none,
    or a chain that loops are all ``pinned=None`` with the reason named —
    never the replay's own act record, which would describe the acts.
    """
    root = Path(results_root) / "panel_cycles"
    current = Path(cycle_dir)
    seen: List[str] = []
    inherited = False
    while True:
        if not current.is_dir():
            return Regime(
                None,
                source="absent",
                problems=(f"the tag {current.name} is not on this seat",),
            )
        if current.name in seen or len(seen) >= MAX_REPLAY_HOPS:
            return Regime(
                None,
                source="replay chain",
                problems=("the replay chain loops or is too deep",),
            )
        seen.append(current.name)
        if not _is_replay(current):
            reading = tag_pins(current)
            regime = regime_of(reading.pins, source=reading.source)
            where = (
                f"source tag {current.name} ({reading.source})"
                if inherited
                else reading.source
            )
            problems = tuple(reading.problems) + tuple(regime.problems)
            return Regime(
                regime.pinned,
                value=regime.value,
                scope=regime.scope,
                source=where,
                problems=problems,
            )
        source, where = _source_tag(current)
        if source is None:
            return Regime(
                None,
                source="replay",
                problems=(
                    f"{current.name} is a replay and names no source cycle"
                    " (pipeline.json, cycle.json or a signature's act_replay)",
                ),
            )
        inherited = True
        current = root / source
