"""A judgeable tag whose Act III carries the section — re-rendered for free
from a recorded cycle (#3560, item 104).

The section that closes Act III (#3858) is written by code, after the
writer. No judge has read a render that carries it: the recorded cycles
predate it. This instrument derives a tag from a recorded cycle by applying
the production post-processing to each recorded act — **no model call, no
new draw** — so that the same judge, on the same passes, reads the same acts
with the section, and nothing else.

Per document (labelled by the father, #3910: ``d<N>`` is its panel position
when ``--panel-file`` is given or the source cycle recorded one, ``s<N>``
sorted file order otherwise — never an
identifier. The ``labels:`` line names the panel file, and one that cannot
be read refuses the run, exit ``2``):

* **fidelity** — the recorded act must end with the count line the contract
  renders today from that state's own evidence, or carry the writer's own
  count. Anything else is not the act the reader received: the document is
  **refused**, its pair copied as recorded, and the gap named — never
  painted over;
* **isolation** — the re-rendered act must be the recorded prose followed by
  the section, byte for byte. The count line a recorded act ends with leaves
  with the re-render: the contract no longer prints it (#4115). A contract
  that rewrites the prose is a gap too;
* what the section carries and refuses (per class), the act's length and its
  §4 gate verdict, before and after.

The two steps production runs after the writer's prose are the two replayed
here, and only those: the render contract (the count line and the section,
plus the motif it files) and the §4 self-check that files its own note. They
are filed under the act's own notes the way production files them. The
evidence is rebuilt from the recorded state; everything else the recorded
state holds is copied as recorded.

What the tag carries, in the form ``run_cycle.py --stage judges`` reads: a
``states/`` directory whose acts carry the section, a ``signatures/``
directory — the source's own, so the arm's model stays the one that ran
(#3816) — whose sanitised state records the new act's length, and a
``pipeline.json`` written **refusing first** (rc 1 until every pair is
re-rendered and read back). When the source carries a pin record, the tag
carries its rows under the same contract key: the tag's acts are the
source's, so they were sampled under the source's pins. The instrument's own
record is ``act3_rerender.json``. The source cycle is never written to, and
the source's replay record is never copied as a whole: no act was replayed
here.

Before the record says rc 0, the tag is read back **through the cycle's and
the judge's own entry points**: the preflight, the pipeline record rule, the
harvest, the judged text (the source's text with the section in place of the
count line, or the source's text unchanged), the arm health, the arm's model and the pins — each equal
to what the same reader says of the source, apart from the section.

Exit codes: ``0`` the tag is written and reads back judgeable (a refused
document is named, and its pair is the recorded one); ``1`` refused (the
self-check, a HEAD that moved, a tag that exists, an output git could
track); ``2`` nothing to re-render, or a usage fault.

Privacy: counts, lens names, verdict bands and opaque labels — never a
statement, never an act.

Usage:
    python scripts/panel/act3_rerender_tag.py <source-cycle-dir> --tag <new-tag>
    python scripts/panel/act3_rerender_tag.py <source-cycle-dir> --tag <new-tag> --dry-run
"""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.panel import _common as c  # noqa: E402
from scripts.panel import act_pins  # noqa: E402
from scripts.panel._common import (  # noqa: E402
    doc_labels,
    docs_in,
    labels_note,
    render_provenance,
    resolve_panel,
)

from argumentation_analysis.evaluation.sanitize_state import (
    sanitize_state,
)  # noqa: E402
from argumentation_analysis.reporting.restitution.act3_conclusion_plugin import (  # noqa: E402
    build_act3_evidence,
)
from argumentation_analysis.reporting.restitution.act3_render_contract import (  # noqa: E402
    UNCOUNTED_SECTION_HEADING,
    apply_act3_render_contract,
    read_act3_render_contract,
    render_act3_count_line,
    uncounted_section_reading,
)
from argumentation_analysis.reporting.restitution.readability_gate import (  # noqa: E402
    ReadabilityGate,
)

JSON = Dict[str, Any]

INSTRUMENT = "scripts/panel/act3_rerender_tag.py"
REPORT = "act3_rerender.json"
#: The signature's own block: what was done to this act, and where from.
BLOCK = "act3_rerender"
PIPELINE_RECORD = "pipeline.json"
STAGE = "act3-rerender"

#: The act this instrument re-renders, and the state's own map of what it
#: could not do.
ACT = "act3_conclusion"
DEGRADED = "restitution_acts_degraded"
#: The keys production files under the act's own notes.
MOTIF_KEY = "act3_render_contract"
GATE_KEY = "act3_conclusion_gate"
#: The tag's pair may differ from the recorded one here, and nowhere else.
STATE_KEYS = (ACT, DEGRADED)
SIGNATURE_KEYS = ("state", BLOCK)

RE_RENDERED = "re-rendered"
COPIED = "copied"
REFUSED = "refused"

NO_ACT = "no act"
COUNTED_BY_THE_WRITER = "counted by the writer"
FIDELITY_OK = "ok"
FIDELITY_FAILED = "FAILED"

