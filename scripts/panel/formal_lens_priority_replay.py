"""Free replay: do the formal lenses examine the passages the fallacy lens flags? (#3903)

    python scripts/panel/formal_lens_priority_replay.py --states-dir <cycle>/states \\
        [--panel-file <panel.txt>] [--formal] [--pillars] [--out <gitignored file>]

No model call, no JVM. Each recorded state is replayed through the
production selection seam of the three formal sites (JTMS, the ASPIC+ rule
selection, the AF family frame), unarmed and under each arm of the switch
(``ARGUMENTATION_FORMAL_PRIORITY``), and the units the speaker's own
sophismes target are counted inside each population:

  off           today's selection: the stratified pick the sites always made
  half_seats    at most half the seats to the targets, themselves stratified
  every_target  every target first, the rest stratified
  pillars       the located thesis, mechanism and pillars first in the 40-unit
                frame, one unit each; the two seated sites keep ``off``'s pick

``--pillars`` restricts the report to the #4064 census: claims named, units
seated under ``off`` and ``pillars``, and claims no unit overlaps. The unit
budget and the ``off`` population control stay in force. A document with no
argument population is named, not counted as a panel of zeroes.

Per document — labelled ``d<N>`` by panel position (``--panel-file``, or by
default the panel the cycle recorded), ``s<N>`` by sorted file order without
one (``_common.doc_labels``, #3910) — the units, the targets, and for each
site and arm the targets inside the population, the bands covered and the
largest uncovered stretch. A panel file that cannot be read refuses the run
(exit ``2``): file-order labels under a panel that was asked for would name
other documents.

**Control of the population.** Unarmed, the replayed population of a site
the state recorded (``analysis_coverage[site].unit_ids``) must equal the
record: a line whose control fails measures the replay, not the run. A site
the state did not record is said so — ASPIC+ records nothing when the
translator supplied genuine rules, the branch the lever does not move.

``--formal`` adds what a population cannot give: the convergence (#3903,
ask 4). The outputs the lever moves are replayed on the recorded upstream
outputs, per arm:

  jtms     ``_invoke_jtms`` itself (Python), on the upstream outputs rebuilt
           from the state's own records;
  bipolar  the recorded support edges whose both ends are in the new frame,
           through the production insight (articulation points, cycles);
  dung     the recorded attack edges whose both ends are in the new frame,
           through the production grounded labelling;
  aspic    the recorded decisions, HELD: the rule selection the lever moves
           runs only when the translator gave no genuine rule;
  delp     the recorded program, unchanged: it is translated from the run's
           unit inventory, not from the frame the lever moves (#3906), so the
           arm cannot reach it — the control measures that, it does not
           assume it.

"Rebuilt" (recomputed here, untouched by the frame) and "held" (drawn from
the frame in a paid run) cover the production order between them — the set is
read off ``LENS_ORDER``, never copied: a lens added to production and
forgotten here fails the replay's control rather than counting on the
recorded frame.

The production resolver (``resolve_convergences``, the tracked credit
ledger's routes) is then asked for the convergences. **Its control**: on the
unarmed replay every replayed output must equal the recorded one, the
resolver must count what it counts on the raw state, and the same count must
come back whether the signals are read off the state or handed in.

What the free replay cannot do is said, not hidden. A paid armed run would
ask the translators again over the new frame's labels; the replay holds the
recorded edges and keeps those that survive in the new frame, so an armed
convergence is a LOWER BOUND on the paid run's.

Exit code ``2`` when no state was loaded: a zero is not a measure. Exit
``3`` when a control fails.

Privacy: labels, unit counts and coverage figures — never a passage.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from collections import Counter
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple, cast

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.panel import _common as c  # noqa: E402

EXIT_OK = 0
EXIT_NO_STATE = 2
EXIT_CONTROL_FAILED = 3

#: The budgets of two sites, as the production call sites write them. A
#: witness pins them to the source, and the frame's budget is read from it.
JTMS_BUDGET = 10
ASPIC_BUDGET = 4

SITES: Tuple[str, ...] = ("jtms", "aspic", "af_family_frame")

OK = "ok"
FAILED = "FAILED"
#: #3917 — the line cannot be cited: the fallacy head was not recorded in the
#: phase's order, so nothing about the run was measured. Distinct from a
#: control failure, which measures a divergent replay.
UNCITABLE = "uncitable"


def _selection() -> Any:
    from argumentation_analysis.orchestration import selection as sel

    return sel


def _callables() -> Any:
    from argumentation_analysis.orchestration import invoke_callables as ic

    return ic


def _lenses() -> Tuple[Any, Any]:
    from argumentation_analysis.reporting.restitution import lens_convergence as lc
    from argumentation_analysis.reporting.restitution import native_dung as nd

    return lc, nd


def arms() -> Tuple[Tuple[str, str], ...]:
    """The switch's positions, by the name the table prints."""
    sel = _selection()
    return (
        ("off", sel.FORMAL_PRIORITY_OFF),
        ("half_seats", sel.FORMAL_PRIORITY_HALF_SEATS),
        ("every_target", sel.FORMAL_PRIORITY_EVERY_TARGET),
        ("pillars", sel.FORMAL_PRIORITY_PILLARS),
    )


