"""Paired JTMS selection replay with no model calls.

From the trusted checkout, pass the private states directory:
    python -I -c "import sys,runpy; sys.path[:0]=['.','src']; runpy.run_module('scripts.panel.jtms_support_seats_replay',run_name='__main__')" STATES_DIR

Both columns use the same reconstructed fallacy order and current JTMS code;
the old column substitutes the ten-seat baseline for support-first seating.
Stored dict order is used when phase ranks cannot reconstruct the original order,
so neither column purports to reproduce the original run. Labels are sorted-file
indices, not panel IDs. The deliberately emitted results contain counts only.
"""

from __future__ import annotations

import asyncio
import copy
import json
from pathlib import Path
import sys
import time
from typing import Any, Dict, List, Optional, Set, Tuple

from argumentation_analysis.orchestration import invoke_callables as ic
from argumentation_analysis.services.jtms.jtms_core import JTMS
from scripts.panel import formal_lens_priority_replay as replay


def support_counts(
    units: Set[str], pairs: Set[Tuple[str, str]], old: Set[str], new: Set[str]
) -> Dict[str, int]:
    eligible = {(a, b) for a, b in pairs if a != b and a in units and b in units}
    before = {(a, b) for a, b in eligible if a in old and b in old}
    after = {(a, b) for a, b in eligible if a in new and b in new}
    return {
        "eligible": len(eligible),
        "old_kept": len(before),
        "new_kept": len(after),
        "gained": len(after - before),
        "lost": len(before - after),
        "old_units_out": len(old - new),
    }


def reconstructed_context(state: Dict[str, Any]) -> Tuple[Dict[str, Any], str]:
    """Use recorded phase order when complete; otherwise preserve stored order."""
    context, reason = replay._jtms_context(state)
    if reason is None:
        return context, "recorded phase ranks"
    records = state.get("identified_fallacies") or {}
    if not isinstance(records, dict):
        raise ValueError("invalid fallacy records")
    fallacies = []
    for value in records.values():
        if isinstance(value, dict):
            record = dict(value)
            record["explanation"] = str(record.get("justification") or "")
            target = record.get("target_argument_id")
            if isinstance(target, str) and target:
                record["target_argument"] = target
            fallacies.append(record)
    context["phase_hierarchical_fallacy_output"] = {"fallacies": fallacies}
    return context, "stored order; original phase order unavailable"


def transition_counts(
    events: List[Tuple[str, Dict[str, Tuple[Any, Any]]]],
    argument_ids: Set[str],
) -> Dict[str, int]:
    """Count True-to-not-True drops at each flagged-passage retraction."""
    return {
        "retractions": len(events),
        "trigger_drops": sum(
            changes.get(trigger, (None, None))[0] is True
            and changes.get(trigger, (None, None))[1] is not True
            for trigger, changes in events
        ),
        "other_belief_drops": sum(
            sum(
                name != trigger and old is True and new is not True
                for name, (old, new) in changes.items()
            )
            for trigger, changes in events
        ),
        "other_argument_drops": sum(
            sum(
                name != trigger
                and name.split(":", 1)[0] in argument_ids
                and old is True
                and new is not True
                for name, (old, new) in changes.items()
            )
            for trigger, changes in events
        ),
    }


async def replay_one(state: Dict[str, Any]) -> Dict[str, Any]:
    units = replay._selection().merged_population_units(replay._ReplayState(state))
    if not units:
        return {"status": "no population"}
    context, order = reconstructed_context(state)
    original_formal = getattr(ic, "formal_lens_selection")
    original_budgeted = getattr(ic, "budgeted_selection")
    original_support = getattr(ic, "jtms_support_selection")
    original_validity = JTMS.set_belief_validity
    selected: Set[str] = set()
    events: List[Tuple[str, Dict[str, Tuple[Any, Any]]]] = []
    old_arm = False

    def baseline(fn: Any, *args: Any, **kwargs: Any) -> Any:
        nonlocal selected
        args_list = list(args)
        if old_arm:
            args_list[2] = 10
        result = fn(*args_list, **kwargs)
        selected = {unit.unit_id for unit in result.selected}
        return result

    def formal(*args: Any, **kwargs: Any) -> Any:
        return baseline(original_formal, *args, **kwargs)

    def budgeted(*args: Any, **kwargs: Any) -> Any:
        return baseline(original_budgeted, *args, **kwargs)

    def support(*args: Any, **kwargs: Any) -> Any:
        nonlocal selected
        if old_arm:
            return kwargs["baseline"], {}
        result, stats = original_support(*args, **kwargs)
        selected = {unit.unit_id for unit in result.selected}
        return result, stats

    def validity(instance: Any, name: str, value: Optional[bool]) -> Any:
        capture = (
            bool(getattr(instance, "_tracing_enabled", False))
            and value is False
            and name.split(":", 1)[0] in selected
        )
        before = (
            {key: belief.valid for key, belief in instance.beliefs.items()}
            if capture
            else {}
        )
        result = original_validity(instance, name, value)
        if capture:
            changes = {
                key: (before[key], belief.valid)
                for key, belief in instance.beliefs.items()
                if key in before and before[key] is not belief.valid
            }
            events.append((name, changes))
        return result

    setattr(ic, "formal_lens_selection", formal)
    setattr(ic, "budgeted_selection", budgeted)
    setattr(ic, "jtms_support_selection", support)
    setattr(JTMS, "set_belief_validity", validity)
    runs = []
    try:
        for old_arm in (True, False):
            selected.clear()
            events.clear()
            run_context = copy.deepcopy(context)
            run_context["_state_object"] = replay._ReplayState(copy.deepcopy(state))
            start = time.perf_counter()
            await ic._invoke_jtms(str(state.get("raw_text") or ""), run_context)
            seconds = time.perf_counter() - start
            runs.append((set(selected), transition_counts(events, selected), seconds))
    finally:
        setattr(ic, "formal_lens_selection", original_formal)
        setattr(ic, "budgeted_selection", original_budgeted)
        setattr(ic, "jtms_support_selection", original_support)
        setattr(JTMS, "set_belief_validity", original_validity)
    old_ids, old_drops, old_seconds = runs[0]
    new_ids, new_drops, new_seconds = runs[1]
    pairs = {
        (str(pair[0]), str(pair[1]))
        for entry in state.get("bipolar_results") or []
        if isinstance(entry, dict)
        for pair in entry.get("supports") or []
        if isinstance(pair, (list, tuple)) and len(pair) == 2
    }
    return {
        "status": "paired",
        "fallacy_order_both": order,
        "population": len(units),
        "old_seats": len(old_ids),
        "new_seats": len(new_ids),
        "supports": support_counts({u.unit_id for u in units}, pairs, old_ids, new_ids),
        "old_drops": old_drops,
        "new_drops": new_drops,
        "old_seconds": round(old_seconds, 6),
        "new_seconds": round(new_seconds, 6),
    }


async def main(root: Path) -> int:
    paths = sorted(root.glob("*.json"))
    if not paths:
        print(json.dumps({"error": "no state files"}))
        return 2
    for index, path in enumerate(paths):
        state = json.loads(path.read_text(encoding="utf-8-sig"))
        result = await replay_one(state)
        print(
            json.dumps({"case": f"s{index}", **result}, ensure_ascii=True), flush=True
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main(Path(sys.argv[1]))))