GAP_FIDELITY = (
    "fidelity FAILED: the recorded act does not end with the count line the "
    "contract renders today from this state's own evidence — the re-render "
    "would not start from the act the reader received"
)
GAP_ISOLATION = (
    "not isolated: the re-rendered act is not the recorded prose followed by "
    "the section — the contract rewrote the prose"
)
GAP_ALREADY = (
    "already rendered: the recorded act carries a section, and today's "
    "contract would not return it unchanged"
)
GAP_ENGINE = (
    "engine record: the judged text is not built from the acts, so the "
    "section would not reach the judge"
)
GAP_SIGNATURE = "no signature: the source cycle holds none for this state"

EXIT_OK, EXIT_REFUSED, EXIT_USAGE = 0, 1, 2


# ---------------------------------------------------------------------------
# One recorded act
# ---------------------------------------------------------------------------


@dataclass
class Row:
    """What the re-render read and did on one recorded act.

    ``rendered`` holds the re-rendered act in memory (never in the report).
    """

    label: str
    doc: str
    status: str = COPIED
    fidelity: str = NO_ACT
    gap: str = ""
    uncounted: int = 0
    carried: int = 0
    refused: Dict[str, int] = field(default_factory=dict)
    chars_before: int = 0
    chars_after: int = 0
    gate_before: str = ""
    gate_after: str = ""
    motif: str = ""
    #: The act's notes as production would file them; ``None`` = unchanged.
    notes: Optional[Dict[str, str]] = None
    rendered: str = field(default="", repr=False, compare=False)

    def as_dict(self) -> JSON:
        """The row as the report keeps it — counts and bands, no text."""
        return {
            "label": self.label,
            "doc": self.doc,
            "status": self.status,
            "fidelity": self.fidelity,
            "gap": self.gap,
            "uncounted": self.uncounted,
            "carried": self.carried,
            "refused": dict(self.refused),
            "chars_before": self.chars_before,
            "chars_after": self.chars_after,
            "gate_before": self.gate_before,
            "gate_after": self.gate_after,
            "motif": self.motif,
            "notes_changed": self.notes is not None,
        }


def _band(verdict: Any) -> str:
    """The gate's band and how many reasons it found."""
    return f"{verdict.band}/{len(verdict.reasons)}"


def production_notes(
    raw: Mapping[str, Any], motif: str, verdict: Any
) -> Optional[Dict[str, str]]:
    """The act's notes after the two replayed steps — ``None`` when they are
    the recorded ones.

    Production files the contract's motif when there is one, then the §4
    note when the band is not PASS.
    """
    degraded = raw.get(DEGRADED)
    degraded = degraded if isinstance(degraded, dict) else {}
    recorded = degraded.get(ACT)
    recorded = recorded if isinstance(recorded, dict) else {}
    notes = dict(recorded)
    if motif:
        notes[MOTIF_KEY] = motif
    else:
        notes.pop(MOTIF_KEY, None)
    if verdict.band != "PASS":
        notes[GATE_KEY] = f"Autocontrôle de lisibilité = {verdict.band}: " + "; ".join(
            verdict.reasons[:3]
        )
    else:
        notes.pop(GATE_KEY, None)
    return None if notes == recorded else notes


def read_one(raw: Mapping[str, Any], label: str, doc: str) -> Row:
    """Read one recorded act and decide what the re-render does to it."""
    recorded = str(raw.get(ACT) or "")
    if not recorded.strip():
        return Row(
            label=label,
            doc=doc,
            status=COPIED,
            fidelity=NO_ACT,
            chars_before=len(recorded),
        )
    evidence = build_act3_evidence(SimpleNamespace(**raw))
    reading = read_act3_render_contract(recorded, evidence)
    line = render_act3_count_line(reading)
    if not line:
        fidelity = COUNTED_BY_THE_WRITER
    elif recorded.endswith("\n" + line):
        fidelity = FIDELITY_OK
    else:
        fidelity = FIDELITY_FAILED

    after, motif = apply_act3_render_contract(recorded, evidence)
    carried, refused = uncounted_section_reading(reading, evidence, recorded)
    silent = {lens.capability for lens in reading.silent}
    uncounted = sum(
        1
        for finding in evidence.structured_findings
        if finding.capability in silent and finding.statement
    )
    gate = ReadabilityGate()
    before_verdict = gate.check_body(recorded)
    verdict = gate.check_body(after)
    row = Row(
        label=label,
        doc=doc,
        fidelity=fidelity,
        uncounted=uncounted,
        carried=len(carried),
        refused=dict(refused),
        chars_before=len(recorded),
        chars_after=len(after),
        gate_before=_band(before_verdict),
        gate_after=_band(verdict),
        motif=motif,
    )
    # Without the count line it was recorded with, when that is all the
    # contract had appended (#4115).
    prose = recorded[: -len(line) - 1] if fidelity == FIDELITY_OK else recorded
    if after in (recorded, prose):
        # Nothing to add: no section, or the act already carries today's.
        return row
    if UNCOUNTED_SECTION_HEADING in recorded:
        row.status, row.gap = REFUSED, GAP_ALREADY
        return row
    if fidelity == FIDELITY_FAILED:
        row.status, row.gap = REFUSED, GAP_FIDELITY
        return row
    suffix = after[len(prose) :]
    if not (
        after.startswith(prose)
        and suffix.startswith("\n\n" + UNCOUNTED_SECTION_HEADING)
    ):
        row.status, row.gap = REFUSED, GAP_ISOLATION
        return row
    row.status = RE_RENDERED
    row.notes = production_notes(raw, motif, verdict)
    row.rendered = after
    return row