# ---------------------------------------------------------------------------
# The populations, replayed through the production seam
# ---------------------------------------------------------------------------


def frame_selection(ns: Any, units: Sequence[Any], arm: str) -> Any:
    """The AF family frame's population, by ``_af_frame_pairs``'s own branches:
    every unit at or under the budget, the shared seam above it."""
    sel, ic = _selection(), _callables()
    text_length = sel.state_text_length(ns)
    if len(units) <= ic._AF_FRAME_NODE_BUDGET:
        bands, total, span, stretch = sel.coverage_figure(units, text_length)
        return replace(
            sel.SelectionResult(tuple(units), len(units), len(units), bands, total),
            span=span,
            largest_uncovered_stretch=stretch,
        )
    return sel.formal_lens_selection(ns, units, ic._AF_FRAME_NODE_BUDGET, arm)


class _PillarReplayState(SimpleNamespace):
    """A recorded state plus the production recorder's sink (#4064).

    The replay measures the PRODUCTION frame site (``_af_frame_pairs``) rather
    than a re-implementation of its branches: the budget split, the fallback
    and the record are then the ones a paid run writes, and the ``off`` frame
    it returns is the byte-identity witness against the recorded one.
    """

    def __init__(self, **state: Any) -> None:
        super().__init__(**state)
        self.coverage_record: Dict[str, Any] = {}

    def record_analysis_coverage(
        self,
        phase: str,
        k: int,
        n_total: int,
        bands_covered: int,
        bands_total: int,
        span: Any = None,
        largest_uncovered_stretch: Any = None,
        unit_ids: Any = None,
        extra_fields: Any = None,
    ) -> None:
        if phase == _callables()._AF_FRAME_COVERAGE_SITE:
            self.coverage_record = dict(extra_fields or {})
            self.coverage_record["unit_ids"] = [str(u) for u in unit_ids or []]


def _frame_under(label: str, state: Dict[str, Any], arm: str) -> Dict[str, Any]:
    """The production AF frame under one arm, and the record it wrote."""
    ns = _PillarReplayState(**state)
    ns.formal_priority_armed = arm
    sel, ic = _selection(), _callables()
    units = sel.merged_population_units(ns)
    kept = [unit_id for unit_id, _text in ic._af_frame_pairs(units, ns)]
    return {
        "label": label,
        "unit_ids": sorted(kept),
        "record": ns.coverage_record,
        "units": units,
    }


def pillar_line(label: str, state: Dict[str, Any]) -> Dict[str, Any]:
    """#4064 — central claims and their seats, in the 40-unit frame only.

    ``off`` and ``pillars`` both go through ``_af_frame_pairs``: the off row
    is also the control against the frame the cycle recorded.
    """
    sel = _selection()
    probe = _PillarReplayState(**state)
    units = sel.merged_population_units(probe)
    line: Dict[str, Any] = {"label": label, "units": len(units)}
    if not units:
        line["control"] = "no population"
        return line
    seats, missing, named = sel.central_claim_seats(probe, units)
    line["claims_named"] = named
    line["claims_without_unit"] = len(missing)
    line["missing_claims"] = missing
    line["arms"] = {}
    # Which role each seated claim plays, so the table can say whether the
    # thesis AND at least one pillar entered the frame, not only how many
    # units did. Roles and booleans only: never an id, never a passage.
    roles_by_unit = {
        unit_id: {claim["role"] for claim in claims}
        for unit_id, claims in seats.items()
    }
    for arm in (sel.FORMAL_PRIORITY_OFF, sel.FORMAL_PRIORITY_PILLARS):
        frame = _frame_under(label, state, arm)
        selected = set(frame["unit_ids"])
        seated_roles = set()
        for unit_id in set(seats) & selected:
            seated_roles |= roles_by_unit[unit_id]
        line["arms"][arm] = {
            "claims_seated": sum(
                len(claims) for unit_id, claims in seats.items() if unit_id in selected
            ),
            "units_seated": len(set(seats) & selected),
            "unit_ids": frame["unit_ids"],
            "thesis_in": "thesis" in seated_roles,
            "pillar_in": "pillar" in seated_roles,
            "thesis_and_pillar_in": "thesis" in seated_roles
            and "pillar" in seated_roles,
        }
        if arm == sel.FORMAL_PRIORITY_OFF:
            line["off_units_seated"] = line["arms"][arm]["units_seated"]
        else:
            line["record"] = frame["record"]
            line["pillars_units_seated"] = line["arms"][arm]["units_seated"]
    # How many passages the seating pushed out of the frame, and whether the
    # budget held: a seat taken is a seat lost elsewhere, and the table says
    # so instead of letting a gain read as free.
    off_ids = set(line["arms"][sel.FORMAL_PRIORITY_OFF]["unit_ids"])
    pillars_ids = set(line["arms"][sel.FORMAL_PRIORITY_PILLARS]["unit_ids"])
    line["pushed_out"] = len(off_ids - pillars_ids)
    line["added"] = len(pillars_ids - off_ids)
    line["budget_held"] = len(pillars_ids) == len(off_ids)
    recorded = recorded_ids(state, "af_family_frame")
    line["control"] = (
        OK
        if recorded is None
        or sorted(recorded) == line["arms"][sel.FORMAL_PRIORITY_OFF]["unit_ids"]
        else FAILED
    )
    return line


