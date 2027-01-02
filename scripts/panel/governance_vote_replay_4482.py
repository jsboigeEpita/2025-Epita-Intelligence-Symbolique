"""The governance vote on recorded states, replayed through the production phase (#4482).

#4482 takes the model call out of the governance phase, with the fields only
it writes. The vote must not move. This instrument reads each recorded state,
runs the governance phase of the checkout under measure on it — the state's
own quality scores, its own population — writes the decision the way the
pipeline writes it, and compares the figures of the vote with the ones the
state recorded: the winner, the support of each option, the methods behind
that support, the number of methods that decided, the tier that decided, the
distinct winners and the consensus protocols' own verdicts.

No model call. The instrument hands the phase no client and counts how many
times the phase asked for one: once per state where the call is still in the
code, never where it left.

A control runs beside each state: the same state with the scores of two
options exchanged. If the control moves no figure on any state, the instrument
cannot see a move and exits 1.

Usage (repo root):

    python scripts/panel/governance_vote_replay_4482.py --states-dir DIR \
        [--checkout DIR] [--panel-file FILE]

Exit codes: ``0`` every state replays the vote it recorded, ``1`` a figure
moved or a blind control, ``2`` nothing to read.

Privacy: counts, labels and code tokens only — never a passage, never a
document name.
"""

from __future__ import annotations

import argparse
import asyncio
import copy
import sys
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.panel import _common as c  # noqa: E402

State = Dict[str, Any]
Decision = Optional[Dict[str, Any]]

#: The figures of the vote a decision records. #4482 asks that the vote does
#: not move — « same winner, same support and same divergence ». Each one is
#: read off the record as the writer stored it, never recomputed here.
FIGURES: Tuple[str, ...] = (
    "winner",
    "support_by_option",
    "methods_by_option",
    "n_methods_decided",
    "winner_basis",
    "winners",
    "consensus_protocols",
)


def _filled(value: Any) -> Any:
    """``None`` for an absent figure, so an absent one equals an empty one."""
    return None if value is None or value == [] or value == {} else value


def moved_figures(
    left: Optional[Mapping[str, Any]], right: Optional[Mapping[str, Any]]
) -> List[str]:
    """The names of the figures that differ between two decisions.

    A decision that is ``None`` (the writer wrote none) compares unequal to
    any decision: no vote recorded is a figure of its own.
    """
    if left is None or right is None:
        return [] if left is None and right is None else ["decision"]
    return [
        name for name in FIGURES if _filled(left.get(name)) != _filled(right.get(name))
    ]


def recorded_vote(record: Mapping[str, Any]) -> Decision:
    """The last decision of the record that carries a vote, if any."""
    decisions = record.get("governance_decisions")
    for decision in reversed(decisions if isinstance(decisions, list) else []):
        if (
            isinstance(decision, dict)
            and decision.get("winner_provenance") == "vote_aggregate"
        ):
            return dict(decision)
    return None


def hydrate(record: Mapping[str, Any], state_class: Any) -> Any:
    """The recorded state as the object the pipeline wrote it from.

    A deep copy: the phase records its coverage on the state and the writer
    appends its decision there.
    """
    raw = record.get("raw_text")
    obj = state_class(raw if isinstance(raw, str) else "")
    obj.__dict__.update(copy.deepcopy(dict(record)))
    return obj


def per_argument_scores(record: Mapping[str, Any]) -> Dict[str, Any]:
    """The quality phase's scores, in the shape the governance phase reads.

    The vote reads ONE input — the quality scores of the evaluated arguments.
    The state stores them under each argument as ``scores``; the phase reads
    them under ``scores_par_vertu``.
    """
    per_argument: Dict[str, Any] = {}
    qualities = record.get("argument_quality_scores")
    for arg_id, entry in qualities.items() if isinstance(qualities, dict) else []:
        if isinstance(entry, dict) and isinstance(entry.get("scores"), dict):
            per_argument[str(arg_id)] = {"scores_par_vertu": entry["scores"]}
    return per_argument


def context_of(
    record: Mapping[str, Any], state: Any, per_argument: Mapping[str, Any]
) -> Dict[str, Any]:
    """What the pipeline hands the governance phase, rebuilt from the record.

    The conflict positions read the state's own population through the state
    object; the extract's arguments stand in for a state that carries none.
    """
    arguments: List[Dict[str, Any]] = []
    identified = record.get("identified_arguments")
    for arg_id, value in identified.items() if isinstance(identified, dict) else []:
        text = value.get("text") if isinstance(value, dict) else value
        arguments.append({"id": str(arg_id), "text": text})
    return {
        "phase_extract_output": {"arguments": arguments, "claims": []},
        "phase_quality_output": {"per_argument_scores": dict(per_argument)},
        "_state_object": state,
    }


def two_options_swapped(per_argument: Mapping[str, Any]) -> Dict[str, Any]:
    """The control's input: the scores of two options exchanged."""
    out = copy.deepcopy(dict(per_argument))
    keys = sorted(out)
    if len(keys) >= 2:
        out[keys[0]], out[keys[1]] = out[keys[1]], out[keys[0]]
    return out


