"""Compare JTMS seating against recorded states without model calls.

Run from the checkout with isolated Python, passing a local states directory:
    python -I -c "import sys,runpy; sys.path[:0]=['.','src']; runpy.run_module('scripts.panel.jtms_support_seats_replay',run_name='__main__')" STATES_DIR

The historical *function* comes from the fixed recorded revision below; its
imports and helpers remain those of the current checkout. Therefore matching
controls are necessary, not proof that the full historical environment was
recreated. No source text, belief names, unit identifiers or file names are
printed. The label is the index in sorted input-file order, not a panel ID.
"""

from __future__ import annotations

import ast
import asyncio
import json
from pathlib import Path
import subprocess
import sys
import time
from typing import Any, Dict, List, Optional, Set, Tuple

from argumentation_analysis.orchestration import invoke_callables as ic
from argumentation_analysis.services.jtms.jtms_core import JTMS
from scripts.panel import formal_lens_priority_replay as replay

HISTORICAL_REVISION = "367d26cbf"
HISTORICAL_PATH = "argumentation_analysis/orchestration/invoke_callables.py"


def historical_function() -> Tuple[Dict[str, Any], Any]:
    """Load only the historical function; all dependencies remain current."""
    source = subprocess.check_output(
        ["git", "show", f"{HISTORICAL_REVISION}:{HISTORICAL_PATH}"],
        encoding="utf-8",
    )
    tree = ast.parse(source)
    function = next(
        node
        for node in tree.body
        if isinstance(node, ast.AsyncFunctionDef) and node.name == "_invoke_jtms"
    )
    module = ast.fix_missing_locations(ast.Module(body=[function], type_ignores=[]))
    namespace = dict(vars(ic))
    exec(compile(module, "<historical-jtms>", "exec"), namespace)
    return namespace, namespace["_invoke_jtms"]


def canonical_chain(entries: Any) -> List[Tuple[str, Tuple[str, ...]]]:
    """Keep trigger and cascades, but exclude prose and causal annotations."""
    return [
        (str(entry.get("trigger") or ""), tuple(sorted(entry.get("cascaded") or [])))
        for entry in entries or []
        if isinstance(entry, dict)
    ]


def belief_control(recorded: Any, reconstructed: Any) -> Dict[str, Any]:
    """Compare reconstructed beliefs by name; other phases may have added entries."""
    if not isinstance(recorded, dict) or not isinstance(reconstructed, dict):
        return {"status": "uncitable", "reason": "belief records missing"}
    by_name: Dict[str, Any] = {}
    for value in recorded.values():
        if (
            not isinstance(value, dict)
            or not isinstance(value.get("name"), str)
            or "valid" not in value
            or (value["valid"] is not None and type(value["valid"]) is not bool)
        ):
            return {"status": "uncitable", "reason": "invalid recorded belief"}
        name = value["name"]
        if name in by_name:
            return {"status": "uncitable", "reason": "duplicate belief name"}
        by_name[name] = value.get("valid")
    if any(
        not isinstance(value, dict)
        or "valid" not in value
        or (value["valid"] is not None and type(value["valid"]) is not bool)
        for value in reconstructed.values()
    ):
        return {"status": "uncitable", "reason": "invalid reconstructed belief"}
    observed = {name: value["valid"] for name, value in reconstructed.items()}
    missing = set(observed) - set(by_name)
    changed = sum(
        observed[name] != by_name[name] for name in set(observed) & set(by_name)
    )
    return {
        "status": "ok" if not missing and not changed else "FAILED",
        "missing": len(missing),
        "changed": changed,
        "other_recorded": len(set(by_name) - set(observed)),
    }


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


def transition_counts(
    events: List[Tuple[str, Dict[str, Tuple[Any, Any]]]],
) -> Dict[str, int]:
    """Count each change at each direct false assignment, including non-drops."""
    return {
        "assignments": len(events),
        "transitions": sum(len(changes) for _, changes in events),
        "other_belief_transitions": sum(
            sum(name != trigger for name in changes) for trigger, changes in events
        ),
    }