def render_pillar_lines(lines: Sequence[Dict[str, Any]]) -> None:
    """Counts only: no unit ids or document words in the GitHub-bound table."""
    print(
        "doc | claims | off seated units | pillars seated units | no unit | "
        "thesis+pillar in frame (off -> pillars) | passages pushed out"
    )
    played = [line for line in lines if line.get("arms")]
    for line in lines:
        if not line.get("arms"):
            print(f"{line['label']} | no population | - | - | - | - | -")
            continue
        off_arm = line["arms"]["off"]
        pillars_arm = line["arms"]["pillars"]
        both = "yes" if pillars_arm["thesis_and_pillar_in"] else "no"
        both_before = "yes" if off_arm["thesis_and_pillar_in"] else "no"
        print(
            f"{line['label']} | {line['claims_named']} | "
            f"{line['off_units_seated']} | {line['pillars_units_seated']} | "
            f"{line['claims_without_unit']} | {both_before} -> {both} | "
            f"{line['pushed_out']}"
        )
    print(
        "TOTAL | "
        f"{sum(line['claims_named'] for line in played)} | "
        f"{sum(line['off_units_seated'] for line in played)} | "
        f"{sum(line['pillars_units_seated'] for line in played)} | "
        f"{sum(line['claims_without_unit'] for line in played)} | "
        f"{sum(1 for line in played if line['arms']['off']['thesis_and_pillar_in'])}"
        f" -> "
        f"{sum(1 for line in played if line['arms']['pillars']['thesis_and_pillar_in'])} | "
        f"{sum(line['pushed_out'] for line in played)}"
    )
    over = [line["label"] for line in played if not line["budget_held"]]
    if over:
        print(f"BUDGET NOT HELD on: {', '.join(over)}")
    failed = [line["label"] for line in lines if line.get("control") == FAILED]
    if failed:
        print(f"off frame != the recorded frame on: {', '.join(failed)}")


def populations(ns: Any, units: Sequence[Any], arm: str) -> Dict[str, Any]:
    """What the three sites examine on ``units`` under ``arm``. The ASPIC+
    rule selection draws from the frame's units, as the site does.

    #4064 — ``pillars`` moves the frame alone, as ``_invoke_jtms`` and
    ``_invoke_aspic`` read it: under that arm the two seated sites draw the
    UNARMED selection, the rules from the frame the arm built. Handing the
    arm to the seam here as it stands would name seats a paid run never
    draws; the witness ties this row to the sites' own records.
    """
    sel = _selection()
    frame = frame_selection(ns, units, arm)
    frame_ids = {str(u.unit_id) for u in frame.selected}
    frame_units = [u for u in units if str(u.unit_id) in frame_ids]
    seats_arm = sel.FORMAL_PRIORITY_OFF if arm == sel.FORMAL_PRIORITY_PILLARS else arm
    return {
        "jtms": sel.formal_lens_selection(ns, units, JTMS_BUDGET, seats_arm),
        "aspic": sel.formal_lens_selection(ns, frame_units, ASPIC_BUDGET, seats_arm),
        "af_family_frame": frame,
    }


def _site_line(result: Any, targets: Set[str]) -> Dict[str, Any]:
    unit_ids = sorted(str(u.unit_id) for u in result.selected)
    return {
        "inside": len(targets & set(unit_ids)),
        "k": len(unit_ids),
        "n": result.n_total,
        "bands": f"{result.bands_covered}/{result.bands_total}",
        "stretch": result.largest_uncovered_stretch,
        "unit_ids": unit_ids,
    }