# ---------------------------------------------------------------------------
# The files, byte for byte
# ---------------------------------------------------------------------------


#: The ``json.dumps`` settings a recorded file may have been written with,
#: in the order the writers use them. The first that reproduces the file is
#: the file's.
_FORMATS: Tuple[Dict[str, Any], ...] = tuple(
    {"indent": indent, "ensure_ascii": ensure_ascii, "separators": separators}
    for indent in (2, None, 1, 4)
    for ensure_ascii in (False, True)
    for separators in (None, (",", ":"), (", ", ": "))
)

_DEFAULT_FORMAT: JSON = {
    "indent": 2,
    "ensure_ascii": False,
    "separators": None,
    "newline": "\n",
    "tail": "",
}


def writer_format(text: str, obj: Any) -> JSON:
    """The ``json.dumps`` settings that reproduce a recorded file byte for
    byte — indentation, ASCII, separators, the line ending, a trailing
    newline.

    The point is a diff: the new pair must differ from the recorded one by
    the section and nothing else, and a file re-serialised in another format
    would show differences that have nothing to do with the section. A
    recorded cycle is written on Windows too (``\\r\\n``); the ending is read
    from the file itself, never from the seat that re-renders it.
    """
    newline = "\r\n" if "\r\n" in text else "\n"
    for candidate in _FORMATS:
        fmt = {**candidate, "newline": newline, "tail": ""}
        for tail in ("", "\n"):
            fmt["tail"] = tail
            if _dump(obj, fmt) == text:
                return fmt
    return {**_DEFAULT_FORMAT, "newline": newline}


def _dump(obj: Any, fmt: Mapping[str, Any]) -> str:
    """The file's text, in the format it was recorded in.

    A real newline in a JSON text is structural only — inside a string the
    writers escape it — so the line ending can be swapped without touching a
    value.
    """
    dumped = json.dumps(
        obj,
        ensure_ascii=bool(fmt["ensure_ascii"]),
        indent=fmt["indent"],
        separators=fmt["separators"],
    ) + str(fmt["tail"])
    return str(dumped).replace("\n", str(fmt["newline"]))


def _read_json(path: Path) -> Tuple[JSON, str, JSON]:
    """One JSON object, its recorded text, and the format that text is in."""
    # ``newline=""``: the text keeps the line endings it was written with.
    text = path.read_bytes().decode("utf-8")
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError(f"{path.name}: not a JSON object")
    return data, text, writer_format(text, data)


def _write_text(path: Path, text: str) -> None:
    """A file's exact text: the line endings it was given, nothing swapped."""
    path.write_bytes(text.encode("utf-8"))


def _load(path: Path) -> JSON:
    """One JSON object, or a loud stop — never a silent empty read."""
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{path.name}: not a JSON object")
    return data


def _inner(record: Mapping[str, Any]) -> Mapping[str, Any]:
    """The level the producers read — nested under ``state``, or flat."""
    nested = record.get("state")
    return nested if isinstance(nested, dict) else record