async def replay_one(
    state: Dict[str, Any], namespace: Dict[str, Any], old_invoke: Any
) -> Dict[str, Any]:
    units = replay._selection().merged_population_units(replay._ReplayState(state))
    if not units:
        return {"status": "no population"}
    selected: List[Set[str]] = []
    events: List[Tuple[str, Dict[str, Tuple[Any, Any]]]] = []
    old_select = namespace["formal_lens_selection"]
    new_select = getattr(ic, "formal_lens_selection")
    support_select = getattr(ic, "jtms_support_selection")
    old_set_validity = JTMS.set_belief_validity

    def capture_old(*args: Any, **kwargs: Any) -> Any:
        result = old_select(*args, **kwargs)
        selected.append({unit.unit_id for unit in result.selected})
        return result

    def capture_new(*args: Any, **kwargs: Any) -> Any:
        result = new_select(*args, **kwargs)
        selected.append({unit.unit_id for unit in result.selected})
        return result

    def capture_support(*args: Any, **kwargs: Any) -> Any:
        result, stats = support_select(*args, **kwargs)
        selected.append({unit.unit_id for unit in result.selected})
        return result, stats

    def capture_validity(instance: Any, name: str, validity: Optional[bool]) -> Any:
        capture = (
            bool(getattr(instance, "_tracing_enabled", False)) and validity is False
        )
        before = (
            {key: belief.valid for key, belief in instance.beliefs.items()}
            if capture
            else {}
        )
        result = old_set_validity(instance, name, validity)
        if capture:
            changes = {
                key: (before[key], belief.valid)
                for key, belief in instance.beliefs.items()
                if key in before and before[key] is not belief.valid
            }
            events.append((name, changes))
        return result

    namespace["formal_lens_selection"] = capture_old
    setattr(ic, "formal_lens_selection", capture_new)
    setattr(ic, "jtms_support_selection", capture_support)
    setattr(JTMS, "set_belief_validity", capture_validity)
    try:
        context, reason = replay._jtms_context(state)
        context["_state_object"] = replay._ReplayState(state)
        before = await old_invoke(str(state.get("raw_text") or ""), context)
        old_events = list(events)
        events.clear()
        context, _ = replay._jtms_context(state)
        context["_state_object"] = replay._ReplayState(state)
        start = time.perf_counter()
        after = await ic._invoke_jtms(str(state.get("raw_text") or ""), context)
        seconds = time.perf_counter() - start
        new_events = list(events)
    finally:
        namespace["formal_lens_selection"] = old_select
        setattr(ic, "formal_lens_selection", new_select)
        setattr(ic, "jtms_support_selection", support_select)
        setattr(JTMS, "set_belief_validity", old_set_validity)
    if len(selected) != 2:
        return {"status": "uncitable", "reason": "selection capture failed"}
    old_ids, new_ids = selected
    recorded_ids = replay.recorded_ids(state, "jtms")
    selection_ok = (
        recorded_ids is not None
        and len(recorded_ids) == len(old_ids)
        and set(recorded_ids) == old_ids
    )
    recorded_head = state.get("jtms_applied_fallacy_indexes")
    head_ok = reason is None and (
        recorded_head == before.get("applied_fallacy_indexes")
        or (
            not state.get("identified_fallacies")
            and not before.get("applied_fallacy_indexes")
        )
    )
    recorded_chain = state.get("jtms_retraction_chain")
    recorded_withdrawals = state.get("jtms_counterfactual_withdrawals")
    chain_ok = isinstance(recorded_chain, list) and canonical_chain(
        recorded_chain
    ) == canonical_chain(before.get("retraction_chain"))
    withdrawals_ok = isinstance(recorded_withdrawals, list) and replay._withdrawal_keys(
        recorded_withdrawals
    ) == replay._withdrawal_keys(before.get("counterfactual_withdrawals"))
    beliefs = belief_control(state.get("jtms_beliefs"), before.get("beliefs"))
    pairs = {
        (str(pair[0]), str(pair[1]))
        for entry in state.get("bipolar_results") or []
        if isinstance(entry, dict)
        for pair in entry.get("supports") or []
        if isinstance(pair, (list, tuple)) and len(pair) == 2
    }
    controls = {
        "selection": selection_ok,
        "head": head_ok,
        "chain": chain_ok,
        "withdrawals": withdrawals_ok,
        "beliefs": beliefs,
    }
    citable = (
        selection_ok
        and head_ok
        and chain_ok
        and withdrawals_ok
        and beliefs["status"] == "ok"
    )
    return {
        "status": "controlled" if citable else "uncitable",
        "population": len(units),
        "old_seats": len(old_ids),
        "new_seats": len(new_ids),
        "supports": support_counts({u.unit_id for u in units}, pairs, old_ids, new_ids),
        "controls": controls,
        "old_transitions": transition_counts(old_events) if citable else None,
        "new_transitions": transition_counts(new_events) if citable else None,
        "chain_changed": (
            canonical_chain(before.get("retraction_chain"))
            != canonical_chain(after.get("retraction_chain"))
            if citable
            else None
        ),
        "current_seconds": round(seconds, 6),
    }


async def main(root: Path) -> int:
    namespace, old_invoke = historical_function()
    paths = sorted(root.glob("*.json"))
    if not paths:
        print(json.dumps({"error": "no state files"}))
        return 2
    for index, path in enumerate(paths):
        state = json.loads(path.read_text(encoding="utf-8-sig"))
        result = await replay_one(state, namespace, old_invoke)
        print(
            json.dumps({"case": f"s{index}", **result}, ensure_ascii=True), flush=True
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main(Path(sys.argv[1]))))