def recorded_ids(state: Dict[str, Any], site: str) -> Optional[List[str]]:
    """The unit ids the state recorded for ``site``, or ``None`` when the
    site left no record of a selection."""
    record = (state.get("analysis_coverage") or {}).get(site)
    if not isinstance(record, dict):
        return None
    unit_ids = [str(u) for u in record.get("unit_ids") or []]
    return unit_ids or None


def selection_control(
    state: Dict[str, Any], replayed: Dict[str, Any]
) -> Dict[str, str]:
    """Per site: does the UNARMED replay give back the recorded population?"""
    out: Dict[str, str] = {}
    for site in SITES:
        recorded = recorded_ids(state, site)
        if recorded is None:
            out[site] = "no record"
        elif sorted(recorded) == replayed[site]["unit_ids"]:
            out[site] = OK
        else:
            out[site] = FAILED
    return out


# ---------------------------------------------------------------------------
# The formal outputs, replayed per arm
# ---------------------------------------------------------------------------


class _ReplayState:
    """A recorded state, with the outputs a replay replaces.

    Stands where production passes its ``_state_object``: the production
    phase reads its inputs by attribute, and what it records stays here.
    """

    def __init__(self, state: Dict[str, Any], **replaced: Any) -> None:
        self.__dict__.update(state)
        self.__dict__.update(replaced)

    def record_analysis_coverage(
        self,
        site: str,
        k: int,
        n: int,
        bands_covered: int,
        bands_total: int,
        **fields: Any,
    ) -> None:
        return None

    def add_trace_entry(self, **fields: Any) -> None:
        return None


def _phase_ordered_fallacies(
    state: Dict[str, Any],
) -> Tuple[List[Dict[str, Any]], Optional[str]]:
    """The fallacies in the PHASE's own list order, or why they cannot be
    put back in it (#3917).

    ``identified_fallacies`` is a dict, so the state keeps the writer's
    insertion order — not the phase's. The JTMS head is the first six of the
    phase's list, and on the c25 panel the two orders disagree (d8: one
    withdrawal replayed instead of three). Each record now carries
    ``phase_index``, the rank it had in the phase list. A state recorded
    before that key, or one whose ranks do not cover ``0..N-1``, cannot be
    put back in the phase's order: the head read off the dict is a
    different head, so the line is uncitable — never silently divergent.
    """
    records = [
        dict(record)
        for record in (state.get("identified_fallacies") or {}).values()
        if isinstance(record, dict)
    ]
    ranks = [record.get("phase_index") for record in records]
    if any(not isinstance(rank, int) or isinstance(rank, bool) for rank in ranks):
        return [], "the state records no phase order (#3917)"
    int_ranks = [cast(int, rank) for rank in ranks]
    if sorted(int_ranks) != list(range(len(records))):
        return [], "the recorded phase ranks do not cover 0..N-1"
    ordered = [record for _rank, record in sorted(zip(int_ranks, records))]
    for fallacy in ordered:
        fallacy["explanation"] = str(fallacy.get("justification") or "")
        target = fallacy.get("target_argument_id")
        if isinstance(target, str) and target:
            fallacy["target_argument"] = target
    return ordered, None


def _jtms_context(
    state: Dict[str, Any],
) -> Tuple[Dict[str, Any], Optional[str]]:
    """The upstream outputs ``_invoke_jtms`` reads, rebuilt from the state,
    and the reason the fallacy head is uncitable when it is.

    The state keeps what its writers kept of the phase outputs, under their
    own names; the phase's keys are put back here. A fallacy's target
    travels as the id the writer resolved, its explanation as the
    justification the writer stored. Claims are left out: none carries a
    recorded source unit, so each would be a belief no withdrawal reaches.
    ``formal_control`` says whether the rebuild is the run's.
    """
    fallacies, reason = _phase_ordered_fallacies(state)
    counters = [
        {
            "counter_argument": str(record.get("counter_content") or ""),
            "target_unit_id": record.get("target_arg_id"),
            "target_text": str(record.get("original_argument") or ""),
        }
        for record in (state.get("counter_arguments") or [])
        if isinstance(record, dict)
    ]
    scores = {
        str(unit_id): {
            "note_finale": score.get("overall", 0.0),
            "scores_par_vertu": score.get("scores") or {},
        }
        for unit_id, score in (state.get("argument_quality_scores") or {}).items()
        if isinstance(score, dict)
    }
    return {
        "phase_extract_output": {"arguments": [], "claims": []},
        "phase_quality_output": {"per_argument_scores": scores},
        "phase_hierarchical_fallacy_output": {"fallacies": fallacies},
        "phase_counter_output": {"llm_counter_arguments": counters},
    }, reason