def replay(
    record: Mapping[str, Any],
    phase: Any,
    writer: Any,
    state_class: Any,
    per_argument: Optional[Mapping[str, Any]] = None,
) -> Tuple[Decision, Dict[str, Any]]:
    """Run the governance phase and its writer on one recorded state.

    Returns the decision the writer appended (``None`` when it wrote none)
    and the phase's result. The record is read, never written.
    """
    state = hydrate(record, state_class)
    scores = per_argument_scores(record) if per_argument is None else per_argument
    context = context_of(record, state, scores)
    written = len(state.governance_decisions)
    result = asyncio.run(phase(state.raw_text or "", context))
    writer(result, state, {})
    decisions = state.governance_decisions
    appended = decisions[-1] if len(decisions) > written else None
    decision = dict(appended) if isinstance(appended, dict) else None
    return decision, result if isinstance(result, dict) else {}


def load_phase(checkout: Path) -> Tuple[Any, Any, Any, Any]:
    """The module, the governance phase, its writer and the state class.

    All four come from ``checkout``: the code under measure is the code that
    runs, not the code this instrument was written in.
    """
    root = str(checkout.resolve())
    if root not in sys.path:
        sys.path.insert(0, root)
    from argumentation_analysis.core.shared_state import UnifiedAnalysisState
    from argumentation_analysis.orchestration import invoke_callables, state_writers

    return (
        invoke_callables,
        invoke_callables._invoke_governance,
        state_writers._write_governance_to_state,
        UnifiedAnalysisState,
    )


class _NoModel:
    """Hands the phase no client, and counts the times it asked for one."""

    def __init__(self, invoke: Any) -> None:
        self._invoke = invoke
        self.asks = 0
        self._saved_getter = getattr(invoke, "_get_openai_client", None)
        self._saved_completion = getattr(invoke, "_guarded_chat_completion", None)

    def __enter__(self) -> "_NoModel":
        instrument = self

        def no_client() -> Tuple[None, str]:
            instrument.asks += 1
            return None, ""

        def refuse(*_args: Any, **_kwargs: Any) -> Any:
            raise RuntimeError("the replay makes no model call")

        self._invoke._get_openai_client = no_client
        self._invoke._guarded_chat_completion = refuse
        return self

    def __exit__(self, *_exc: Any) -> None:
        if self._saved_getter is not None:
            self._invoke._get_openai_client = self._saved_getter
        if self._saved_completion is not None:
            self._invoke._guarded_chat_completion = self._saved_completion


def code_under_measure(checkout: Path) -> str:
    """One line naming the code that ran: its path, head and dirtiness."""
    head = c.git_query(checkout, "rev-parse", "--short", "HEAD")
    status = c.git_query(checkout, "status", "--porcelain")
    dirty = "unknown" if status is None else ("true" if status else "false")
    return f"code under measure: {checkout} | head={head or 'unknown'} | dirty={dirty}"


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--states-dir",
        type=Path,
        required=True,
        help="directory of recorded state_full_*.json dumps",
    )
    parser.add_argument(
        "--checkout",
        type=Path,
        default=ROOT,
        help="the checkout whose governance phase runs (default: this one)",
    )
    parser.add_argument(
        "--panel-file",
        type=Path,
        default=None,
        help="the panel's ids, to label documents by panel position",
    )
    args = parser.parse_args(argv)

    docs = c.docs_in(args.states_dir)
    if not docs:
        print(f"no state_full_*.json under {args.states_dir}")
        return 2
    panel = c.read_panel(args.panel_file)
    records = c.labelled(
        [(doc, c.load_state(args.states_dir, doc)) for doc in docs], panel
    )

    print(
        c.render_provenance(
            Path(__file__),
            list(argv if argv is not None else sys.argv[1:]),
            directories=[args.states_dir],
            loaded=len(records),
        )
    )
    print(code_under_measure(args.checkout))
    print(c.labels_note(args.panel_file))

    invoke, phase, writer, state_class = load_phase(args.checkout)
    with _NoModel(invoke) as no_model:
        with_vote = same = replayed_none = invented = 0
        control_moved = 0
        asking = 0
        lines: List[str] = []
        for label, _doc, record in records:
            recorded = recorded_vote(record)
            with_vote += recorded is not None
            before = no_model.asks
            decision, _result = replay(record, phase, writer, state_class)
            asked = no_model.asks - before
            asking += asked > 0
            moved = moved_figures(recorded, decision)
            if recorded is not None and decision is None:
                replayed_none += 1
            if recorded is None and decision is not None:
                invented += 1
            same += not moved
            control, _control_result = replay(
                record,
                phase,
                writer,
                state_class,
                per_argument=two_options_swapped(per_argument_scores(record)),
            )
            control_moved += bool(moved_figures(decision, control))
            state_of = "recorded vote" if recorded is not None else "no recorded vote"
            verdict = "figures same" if not moved else "MOVED " + ", ".join(moved)
            lines.append(
                f"  {label}: {state_of} — {verdict} ({len(FIGURES)} compared)"
                f" | client asked: {'yes' if asked else 'no'}"
                f" | control moved: {'yes' if moved_figures(decision, control) else 'no'}"
            )

    compared = len(records)
    print(f"states read: {compared}; with a recorded vote: {with_vote}")
    print(f"figures compared per state: {len(FIGURES)}")
    print(
        f"states where the replayed decision equals the recorded one: "
        f"{same} of {compared}"
    )
    print(
        f"states with a recorded vote where the replay wrote none: {replayed_none}; "
        f"states with no recorded vote where the replay wrote one: {invented}"
    )
    print(
        "the phase asked for a model client on "
        f"{asking} of {compared} states (each ask refused: no call was made)"
    )
    print(
        "control (two options' scores exchanged): the figures moved on "
        f"{control_moved} of {compared} states"
    )
    for line in lines:
        print(line)
    if same != compared or not control_moved:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
