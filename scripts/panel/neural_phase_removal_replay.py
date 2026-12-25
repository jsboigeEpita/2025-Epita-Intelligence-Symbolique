"""The three acts' inputs, with and without the neural fallacy phase (#4040).

#4040 removes ``neural_detect`` from the ``spectacular`` workflow. This
instrument takes recorded states and reads each one twice — as recorded, and
with every trace of the neural phase removed — and compares what the three act
writers are given: the evidence each act builds from the state, and the prompt
made of it. No model call.

Removed: the state fields the neural writer fills, the ``neural_detect`` entry
of each formal-synthesis report, of the workflow record (phases and degraded
list) and of the usage ledger. The reports' summary prose is replaced by a
sentinel, so an act that read it would differ.

A control runs beside each state: the same state without its hierarchical
fallacies, which the acts do read. If the control changes no prompt on any
state, the instrument cannot see a change and exits 1.

Limit: the deep synthesis listed the neural detections in its briefing, and the
acts read its gate verdicts. A recorded state holds those verdicts fixed; a
fresh run draws new ones.

Usage:
    python scripts/panel/neural_phase_removal_replay.py <states-dir> [...]

Exit codes: ``0`` every state gives the same three prompts, ``1`` a difference
or a blind control, ``2`` nothing to read.

Privacy: counts and act names only — never a prompt, never a document id.
"""

from __future__ import annotations

import copy
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List, Mapping, Sequence, Tuple

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.panel._common import docs_in, load_state, render_provenance  # noqa: E402

from argumentation_analysis.core.shared_state import (  # noqa: E402
    UnifiedAnalysisState,
)
from argumentation_analysis.reporting.restitution.act1_framing_plugin import (  # noqa: E402
    build_act1_evidence,
    build_act1_prompt,
)
from argumentation_analysis.reporting.restitution.act2_narrative_plugin import (  # noqa: E402
    build_act2_evidence,
    build_act2_prompt,
)
from argumentation_analysis.reporting.restitution.act3_conclusion_plugin import (  # noqa: E402
    build_act3_evidence,
    build_act3_prompt,
)

NEURAL_PHASE = "neural_detect"
NEURAL_CAPABILITY = "neural_fallacy_detection"
NEURAL_FIELDS = (
    "neural_fallacy_scores",
    "neural_finish_reason_events",
    "neural_finish_reason_counts",
    "neural_configured_model",
    "neural_phase_status",
)
SUMMARY_SENTINEL = "<summary removed>"
ACTS = (
    ("act1", build_act1_evidence, build_act1_prompt),
    ("act2", build_act2_evidence, build_act2_prompt),
    ("act3", build_act3_evidence, build_act3_prompt),
)

State = Dict[str, Any]


def without_neural_phase(raw: Mapping[str, Any]) -> State:
    """The state as a run without the phase would have left it."""
    state = copy.deepcopy(dict(raw))
    blank = UnifiedAnalysisState("")
    for name in NEURAL_FIELDS:
        state[name] = copy.deepcopy(getattr(blank, name))
    for report in state.get("formal_synthesis_reports") or []:
        if not isinstance(report, dict):
            continue
        (report.get("phase_results") or {}).pop(NEURAL_PHASE, None)
        if "summary" in report:
            report["summary"] = SUMMARY_SENTINEL
    for record in (state.get("workflow_results") or {}).values():
        if not isinstance(record, dict):
            continue
        phases = record.get("phases")
        if isinstance(phases, dict):
            phases.pop(NEURAL_PHASE, None)
        for key, gone in (
            ("degraded_phases", NEURAL_PHASE),
            ("capabilities_degraded", NEURAL_CAPABILITY),
            ("capabilities_used", NEURAL_CAPABILITY),
        ):
            if isinstance(record.get(key), list):
                record[key] = [value for value in record[key] if value != gone]
    (state.get("llm_usage") or {}).pop(NEURAL_PHASE, None)
    return state


def without_fallacies(raw: Mapping[str, Any]) -> State:
    """The control: a change the acts must see."""
    state = copy.deepcopy(dict(raw))
    state["identified_fallacies"] = {}
    return state


def act_inputs(raw: Mapping[str, Any]) -> Dict[str, Tuple[Any, str]]:
    """Evidence and prompt of each act, each built from its own copy."""
    inputs = {}
    for name, evidence_of, prompt_of in ACTS:
        evidence = evidence_of(SimpleNamespace(**copy.deepcopy(dict(raw))))
        inputs[name] = (evidence, prompt_of(evidence))
    return inputs


def differing_acts(
    left: Mapping[str, Tuple[Any, str]], right: Mapping[str, Tuple[Any, str]]
) -> List[str]:
    """The acts whose evidence or prompt is not the same on both sides."""
    return [name for name, pair in left.items() if pair != right[name]]


def main(argv: Sequence[str]) -> int:
    directories = [Path(arg) for arg in argv]
    states = [
        load_state(directory, doc)
        for directory in directories
        for doc in docs_in(directory)
    ]
    if not states:
        print("nothing to read: give one or more states directories")
        return 2

    holding = changed = control_seen = prompt_chars = 0
    differing: Dict[str, int] = {name: 0 for name, _, _ in ACTS}
    for raw in states:
        holding += bool(raw.get("neural_fallacy_scores"))
        recorded = act_inputs(raw)
        prompt_chars += sum(len(prompt) for _, prompt in recorded.values())
        acts = differing_acts(recorded, act_inputs(without_neural_phase(raw)))
        changed += bool(acts)
        for name in acts:
            differing[name] += 1
        control_seen += bool(
            differing_acts(recorded, act_inputs(without_fallacies(raw)))
        )

    print(
        render_provenance(
            Path(__file__),
            argv,
            directories=directories,
            loaded=len(states),
        )
    )
    print(f"states read: {len(states)}; with neural detections: {holding}")
    print(f"prompt characters compared (recorded side, three acts): {prompt_chars}")
    print(
        f"states where an act differs without the neural phase: {changed} "
        + " ".join(f"{name}={count}" for name, count in differing.items())
    )
    print(
        "control (hierarchical fallacies removed): an act differs on "
        f"{control_seen} of {len(states)} states"
    )
    return 1 if changed or not control_seen else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