def _pairs_in(edges: Any, nodes: Set[str]) -> List[List[str]]:
    """The recorded edges whose both ends are nodes of the new frame."""
    return [
        [str(edge[0]), str(edge[1])]
        for edge in edges or []
        if isinstance(edge, (list, tuple))
        and len(edge) == 2
        and str(edge[0]) in nodes
        and str(edge[1]) in nodes
    ]


async def formal_view(
    state: Dict[str, Any], arm: str, nodes: Set[str]
) -> Tuple[Dict[str, Any], Optional[str]]:
    """The recorded state with the outputs the lever moves, replayed under
    ``arm`` on a frame whose nodes are ``nodes`` — and, for the unarmed
    order, the reason the JTMS head could not be cited when it could not
    be (#3917)."""
    from argumentation_analysis.agents.core.logic.bipolar_insight import (
        detect_support_articulation_points,
        detect_support_cycles,
    )

    _lc, nd = _lenses()
    ic = _callables()
    bipolar: List[Dict[str, Any]] = []
    for entry in state.get("bipolar_results") or []:
        if not isinstance(entry, dict):
            continue
        supports = _pairs_in(entry.get("supports"), nodes)
        bipolar.append(
            dict(
                entry,
                supports=supports,
                articulation_points=detect_support_articulation_points(supports),
                support_cycles=detect_support_cycles(supports),
            )
        )
    dung: Dict[str, Any] = {}
    for name, framework in (state.get("dung_frameworks") or {}).items():
        if isinstance(framework, dict) and nd.is_native_dung_framework(framework):
            # The recorded extensions stay: they feed the accepted and
            # undecided classes, which the lens does not read — a rejection
            # is the grounded labelling of ``arguments`` and ``attacks``.
            dung[name] = dict(
                framework,
                arguments=[
                    str(a) for a in framework.get("arguments") or [] if str(a) in nodes
                ],
                attacks=_pairs_in(framework.get("attacks"), nodes),
            )
        else:
            dung[name] = framework
    replay_state = _ReplayState(
        state, formal_priority_armed=arm, bipolar_results=bipolar
    )
    context, reason = _jtms_context(state)
    context["_state_object"] = replay_state
    result = await ic._invoke_jtms(str(state.get("raw_text") or ""), context)
    if reason is None:
        # #3917 — the recorded ranks say which fallacies the run applied; the
        # replay's head must name the same set, or the line is not this run's.
        # An empty head needs no key: both orders hold nothing, so nothing is
        # read off the wrong one.
        recorded = state.get("jtms_applied_fallacy_indexes")
        replayed = [int(index) for index in result.get("applied_fallacy_indexes") or []]
        if isinstance(recorded, list):
            if [int(index) for index in recorded] != replayed:
                reason = "the replayed head is not the recorded one (#3917)"
        elif state.get("identified_fallacies"):
            reason = "the state records no applied fallacy ranks (#3917)"
    return (
        dict(
            state,
            bipolar_results=bipolar,
            dung_frameworks=dung,
            jtms_counterfactual_withdrawals=list(
                result.get("counterfactual_withdrawals") or []
            ),
        ),
        reason,
    )


def _withdrawal_keys(entries: Any) -> List[Tuple[str, Tuple[str, ...]]]:
    return sorted(
        (
            str(entry.get("premise_unit_id") or ""),
            tuple(
                sorted(
                    str(fall.get("unit_id") or "")
                    for fall in entry.get("falls") or []
                    if isinstance(fall, dict)
                )
            ),
        )
        for entry in entries or []
        if isinstance(entry, dict)
    )


def _insight_keys(entry: Any) -> Tuple[Any, Any]:
    points = sorted(
        (
            str(point.get("node") or ""),
            tuple(sorted(str(d) for d in point.get("dependents") or [])),
        )
        for point in (entry or {}).get("articulation_points") or []
        if isinstance(point, dict)
    )
    cycles = sorted(
        tuple(sorted(str(node) for node in group))
        for group in (entry or {}).get("support_cycles") or []
    )
    return points, cycles


def _rejections(state: Dict[str, Any]) -> Dict[str, str]:
    _lc, nd = _lenses()
    return dict(nd.decode_native_dung(SimpleNamespace(**state)).rejected_by_arg)