def _is_count(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def rewritten_pair(
    state: JSON,
    signature: JSON,
    after: str,
    notes: Optional[Dict[str, str]],
    row: Row,
    *,
    source: str,
    head: Optional[str],
) -> Tuple[JSON, JSON]:
    """The recorded pair with the re-rendered act — and nothing else changed.

    The state gets the act and the notes production would file. The
    signature keeps everything the run wrote (the arm's model above all) and
    gets the new act's length where it recorded the old one, the notes where
    it carried them, and a block saying what was done.
    """
    nested = isinstance(state.get("state"), dict)
    new_state = dict(state)
    # One dict to change: the state's own level, nested or flat.
    inner = dict(state["state"]) if nested else new_state
    inner[ACT] = after
    if notes:
        degraded = inner.get(DEGRADED)
        degraded = dict(degraded) if isinstance(degraded, dict) else {}
        degraded[ACT] = notes
        inner[DEGRADED] = degraded
    elif isinstance(inner.get(DEGRADED), dict) and ACT in inner[DEGRADED]:
        degraded = dict(inner[DEGRADED])
        degraded.pop(ACT)
        inner[DEGRADED] = degraded
    if nested:
        new_state["state"] = inner

    new_signature = dict(signature)
    block = signature.get("state")
    if isinstance(block, dict):
        block = dict(block)
        entry = block.get(ACT)
        if (
            isinstance(entry, dict)
            and entry.get("stripped") is True
            and _is_count(entry.get("length"))
        ):
            block[ACT] = {**entry, "length": len(after)}
        elif isinstance(entry, str):
            block[ACT] = after
        if inner.get(DEGRADED) != _inner(state).get(DEGRADED):
            block[DEGRADED] = inner.get(DEGRADED)
        new_signature["state"] = block
    new_signature[BLOCK] = {
        "instrument": INSTRUMENT,
        "source_cycle": source,
        "head": head,
        "fidelity": row.fidelity,
        "status": row.status,
        "chars_before": row.chars_before,
        "chars_after": row.chars_after,
        "carried": row.carried,
        "refused": dict(row.refused),
        "model_calls": 0,
    }
    return new_state, new_signature


def _changed(first: Any, second: Any) -> List[str]:
    """The keys whose value differs between two mappings."""
    first = first if isinstance(first, dict) else {}
    second = second if isinstance(second, dict) else {}
    return sorted(
        key for key in set(first) | set(second) if first.get(key) != second.get(key)
    )


def pair_problems(
    old_state: Mapping[str, Any],
    old_signature: Mapping[str, Any],
    new_state: Mapping[str, Any],
    new_signature: Mapping[str, Any],
) -> List[str]:
    """Why a rewritten pair is not « the recorded one plus the section »."""
    problems: List[str] = []
    stray = [
        key
        for key in _changed(_inner(old_state), _inner(new_state))
        if key not in STATE_KEYS
    ]
    if stray:
        problems.append(f"the state changed outside the act and its notes: {stray}")
    stray = [
        key
        for key in _changed(old_signature, new_signature)
        if key not in SIGNATURE_KEYS
    ]
    if stray:
        problems.append(f"the signature changed outside its sanitised state: {stray}")
    stray = [
        key
        for key in _changed(old_signature.get("state"), new_signature.get("state"))
        if key not in STATE_KEYS
    ]
    if stray:
        problems.append(
            "the sanitised state changed outside the act and its notes: " f"{stray}"
        )
    # The signature is what the sanitiser writes for the state. Re-running it
    # on both pairs, the rewrite must open no disagreement the recorded pair
    # did not already carry.
    try:
        new_clean = sanitize_state(_inner(new_state))
        old_clean = sanitize_state(_inner(old_state))
    except RuntimeError as exc:
        raise ControlUnavailable(str(exc)) from exc
    introduced = set(_changed(new_clean, new_signature.get("state"))) - set(
        _changed(old_clean, old_signature.get("state"))
    )
    if introduced:
        problems.append(
            f"the sanitiser disagrees with the signature on: {sorted(introduced)}"
        )
    return problems


class ControlUnavailable(RuntimeError):
    """A control could not run on this seat — a fault of the seat, never a
    reading on the acts: the run stops and says so, instead of refusing
    every document for a reason that is not theirs."""


class RewriteRefused(RuntimeError):
    """A rewritten pair did not hold its own controls.

    That is a defect of the instrument, or a recorded shape it does not
    know — never a reading on the act. The run stops **before** the tag
    exists: a document copied « as recorded » because the rewrite failed
    would pass for a document the re-render had nothing to add.
    """

    def __init__(self, problems: Sequence[str]) -> None:
        super().__init__("; ".join(problems))
        self.problems = list(problems)


# ---------------------------------------------------------------------------
# Reading the tag back
# ---------------------------------------------------------------------------


def pins_carrier(source: Path, name: str) -> Optional[JSON]:
    """The tag's pin record, when the source carries one.

    The rows are the source's, verbatim: the tag's acts are the source's, so
    they were sampled under the source's pins. Nothing else of the source's
    record is carried — no act was replayed here — and the file says so.
    """
    path = source / act_pins.REPORT
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    carrier: JSON = {}
    if isinstance(data.get(act_pins.FIELD), dict):
        carrier[act_pins.FIELD] = data[act_pins.FIELD]
    gate = data.get("gate")
    notes = gate.get("notes") if isinstance(gate, dict) else None
    rows = notes.get("pins") if isinstance(notes, dict) else None
    if isinstance(rows, dict):
        carrier["gate"] = {"notes": {"pins": rows}}
    carrier.update(
        instrument=INSTRUMENT,
        stage=STAGE,
        source_cycle=name,
        model_calls=0,
    )
    if carrier:
        carrier["note"] = (
            "the pin rows are the source cycle's, verbatim: no act was "
            "replayed here — the acts are the source's, re-rendered with "
            "today's contract"
        )
    else:
        # The source's record names no pin: the tag's says the same, so the
        # same reader gives the same reading of both.
        carrier["note"] = (
            "the source cycle's replay record names no pin, and neither does "
            "this one: no act was replayed here"
        )
    return carrier


def self_check(
    destination: Path,
    source: Path,
    docs: Sequence[str],
    rows: Sequence[Row],
    candidate: Mapping[str, Any],
    results_root: Path,
) -> JSON:
    """Read the tag back through the cycle's and the judge's own entry
    points, and compare each reading with the same reader's on the source.

    The record on disk at this moment is the unverified one (rc 1), so the
    record's verdict is taken on ``candidate`` — the record this run would
    write — and the reader never grades its own writer's last act.
    """
    problems: List[str] = []
    from scripts.dataset import judge_panel as judged
    from scripts.panel import act_replay_preflight as preflight_module
    from scripts.panel.run_cycle import (
        Config,
        pipeline_problem,
        recorded_pipeline,
        unharvested,
    )

    probe = destination.parent / f".{destination.name}.probe"
    verdict = preflight_module.preflight(destination, probe, list(docs))
    unexpected = [
        problem.as_dict()
        for problem in verdict.problems
        if not (
            problem.kind == preflight_module.RECORD_MISSING
            and problem.detail == preflight_module.CYCLE_RECORD
        )
    ]
    if unexpected:
        problems.append(f"the preflight does not read the tag: {unexpected[:4]}")

    cfg = Config(
        tag=destination.name,
        panel_file=destination / "unused-panel.txt",
        zeroshot_dir=destination / "unused-zeroshot",
        results_root=results_root,
        stage="judges",
    )
    if recorded_pipeline(cfg) is None:
        problems.append(f"{PIPELINE_RECORD} unreadable: the judges stage would stop")
    why = pipeline_problem(candidate)
    if why is not None:
        problems.append(why)
    missing = unharvested(cfg, list(docs))
    if missing:
        problems.append(f"{len(missing)} document(s) unharvested")

    by_doc = {row.doc: row for row in rows}
    health: Dict[str, JSON] = {}
    for doc in docs:
        label = by_doc[doc].label if doc in by_doc else doc
        try:
            tag_state = c.load_state(cfg.states_dir, doc)
            tag_signature = _load(cfg.signatures_dir / f"signature_{doc}.json")
            source_state = c.load_state(source / "states", doc)
            source_signature = _load(source / "signatures" / f"signature_{doc}.json")
            tag_text = judged.pipeline_text_from_state(tag_state, tag_signature)
            source_text = judged.pipeline_text_from_state(
                source_state, source_signature
            )
            tag_health = judged.arm_health(tag_state, tag_signature)
            source_health = judged.arm_health(source_state, source_signature)
        except Exception as exc:  # noqa: BLE001 — the reason is the finding
            problems.append(f"{label}: {type(exc).__name__}: {exc}")
            continue
        health[doc] = {
            "label": label,
            "chars_source": len(source_text),
            "chars_tag": len(tag_text),
            "pipeline_degraded": bool(tag_health.get("pipeline_degraded")),
            "report_gained": bool(tag_health.get("acts_degraded_reported"))
            and not bool(source_health.get("acts_degraded_reported")),
        }
        # The arm's health is the judge's refusal threshold and its
        # descriptive readings. The tag is EXPECTED to gain the act's report
        # of what the contract did (production files the motif): that field
        # alone may change, and only from « no report » to « a report ».
        # Every other reading must read as the source's.
        shared = {
            key: value
            for key, value in tag_health.items()
            if key != "acts_degraded_reported"
        }
        source_shared = {
            key: value
            for key, value in source_health.items()
            if key != "acts_degraded_reported"
        }
        if shared != source_shared:
            problems.append(f"{label}: the arm's health differs from the source's")
        if source_health.get("acts_degraded_reported") and not tag_health.get(
            "acts_degraded_reported"
        ):
            problems.append(
                f"{label}: the act's report of what it could not do was lost"
            )
        if doc not in by_doc:
            continue
        row = by_doc[doc]
        if row.status == RE_RENDERED:
            tag_act = str(tag_state.get(ACT) or "")
            source_act = str(source_state.get(ACT) or "")
            # Read on the file, against the act this run rendered: its prose
            # was checked against the recorded one (``read_one``).
            if (
                tag_act != row.rendered
                or tag_text.count(tag_act) != 1
                or tag_text.replace(tag_act, source_act, 1) != source_text
            ):
                problems.append(
                    f"{label}: the judged text is not the source's with the "
                    "re-rendered act in place"
                )
        elif tag_text != source_text:
            problems.append(
                f"{label}: the judged text differs from the source's, and no act "
                "was re-rendered"
            )

    tag_models = judged.arm_model_reading(cfg.signatures_dir, list(docs))
    source_models = judged.arm_model_reading(source / "signatures", list(docs))
    if tag_models != source_models:
        problems.append("the arm's model reading differs from the source's (#3816)")
    tag_reading = act_pins.tag_pins(destination)
    source_reading = act_pins.tag_pins(source)
    if (
        tag_reading.pins != source_reading.pins
        or tag_reading.source != source_reading.source
        or tag_reading.problems != source_reading.problems
    ):
        problems.append("the tag's pins do not read as the source's")
    return {
        "ok": not problems,
        "problems": problems,
        "preflight_problems": len(verdict.problems),
        "documents": len(health),
        "health": health,
        "arm_models": {
            model: len(named)
            for model, named in (tag_models.get("models") or {}).items()
        },
        "pins": {
            "reading": tag_reading.source,
            "set": sorted(name for name, pin in tag_reading.pins.items() if pin.set),
        },
    }


# ---------------------------------------------------------------------------
# The tag
# ---------------------------------------------------------------------------


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _head() -> Optional[str]:
    return c.git_query(ROOT, "rev-parse", "HEAD")


def _write_json(path: Path, obj: Any) -> None:
    """One of the tag's own records. ``\\n`` on every seat: the same record
    is the same bytes wherever it is written."""
    _write_text(path, json.dumps(obj, ensure_ascii=False, indent=2) + "\n")


def _record(
    *,
    rc: int,
    self_checked: bool,
    source: str,
    source_head: Optional[str],
    head: Optional[str],
    head_after: Optional[str],
    started: str,
    rows: Sequence[Row],
    refused: Optional[str],
) -> JSON:
    """The record the judges stage reads — rc 0 only when everything holds."""
    record: JSON = {
        "rc": rc,
        "stage": STAGE,
        "instrument": INSTRUMENT,
        "source_cycle": source,
        "source_head": source_head,
        "started_utc": started,
        "head": head,
        "head_after": head_after,
        "harvest": {"copied": len(rows), "missing": 0, "stale": 0},
        "rerender": counts(rows),
        "self_checked": self_checked,
        "model_calls": 0,
    }
    if refused:
        record["refused"] = refused
    return record


def counts(rows: Sequence[Row]) -> Dict[str, int]:
    """What the re-render did, over the whole source."""
    return {
        "re_rendered": sum(1 for row in rows if row.status == RE_RENDERED),
        "copied": sum(1 for row in rows if row.status == COPIED),
        "refused": sum(1 for row in rows if row.status == REFUSED),
        "carried": sum(row.carried for row in rows),
        "refused_statements": sum(sum(row.refused.values()) for row in rows),
    }


def _print_row(row: Row) -> None:
    """One line per document — counts and bands, never a text."""
    refused = " ; ".join(
        f"{name} : {count}" for name, count in sorted(row.refused.items())
    )
    print(
        f"{row.label} | {row.status} | fidelity {row.fidelity} | uncounted "
        f"{row.uncounted} | carried {row.carried} | refused by the gate "
        f"{sum(row.refused.values())} ({refused or 'none'}) | act "
        f"{row.chars_before} -> {row.chars_after} | §4 {row.gate_before or '-'} -> "
        f"{row.gate_after or '-'}" + (f" | {row.gap}" if row.gap else "")
    )


def _summarise(rows: Sequence[Row]) -> List[str]:
    """The lines a dashboard post is written from — counts and labels."""
    living = [row for row in rows if row.fidelity != NO_ACT]
    fidelity = " ; ".join(
        f"{name} {sum(1 for row in living if row.fidelity == name)}"
        for name in (FIDELITY_OK, COUNTED_BY_THE_WRITER, FIDELITY_FAILED)
        if any(living_row.fidelity == name for living_row in living)
    )
    lines = [
        f"documents: {len(rows)} | acts re-rendered: "
        f"{sum(1 for row in rows if row.status == RE_RENDERED)} | copied unchanged: "
        f"{sum(1 for row in rows if row.status == COPIED)} | refused: "
        f"{sum(1 for row in rows if row.status == REFUSED)}",
        f"acts read: {len(living)} of {len(rows)} documents | fidelity: {fidelity or 'none'}",
        f"statements carried by the sections: {sum(row.carried for row in rows)} | "
        "refused by the gate: "
        f"{sum(sum(row.refused.values()) for row in rows)}",
        f"act chars: {sum(row.chars_before for row in rows)} -> "
        f"{sum(row.chars_after for row in rows)}",
        f"§4 verdict changed on "
        f"{sum(1 for row in living if row.gate_before != row.gate_after)} act(s) of "
        f"{len(living)}",
    ]
    refused = [row for row in rows if row.status == REFUSED]
    if refused:
        lines.append(
            "refused, copied as recorded: "
            + " ; ".join(f"{row.label} ({row.gap.split(':')[0]})" for row in refused)
        )
    return lines


def _parse(
    argv: Sequence[str],
) -> Tuple[Optional[Path], Optional[str], Path, bool, List[str], Optional[Path]]:
    """The source cycle, the tag, the results root, the dry-run flag, the
    faults of the command line, and the panel file it names (#3910)."""
    source: Optional[Path] = None
    tag: Optional[str] = None
    results_root = c.RESULTS_ROOT
    dry_run = False
    panel_file: Optional[Path] = None
    faults: List[str] = []
    rest: List[str] = []
    index = 0
    while index < len(argv):
        item = argv[index]
        if item in ("--tag", "--results-root", "--panel-file"):
            if index + 1 >= len(argv):
                faults.append(f"{item} needs a value")
                break
            if item == "--tag":
                tag = argv[index + 1]
            elif item == "--panel-file":
                panel_file = Path(argv[index + 1])
            else:
                results_root = Path(argv[index + 1])
            index += 2
        elif item == "--dry-run":
            dry_run = True
            index += 1
        else:
            rest.append(item)
            index += 1
    if len(rest) != 1:
        faults.append("one source cycle directory is expected")
    elif source is None:
        source = Path(rest[0])
    return source, tag, results_root, dry_run, faults, panel_file


def _read_source(
    source: Path,
    docs: Sequence[str],
    labels: Mapping[str, str],
    states_dir: Path,
    signatures_dir: Path,
    head: Optional[str],
) -> Tuple[List[Row], List[Tuple[str, JSON, JSON, JSON, JSON]]]:
    """Read every recorded pair of the source and decide what becomes of it.

    Nothing is written here: the rows and the pairs are the whole decision,
    in memory. A document the re-render refuses keeps its recorded pair, so
    the tag carries it as the reader received it.

    Raises ``ControlUnavailable`` when a control cannot run on this seat —
    that is a fault of the seat, not a reading on the acts — and
    ``RewriteRefused`` when a rewritten pair does not hold its controls:
    nothing is written in either case.
    """
    from scripts.dataset.render_campaign_reading_folder import provenance_mode

    rows: List[Row] = []
    pairs: List[Tuple[str, JSON, JSON, JSON, JSON]] = []
    for doc in docs:
        label = labels[doc]
        state, _text, state_fmt = _read_json(states_dir / f"state_full_{doc}.json")
        signature_path = signatures_dir / f"signature_{doc}.json"
        if not signature_path.is_file():
            raise RewriteRefused([f"{label}: {GAP_SIGNATURE} — no tag is written"])
        signature, _text, signature_fmt = _read_json(signature_path)
        row = read_one(_inner(state), label, doc)
        if row.status == RE_RENDERED:
            if provenance_mode(signature) is not None:
                # A reading on the source: the pair is copied as recorded.
                row.status, row.gap, row.notes, row.rendered = (
                    REFUSED,
                    GAP_ENGINE,
                    None,
                    "",
                )
            else:
                new_state, new_signature = rewritten_pair(
                    state,
                    signature,
                    row.rendered,
                    row.notes,
                    row,
                    source=source.name,
                    head=head,
                )
                found = pair_problems(state, signature, new_state, new_signature)
                if found:
                    raise RewriteRefused([f"{label}: {problem}" for problem in found])
                rows.append(row)
                pairs.append((doc, new_state, new_signature, state_fmt, signature_fmt))
                continue
        rows.append(row)
        pairs.append((doc, state, signature, state_fmt, signature_fmt))
    return rows, pairs


def run(
    source: Path,
    tag: str,
    results_root: Path,
    argv: Sequence[str],
    *,
    dry_run: bool = False,
    panel_file: Optional[Path] = None,
) -> int:
    """Re-render the source cycle into a new tag, and read the tag back."""
    states_dir, signatures_dir = source / "states", source / "signatures"
    if not states_dir.is_dir() or not signatures_dir.is_dir():
        print(f"not a cycle: {source} — it holds no states/ or signatures/")
        return EXIT_USAGE
    docs = docs_in(states_dir)
    if not docs:
        print(f"no state to re-render under {states_dir}")
        return EXIT_USAGE
    try:
        panel, panel_path = resolve_panel(source, panel_file)
    except ValueError as exc:
        print(f"panel file refused: {exc}")
        return EXIT_USAGE
    labels = doc_labels(docs, panel)
    destination = results_root / "panel_cycles" / tag
    if source.resolve() == destination.resolve():
        print("the tag would be the source cycle: refused")
        return EXIT_USAGE

    from scripts.dataset.render_campaign_reading_folder import provenance_mode

    started = _utc_now()
    head_before = _head()
    print(
        render_provenance(
            Path(__file__),
            list(argv),
            directories=[states_dir],
            loaded=len(docs),
            model_calls="0 (the re-render makes none)",
        )
    )
    print(labels_note(panel_path))
    if dry_run:
        print("(dry run: nothing is written)")

    # Everything is read and decided in memory before the tag exists: a run
    # that dies here leaves no tag at all.
    rows: List[Row] = []
    pairs: List[Tuple[str, JSON, JSON, JSON, JSON]] = []
    try:
        rows, pairs = _read_source(
            source, docs, labels, states_dir, signatures_dir, head_before
        )
    except ControlUnavailable as exc:
        print(f"a control could not run on this seat — no tag is written: {exc}")
        return EXIT_REFUSED
    except RewriteRefused as exc:
        print("a rewritten pair did not hold its controls — no tag is written:")
        for problem in exc.problems:
            print(f"  {problem}")
        return EXIT_REFUSED

    print(f"source: {source} | documents: {len(docs)}")
    for row in rows:
        _print_row(row)
    for line in _summarise(rows):
        print(line)
    if not any(row.status == RE_RENDERED for row in rows):
        print("nothing to re-render: no tag is written")
        return EXIT_USAGE
    if dry_run:
        return EXIT_OK

    if destination.exists():
        print(f"the tag already exists: {destination} — refused")
        return EXIT_REFUSED
    try:
        c.ensure_gitignored(destination)
    except c.OutputRefused as exc:
        print(str(exc))
        return EXIT_REFUSED

    source_head: Optional[str] = None
    source_record = source / PIPELINE_RECORD
    if source_record.is_file():
        try:
            recorded = json.loads(source_record.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            recorded = None
        if isinstance(recorded, dict) and recorded.get("head") is not None:
            source_head = str(recorded["head"])

    (destination / "states").mkdir(parents=True, exist_ok=True)
    (destination / "signatures").mkdir(parents=True, exist_ok=True)
    refusing: JSON = {
        "rc": 1,
        "stage": STAGE,
        "instrument": INSTRUMENT,
        "source_cycle": source.name,
        "source_head": source_head,
        "started_utc": started,
        "head": head_before,
        "head_after": head_before,
        "harvest": {"copied": 0, "missing": len(rows), "stale": 0},
        "note": (
            "refusing first: this record says rc=1 until every pair is "
            "re-rendered and read back — a run that dies here leaves a tag "
            "the judges stage refuses"
        ),
        "model_calls": 0,
    }
    # Refusing first: the tag says rc 1 before a single pair lands in it.
    _write_json(destination / PIPELINE_RECORD, refusing)
    for doc, new_state, new_signature, state_fmt, signature_fmt in pairs:
        # Each file in the format its recorded twin was written in.
        _write_text(
            destination / "states" / f"state_full_{doc}.json",
            _dump(new_state, state_fmt),
        )
        _write_text(
            destination / "signatures" / f"signature_{doc}.json",
            _dump(new_signature, signature_fmt),
        )
    carrier = pins_carrier(source, source.name)
    if carrier is not None:
        _write_json(destination / act_pins.REPORT, carrier)
    # The harvest is complete; the rc is not 0 until the tag is read back.
    _write_json(
        destination / PIPELINE_RECORD,
        _record(
            rc=1,
            self_checked=False,
            source=source.name,
            source_head=source_head,
            head=head_before,
            head_after=head_before,
            started=started,
            rows=rows,
            refused="the tag has not been read back yet",
        ),
    )

    head_after = _head()
    candidate = _record(
        rc=0,
        self_checked=True,
        source=source.name,
        source_head=source_head,
        head=head_before,
        head_after=head_after,
        started=started,
        rows=rows,
        refused=None,
    )
    check = self_check(destination, source, docs, rows, candidate, results_root)
    problems: List[str] = list(check["problems"])
    if head_before != head_after:
        problems.append(
            "HEAD moved during the re-render: the acts would not all read the same code"
        )
    ok = not problems
    final = _record(
        rc=0 if ok else 1,
        self_checked=ok,
        source=source.name,
        source_head=source_head,
        head=head_before,
        head_after=head_after,
        started=started,
        rows=rows,
        refused=None if ok else "; ".join(problems[:6]),
    )
    _write_json(destination / PIPELINE_RECORD, final)

    report: JSON = {
        "instrument": INSTRUMENT,
        "stage": STAGE,
        "ok": ok,
        "tag": destination.name,
        "source_cycle": source.name,
        "source_head": source_head,
        "head": head_before,
        "head_after": head_after,
        "started_utc": started,
        "finished_utc": _utc_now(),
        "provenance": render_provenance(
            Path(__file__),
            list(argv),
            directories=[states_dir],
            loaded=len(docs),
            model_calls="0 (the re-render makes none)",
        ),
        "counts": counts(rows),
        "documents": [row.as_dict() for row in rows],
        "self_check": check,
        "problems": problems,
        "model_calls": 0,
    }
    _write_json(destination / REPORT, report)

    print(f"tag: {destination}")
    print(
        "self-check: "
        + ("ok" if check["ok"] else "FAILED")
        + f" | documents read back: {check['documents']} | preflight problems "
        f"(the cycle record only): {check['preflight_problems']} | arm models: "
        f"{check['arm_models']} | pins: {check['pins']}"
    )
    for problem in problems:
        print(f"problem: {problem}")
    print("model calls: 0 (the re-render makes none)")
    if not ok:
        print("the tag is refused: the judges stage would stop on it")
    return EXIT_OK if ok else EXIT_REFUSED


def main(argv: Optional[Sequence[str]] = None) -> int:
    invoked = list(sys.argv[1:] if argv is None else argv)
    source, tag, results_root, dry_run, faults, panel_file = _parse(invoked)
    if source is None or tag is None or faults:
        print(
            f"usage: python {INSTRUMENT} <source-cycle-dir> --tag <new-tag> [--dry-run]"
        )
        for fault in faults:
            print(f"  {fault}")
        return EXIT_USAGE
    return run(
        source, tag, results_root, invoked, dry_run=dry_run, panel_file=panel_file
    )


if __name__ == "__main__":
    raise SystemExit(main())