def rebuilt_lenses() -> Tuple[str, ...]:
    """The lenses the replay REBUILDS from recorded inputs — or that no
    selection feeds: the fallacy lens reads the speaker's own detections, the
    bipolar insight and the native Dung labelling are recomputed above, and
    the DeLP program is translated from the run's own unit inventory
    (``_invoke_delp`` reads the shared extract helper, ``_extract_arguments_
    from_context``), never from the AF family frame the lever moves.

    The control proved the last point rather than assuming it: restricting
    DeLP to the replayed frame moved the resolver's count on three documents,
    so some recorded DeLP passages lie outside the recorded frame — a program
    drawn from it could not name them.

    Every other lens of the production order IS drawn from the frame in a
    paid run (the ASPIC+ rule selection) and is HELD by the replay: its
    signals outside the replayed frame would name a passage the arm cannot
    reach. The order is read, never copied, and the two halves must partition
    it: a lens added to production and forgotten here would be neither
    rebuilt nor held, and would silently count on the recorded frame.
    """
    lc, _nd = _lenses()
    return (
        lc.LENS_BIPOLAR,
        lc.LENS_JTMS,
        lc.LENS_DELP,
        lc.LENS_DUNG,
        lc.LENS_FALLACY,
    )


def held_lenses() -> Tuple[str, ...]:
    """The lenses of the production order the replay neither rebuilds nor
    feeds — held to the replayed frame."""
    lc, _nd = _lenses()
    rebuilt = set(rebuilt_lenses())
    return tuple(lens for lens in lc.LENS_ORDER if lens not in rebuilt)


def restrict_to_frame(
    signals: Dict[str, List[Any]], frame: Set[str]
) -> Dict[str, List[Any]]:
    """A signal set the resolver can read as the replayed frame allows.

    A rebuilt lens may name a unit outside the frame — the fallacy lens reads
    the whole population, JTMS picks its own seats — and keeps it. A held
    lens names only units of the frame: in a paid run it never saw the
    others.
    """
    held = set(held_lenses())
    out: Dict[str, List[Any]] = {}
    for unit, found in signals.items():
        kept = found if unit in frame else [s for s in found if s.lens not in held]
        if kept:
            out[unit] = kept
    return out


def convergence_figure(
    state: Dict[str, Any],
    routes: Any,
    frame: Optional[Set[str]] = None,
    signals: Optional[Dict[str, List[Any]]] = None,
) -> Dict[str, Any]:
    """What the production resolver sees on ``state`` — its signals read off
    the state, or handed in by the caller, and restricted to ``frame`` when
    one is given (the two arms' frames differ)."""
    lc, _nd = _lenses()
    read = lc.lens_signals(state) if signals is None else signals
    if frame is not None:
        read = restrict_to_frame(read, frame)
    lenses_per_unit = {
        unit: len({signal.lens for signal in found}) for unit, found in read.items()
    }
    return {
        "convergences": len(lc.resolve_convergences(state, routes, signals=read)),
        "max_lenses": max(lenses_per_unit.values(), default=0),
        "units_2": sum(1 for count in lenses_per_unit.values() if count >= 2),
        "units_3": sum(1 for count in lenses_per_unit.values() if count >= 3),
        "lens_units": {
            lens: sum(
                1 for found in read.values() if any(s.lens == lens for s in found)
            )
            for lens in lc.LENS_ORDER
        },
    }


def formal_control(
    state: Dict[str, Any], view: Dict[str, Any], jtms_reason: Optional[str] = None
) -> Dict[str, str]:
    """Does the UNARMED replay give back each recorded lens output?

    ``jtms_reason`` names why the fallacy head could not be put back in the
    phase's order (#3917): the JTMS line is then uncitable — neither ``ok``
    nor ``FAILED``, because nothing about the run was measured.
    """
    return {
        "jtms": (
            f"{UNCITABLE}: {jtms_reason}"
            if jtms_reason
            else (
                OK
                if _withdrawal_keys(view.get("jtms_counterfactual_withdrawals"))
                == _withdrawal_keys(state.get("jtms_counterfactual_withdrawals"))
                else FAILED
            )
        ),
        "bipolar": (
            OK
            if [_insight_keys(e) for e in view.get("bipolar_results") or []]
            == [_insight_keys(e) for e in state.get("bipolar_results") or []]
            else FAILED
        ),
        "dung": OK if _rejections(view) == _rejections(state) else FAILED,
    }


# ---------------------------------------------------------------------------
# One document
# ---------------------------------------------------------------------------


async def replay_document(
    label: str,
    state: Dict[str, Any],
    formal: bool = False,
    routes: Any = None,
) -> Dict[str, Any]:
    """One document's line: the populations under each arm, their control,
    and with ``formal`` the convergence under each arm and its control."""
    sel = _selection()
    ns = SimpleNamespace(**state)
    units = sel.merged_population_units(ns)
    targets = set(sel.speaker_target_unit_ids(ns, units))
    line: Dict[str, Any] = {
        "label": label,
        "units": len(units),
        "targets": len(targets),
        "arms": {},
    }
    if not units:
        line["control"] = {site: "no population" for site in SITES}
        return line
    nodes_by_arm: Dict[str, Set[str]] = {}
    unarmed: Optional[Dict[str, Dict[str, Any]]] = None
    for name, arm in arms():
        sites = populations(ns, units, arm)
        nodes_by_arm[name] = {str(u.unit_id) for u in sites["af_family_frame"].selected}
        line["arms"][name] = {
            site: _site_line(result, targets) for site, result in sites.items()
        }
        if name == "off":
            unarmed = line["arms"][name]
    assert unarmed is not None
    line["control"] = selection_control(state, unarmed)
    if not formal:
        return line
    lc, _nd = _lenses()
    line["formal"] = {}
    unarmed_view: Optional[Dict[str, Any]] = None
    jtms_reason: Optional[str] = None
    for name, arm in arms():
        view, reason = await formal_view(state, arm, nodes_by_arm[name])
        figure = convergence_figure(
            view, routes, nodes_by_arm[name], lc.lens_signals(view)
        )
        line["formal"][name] = figure
        if name == "off":
            unarmed_view = view
            jtms_reason = reason
    assert unarmed_view is not None
    line["formal_control"] = formal_control(state, unarmed_view, jtms_reason)
    same = line["formal"]["off"] == convergence_figure(state, routes)
    # #3917 — an uncitable JTMS head leaves the replayed view without that
    # lens's signal, so the resolver's self-control cannot hold. That is the
    # refusal, not a divergence: it is named, never reported as FAILED.
    line["formal_control"]["resolver"] = (
        f"{UNCITABLE}: the JTMS signal is not replayed (#3917)"
        if jtms_reason
        else (OK if same else FAILED)
    )
    line["formal_control"]["handed"] = (
        OK
        if convergence_figure(state, routes, signals=lc.lens_signals(state))
        == convergence_figure(state, routes)
        else FAILED
    )
    line["formal_control"]["minimum"] = str(lc.MIN_NAMED_LENSES)
    return line


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------


def _pct(value: Any) -> str:
    return "-" if value is None else f"{round(float(value) * 100)}%"


def _site_cell(site: Dict[str, Any]) -> str:
    return (
        f"{site['inside']}/{site['k']} bands={site['bands']} "
        f"stretch={_pct(site['stretch'])}"
    )


def _controls(controls: Dict[str, str]) -> str:
    return " ".join(f"{site}={verdict}" for site, verdict in controls.items())


def _figure_cell(figure: Dict[str, Any]) -> str:
    lenses = " ".join(f"{lens}={count}" for lens, count in figure["lens_units"].items())
    return (
        f"convergences={figure['convergences']} max-lenses={figure['max_lenses']} "
        f"units>=2={figure['units_2']} units>=3={figure['units_3']} | {lenses}"
    )


def totals(lines: Sequence[Dict[str, Any]], formal: bool) -> Dict[str, Any]:
    """Per site and arm, the targets inside the population over the panel's
    targets, and the JTMS selection's largest stretch; with ``formal``, the
    convergence per arm."""
    out: Dict[str, Any] = {"documents": len(lines), "targets": 0, "sites": {}}
    played = [line for line in lines if line["arms"]]
    for line in played:
        out["targets"] += line["targets"]
    for site in SITES:
        out["sites"][site] = {
            name: {
                "inside": sum(line["arms"][name][site]["inside"] for line in played),
                "k": sum(line["arms"][name][site]["k"] for line in played),
                "stretch_max": max(
                    (line["arms"][name][site]["stretch"] or 0.0 for line in played),
                    default=None,
                ),
            }
            for name, _arm in arms()
        }
    if formal and any("formal" in line for line in lines):
        out["formal"] = {
            name: {
                "documents": sum(
                    1 for line in played if name in line.get("formal", {})
                ),
                "with_convergence": sum(
                    1
                    for line in played
                    if line.get("formal", {}).get(name, {}).get("convergences")
                ),
                "convergences": sum(
                    line.get("formal", {}).get(name, {}).get("convergences", 0)
                    for line in played
                ),
                "documents_by_max_lenses": dict(
                    sorted(
                        Counter(
                            line["formal"][name]["max_lenses"] for line in played
                        ).items()
                    )
                ),
            }
            for name, _arm in arms()
        }
    return out


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__.split("\n\n", 1)[0],
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--states-dir", type=Path, required=True)
    parser.add_argument(
        "--panel-file",
        type=Path,
        default=None,
        help="the panel's ids, one per line: a label is then the panel position (d<N>)",
    )
    parser.add_argument(
        "--formal",
        action="store_true",
        default=False,
        help="also replay the formal outputs per arm and count the convergences",
    )
    parser.add_argument(
        "--pillars",
        action="store_true",
        default=False,
        help="only the #4064 central-claim seat census in the AF frame",
    )
    parser.add_argument("--ledger", type=Path, default=None)
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args(argv)
    invoked = list(sys.argv[1:] if argv is None else argv)

    try:
        panel, panel_path = c.resolve_panel(args.states_dir, args.panel_file)
    except ValueError as exc:
        print(f"panel file refused: {exc}")
        return EXIT_NO_STATE
    docs = panel or c.docs_in(args.states_dir)
    labels = c.doc_labels(docs, panel)
    routes = None
    if args.formal:
        lc, _nd = _lenses()
        routes = lc.credit_routes(lc.load_credit_ledger(args.ledger))

    lines: List[Dict[str, Any]] = []
    for doc in docs:
        if not c.state_path(args.states_dir, doc).exists():
            print(f"{labels[doc]}: no recorded state — skipped")
            continue
        state = c.load_state(args.states_dir, doc)
        if args.pillars:
            lines.append(pillar_line(labels[doc], state))
        else:
            lines.append(
                asyncio.run(replay_document(labels[doc], state, args.formal, routes))
            )

    print(
        c.render_provenance(
            Path(__file__),
            invoked,
            directories=[args.states_dir],
            loaded=len(lines),
        )
    )
    print(c.labels_note(panel_path))
    if args.pillars:
        render_pillar_lines(lines)
        if not lines:
            print("no state loaded: a zero is not a measure")
            return EXIT_NO_STATE
        failed = [line["label"] for line in lines if line["control"] == FAILED]
        if failed:
            print(f"CONTROL FAILED on {len(failed)} document(s): {failed}")
            return EXIT_CONTROL_FAILED
        if args.out is not None:
            c.ensure_gitignored(args.out)
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text(
                json.dumps({"documents": lines}, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            print(f"written: {args.out}")
        return EXIT_OK
    for line in lines:
        print(
            f"{line['label']} units={line['units']} targets={line['targets']}"
            f" | control: {_controls(line['control'])}"
        )
        if not line["arms"]:
            continue
        for site in SITES:
            cells = " | ".join(
                f"{name} {_site_cell(line['arms'][name][site])}"
                for name, _arm in arms()
            )
            print(f"    {site}: {cells}")
        if "formal" in line:
            for name, _arm in arms():
                print(f"    convergence {name}: {_figure_cell(line['formal'][name])}")
            print(f"    formal control: {_controls(line['formal_control'])}")
    total = totals(lines, args.formal)
    # #3917 — a state recorded before the phase order was kept cannot have
    # its JTMS head replayed; the panel says how many, by name, so the
    # figure above is never read as the whole panel's.
    uncitable = [
        (line["label"], line["formal_control"]["jtms"])
        for line in lines
        if str(line.get("formal_control", {}).get("jtms", "")).startswith(UNCITABLE)
    ]
    if uncitable:
        print(
            f"JTMS head uncitable on {len(uncitable)}/{len(lines)} document(s) "
            "— that lens is not cited there: "
            + "; ".join(f"{label} ({verdict})" for label, verdict in uncitable)
        )
    for site in SITES:
        cells = " | ".join(
            f"{name} {figure['inside']}/{total['targets']} "
            f"(k={figure['k']}, stretch max {_pct(figure['stretch_max'])})"
            for name, figure in total["sites"][site].items()
        )
        print(f"TOTAL {site}: {cells}")
    for name, figure in total.get("formal", {}).items():
        print(
            f"TOTAL convergence {name}: documents with one="
            f"{figure['with_convergence']}/{figure['documents']} "
            f"convergent passages={figure['convergences']} "
            f"documents by largest lens count on one unit="
            f"{figure['documents_by_max_lenses']}"
        )

    if args.out is not None:
        c.ensure_gitignored(args.out)
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(
            json.dumps(
                {"documents": lines, "totals": total}, ensure_ascii=False, indent=2
            ),
            encoding="utf-8",
        )
        print(f"written: {args.out}")

    if not lines:
        print("no state loaded: a zero is not a measure")
        return EXIT_NO_STATE
    failed = [
        line["label"]
        for line in lines
        if FAILED in line["control"].values()
        or FAILED in line.get("formal_control", {}).values()
    ]
    if failed:
        print(
            f"CONTROL FAILED on {len(failed)} document(s): {failed} — what these "
            "lines measure is the replay, not the run"
        )
        return EXIT_CONTROL_FAILED
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
